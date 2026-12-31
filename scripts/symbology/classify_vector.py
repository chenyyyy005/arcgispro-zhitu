#!/usr/bin/env python3
"""S3 矢量分级设色脚手架（ArcGIS Pro CIM V3 CIMClassBreaksRenderer）。

彻底消灭手写 CIM 分级面时最隐蔽的 Pro 3.7 坑：
- 严格锁定 normalizationType = "Nothing"（严禁写 "None"，否则 Pro 3.7 静默回退为 'Field' 按空字段归一化导致全图渲染成空白）；
- 强制读回校验 renderer 类型、normalizationType 与 breaks 数量；
- 自动生成干净整数/小数标签，保留用户显式 --labels，不产生 6 位野生小数。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

_SYMB_DIR = Path(__file__).resolve().parent
if str(_SYMB_DIR) not in sys.path:
    sys.path.insert(0, str(_SYMB_DIR))

import classify_raster  # noqa: E402

try:
    import arcpy
    from arcpy import cim
except ImportError:
    arcpy = None
    cim = None

VECTOR_PALETTES: dict[str, list[tuple[int, int, int]]] = dict(classify_raster.PALETTES)
# 矢量分级面最低档必须保有可见底色（避免接近纯白或暖米白纸底被误判为“未渲染”）
VECTOR_PALETTES["terracotta"] = [
    (239, 212, 188),
    (229, 186, 155),
    (214, 155, 121),
    (194, 121, 90),
    (166, 86, 62),
    (128, 55, 40),
]
VECTOR_PALETTES["blues"] = [
    (212, 229, 244),
    (176, 209, 236),
    (132, 182, 224),
    (84, 150, 206),
    (46, 116, 180),
    (23, 80, 142),
]
VECTOR_PALETTES["viridis_soft"] = [
    (210, 226, 198),
    (172, 206, 180),
    (126, 182, 170),
    (84, 148, 160),
    (62, 108, 140),
    (54, 68, 108),
]
VECTOR_PALETTES["blue_green_soft"] = [
    (212, 228, 236),
    (171, 202, 216),
    (125, 172, 191),
    (78, 138, 163),
    (43, 101, 127),
]
VECTOR_PALETTES["amber_soft"] = [
    (242, 226, 194),
    (231, 199, 148),
    (214, 164, 106),
    (188, 124, 70),
    (148, 82, 42),
]


def sample_vector_palette(
    palette_name: str,
    n_classes: int,
    custom_hexes: list[str] | None = None,
) -> list[tuple[int, int, int]]:
    """采样矢量分级柔和色带（支持 2..15 级，纯标准库可单测）。"""
    if n_classes < 2 or n_classes > 15:
        raise ValueError(f"分级数必须在 2..15 之间：{n_classes}")
    if custom_hexes:
        return classify_raster.sample_palette("blues", n_classes, custom_hexes=custom_hexes)
    if palette_name not in VECTOR_PALETTES:
        raise ValueError(f"未知色带：{palette_name}；可选：{', '.join(sorted(VECTOR_PALETTES))}")
    stops = VECTOR_PALETTES[palette_name]
    if n_classes == len(stops):
        return list(stops)
    out: list[tuple[int, int, int]] = []
    max_idx = len(stops) - 1
    for i in range(n_classes):
        pos = (i / (n_classes - 1)) * max_idx
        lo = int(math.floor(pos))
        hi = min(lo + 1, max_idx)
        frac = pos - lo
        c0, c1 = stops[lo], stops[hi]
        out.append(
            (
                int(round(c0[0] + (c1[0] - c0[0]) * frac)),
                int(round(c0[1] + (c1[1] - c0[1]) * frac)),
                int(round(c0[2] + (c1[2] - c0[2]) * frac)),
            )
        )
    return out


def compute_vector_breaks(values: list[float], n_classes: int = 5, method: str = "quantile") -> list[float]:
    """根据要素数值分布计算严格递增分级上界（支持 quantile / equal，纯标准库可单测）。"""
    clean = sorted(float(v) for v in values if isinstance(v, (int, float)) and not math.isnan(v) and not math.isinf(v))
    if not clean:
        raise ValueError("目标字段没有有效数值")
    if n_classes < 2 or n_classes > 15:
        raise ValueError(f"分级数必须在 2..15 之间：{n_classes}")
    vmin, vmax = clean[0], clean[-1]
    if vmax <= vmin:
        return [vmax]
    if method == "equal":
        return classify_raster.compute_nice_breaks(vmin, vmax, n_classes)

    # Quantile 分位断点并去重严格递增
    n = len(clean)
    uppers: list[float] = []
    for i in range(1, n_classes):
        idx = min(n - 1, max(0, int(math.floor(i * n / n_classes)) - 1))
        cand = clean[idx]
        if (not uppers or cand > uppers[-1]) and cand < vmax:
            uppers.append(cand)
    uppers.append(vmax)
    # 若因重复值导致级数不足，退回等间距补齐
    if len(uppers) < min(n_classes, len(set(clean))):
        return classify_raster.compute_nice_breaks(vmin, vmax, min(n_classes, len(set(clean))))
    return uppers


def _fmt_num(val: float, decimals: int) -> str:
    if decimals <= 0 or abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.{decimals}f}".rstrip("0").rstrip(".")


def build_vector_break_specs(
    vmin: float,
    uppers: list[float],
    colors: list[tuple[int, int, int]],
    *,
    custom_labels: list[str] | None = None,
    integer_data: bool = False,
) -> list[dict[str, object]]:
    """构造严格无重界语义的矢量分级规格（纯标准库可单测）。"""
    if len(uppers) != len(colors):
        raise ValueError(f"断点数量（{len(uppers)}）与颜色数量（{len(colors)}）不一致")
    if custom_labels is not None and len(custom_labels) != len(uppers):
        raise ValueError(f"--labels 数量（{len(custom_labels)}）必须与分级数（{len(uppers)}）一致")

    all_v = [vmin] + list(uppers)
    span = max(all_v) - min(all_v)
    all_int = integer_data or all(abs(v - round(v)) < 1e-4 for v in all_v)
    dec = 0 if (all_int or span >= 50) else (1 if span >= 5 else 2)

    specs: list[dict[str, object]] = []
    prev = vmin
    for idx, (ub, rgb) in enumerate(zip(uppers, colors)):
        if custom_labels is not None:
            lbl = custom_labels[idx].strip()
        elif idx == 0:
            lbl = f"≤ {_fmt_num(ub, dec)}"
        elif idx == len(uppers) - 1:
            lbl = f"> {_fmt_num(prev, dec)}"
        else:
            lo_disp = prev + 1.0 if (all_int and ub >= prev + 1.0) else prev
            lbl = f"{_fmt_num(lo_disp, dec)}–{_fmt_num(ub, dec)}"
        specs.append({"upper": float(ub), "label": lbl, "rgb": list(rgb)})
        prev = ub
    return specs


def _c(cls_name: str):
    return cim.CreateCIMObjectFromClassName(cls_name, "V3")


def _rgb(rgb: tuple[int, int, int], alpha: float = 100.0):
    c = _c("CIMRGBColor")
    c.values = [float(rgb[0]), float(rgb[1]), float(rgb[2]), float(alpha)]
    return c


def classify_vector_layer(
    lyr,
    *,
    field: str,
    palette: str = "blue_green_soft",
    classes: int = 5,
    method: str = "quantile",
    manual_uppers: list[float] | None = None,
    custom_labels: list[str] | None = None,
    custom_hexes: list[str] | None = None,
    stroke_hex: str = "#8A9BA8",
    stroke_width: float = 0.45,
    fill_alpha: float = 100.0,
    normalization_field: str = "",
    rename: str | None = None,
) -> dict[str, object]:
    """用 CIMClassBreaksRenderer 为面要素设置分级设色并强制读回校验 normalizationType 与 breaks。"""
    if arcpy is None or cim is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")

    norm_f = normalization_field.strip()
    read_fields = [field, norm_f] if norm_f else [field]
    raw_vals: list[float] = []
    with arcpy.da.SearchCursor(lyr.dataSource, read_fields) as cur:
        for row in cur:
            v = row[0]
            if v is None:
                continue
            vf = float(v)
            if norm_f:
                denom = row[1]
                if denom is None or float(denom) == 0.0:
                    continue
                vf = vf / float(denom)
            raw_vals.append(vf)
    if not raw_vals:
        raise ValueError(f"图层 {lyr.name} 字段 {field} 无有效数值，无法分级设色")

    vmin, vmax = min(raw_vals), max(raw_vals)
    is_int = (not norm_f) and all(abs(v - round(v)) < 1e-6 for v in raw_vals)

    if manual_uppers:
        uppers = sorted(float(x) for x in manual_uppers)
        if uppers[-1] < vmax:
            uppers.append(vmax)
    else:
        uppers = compute_vector_breaks(raw_vals, n_classes=classes, method=method)

    colors = sample_vector_palette(palette, len(uppers), custom_hexes=custom_hexes)
    specs = build_vector_break_specs(vmin, uppers, colors, custom_labels=custom_labels, integer_data=is_int)
    stroke_rgb = classify_raster.parse_hex_color(stroke_hex) if stroke_hex.strip() else None

    d = lyr.getDefinition("V3")
    rend = _c("CIMClassBreaksRenderer")
    rend.field = field
    rend.classBreakType = "GraduatedColor"
    rend.classificationMethod = "Manual"
    rend.minimumBreak = float(vmin)
    rend.showInAscendingOrder = True
    # 实测铁律 1：CreateCIMObjectFromClassName 会带一个非 None 的空 valueExpressionInfo 与 useExclusionSymbol=True，
    # 不清零会导致 Pro 3.7 按空 Arcade 表达式求值，全部面要素渲染成纯白空白！
    rend.valueExpressionInfo = None
    rend.useExclusionSymbol = False
    rend.backgroundSymbol = None
    rend.exclusionSymbol = None
    rend.defaultSymbol = None
    # 实测铁律 2：无归一化时必须设 "Nothing"，严禁设 "None"（否则 Pro 3.7 静默变 'Field' 导致全图空白！）
    if norm_f:
        rend.normalizationType = "Field"
        rend.normalizationField = norm_f
    else:
        rend.normalizationType = "Nothing"
        rend.normalizationField = ""

    cim_breaks = []
    for sp in specs:
        br = _c("CIMClassBreak")
        br.upperBound = float(sp["upper"])
        br.label = str(sp["label"])
        ps = _c("CIMPolygonSymbol")
        slayers = []
        if stroke_rgb is not None and stroke_width > 0:
            st = _c("CIMSolidStroke")
            st.enable = True
            st.color = _rgb(stroke_rgb, 100.0)
            st.width = float(stroke_width)
            slayers.append(st)
        sf = _c("CIMSolidFill")
        sf.enable = True
        sf.color = _rgb((int(sp["rgb"][0]), int(sp["rgb"][1]), int(sp["rgb"][2])), float(fill_alpha))
        slayers.append(sf)
        ps.symbolLayers = slayers
        ref = _c("CIMSymbolReference")
        ref.symbol = ps
        br.symbol = ref
        cim_breaks.append(br)
    rend.breaks = cim_breaks
    d.renderer = rend
    lyr.setDefinition(d)

    if rename and rename.strip():
        lyr.name = rename.strip()

    # 强制读回校验：确保 normalizationType 未静默漂移为 Field
    rb = lyr.getDefinition("V3")
    rb_rend = getattr(rb, "renderer", None)
    rb_type = type(rb_rend).__name__ if rb_rend is not None else "None"
    rb_norm = str(getattr(rb_rend, "normalizationType", "") or "")
    rb_nfield = str(getattr(rb_rend, "normalizationField", "") or "").strip()
    rb_breaks = getattr(rb_rend, "breaks", None) or []
    if rb_type != "CIMClassBreaksRenderer" or len(rb_breaks) != len(specs):
        raise RuntimeError(f"矢量分级读回校验失败：type={rb_type}, breaks={len(rb_breaks)} != {len(specs)}")
    if not norm_f and rb_norm == "Field" and not rb_nfield:
        raise RuntimeError("矢量分级归一化读回异常：normalizationType 漂移为 Field 且字段为空")
    rb_vei = getattr(rb_rend, "valueExpressionInfo", None)
    if rb_vei is not None and not str(getattr(rb_vei, "expression", "") or "").strip():
        raise RuntimeError("矢量分级读回异常：存在空的 valueExpressionInfo，会导致全图渲染为空白")

    return {
        "layer": lyr.name,
        "field": field,
        "feature_count_valid": len(raw_vals),
        "min": round(vmin, 4),
        "max": round(vmax, 4),
        "palette": "custom" if custom_hexes else palette,
        "normalization_type": rb_norm,
        "class_count": len(rb_breaks),
        "breaks": [{"upper": b.upperBound, "label": b.label} for b in rb_breaks],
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
    parser.add_argument("--map", required=True, help="目标地图名称")
    parser.add_argument("--layer", required=True, help="目标面图层名称")
    parser.add_argument("--field", required=True, help="分级数值字段名")
    parser.add_argument("--palette", default="blue_green_soft", choices=sorted(VECTOR_PALETTES), help="内置柔和色带（默认 blue_green_soft）")
    parser.add_argument("--classes", type=int, default=5, help="自动分级数（默认 5，传 --breaks 时忽略）")
    parser.add_argument("--method", choices=("quantile", "equal"), default="quantile", help="自动断点方法（默认 quantile）")
    parser.add_argument("--breaks", default="", help="可选：逗号分隔手动上界（如 5,28,109,188,560）")
    parser.add_argument("--labels", default="", help="可选：逗号分隔自定义图例标签（如 ≤ 5,6–28,29–109,110–188,> 188）")
    parser.add_argument("--colors", default="", help="可选：逗号分隔十六进制色带（覆盖 --palette）")
    parser.add_argument("--stroke", default="#8A9BA8", help="面边界描边色（传空字符串关闭描边）")
    parser.add_argument("--stroke-width", type=float, default=0.45, help="面边界线宽 pt（默认 0.45）")
    parser.add_argument("--fill-alpha", type=float, default=100.0, help="填充不透明度 0–100（默认 100）")
    parser.add_argument("--normalization-field", default="", help="可选：归一化分母字段（留空则锁定 Nothing）")
    parser.add_argument("--rename", "--display-name", dest="rename", default="", help="可选：同步重命名图层为中文图例标题")
    args = parser.parse_args(argv)

    if arcpy is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")

    manual_uppers = [float(x.strip()) for x in args.breaks.split(",") if x.strip()] or None
    custom_labels = [x.strip() for x in args.labels.split(",") if x.strip()] or None
    custom_hexes = [x.strip() for x in args.colors.split(",") if x.strip()] or None

    proj_path = Path(args.project).expanduser().resolve(strict=True)
    aprx = arcpy.mp.ArcGISProject(str(proj_path))
    try:
        maps = [m for m in aprx.listMaps() if m.name == args.map]
        if len(maps) != 1:
            raise ValueError(f"地图必须唯一：{args.map}")
        lyrs = [l for l in maps[0].listLayers() if l.name == args.layer]
        if len(lyrs) != 1:
            raise ValueError(f"图层必须唯一：{args.layer}")

        res = classify_vector_layer(
            lyrs[0],
            field=args.field,
            palette=args.palette,
            classes=args.classes,
            method=args.method,
            manual_uppers=manual_uppers,
            custom_labels=custom_labels,
            custom_hexes=custom_hexes,
            stroke_hex=args.stroke,
            stroke_width=args.stroke_width,
            fill_alpha=args.fill_alpha,
            normalization_field=args.normalization_field,
            rename=args.rename.strip() or None,
        )
        aprx.save()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    finally:
        del aprx


if __name__ == "__main__":
    sys.exit(main())
