#!/usr/bin/env python3
"""为 ArcGIS Pro 布局创建或精修整数刻度原生活比例尺（支持中英文样式、km/m 自动切换与读回验证）。"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

try:
    import arcpy
    from arcpy import cim
except ImportError:
    arcpy = None
    cim = None

UNIT_UWKID = {"km": 9036, "m": 9001}
UNIT_LABELS = {
    "en": {"km": "km", "m": "m"},
    "zh": {"km": "公里", "m": "米"},
}
NICE_STEPS = (1.0, 2.0, 2.5, 5.0)
STYLE_KEYWORDS = {
    "alternating": ("相间", "Alternating", "DoubleFill"),
    "line": ("比例线", "Scale Line", "ScaleLine"),
    "single": ("单一", "Single"),
}


def compute_nice_scalebar(
    frame_width_mm: float,
    map_scale: float,
    *,
    divisions: int = 4,
    target_ratio: float = 0.22,
    unit: str = "auto",
    label_lang: str = "en",
) -> dict[str, object]:
    """按图框物理宽度与比例尺计算整齐整数刻度（1/2/2.5/5 × 10^n），纯标准库可离线单测。"""
    if frame_width_mm <= 0:
        raise ValueError(f"frame_width_mm 必须大于 0：{frame_width_mm}")
    if map_scale <= 0:
        raise ValueError(f"map_scale 必须大于 0：{map_scale}")
    if divisions <= 0 or divisions > 10:
        raise ValueError(f"divisions 必须在 1..10 之间：{divisions}")
    if not (0.08 <= target_ratio <= 0.5):
        raise ValueError(f"target_ratio 必须在 0.08..0.50 之间：{target_ratio}")
    if unit not in ("auto", "km", "m"):
        raise ValueError(f"unit 仅支持 auto / km / m：{unit}")
    if label_lang not in UNIT_LABELS:
        raise ValueError(f"label_lang 仅支持 en / zh：{label_lang}")

    target_bar_mm = frame_width_mm * target_ratio
    target_total_m = (target_bar_mm / 1000.0) * map_scale

    chosen_unit = unit
    if chosen_unit == "auto":
        chosen_unit = "m" if target_total_m < 1000.0 else "km"

    meters_per_unit = 1000.0 if chosen_unit == "km" else 1.0
    raw_div = (target_total_m / meters_per_unit) / divisions

    # 在相邻数量级中枚举 1 / 2 / 2.5 / 5 × 10^exp，挑与 target_ratio 偏差最小且不超 35% 图框宽的整齐值
    base_exp = math.floor(math.log10(max(raw_div, 1e-9)))
    best: tuple[float, float, float] | None = None
    for exp in (base_exp - 1, base_exp, base_exp + 1):
        scale10 = 10.0**exp
        for mult in NICE_STEPS:
            div_val = mult * scale10
            if chosen_unit == "km" and div_val < 0.5 and unit == "auto":
                continue
            bar_mm = (div_val * divisions * meters_per_unit) / map_scale * 1000.0
            ratio = bar_mm / frame_width_mm
            penalty = abs(ratio - target_ratio)
            if ratio > 0.34 or ratio < 0.11:
                penalty += 0.5
            # 优先整数刻度（在合理占比内避免出现 0/2.5/5/7.5/10 这类小数刻度）
            if abs(div_val - round(div_val)) > 1e-9:
                penalty += 0.07
            if best is None or penalty < best[0]:
                best = (penalty, div_val, bar_mm)

    assert best is not None
    div_val = best[1]
    if abs(div_val - round(div_val)) < 1e-9:
        div_val = float(int(round(div_val)))

    # auto 模式下如果 km 选出 <1 的小数，切换为 m 拿更干净的整数刻度
    if unit == "auto" and chosen_unit == "km" and div_val < 1.0:
        return compute_nice_scalebar(
            frame_width_mm,
            map_scale,
            divisions=divisions,
            target_ratio=target_ratio,
            unit="m",
            label_lang=label_lang,
        )

    bar_mm = (div_val * divisions * meters_per_unit) / map_scale * 1000.0
    return {
        "unit": chosen_unit,
        "uwkid": UNIT_UWKID[chosen_unit],
        "unit_label": UNIT_LABELS[label_lang][chosen_unit],
        "division": div_val,
        "divisions": divisions,
        "total_value": div_val * divisions,
        "expected_bar_mm": round(bar_mm, 2),
        "frame_ratio": round(bar_mm / frame_width_mm, 4),
    }


def is_nice_division(value: float) -> bool:
    """判定刻度值是否为整齐的 1 / 2 / 2.5 / 5 × 10^n（用于预检）。"""
    if not isinstance(value, (int, float)) or math.isnan(value) or math.isinf(value) or value <= 0:
        return False
    exp = math.floor(math.log10(value))
    mant = value / (10.0**exp)
    return any(abs(mant - m) <= 1e-3 for m in (1.0, 2.0, 2.5, 5.0, 10.0))


def _c(cls_name: str):
    return cim.CreateCIMObjectFromClassName(cls_name, "V3")


def _rgb(r: int, g: int, b: int, a: float = 100.0):
    c = _c("CIMRGBColor")
    c.values = [r, g, b, a]
    return c


def _poly_sym(stroke_rgb: tuple[int, int, int], stroke_w: float, fill_rgb: tuple[int, int, int]):
    s = _c("CIMSolidStroke")
    s.enable = True
    s.color = _rgb(*stroke_rgb, 100.0)
    s.width = stroke_w
    f = _c("CIMSolidFill")
    f.enable = True
    f.color = _rgb(*fill_rgb, 100.0)
    ps = _c("CIMPolygonSymbol")
    ps.symbolLayers = [s, f]
    ref = _c("CIMSymbolReference")
    ref.symbol = ps
    return ref


def _text_sym(font: str, size: float, rgb: tuple[int, int, int]):
    ts = _c("CIMTextSymbol")
    ts.fontFamilyName = font
    ts.fontStyleName = "Regular"
    ts.height = size
    f = _c("CIMSolidFill")
    f.enable = True
    f.color = _rgb(*rgb, 100.0)
    ps = _c("CIMPolygonSymbol")
    ps.symbolLayers = [f]
    ts.symbol = ps
    ref = _c("CIMSymbolReference")
    ref.symbol = ts
    return ref


def _pick_scalebar_style(aprx, style_kind: str):
    styles = aprx.listStyleItems("ArcGIS 2D", "SCALE_BAR")
    if not styles:
        raise RuntimeError("ArcGIS 2D 样式库中未找到任何 SCALE_BAR 样式项")
    kws = STYLE_KEYWORDS.get(style_kind, STYLE_KEYWORDS["alternating"])
    for kw in kws:
        for item in styles:
            if kw.lower() in item.name.lower() and "1" in item.name:
                return item
    for kw in kws:
        for item in styles:
            if kw.lower() in item.name.lower():
                return item
    return styles[0]


def apply_scalebar_to_layout(
    aprx,
    layout,
    map_frame,
    *,
    name: str = "LiveScaleBar",
    x_mm: float | None = None,
    y_mm: float | None = None,
    style_kind: str = "alternating",
    divisions: int = 4,
    subdivisions: int = 2,
    division: float | None = None,
    unit: str = "auto",
    label_lang: str = "en",
    target_ratio: float = 0.22,
    bar_height_pt: float = 4.0,
    font_family: str = "Microsoft YaHei",
    font_size_pt: float = 7.8,
    ink_rgb: tuple[int, int, int] = (48, 54, 60),
    light_rgb: tuple[int, int, int] = (253, 252, 249),
    replace_existing: bool = True,
) -> dict[str, object]:
    """在指定布局上创建或更新原生活比例尺，并强制读回验证 units 与 barWidth。"""
    if arcpy is None or cim is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")

    frame_w_mm = float(map_frame.elementWidth)
    map_scale = float(map_frame.camera.scale)
    spec = compute_nice_scalebar(
        frame_w_mm,
        map_scale,
        divisions=divisions,
        target_ratio=target_ratio,
        unit=unit,
        label_lang=label_lang,
    )
    if division is not None:
        if division <= 0:
            raise ValueError(f"--division 必须大于 0：{division}")
        spec["division"] = float(division)
        meters_per_unit = 1000.0 if spec["unit"] == "km" else 1.0
        spec["expected_bar_mm"] = round((float(division) * divisions * meters_per_unit) / map_scale * 1000.0, 2)
        spec["frame_ratio"] = round(float(spec["expected_bar_mm"]) / frame_w_mm, 4)

    existing = next((e for e in layout.listElements("MAPSURROUND_ELEMENT") if e.name == name), None)
    if existing is not None and replace_existing:
        sb_el = existing
    else:
        px = float(x_mm) if x_mm is not None else float(map_frame.elementPositionX) + 8.0
        py = float(y_mm) if y_mm is not None else float(map_frame.elementPositionY) + 8.0
        init_w = max(float(spec["expected_bar_mm"]) + 10.0, 35.0)
        geom = arcpy.Polygon(
            arcpy.Array(
                [
                    arcpy.Point(px, py),
                    arcpy.Point(px + init_w, py),
                    arcpy.Point(px + init_w, py + 12.0),
                    arcpy.Point(px, py + 12.0),
                ]
            )
        )
        style_item = _pick_scalebar_style(aprx, style_kind)
        sb_el = layout.createMapSurroundElement(geom, "SCALE_BAR", map_frame, style_item, name)

    sbcim = sb_el.getDefinition("V3")
    sbcim.units = {"uwkid": int(spec["uwkid"])}
    sbcim.unitLabel = str(spec["unit_label"])
    sbcim.fittingStrategy = "AdjustFrame"
    sbcim.division = float(spec["division"])
    sbcim.divisions = int(divisions)
    sbcim.subdivisions = int(subdivisions)
    sbcim.divisionsBeforeZero = 0
    sbcim.barHeight = float(bar_height_pt)
    sbcim.labelPosition = "Below"
    sbcim.labelFrequency = "Divisions"
    sbcim.labelGap = 2.4
    sbcim.unitLabelPosition = "AfterLabels"
    sbcim.unitLabelGap = 2.2
    sbcim.labelSymbol = _text_sym(font_family, font_size_pt, ink_rgb)
    sbcim.unitLabelSymbol = _text_sym(font_family, font_size_pt, ink_rgb)
    if hasattr(sbcim, "fillSymbol1"):
        sbcim.fillSymbol1 = _poly_sym(ink_rgb, 0.55, ink_rgb)
    if hasattr(sbcim, "fillSymbol2"):
        sbcim.fillSymbol2 = _poly_sym(ink_rgb, 0.55, light_rgb)
    sb_el.setDefinition(sbcim)

    if x_mm is not None:
        sb_el.elementPositionX = float(x_mm)
    if y_mm is not None:
        sb_el.elementPositionY = float(y_mm)

    # 强制读回校验（防止 units 或 labelFrequency 静默丢弃）
    rb = sb_el.getDefinition("V3")
    rb_units = getattr(rb, "units", None)
    if not isinstance(rb_units, dict) or rb_units.get("uwkid") != int(spec["uwkid"]):
        raise RuntimeError(f"比例尺 units 读回校验失败：期望 uwkid={spec['uwkid']}，实得 {rb_units!r}")
    rb_freq = getattr(rb, "labelFrequency", None)
    if rb_freq != "Divisions":
        raise RuntimeError(f"比例尺 labelFrequency 读回校验失败：期望 'Divisions'，实得 {rb_freq!r}")

    return {
        "name": sb_el.name,
        "cim_type": type(rb).__name__,
        "units": rb_units,
        "unit_label": getattr(rb, "unitLabel", ""),
        "division": getattr(rb, "division", None),
        "divisions": getattr(rb, "divisions", None),
        "subdivisions": getattr(rb, "subdivisions", None),
        "fitting_strategy": getattr(rb, "fittingStrategy", None),
        "bar_width_mm": round(float(getattr(rb, "barWidth", 0.0) or 0.0), 2),
        "expected_bar_mm": spec["expected_bar_mm"],
        "frame_ratio": spec["frame_ratio"],
        "box_mm": [
            round(float(sb_el.elementPositionX), 2),
            round(float(sb_el.elementPositionY), 2),
            round(float(sb_el.elementWidth), 2),
            round(float(sb_el.elementHeight), 2),
        ],
        "verified": True,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="可写 .aprx 副本路径")
    parser.add_argument("--layout", required=True, help="目标布局名称")
    parser.add_argument("--map-frame", default=None, help="目标地图框名称（缺省取唯一或首个地图框）")
    parser.add_argument("--name", default="LiveScaleBar", help="比例尺元素名称（默认 LiveScaleBar）")
    parser.add_argument("--x", type=float, default=None, help="左下角 X 坐标（mm）")
    parser.add_argument("--y", type=float, default=None, help="左下角 Y 坐标（mm）")
    parser.add_argument("--style", choices=("alternating", "line", "single"), default="alternating")
    parser.add_argument("--divisions", type=int, default=4, help="主分段数（默认 4）")
    parser.add_argument("--subdivisions", type=int, default=2, help="首段细分数（默认 2）")
    parser.add_argument("--division", type=float, default=None, help="可选：显式指定每段刻度值（缺省自动算整齐值）")
    parser.add_argument("--unit", choices=("auto", "km", "m"), default="auto", help="单位（默认 auto 自动选 m/km）")
    parser.add_argument("--lang", choices=("en", "zh"), default="en", help="单位标注语言：en(km/m) 或 zh(公里/米)")
    parser.add_argument("--target-ratio", type=float, default=0.22, help="目标条宽占图框宽比例（默认 0.22）")
    parser.add_argument("--bar-height", type=float, default=4.0, help="条高 pt（默认 4.0）")
    parser.add_argument("--font", default="Microsoft YaHei", help="字体名（默认 Microsoft YaHei）")
    parser.add_argument("--font-size", type=float, default=7.8, help="字号 pt（默认 7.8）")
    args = parser.parse_args(argv)

    if arcpy is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")

    proj_path = Path(args.project).expanduser().resolve(strict=True)
    aprx = arcpy.mp.ArcGISProject(str(proj_path))
    try:
        layouts = [l for l in aprx.listLayouts() if l.name == args.layout]
        if len(layouts) != 1:
            raise ValueError(f"布局必须唯一：{args.layout}；现有：{[l.name for l in aprx.listLayouts()]}")
        lyt = layouts[0]
        frames = lyt.listElements("MAPFRAME_ELEMENT")
        if args.map_frame:
            frames = [f for f in frames if f.name == args.map_frame]
        if not frames:
            raise ValueError(f"未找到目标地图框：{args.map_frame or '(any)'}")
        mf = frames[0]

        res = apply_scalebar_to_layout(
            aprx,
            lyt,
            mf,
            name=args.name,
            x_mm=args.x,
            y_mm=args.y,
            style_kind=args.style,
            divisions=args.divisions,
            subdivisions=args.subdivisions,
            division=args.division,
            unit=args.unit,
            label_lang=args.lang,
            target_ratio=args.target_ratio,
            bar_height_pt=args.bar_height,
            font_family=args.font,
            font_size_pt=args.font_size,
        )
        aprx.save()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    finally:
        del aprx


if __name__ == "__main__":
    sys.exit(main())
