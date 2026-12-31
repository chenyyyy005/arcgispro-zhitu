"""用 ArcGIS Pro Python 预检并导出已保存布局；只读工程，不代替目视验收。"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

try:
    import arcpy
except ImportError:
    arcpy = None

VALID_REQUIRE_ELEMENTS = ("title", "legend", "north_arrow", "scale_bar", "grid")
VERBOSE_SCALEBAR_UNITS = {"kilometers", "meters", "miles", "feet", "centimeters", "millimeters"}
NOISE_LEGEND_KEYWORDS = ("山体阴影", "山影", "hillshade", "蒙版", "掩膜", "mask", "world imagery", "wayback")
TECH_NAME_RE = re.compile(
    r"(?:\.(?:shp|tif|tiff|img|gdb|lyrx)$|(?:^|_)(?:clip|proj|reproj|utm\d+|wgs84|cgcs2000|objectid|gridcode|shape_area|shape_leng)(?:$|_))",
    re.IGNORECASE,
)
RAW_DECIMALS_RE = re.compile(r"\d+\.\d{4,}")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _is_nice_division(val: object) -> bool:
    if not isinstance(val, (int, float)) or math.isnan(val) or math.isinf(val) or val <= 0:
        return False
    exp = math.floor(math.log10(val))
    mant = val / (10.0**exp)
    return any(abs(mant - m) <= 1e-3 for m in (1.0, 2.0, 2.5, 5.0, 10.0))


def _elem_box(elem, cim_obj=None) -> tuple[float, float, float, float] | None:
    """按元素 CIM anchor（或 frame rings）精确计算页面包围盒 (xmin, ymin, xmax, ymax)。"""
    if cim_obj is not None:
        frame = getattr(cim_obj, "frame", None)
        rings = frame.get("rings") if isinstance(frame, dict) else getattr(frame, "rings", None)
        if rings:
            xs = [float(pt[0]) for ring in rings for pt in ring]
            ys = [float(pt[1]) for ring in rings for pt in ring]
            if xs and ys:
                return (min(xs), min(ys), max(xs), max(ys))

    x = getattr(elem, "elementPositionX", None)
    y = getattr(elem, "elementPositionY", None)
    w = getattr(elem, "elementWidth", None)
    h = getattr(elem, "elementHeight", None)
    if not all(isinstance(v, (int, float)) for v in (x, y, w, h)):
        return None
    if w <= 0 or h <= 0:
        return None
    xf, yf, wf, hf = float(x), float(y), float(w), float(h)
    anchor = str(getattr(cim_obj, "anchor", "BottomLeftCorner") or "BottomLeftCorner")
    if anchor.startswith("Top"):
        y1, y2 = yf - hf, yf
    elif anchor in ("LeftMidPoint", "CenterPoint", "RightMidPoint"):
        y1, y2 = yf - hf / 2.0, yf + hf / 2.0
    else:
        y1, y2 = yf, yf + hf

    if anchor.endswith("RightCorner") or anchor == "RightMidPoint":
        x1, x2 = xf - wf, xf
    elif anchor in ("TopMidPoint", "CenterPoint", "BottomMidPoint"):
        x1, x2 = xf - wf / 2.0, xf + wf / 2.0
    else:
        x1, x2 = xf, xf + wf
    return (x1, y1, x2, y2)


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], tol: float = 0.5) -> bool:
    ox = min(a[2], b[2]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    return ox > tol and oy > tol


def _layer_geom_kind(lyr, lyr_cim=None) -> str:
    """判断可见矢量图层几何类型（point / polyline / hollow_polygon / polygon / ''），用于检测被不透明栅格压盖。"""
    st = str(getattr(lyr, "shapeType", "") or "").lower()
    sym = None
    if lyr_cim is not None:
        rend = getattr(lyr_cim, "renderer", None)
        sym = getattr(getattr(rend, "symbol", None), "symbol", None)
        if not st and sym is not None:
            sname = type(sym).__name__
            if "Point" in sname:
                st = "point"
            elif "Line" in sname:
                st = "polyline"
            elif "Polygon" in sname:
                st = "polygon"
    if not st and arcpy is not None and getattr(lyr, "dataSource", None):
        try:
            st = str(getattr(arcpy.Describe(lyr.dataSource), "shapeType", "") or "").lower()
        except Exception:
            st = ""
    if "point" in st:
        return "point"
    if "line" in st:
        return "polyline"
    if "polygon" in st:
        if sym is not None:
            slayers = list(getattr(sym, "symbolLayers", None) or [])
            if slayers and not any("Fill" in type(sl).__name__ and getattr(sl, "enable", True) for sl in slayers):
                return "hollow_polygon"
        return "polygon"
    return ""


def _collect_layout_preflight(layout) -> dict:
    frames = layout.listElements("MAPFRAME_ELEMENT")
    texts = layout.listElements("TEXT_ELEMENT")
    legends = layout.listElements("LEGEND_ELEMENT")
    scalebars = layout.listElements("MAPSURROUND_ELEMENT")
    graphics = layout.listElements("GRAPHIC_ELEMENT")

    has_cjk_text = any(CJK_RE.search(getattr(t, "text", "") or "") for t in texts)
    carto_issues: list[str] = []

    # 收集所有图层引用、主图框宽度、地图框包围盒，并排查“不透明栅格压住可见矢量点/线/空心边界”
    layer_by_name = {}
    frame_widths: list[float] = []
    frame_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
    for frame in frames:
        fw = getattr(frame, "elementWidth", None)
        if isinstance(fw, (int, float)) and fw > 0:
            frame_widths.append(float(fw))
        try:
            fcim_box = frame.getDefinition("V3")
        except Exception:
            fcim_box = None
        fbox = _elem_box(frame, fcim_box)
        if fbox:
            frame_boxes.append((frame.name, fbox))
        if frame.map:
            top_opaque_raster: tuple[str, float] | None = None
            for lyr in frame.map.listLayers():
                layer_by_name[lyr.name] = lyr
                if getattr(lyr, "isGroupLayer", False) or not bool(getattr(lyr, "visible", True)):
                    continue
                if getattr(lyr, "isRasterLayer", False):
                    trans = float(getattr(lyr, "transparency", 0.0) or 0.0)
                    if trans < 10.0 and top_opaque_raster is None:
                        top_opaque_raster = (lyr.name, trans)
                elif getattr(lyr, "isFeatureLayer", False) and top_opaque_raster is not None:
                    l_lower = (lyr.name or "").lower()
                    if any(kw in l_lower for kw in NOISE_LEGEND_KEYWORDS):
                        continue
                    try:
                        lcim_v = lyr.getDefinition("V3")
                    except Exception:
                        lcim_v = None
                    gkind = _layer_geom_kind(lyr, lcim_v)
                    if gkind in ("point", "polyline", "hollow_polygon"):
                        carto_issues.append(
                            f"不透明栅格层 '{top_opaque_raster[0]}'（透明度 {top_opaque_raster[1]:.0f}%）"
                            f"位于可见矢量层 '{lyr.name}' 上方，将遮盖点/线或边界要素（请把矢量移至栅格上方）"
                        )
    primary_frame_w = max(frame_widths) if frame_widths else None

    north_arrows = []
    scale_bars = []
    placed_boxes: list[tuple[str, tuple[float, float, float, float]]] = []

    for elem in scalebars:
        name_lower = (elem.name or "").lower()
        try:
            cim = elem.getDefinition("V3")
            cim_type = type(cim).__name__
        except Exception:
            cim = None
            cim_type = ""
        if "NorthArrow" in cim_type or "指北" in (elem.name or "") or "north" in name_lower:
            north_arrows.append({"name": elem.name, "x": elem.elementPositionX, "y": elem.elementPositionY})
            box = _elem_box(elem, cim)
            if box:
                placed_boxes.append((f"指北针:{elem.name}", box))
        elif "ScaleBar" in cim_type or "ScaleLine" in cim_type or "比例尺" in (elem.name or "") or "scale" in name_lower:
            sb_entry = {"name": elem.name, "x": elem.elementPositionX, "y": elem.elementPositionY, "type": cim_type}
            if cim is not None:
                unit_lbl = str(getattr(cim, "unitLabel", "") or "").strip()
                div_val = getattr(cim, "division", None)
                units_val = getattr(cim, "units", None)
                sb_entry["unit_label"] = unit_lbl
                sb_entry["division"] = div_val
                if unit_lbl.lower() in VERBOSE_SCALEBAR_UNITS:
                    carto_issues.append(f"比例尺 {elem.name} 含英文全拼单位 '{unit_lbl}'（建议改为 km/m 或 公里/米）")
                if isinstance(div_val, (int, float)) and div_val > 0 and not _is_nice_division(div_val):
                    carto_issues.append(f"比例尺 {elem.name} 刻度非整齐数（division={div_val}）")
                if units_val == "":
                    carto_issues.append(f"比例尺 {elem.name} units 为空（需设为 {{'uwkid': 9036}} 或 9001）")
                bar_w = getattr(cim, "barWidth", None)
                eff_w = float(bar_w) if isinstance(bar_w, (int, float)) and bar_w > 0 else getattr(elem, "elementWidth", None)
                if primary_frame_w and isinstance(eff_w, (int, float)) and eff_w > 0:
                    ratio = float(eff_w) / primary_frame_w
                    sb_entry["frame_ratio"] = round(ratio, 4)
                    if ratio < 0.10 or ratio > 0.45:
                        carto_issues.append(
                            f"比例尺 {elem.name} 条长占主图框宽度 {ratio:.1%}（建议控制在 12%–42% 之间）"
                        )
            scale_bars.append(sb_entry)
            box = _elem_box(elem, cim)
            if box:
                placed_boxes.append((f"比例尺:{elem.name}", box))

    overflow_legends: list[str] = []
    for leg in legends:
        try:
            lcim = leg.getDefinition("V3")
        except Exception:
            lcim = None
        if bool(getattr(leg, "isOverflowing", False)):
            overflow_legends.append(leg.name)
            carto_issues.append(
                f"图例 {leg.name} 内容溢出边界框（isOverflowing=True，部分图例项被裁切，请调大框高、改用 --legend-pos right 或增加均衡分栏）"
            )
        box = _elem_box(leg, lcim)
        if box:
            placed_boxes.append((f"图例:{leg.name}", box))
        if lcim is not None:
            ltitle = str(getattr(lcim, "title", "") or "").strip()
            if has_cjk_text and bool(getattr(lcim, "showTitle", False)) and ltitle.lower() == "legend":
                carto_issues.append(f"图例 {leg.name} 仍使用英文默认标题 'Legend'")
            for it in getattr(lcim, "items", None) or []:
                iname = str(getattr(it, "name", "") or "")
                ilower = iname.lower()
                if any(kw in ilower for kw in NOISE_LEGEND_KEYWORDS):
                    carto_issues.append(f"图例 {leg.name} 混入辅助/噪声图层 '{iname}'")
                if TECH_NAME_RE.search(iname):
                    carto_issues.append(f"图例 {leg.name} 暴露原始文件或技术字段名 '{iname}'")
                lyr_obj = layer_by_name.get(iname)
                if lyr_obj is not None:
                    try:
                        lyr_cim = lyr_obj.getDefinition("V3")
                        rend = getattr(lyr_cim, "renderer", None)
                        rtype = type(rend).__name__ if rend is not None else ""
                        if rtype == "CIMSimpleRenderer":
                            if bool(getattr(it, "showLayerName", False)) and not bool(getattr(it, "showLabels", True)):
                                carto_issues.append(
                                    f"图例单符号项 '{iname}' 处于文字在上/图标在下错位模式（请设 showLayerName=False, showLabels=True）"
                                )
                        if rtype == "CIMClassBreaksRenderer":
                            ntype = str(getattr(rend, "normalizationType", "") or "")
                            nfield = str(getattr(rend, "normalizationField", "") or "").strip()
                            if ntype == "Field" and not nfield:
                                carto_issues.append(
                                    f"分级面图层 '{iname}' 归一化失效（normalizationType='Field' 但 normalizationField 为空，要素将渲染成全白！请设 normalizationType='Nothing' 或改用 classify_vector.py）"
                                )
                            vei = getattr(rend, "valueExpressionInfo", None)
                            if vei is not None and not str(getattr(vei, "expression", "") or "").strip():
                                carto_issues.append(
                                    f"分级面图层 '{iname}' 含非空但表达式为空的 valueExpressionInfo（Pro 3.7 会将全部要素渲染成全白！请设 valueExpressionInfo=None 或改用 classify_vector.py）"
                                )
                        for br in getattr(rend, "breaks", None) or []:
                            lbl = str(getattr(br, "label", "") or "")
                            if RAW_DECIMALS_RE.search(lbl):
                                carto_issues.append(f"图例项 '{iname}' 含未格式化长小数断点 '{lbl}'")
                                break
                        colz = getattr(lyr_cim, "colorizer", None)
                        colz_type = type(colz).__name__ if colz is not None else ""
                        if colz_type == "CIMRasterStretchColorizer":
                            st_val = getattr(colz, "stretchType", None)
                            if not st_val or str(st_val).lower() == "minmax":
                                carto_issues.append(
                                    f"图例连续栅格项 '{iname}' 拉伸类型无效（stretchType={st_val!r}，易致整图发白，需设为 MinimumMaximum）"
                                )
                            pw_val = float(getattr(it, "patchWidth", 0.0) or 0.0)
                            ph_val = float(getattr(it, "patchHeight", 0.0) or 0.0)
                            if pw_val > 0.0 or ph_val > 0.0:
                                carto_issues.append(
                                    f"图例连续栅格项 '{iname}' 设了固定色块尺寸（{pw_val}×{ph_val}），Pro 3.x 会隐藏色带条（请设为 0）"
                                )
                        for br in getattr(colz, "classBreaks", None) or []:
                            lbl = str(getattr(br, "label", "") or "")
                            if RAW_DECIMALS_RE.search(lbl):
                                carto_issues.append(f"图例栅格项 '{iname}' 含未格式化长小数断点 '{lbl}'")
                                break
                    except Exception:
                        pass

    # 收集信息卡片包围盒，用于检测 PointText（如 MetaText）越出卡片右/下边界
    info_card_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
    for gr in graphics:
        gname = str(getattr(gr, "name", "") or "")
        if gname == "InfoCard" or "infocard" in gname.lower():
            try:
                gcim = gr.getDefinition("V3")
            except Exception:
                gcim = None
            gbox = _elem_box(gr, gcim)
            if gbox:
                info_card_boxes.append((gname, gbox))

    page_w = getattr(layout, "pageWidth", None)
    page_h = getattr(layout, "pageHeight", None)

    # 全部文本元素：标题/眉标防压地图框 + 全部文本（含 PointText MetaText）页面越界与信息卡片越界检测
    title_name_markers = ("title", "subtitle", "kicker", "标题", "副标题", "眉标")
    for txt in texts:
        if not (getattr(txt, "text", "") or "").strip():
            continue
        tname = str(getattr(txt, "name", "") or "")
        try:
            tcim = txt.getDefinition("V3")
        except Exception:
            tcim = None
        tbox = _elem_box(txt, tcim)
        if tbox is None:
            continue
        if any(mk in tname.lower() for mk in title_name_markers):
            for fname, fbox in frame_boxes:
                if _boxes_overlap(tbox, fbox, tol=0.8):
                    carto_issues.append(f"标题元素压盖地图框：{tname} 与 {fname}")
        if isinstance(page_w, (int, float)) and isinstance(page_h, (int, float)):
            if tbox[0] < -0.5 or tbox[1] < -0.5 or tbox[2] > page_w + 0.5 or tbox[3] > page_h + 0.5:
                carto_issues.append(f"文本越出页面边界：{tname}（{[round(v, 1) for v in tbox]}）")
        for cname, cbox in info_card_boxes:
            if cbox[0] - 0.5 <= tbox[0] <= cbox[2] - 2.0 and cbox[1] - 0.5 <= tbox[3] <= cbox[3] + 0.5:
                if tbox[2] > cbox[2] + 0.5 or tbox[1] < cbox[1] - 0.5:
                    carto_issues.append(
                        f"文本越出信息卡片边界：{tname}（{[round(v, 1) for v in tbox]} 超出 {cname} {[round(v, 1) for v in cbox]}，请缩短或换行）"
                    )

    # 页面越界与关键元素两两碰撞检测
    if isinstance(page_w, (int, float)) and isinstance(page_h, (int, float)):
        for label, box in placed_boxes:
            if box[0] < -0.5 or box[1] < -0.5 or box[2] > page_w + 0.5 or box[3] > page_h + 0.5:
                carto_issues.append(f"元素越出页面边界：{label}（{[round(v, 1) for v in box]}）")
    for idx in range(len(placed_boxes)):
        for jdx in range(idx + 1, len(placed_boxes)):
            if _boxes_overlap(placed_boxes[idx][1], placed_boxes[jdx][1]):
                carto_issues.append(f"布局元素发生重叠：{placed_boxes[idx][0]} 与 {placed_boxes[jdx][0]}")

    grids = []
    for frame in frames:
        try:
            fcim = frame.getDefinition("V3")
            for grid in getattr(fcim, "grids", None) or []:
                grids.append({"frame": frame.name, "grid_name": getattr(grid, "name", ""), "type": type(grid).__name__})
        except Exception:
            pass

    broken = sorted({x.name for f in frames if f.map for x in f.map.listLayers() + f.map.listTables() if x.isBroken})
    overflow = [x.name for x in texts if x.isOverflowing]
    non_empty_texts = [x.name for x in texts if (x.text or "").strip()]

    return {
        "frame_count": len(frames),
        "frames": [
            {"name": f.name, "map": f.map.name if f.map else None, "scale": f.camera.scale if f.map else None}
            for f in frames
        ],
        "broken_sources": broken,
        "overflow_texts": overflow,
        "overflow_legends": overflow_legends,
        "text_elements": non_empty_texts,
        "legend_count": len(legends),
        "north_arrows": north_arrows,
        "scale_bars": scale_bars,
        "grids": grids,
        "carto_issues": carto_issues,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project", required=True, help="已保存 .aprx 副本路径")
    p.add_argument("--layout", required=True, help="唯一布局名")
    p.add_argument("--out", help="新 PNG / PDF / TIF 导出路径（--preflight-only 时可省略）")
    p.add_argument("--dpi", type=int, default=300, help="导出分辨率，默认 300")
    p.add_argument("--preflight-only", action="store_true", help="仅做布局要素与断链预检，不导出文件")
    p.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的导出文件")
    p.add_argument(
        "--allow-overflow",
        action="store_true",
        help="检测到文本溢出时仅输出告警而不中止（便于草图导出检查）",
    )
    p.add_argument(
        "--require-elements",
        default="",
        help="细粒度必选要素清单（逗号分隔，可选值：title,legend,north_arrow,scale_bar,grid）",
    )
    p.add_argument(
        "--require-standard-elements",
        action="store_true",
        help="强制要求至少存在文本标题、图例、指北针、比例尺（等价于 --require-elements title,legend,north_arrow,scale_bar）",
    )
    p.add_argument(
        "--require-grid",
        action="store_true",
        help="强制要求地图框至少配置 1 个经纬网/格网（等价于 --require-elements grid）",
    )
    p.add_argument(
        "--strict-carto",
        action="store_true",
        help="严格制图体检：若比例尺/图例/元素越界或碰撞存在问题则中止导出",
    )
    a = p.parse_args()

    req_set: set[str] = set()
    if a.require_elements:
        tokens = [t.strip().lower() for t in a.require_elements.split(",") if t.strip()]
        unknown = [t for t in tokens if t not in VALID_REQUIRE_ELEMENTS]
        if unknown:
            p.error(
                f"--require-elements 含无效项：{', '.join(unknown)}；"
                f"可选值：{', '.join(VALID_REQUIRE_ELEMENTS)}"
            )
        req_set.update(tokens)
    if a.require_standard_elements:
        req_set.update(("title", "legend", "north_arrow", "scale_bar"))
    if a.require_grid:
        req_set.add("grid")

    if arcpy is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")

    project = Path(a.project).resolve(strict=True)
    if project.suffix.lower() != ".aprx" or a.dpi <= 0:
        p.error("需要有效 .aprx 文件和正整数 dpi")
    if not a.preflight_only:
        if not a.out:
            p.error("导出模式必须指定 --out")
        out = Path(a.out).resolve()
        if out.suffix.lower() not in (".png", ".pdf", ".tif", ".tiff"):
            p.error("--out 仅支持 .png / .pdf / .tif")
        if out.exists() and not a.overwrite:
            raise FileExistsError(out)
    else:
        out = None

    aprx = arcpy.mp.ArcGISProject(str(project))
    layouts = [x for x in aprx.listLayouts() if x.name == a.layout]
    if len(layouts) != 1:
        raise ValueError(f"布局必须唯一：{a.layout}；现有：{[x.name for x in aprx.listLayouts()]}")
    layout = layouts[0]

    preflight = _collect_layout_preflight(layout)
    warnings: list[str] = []
    if preflight["frame_count"] == 0 or any(f["map"] is None for f in preflight["frames"]):
        raise ValueError("布局必须含有已绑定地图的地图框")
    if preflight["broken_sources"]:
        raise ValueError(f"布局引用断链：{preflight['broken_sources']}")
    if preflight["overflow_texts"]:
        if a.allow_overflow:
            msg = f"文字溢出（已因 --allow-overflow 放行）：{preflight['overflow_texts']}"
            warnings.append(msg)
            print(f"[WARN] {msg}", file=sys.stderr)
        else:
            raise ValueError(f"文字溢出：{preflight['overflow_texts']}")

    if preflight.get("carto_issues"):
        if a.strict_carto:
            raise ValueError(f"制图体检未通过（--strict-carto）：{preflight['carto_issues']}")
        for issue in preflight["carto_issues"]:
            warnings.append(issue)

    if req_set:
        missing = []
        if "title" in req_set and not preflight["text_elements"]:
            missing.append("图名/文本元素")
        if "legend" in req_set and preflight["legend_count"] == 0:
            missing.append("图例")
        if "north_arrow" in req_set and not preflight["north_arrows"]:
            missing.append("指北针")
        if "scale_bar" in req_set and not preflight["scale_bars"]:
            missing.append("比例尺")
        if "grid" in req_set and not preflight["grids"]:
            missing.append("经纬网/格网")
        if missing:
            raise ValueError(f"缺少必备地图要素，中止导出：{', '.join(missing)}")

    payload = {
        "software": arcpy.GetInstallInfo()["Version"],
        "project": str(project),
        "layout": layout.name,
        "page": [layout.pageWidth, layout.pageHeight],
        "page_units": layout.pageUnits,
        "preflight": preflight,
        "warnings": warnings,
        "visual_check": "未检查",
        "migration_check": "未检查",
    }

    if a.preflight_only:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    assert out is not None
    out.parent.mkdir(parents=True, exist_ok=True)
    ext = out.suffix.lower()
    fmt_name = "TIFF" if ext in (".tif", ".tiff") else ext[1:].upper()
    fmt = arcpy.mp.CreateExportFormat(fmt_name, str(out))
    fmt.resolution = a.dpi
    if ext == ".pdf":
        fmt.embedFonts = True
        fmt.outputAsImage = False
    layout.export(fmt)
    if not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError("导出未产生有效文件")

    payload["dpi"] = a.dpi
    payload["output"] = str(out)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
