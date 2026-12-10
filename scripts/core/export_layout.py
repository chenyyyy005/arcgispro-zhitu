"""用 ArcGIS Pro Python 预检并导出已保存布局；只读工程，不代替目视验收。"""
import argparse
import json
import sys
from pathlib import Path

try:
    import arcpy
except ImportError:
    arcpy = None

VALID_REQUIRE_ELEMENTS = ("title", "legend", "north_arrow", "scale_bar", "grid")


def _collect_layout_preflight(layout) -> dict:
    frames = layout.listElements("MAPFRAME_ELEMENT")
    texts = layout.listElements("TEXT_ELEMENT")
    legends = layout.listElements("LEGEND_ELEMENT")
    scalebars = layout.listElements("MAPSURROUND_ELEMENT")

    north_arrows = []
    scale_bars = []
    for elem in scalebars:
        name_lower = (elem.name or "").lower()
        try:
            cim = elem.getDefinition("V3")
            cim_type = type(cim).__name__
        except Exception:
            cim_type = ""
        if "NorthArrow" in cim_type or "指北" in (elem.name or "") or "north" in name_lower:
            north_arrows.append({"name": elem.name, "x": elem.elementPositionX, "y": elem.elementPositionY})
        elif "ScaleBar" in cim_type or "比例尺" in (elem.name or "") or "scale" in name_lower:
            scale_bars.append({"name": elem.name, "x": elem.elementPositionX, "y": elem.elementPositionY})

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
        "text_elements": non_empty_texts,
        "legend_count": len(legends),
        "north_arrows": north_arrows,
        "scale_bars": scale_bars,
        "grids": grids,
    }


def main():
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
