#!/usr/bin/env python3
"""清洗并精修 ArcGIS Pro 布局图例：自动剔除噪声层、修复单符号纵排错位、清洗 6 位小数断点与技术名。"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

try:
    import arcpy
    from arcpy import cim
except ImportError:
    arcpy = None
    cim = None

NOISE_LAYER_KEYWORDS = (
    "山体阴影",
    "山影",
    "hillshade",
    "阴影",
    "蒙版",
    "掩膜",
    "mask",
    "basemap",
    "底图",
    "world imagery",
    "world_imagery",
    "wayback",
    "tianditu",
    "天地图",
    "高德",
    "mapbox",
    "osm",
    "world topographic",
    "world hillshade",
)
NOISE_EXACT_NAMES = frozenset({"topographic", "world topographic map", "world hillshade"})

RAW_RANGE_RE = re.compile(
    r"^\s*([+-]?\d+(?:\.\d+)?)\s*(?:-|–|—|~|to)\s*([+-]?\d+(?:\.\d+)?)\s*$",
    re.IGNORECASE,
)
RAW_DECIMALS_RE = re.compile(r"\d+\.\d{4,}")
TECH_SUFFIX_RE = re.compile(r"\.(?:shp|tif|tiff|img|gdb|lyrx)$", re.IGNORECASE)


def is_noise_layer_name(name: str) -> bool:
    """识别常见的纯视觉辅助层/底图名称（不应默认放进专题图例）。"""
    lower = (name or "").strip().lower()
    if not lower:
        return True
    if lower in NOISE_EXACT_NAMES:
        return True
    return any(kw in lower for kw in NOISE_LAYER_KEYWORDS)


def sanitize_display_name(raw_name: str, rename_map: dict[str, str] | None = None) -> str:
    """将图层原名映射为干净展示名（优先 rename_map，其次去除常见文件后缀）。"""
    text = (raw_name or "").strip()
    if rename_map and text in rename_map:
        return str(rename_map[text]).strip()
    return TECH_SUFFIX_RE.sub("", text).strip()


def resolve_simple_renderer_label(
    layer_name: str,
    existing_label: str | None,
    rename_map: dict[str, str] | None = None,
) -> str:
    """决定单符号图例文字：优先 rename_map，其次保留已设置的干净自定义 renderer.label（如 vector_symbols.py 写入），最后回退清洗图层名。"""
    lname = (layer_name or "").strip()
    if rename_map and lname in rename_map and str(rename_map[lname]).strip():
        return str(rename_map[lname]).strip()
    cur = (existing_label or "").strip()
    if (
        cur
        and cur != lname
        and not TECH_SUFFIX_RE.search(cur)
        and not RAW_RANGE_RE.match(cur)
        and not RAW_DECIMALS_RE.search(cur)
    ):
        return cur
    return sanitize_display_name(lname, rename_map)


def _fmt_num(val: float, decimals: int) -> str:
    if decimals <= 0 or abs(val - round(val)) < 1e-6:
        return f"{int(round(val))}"
    text = f"{val:.{decimals}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def choose_range_decimals(values: list[float]) -> int:
    """根据一组断点数值跨度自动选择合适的小数位数（彻底消灭 6 位野生小数）。"""
    clean = [v for v in values if isinstance(v, (int, float)) and not math.isnan(v) and not math.isinf(v)]
    if not clean:
        return 0
    if all(abs(v - round(v)) < 1e-4 for v in clean):
        return 0
    span = max(clean) - min(clean)
    if span >= 50:
        return 0
    if span >= 5:
        return 1
    if span >= 0.5:
        return 2
    return 3


def format_break_label(
    low: float | None,
    high: float | None,
    *,
    decimals: int = 0,
    is_first: bool = False,
    is_last: bool = False,
    sep: str = "–",
) -> str:
    """将数值断点格式化为干净易读区间标签（如 '63–200'、'≤ 100'、'> 500'）。"""
    if low is None and high is not None:
        return f"≤ {_fmt_num(high, decimals)}"
    if high is None and low is not None:
        return f"> {_fmt_num(low, decimals)}"
    assert low is not None and high is not None
    if is_first and low == high:
        return f"≤ {_fmt_num(high, decimals)}"
    if is_last and low == high:
        return f"> {_fmt_num(low, decimals)}"
    return f"{_fmt_num(low, decimals)}{sep}{_fmt_num(high, decimals)}"


def clean_raw_range_label(label: str, decimals: int | None = None) -> str:
    """清洗 ArcGIS Pro 默认生成的 '0.000000 - 123.456789' 野生 6 位小数区间标签。"""
    m = RAW_RANGE_RE.match(label or "")
    if not m:
        return (label or "").strip()
    lo, hi = float(m.group(1)), float(m.group(2))
    dec = choose_range_decimals([lo, hi]) if decimals is None else decimals
    return format_break_label(lo, hi, decimals=dec)


def _c(cls_name: str):
    return cim.CreateCIMObjectFromClassName(cls_name, "V3")


def _rgb(r: int, g: int, b: int, a: float = 100.0):
    c = _c("CIMRGBColor")
    c.values = [r, g, b, a]
    return c


def _fill(r: int, g: int, b: int, a: float = 100.0):
    f = _c("CIMSolidFill")
    f.enable = True
    f.color = _rgb(r, g, b, a)
    return f


def _stroke(r: int, g: int, b: int, w: float, a: float = 100.0):
    s = _c("CIMSolidStroke")
    s.enable = True
    s.color = _rgb(r, g, b, a)
    s.width = w
    return s


def _text_sym(font: str, size: float, rgb: tuple[int, int, int], bold: bool = False):
    ts = _c("CIMTextSymbol")
    ts.fontFamilyName = font
    ts.fontStyleName = "Bold" if bold else "Regular"
    ts.height = size
    ps = _c("CIMPolygonSymbol")
    ps.symbolLayers = [_fill(*rgb, 100.0)]
    ts.symbol = ps
    ref = _c("CIMSymbolReference")
    ref.symbol = ts
    return ref


def _poly_ref(fill_rgba: tuple[int, int, int, float]):
    ps = _c("CIMPolygonSymbol")
    ps.symbolLayers = [_fill(*fill_rgba)]
    ref = _c("CIMSymbolReference")
    ref.symbol = ps
    return ref


def _line_ref(stroke_rgba: tuple[int, int, int, float], width: float):
    ls = _c("CIMLineSymbol")
    ls.symbolLayers = [_stroke(stroke_rgba[0], stroke_rgba[1], stroke_rgba[2], width, stroke_rgba[3])]
    ref = _c("CIMSymbolReference")
    ref.symbol = ls
    return ref


def _clean_layer_renderer_labels(
    lyr,
    layer_name: str,
    rename_map: dict[str, str] | None = None,
    format_decimals: bool = True,
) -> tuple[str, str]:
    """规范图层自身渲染器标签，并返回 (渲染模式 'simple'|'multi'|'stretch', 最终展示名)。"""
    d = lyr.getDefinition("V3")
    rend = getattr(d, "renderer", None)
    if rend is not None:
        rtype = type(rend).__name__
        if rtype == "CIMSimpleRenderer":
            # 尊重 vector_symbols.py 已写入的干净自定义 renderer.label；避免每次强迫额外传 rename-json
            eff_label = resolve_simple_renderer_label(layer_name, getattr(rend, "label", ""), rename_map)
            if getattr(rend, "label", "") != eff_label:
                rend.label = eff_label
                lyr.setDefinition(d)
            return ("simple", eff_label)
        if rtype == "CIMClassBreaksRenderer" and format_decimals:
            breaks = getattr(rend, "breaks", None) or []
            uppers = [float(b.upperBound) for b in breaks if hasattr(b, "upperBound")]
            min_b = getattr(rend, "minimumBreak", None)
            all_vals = ([float(min_b)] if isinstance(min_b, (int, float)) else []) + uppers
            dec = choose_range_decimals(all_vals)
            prev = float(min_b) if isinstance(min_b, (int, float)) else None
            changed = False
            for idx, br in enumerate(breaks):
                lbl = str(getattr(br, "label", "") or "")
                if RAW_RANGE_RE.match(lbl) or not lbl:
                    hi = float(br.upperBound)
                    br.label = format_break_label(prev, hi, decimals=dec, is_first=(idx == 0))
                    changed = True
                prev = float(br.upperBound)
            if changed:
                lyr.setDefinition(d)
        return ("multi", sanitize_display_name(layer_name, rename_map))

    # 栅格色带检查（区分连续拉伸 stretch 与离散分级 classify）
    colz = getattr(d, "colorizer", None)
    colz_type = type(colz).__name__ if colz is not None else ""
    if colz_type == "CIMRasterStretchColorizer":
        return ("stretch", sanitize_display_name(layer_name, rename_map))
    if colz_type == "CIMRasterClassifyColorizer" and format_decimals:
        breaks = getattr(colz, "classBreaks", None) or []
        uppers = [float(b.upperBound) for b in breaks if hasattr(b, "upperBound")]
        min_b = getattr(colz, "minimumBreak", None)
        all_vals = ([float(min_b)] if isinstance(min_b, (int, float)) else []) + uppers
        dec = choose_range_decimals(all_vals)
        prev = float(min_b) if isinstance(min_b, (int, float)) else None
        changed = False
        for idx, br in enumerate(breaks):
            lbl = str(getattr(br, "label", "") or "")
            if RAW_RANGE_RE.match(lbl) or not lbl:
                hi = float(br.upperBound)
                br.label = format_break_label(prev, hi, decimals=dec, is_first=(idx == 0))
                changed = True
            prev = float(br.upperBound)
        if changed:
            lyr.setDefinition(d)
    return ("multi", sanitize_display_name(layer_name, rename_map))


def polish_legend_on_layout(
    aprx,
    layout,
    map_frame,
    *,
    name: str = "MapLegend",
    box_mm: tuple[float, float, float, float] | None = None,
    title: str = "图例",
    include_layers: list[str] | None = None,
    exclude_layers: list[str] | None = None,
    order_layers: list[str] | None = None,
    rename_map: dict[str, str] | None = None,
    drop_invisible: bool = True,
    drop_noise: bool = True,
    format_decimals: bool = True,
    font_family: str = "Microsoft YaHei",
    title_size_pt: float = 9.6,
    layer_name_size_pt: float = 8.5,
    label_size_pt: float = 8.2,
    patch_width_pt: float = 12.5,
    patch_height_pt: float = 4.8,
    card_bg: bool = False,
    columns: int = 1,
    max_height_mm: float | None = None,
) -> dict[str, object]:
    """在指定布局上创建或精修零 AI 味图例，保证左图标右文字对齐且无噪声图层。"""
    if arcpy is None or cim is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")

    m = map_frame.map
    if m is None:
        raise ValueError(f"地图框 {map_frame.name} 未绑定地图")

    include_set = set(include_layers) if include_layers else None
    exclude_set = set(exclude_layers or [])

    # 1. 判定保留哪些图层并整理渲染器标签
    layers_by_name = {lyr.name: lyr for lyr in m.listLayers() if not lyr.isGroupLayer}
    keep_names: list[str] = []
    dropped: list[dict[str, str]] = []
    layer_modes: dict[str, str] = {}

    for lyr in m.listLayers():
        if lyr.isGroupLayer:
            continue
        lname = lyr.name
        if include_set is not None:
            if lname not in include_set:
                dropped.append({"name": lname, "reason": "not_in_include"})
                continue
        else:
            if lname in exclude_set:
                dropped.append({"name": lname, "reason": "explicit_exclude"})
                continue
            if drop_invisible and not lyr.visible:
                dropped.append({"name": lname, "reason": "invisible"})
                continue
            if drop_noise and is_noise_layer_name(lname):
                dropped.append({"name": lname, "reason": "noise_layer"})
                continue

        mode, display_name = _clean_layer_renderer_labels(lyr, lname, rename_map, format_decimals=format_decimals)
        # 如果用户指定了映射重命名且为多类/连续栅格图层，同步更新图层名使图例小标题自然
        if mode in ("multi", "stretch") and display_name and display_name != lname:
            lyr.name = display_name
            layers_by_name[display_name] = lyr
            lname = display_name
        layer_modes[lname] = mode
        keep_names.append(lname)

    if order_layers:
        mapped_order = [sanitize_display_name(x, rename_map) if sanitize_display_name(x, rename_map) in layer_modes else x for x in order_layers]
        ordered = [x for x in mapped_order if x in keep_names]
        ordered += [x for x in keep_names if x not in ordered]
        keep_names = ordered

    keep_set = set(keep_names)

    # 2. 获取或新建图例元素
    leg_el = next((e for e in layout.listElements("LEGEND_ELEMENT") if e.name == name), None)
    if leg_el is None:
        bx1, by1, bx2, by2 = box_mm if box_mm is not None else (207.0, 50.0, 277.0, 159.0)
        geom = arcpy.Polygon(
            arcpy.Array([arcpy.Point(bx1, by1), arcpy.Point(bx2, by1), arcpy.Point(bx2, by2), arcpy.Point(bx1, by2)])
        )
        styles = aprx.listStyleItems("ArcGIS 2D", "LEGEND")
        leg_el = layout.createMapSurroundElement(geom, "LEGEND", map_frame, styles[0] if styles else None, name)

    # 3. 必须先关闭所有自动同步，再用原生 removeItem 移除不需要的项
    # （Pro 3.x 默认 syncNewLayer/syncLayerOrder/autoAdd=True，不关闭则重开 .aprx 时被删噪声层复活或顺序还原）
    for sync_attr in ("syncNewLayer", "syncLayerOrder", "syncLayerVisibility"):
        if hasattr(leg_el, sync_attr):
            setattr(leg_el, sync_attr, False)
    for item in list(leg_el.items):
        if item.name not in keep_set:
            leg_el.removeItem(item)

    # 4. 精细化设置 CIMLegend 与每个 CIMLegendItem
    lcim = leg_el.getDefinition("V3")
    lcim.autoAdd = False
    lcim.anchor = "TopLeftCorner"
    lcim.showTitle = bool(title.strip())
    lcim.title = title.strip()
    lcim.titleSymbol = _text_sym(font_family, title_size_pt, (40, 46, 53), bold=True)
    lcim.titleGap = 3.5
    lcim.itemGap = 2.6
    lcim.groupGap = 4.2
    lcim.columnGap = 6.0
    col_count = max(1, int(columns))
    lcim.columns = col_count
    lcim.fittingStrategy = "ManualColumns" if col_count > 1 else "AdjustFrame"

    if card_bg:
        lcim.graphicFrame.backgroundSymbol = _poly_ref((253, 252, 249, 92.0))
        lcim.graphicFrame.borderSymbol = _line_ref((188, 184, 174, 85.0), 0.5)
        if hasattr(lcim.graphicFrame, "borderGapX"):
            lcim.graphicFrame.borderGapX = 4.0
        if hasattr(lcim.graphicFrame, "borderGapY"):
            lcim.graphicFrame.borderGapY = 3.0
    else:
        lcim.graphicFrame.backgroundSymbol = _poly_ref((255, 255, 255, 0.0))
        lcim.graphicFrame.borderSymbol = _line_ref((0, 0, 0, 0.0), 0.0)

    by_name = {it.name: it for it in lcim.items if it.name in keep_set}
    rebuilt = []
    for nm in keep_names:
        it = by_name.get(nm)
        if it is None:
            continue
        mode = layer_modes.get(nm, "multi")
        it.showHeading = False
        it.showLabels = True
        if hasattr(it, "placeInNewColumn"):
            it.placeInNewColumn = False
        if mode == "stretch":
            # ArcGIS Pro 3.x 实测铁律：连续拉伸栅格图例项必须保持 patchWidth=0, patchHeight=0，否则色带条彻底消失
            it.showLayerName = True
            it.patchWidth = 0.0
            it.patchHeight = 0.0
            if hasattr(it, "scaleToPatch"):
                it.scaleToPatch = False
            it.layerNameSymbol = _text_sym(font_family, layer_name_size_pt, (44, 50, 57), bold=True)
            it.labelSymbol = _text_sym(font_family, max(label_size_pt - 0.5, 7.0), (64, 70, 77), bold=False)
        elif mode == "simple":
            it.patchWidth = float(patch_width_pt)
            it.patchHeight = float(patch_height_pt)
            it.showLayerName = False
            it.labelSymbol = _text_sym(font_family, label_size_pt, (46, 52, 59), bold=False)
        else:
            it.patchWidth = float(patch_width_pt)
            it.patchHeight = float(patch_height_pt)
            it.showLayerName = True
            it.layerNameSymbol = _text_sym(font_family, layer_name_size_pt, (44, 50, 57), bold=True)
            it.labelSymbol = _text_sym(font_family, max(label_size_pt - 0.3, 7.0), (64, 70, 77), bold=False)
        rebuilt.append(it)
    if col_count > 1 and len(rebuilt) >= col_count:
        step = len(rebuilt) / float(col_count)
        break_indices = {int(round(step * c)) for c in range(1, col_count)}
        for idx, it in enumerate(rebuilt):
            if idx in break_indices and hasattr(it, "placeInNewColumn"):
                it.placeInNewColumn = True
    lcim.items = rebuilt
    leg_el.setDefinition(lcim)

    # 若指定了 order_layers，使用原生 moveItem 二次固化顺序（防 Pro 3.7 忽略 CIM items 重排）
    if order_layers and hasattr(leg_el, "moveItem") and len(keep_names) >= 2:
        for target_nm in reversed(keep_names):
            cur_items = list(leg_el.items)
            if not cur_items or cur_items[0].name == target_nm:
                continue
            target_obj = next((x for x in cur_items if x.name == target_nm), None)
            if target_obj is not None:
                leg_el.moveItem(cur_items[0], target_obj, "BEFORE")

    if col_count > 1 and box_mm is not None:
        bx1, by1, bx2, by2 = box_mm
        leg_el.elementPositionX = bx1
        leg_el.elementPositionY = by2
        leg_el.elementWidth = max(bx2 - bx1, 20.0)
        leg_el.elementHeight = max(by2 - by1, 15.0)

    # 二次锁死自动同步并原生兜底移除，确保重开工程绝对零复活
    for sync_attr in ("syncNewLayer", "syncLayerOrder", "syncLayerVisibility"):
        if hasattr(leg_el, sync_attr):
            setattr(leg_el, sync_attr, False)
    for item in list(leg_el.items):
        if item.name not in keep_set:
            leg_el.removeItem(item)

    # 5. 可选防超高：超过 max_height_mm 自动收紧间距或切 2 列
    if col_count == 1 and max_height_mm is not None and float(leg_el.elementHeight) > max_height_mm:
        lcim2 = leg_el.getDefinition("V3")
        lcim2.autoAdd = False
        lcim2.itemGap = 1.8
        lcim2.columns = 2
        lcim2.fittingStrategy = "ManualColumns"
        items2 = list(getattr(lcim2, "items", None) or [])
        if len(items2) >= 2 and hasattr(items2[len(items2) // 2], "placeInNewColumn"):
            items2[len(items2) // 2].placeInNewColumn = True
        leg_el.setDefinition(lcim2)
        if hasattr(leg_el, "syncNewLayer"):
            leg_el.syncNewLayer = False

    rb = leg_el.getDefinition("V3")
    return {
        "name": leg_el.name,
        "title": rb.title,
        "show_title": bool(rb.showTitle),
        "sync_new_layer": bool(getattr(leg_el, "syncNewLayer", False)),
        "auto_add": bool(getattr(rb, "autoAdd", False)),
        "kept_items": [
            {
                "name": it.name,
                "mode": layer_modes.get(it.name, "multi"),
                "showLayerName": bool(getattr(it, "showLayerName", False)),
                "showLabels": bool(getattr(it, "showLabels", False)),
            }
            for it in rb.items
        ],
        "dropped_layers": dropped,
        "box_mm": [
            round(float(leg_el.elementPositionX), 2),
            round(float(leg_el.elementPositionY), 2),
            round(float(leg_el.elementWidth), 2),
            round(float(leg_el.elementHeight), 2),
        ],
    }


def _parse_box(raw: str | None) -> tuple[float, float, float, float] | None:
    if not raw:
        return None
    parts = [float(x.strip()) for x in raw.split(",")]
    if len(parts) != 4:
        raise ValueError("--box 必须为 4 个逗号分隔数字：x1,y1,x2,y2")
    return (parts[0], parts[1], parts[2], parts[3])


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="可写 .aprx 副本路径")
    parser.add_argument("--layout", required=True, help="目标布局名称")
    parser.add_argument("--map-frame", default=None, help="目标地图框名称（缺省取首个）")
    parser.add_argument("--name", default="MapLegend", help="图例元素名称（默认 MapLegend）")
    parser.add_argument("--box", default=None, help="新建图例位置范围 x1,y1,x2,y2（mm）")
    parser.add_argument("--title", default="图例", help="图例标题（传空字符串隐藏标题）")
    parser.add_argument("--include", default="", help="可选：逗号分隔的白名单图层名")
    parser.add_argument("--exclude", default="", help="可选：逗号分隔的排除图层名")
    parser.add_argument("--order", default="", help="可选：逗号分隔的期望图例排序")
    parser.add_argument("--rename-json", default=None, help="可选：JSON 文件路径，映射 原图层名 -> 中文展示名")
    parser.add_argument("--card-bg", action="store_true", help="添加柔和半透明暖白卡片背景与细灰边框")
    parser.add_argument("--columns", type=int, default=1, help="图例列数（默认 1；底部宽幅图例常用 2 或 3）")
    parser.add_argument("--max-height", type=float, default=None, help="可选：超过该高度（mm）时自动切 2 列")
    args = parser.parse_args(argv)

    if arcpy is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")

    rename_map: dict[str, str] = {}
    if args.rename_json:
        rename_map = json.loads(Path(args.rename_json).read_text(encoding="utf-8"))
        if not isinstance(rename_map, dict):
            parser.error("--rename-json 根节点必须为 JSON 对象")

    proj_path = Path(args.project).expanduser().resolve(strict=True)
    aprx = arcpy.mp.ArcGISProject(str(proj_path))
    try:
        layouts = [l for l in aprx.listLayouts() if l.name == args.layout]
        if len(layouts) != 1:
            raise ValueError(f"布局必须唯一：{args.layout}")
        lyt = layouts[0]
        frames = lyt.listElements("MAPFRAME_ELEMENT")
        if args.map_frame:
            frames = [f for f in frames if f.name == args.map_frame]
        if not frames:
            raise ValueError("未找到目标地图框")

        res = polish_legend_on_layout(
            aprx,
            lyt,
            frames[0],
            name=args.name,
            box_mm=_parse_box(args.box),
            title=args.title,
            include_layers=[x.strip() for x in args.include.split(",") if x.strip()] or None,
            exclude_layers=[x.strip() for x in args.exclude.split(",") if x.strip()] or None,
            order_layers=[x.strip() for x in args.order.split(",") if x.strip()] or None,
            rename_map=rename_map or None,
            card_bg=args.card_bg,
            columns=args.columns,
            max_height_mm=args.max_height,
        )
        aprx.save()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    finally:
        del aprx


if __name__ == "__main__":
    sys.exit(main())
