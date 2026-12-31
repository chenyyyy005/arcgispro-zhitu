#!/usr/bin/env python3
"""使用 ArcGIS Pro CIM V3 为栅格图层分级设色、连续拉伸或唯一值分类配色并强制读回校验。

支持三种模式：
- classify（默认）：CIMRasterClassifyColorizer + CIMRasterClassBreak 离散分级设色；
- stretch：CIMRasterStretchColorizer（MinimumMaximum + useAdvancedLabeling + ≥3 级 stretchClasses）连续色带渲染，避开 'MinMax' 静默变白坑；
- unique：CIMRasterUniqueValueColorizer 离散地类/水体唯一值配色（只写入声明类别，不泄漏 0/20 等裸数字进图例）。
"""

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

# 8 套出版级柔和/科研色带（含顺序地形带、发散色带与 5 级风险带）
PALETTES: dict[str, list[tuple[int, int, int]]] = {
    "imhof_topo": [
        (214, 229, 203),
        (193, 217, 181),
        (221, 227, 184),
        (236, 224, 183),
        (228, 200, 155),
        (207, 166, 125),
        (181, 139, 105),
    ],
    "hypsometric": [
        (196, 222, 198),
        (220, 234, 193),
        (241, 234, 190),
        (238, 204, 155),
        (219, 164, 120),
        (192, 129, 98),
        (164, 104, 88),
    ],
    "viridis_soft": [
        (232, 238, 218),
        (195, 218, 191),
        (146, 193, 177),
        (98, 160, 166),
        (68, 122, 149),
        (61, 86, 124),
        (58, 56, 94),
    ],
    "blues": [
        (235, 243, 250),
        (205, 226, 244),
        (166, 204, 235),
        (120, 177, 222),
        (76, 146, 204),
        (43, 113, 178),
        (23, 80, 142),
    ],
    "terracotta": [
        (247, 238, 226),
        (238, 214, 192),
        (226, 184, 154),
        (210, 150, 118),
        (190, 115, 86),
        (162, 83, 60),
        (128, 55, 40),
    ],
    "diverging_rdbu": [
        (33, 102, 172),
        (103, 169, 207),
        (209, 229, 240),
        (253, 219, 199),
        (239, 138, 98),
        (178, 24, 43),
    ],
    "rdylbu_r": [
        (69, 117, 180),
        (145, 191, 219),
        (224, 243, 248),
        (255, 255, 191),
        (254, 224, 144),
        (252, 141, 89),
        (215, 48, 39),
    ],
    "risk_5class": [
        (44, 123, 182),
        (171, 217, 233),
        (255, 255, 191),
        (253, 174, 97),
        (215, 25, 28),
    ],
}

HEX_RE = re.compile(r"^#?(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})$")


def parse_hex_color(raw: str) -> tuple[int, int, int]:
    token = (raw or "").strip()
    if not HEX_RE.match(token):
        raise ValueError(f"非法十六进制颜色：{raw!r}")
    h = token.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def sample_palette(palette_name: str, n_classes: int, custom_hexes: list[str] | None = None) -> list[tuple[int, int, int]]:
    """线性插值将色带重采样到任意分级数 n_classes（支持 2..15 级）。"""
    if n_classes < 2 or n_classes > 15:
        raise ValueError(f"分级数必须在 2..15 之间：{n_classes}")
    if custom_hexes:
        stops = [parse_hex_color(h) for h in custom_hexes]
        if len(stops) < 2:
            raise ValueError("--colors 至少需要 2 个颜色")
    else:
        if palette_name not in PALETTES:
            raise ValueError(f"未知色带：{palette_name}；可选：{', '.join(sorted(PALETTES))}")
        stops = PALETTES[palette_name]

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


def compute_nice_breaks(zmin: float, zmax: float, n_classes: int) -> list[float]:
    """根据栅格真实 min..max 自动算出整齐内部分级上界（共 n_classes 个上界，末项为 zmax）。"""
    if n_classes < 2 or n_classes > 15:
        raise ValueError(f"分级数必须在 2..15 之间：{n_classes}")
    if zmax <= zmin:
        return [float(zmax)] * n_classes

    span = zmax - zmin
    raw_step = span / n_classes
    exp = math.floor(math.log10(raw_step))
    scale10 = 10.0**exp

    # 选最接近 raw_step 的整齐步长
    step = min((m * scale10 for m in (1.0, 2.0, 2.5, 5.0, 10.0)), key=lambda s: abs(s - raw_step))
    first = math.ceil((zmin + step * 0.35) / step) * step

    inner: list[float] = []
    cur = first
    while len(inner) < n_classes - 1 and cur < zmax - step * 0.15:
        inner.append(round(cur, 6))
        cur += step

    # 若整齐步长导致内点不足，等分补齐严格递增断点
    if len(inner) != n_classes - 1:
        inner = [round(zmin + span * (i / n_classes), 6) for i in range(1, n_classes)]
    return inner + [round(float(zmax), 6)]


def _fmt_val(v: float, decimals: int) -> str:
    if decimals <= 0 or abs(v - round(v)) < 1e-5:
        return str(int(round(v)))
    return f"{v:.{decimals}f}".rstrip("0").rstrip(".")


def build_break_specs(
    zmin: float,
    zmax: float,
    uppers: list[float],
    colors: list[tuple[int, int, int]],
) -> list[dict[str, object]]:
    """构造完整的分级上界、干净区间标签与 RGB 列表。"""
    if len(uppers) != len(colors):
        raise ValueError(f"断点数量（{len(uppers)}）与颜色数量（{len(colors)}）不一致")
    all_v = [zmin] + list(uppers)
    span = max(all_v) - min(all_v)
    if all(abs(v - round(v)) < 1e-4 for v in all_v) or span >= 50:
        dec = 0
    elif span >= 5:
        dec = 1
    else:
        dec = 2

    specs: list[dict[str, object]] = []
    prev = zmin
    for upper, rgb in zip(uppers, colors):
        specs.append(
            {
                "upper": float(upper),
                "label": f"{_fmt_val(prev, dec)}–{_fmt_val(upper, dec)}",
                "rgb": list(rgb),
            }
        )
        prev = upper
    return specs


def compute_nice_stretch_ticks(
    vmin: float,
    vmax: float,
    n_ticks: int = 5,
    manual_ticks: list[float] | None = None,
) -> list[tuple[float, str]]:
    """为连续拉伸色带生成至少 3 个严格递增的整齐刻度 (value, label)（纯标准库可单测）。"""
    if vmax <= vmin:
        raise ValueError(f"连续拉伸范围无效：vmin={vmin} >= vmax={vmax}")
    if manual_ticks:
        vals = sorted({float(x) for x in manual_ticks if vmin - 1e-6 <= float(x) <= vmax + 1e-6})
        if len(vals) < 3:
            raise ValueError(f"连续拉伸 --ticks 至少需要 3 个处于 [{vmin}, {vmax}] 内的递增刻度")
    else:
        n = max(3, min(int(n_ticks), 11))
        span = vmax - vmin
        raw_step = span / (n - 1)
        exp = math.floor(math.log10(max(raw_step, 1e-9)))
        candidates = sorted(
            {m * (10.0**e) for e in (exp - 1, exp, exp + 1) for m in (1.0, 2.0, 2.5, 3.0, 4.0, 5.0)}
        )
        best_inner: list[float] | None = None
        best_score: tuple[int, float] | None = None
        for step in candidates:
            if step <= 0:
                continue
            first = math.ceil((vmin + step * 0.28) / step) * step
            inner_cand: list[float] = []
            cur = first
            while cur <= vmax - step * 0.28 and len(inner_cand) <= 15:
                inner_cand.append(round(cur, 6))
                cur += step
            if not inner_cand or len(inner_cand) > 12:
                continue
            score = (abs((len(inner_cand) + 2) - n), abs(step - raw_step) / max(raw_step, 1e-9))
            if best_score is None or score < best_score:
                best_score = score
                best_inner = inner_cand
        if not best_inner:
            best_inner = [round(vmin + span * (i / (n - 1)), 6) for i in range(1, n - 1)]
        vals = [round(float(vmin), 6)] + best_inner + [round(float(vmax), 6)]

    span = vmax - vmin
    if all(abs(v - round(v)) < 1e-4 for v in vals) or span >= 50:
        dec = 0
    elif span >= 5:
        dec = 1
    else:
        dec = 2
    return [(v, _fmt_val(v, dec)) for v in vals]


def _make_cim_rgb(rgb: tuple[int, int, int], alpha: float = 100.0):
    col = cim.CreateCIMObjectFromClassName("CIMRGBColor", "V3")
    col.values = [float(rgb[0]), float(rgb[1]), float(rgb[2]), float(alpha)]
    return col


def _make_color_ramp(colors: list[tuple[int, int, int]]):
    """构造多段线性连续色带（CIMMultipartColorRamp + CIMLinearContinuousColorRamp）。"""
    if len(colors) == 2:
        seg = cim.CreateCIMObjectFromClassName("CIMLinearContinuousColorRamp", "V3")
        seg.fromColor = _make_cim_rgb(colors[0], 100.0)
        seg.toColor = _make_cim_rgb(colors[1], 100.0)
        return seg
    mp = cim.CreateCIMObjectFromClassName("CIMMultipartColorRamp", "V3")
    parts = []
    for c0, c1 in zip(colors[:-1], colors[1:]):
        seg = cim.CreateCIMObjectFromClassName("CIMLinearContinuousColorRamp", "V3")
        seg.fromColor = _make_cim_rgb(c0, 100.0)
        seg.toColor = _make_cim_rgb(c1, 100.0)
        parts.append(seg)
    mp.colorRamps = parts
    mp.weights = [1.0] * len(parts)
    return mp


def classify_raster_layer(
    lyr,
    *,
    palette: str = "imhof_topo",
    classes: int = 7,
    manual_uppers: list[float] | None = None,
    custom_hexes: list[str] | None = None,
    field: str = "Value",
    nodata_hex: str | None = None,
    transparency: float = 0.0,
    rename: str | None = None,
) -> dict[str, object]:
    """用 CIMRasterClassifyColorizer + CIMRasterClassBreak 设置栅格分级并读回校验。"""
    if arcpy is None or cim is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")
    if not (0.0 <= transparency <= 100.0):
        raise ValueError(f"transparency 必须在 [0, 100]：{transparency}")

    r = arcpy.Raster(lyr.dataSource)
    zmin = float(r.minimum)
    zmax = float(r.maximum)
    r_cols = int(getattr(r, "width", 0) or 0)
    r_rows = int(getattr(r, "height", 0) or 0)

    if manual_uppers:
        uppers = sorted(float(x) for x in manual_uppers)
        if uppers[-1] < zmax:
            uppers.append(zmax)
        n_classes = len(uppers)
    else:
        n_classes = classes
        uppers = compute_nice_breaks(zmin, zmax, n_classes)

    colors = sample_palette(palette, n_classes, custom_hexes=custom_hexes)
    specs = build_break_specs(zmin, zmax, uppers, colors)

    dcim = lyr.getDefinition("V3")
    colz = cim.CreateCIMObjectFromClassName("CIMRasterClassifyColorizer", "V3")
    colz.field = field
    colz.classificationMethod = "Manual"
    colz.minimumBreak = zmin
    colz.showInAscendingOrder = True

    if nodata_hex:
        colz.noDataColor = _make_cim_rgb(parse_hex_color(nodata_hex), 100.0)
    else:
        colz.noDataColor = _make_cim_rgb((255, 255, 255), 0.0)

    cim_breaks = []
    for sp in specs:
        br = cim.CreateCIMObjectFromClassName("CIMRasterClassBreak", "V3")
        br.upperBound = float(sp["upper"])
        br.label = str(sp["label"])
        br.color = _make_cim_rgb((int(sp["rgb"][0]), int(sp["rgb"][1]), int(sp["rgb"][2])), 100.0)
        cim_breaks.append(br)
    colz.classBreaks = cim_breaks
    dcim.colorizer = colz
    if transparency > 0:
        dcim.transparency = float(transparency)
    lyr.setDefinition(dcim)

    if rename and rename.strip():
        lyr.name = rename.strip()

    # 强制读回校验（避免静默丢弃 classBreaks）
    rb = lyr.getDefinition("V3")
    rb_colz = getattr(rb, "colorizer", None)
    rb_breaks = getattr(rb_colz, "classBreaks", None) or []
    if len(rb_breaks) != len(specs):
        raise RuntimeError(
            f"栅格分级读回校验失败：期望 {len(specs)} 级，实得 {len(rb_breaks)} 级（类型 {type(rb_colz).__name__}）"
        )

    out_dict: dict[str, object] = {
        "layer": lyr.name,
        "mode": "classify",
        "min": round(zmin, 3),
        "max": round(zmax, 3),
        "grid_size": [r_cols, r_rows],
        "palette": "custom" if custom_hexes else palette,
        "class_count": len(rb_breaks),
        "breaks": [{"upper": b.upperBound, "label": b.label} for b in rb_breaks],
        "transparency": float(getattr(rb, "transparency", 0.0) or 0.0),
        "verified": True,
    }
    if 0 < r_cols * r_rows <= 250:
        out_dict["hint"] = f"栅格像元网格较小（{r_cols}×{r_rows}），成图可能呈块状，可按需重采样或说明原生分辨率"
    return out_dict


def stretch_raster_layer(
    lyr,
    *,
    palette: str = "rdylbu_r",
    stops: int = 7,
    vmin: float | None = None,
    vmax: float | None = None,
    n_ticks: int = 5,
    manual_ticks: list[float] | None = None,
    custom_hexes: list[str] | None = None,
    nodata_hex: str | None = None,
    transparency: float = 0.0,
    rename: str | None = None,
) -> dict[str, object]:
    """用 CIMRasterStretchColorizer 设置连续色带 + 多级刻度标注并强制读回校验。"""
    if arcpy is None or cim is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")
    if not (0.0 <= transparency <= 100.0):
        raise ValueError(f"transparency 必须在 [0, 100]：{transparency}")

    r = arcpy.Raster(lyr.dataSource)
    raw_min = float(r.minimum)
    raw_max = float(r.maximum)
    r_cols = int(getattr(r, "width", 0) or 0)
    r_rows = int(getattr(r, "height", 0) or 0)
    lo = float(vmin) if vmin is not None else raw_min
    hi = float(vmax) if vmax is not None else raw_max
    if hi <= lo:
        raise ValueError(f"连续拉伸范围无效：vmin={lo} >= vmax={hi}")

    colors = sample_palette(palette, max(2, min(int(stops), 15)), custom_hexes=custom_hexes)
    ticks = compute_nice_stretch_ticks(lo, hi, n_ticks=n_ticks, manual_ticks=manual_ticks)

    sym = lyr.symbology
    if hasattr(sym, "updateColorizer"):
        sym.updateColorizer("RasterStretchColorizer")
        lyr.symbology = sym

    dcim = lyr.getDefinition("V3")
    colz = getattr(dcim, "colorizer", None)
    if colz is None or type(colz).__name__ != "CIMRasterStretchColorizer":
        colz = cim.CreateCIMObjectFromClassName("CIMRasterStretchColorizer", "V3")

    colz.colorRamp = _make_color_ramp(colors)
    # 实测铁律：必须是 'MinimumMaximum'，写 'MinMax' 会被静默清零导致整图发白
    colz.stretchType = "MinimumMaximum"
    colz.useCustomStretchMinMax = True
    colz.customStretchMin = lo
    colz.customStretchMax = hi
    if getattr(colz, "stretchStats", None) is not None:
        colz.stretchStats.min = lo
        colz.stretchStats.max = hi
    if hasattr(colz, "gammaValue"):
        colz.gammaValue = 1.0
    colz.useAdvancedLabeling = True

    cim_ticks = []
    for val, lbl in ticks:
        sc = cim.CreateCIMObjectFromClassName("CIMRasterStretchClass", "V3")
        sc.value = float(val)
        sc.label = str(lbl)
        cim_ticks.append(sc)
    colz.stretchClasses = cim_ticks

    nf = cim.CreateCIMObjectFromClassName("CIMNumericFormat", "V3")
    nf.roundingOption = "esriRoundNumberOfDecimals"
    span = hi - lo
    nf.roundingValue = 0 if (all(abs(v - round(v)) < 1e-4 for v, _ in ticks) or span >= 50) else (1 if span >= 5 else 2)
    colz.numberFormat = nf

    colz.noDataColor = _make_cim_rgb(parse_hex_color(nodata_hex), 100.0) if nodata_hex else _make_cim_rgb((255, 255, 255), 0.0)
    colz.displayBackgroundValue = False
    dcim.colorizer = colz
    if transparency > 0:
        dcim.transparency = float(transparency)
    lyr.setDefinition(dcim)

    if rename and rename.strip():
        lyr.name = rename.strip()

    # 强制读回校验：确保 stretchType 未静默变空且多级刻度完整落地
    rb = lyr.getDefinition("V3")
    rb_colz = getattr(rb, "colorizer", None)
    rb_type = type(rb_colz).__name__ if rb_colz is not None else "None"
    rb_st = getattr(rb_colz, "stretchType", None)
    rb_classes = getattr(rb_colz, "stretchClasses", None) or []
    if rb_type != "CIMRasterStretchColorizer" or rb_st != "MinimumMaximum" or len(rb_classes) < 3:
        raise RuntimeError(
            f"连续拉伸读回校验失败：type={rb_type}, stretchType={rb_st!r}, stretchClasses={len(rb_classes)}"
        )

    out_dict: dict[str, object] = {
        "layer": lyr.name,
        "mode": "stretch",
        "raw_min": round(raw_min, 3),
        "raw_max": round(raw_max, 3),
        "grid_size": [r_cols, r_rows],
        "stretch_min": round(lo, 3),
        "stretch_max": round(hi, 3),
        "display_clipped": bool(lo > raw_min + 1e-6 or hi < raw_max - 1e-6),
        "palette": "custom" if custom_hexes else palette,
        "stretch_type": rb_st,
        "ticks": [{"value": c.value, "label": c.label} for c in rb_classes],
        "transparency": float(getattr(rb, "transparency", 0.0) or 0.0),
        "verified": True,
    }
    if 0 < r_cols * r_rows <= 250:
        out_dict["hint"] = f"栅格像元网格较小（{r_cols}×{r_rows}），连续拉伸可能呈块状马赛克，建议先插值/重采样或改用 classify"
    return out_dict


_NEG_VALUE_FLAGS = frozenset({"--ticks", "--breaks", "--vmin", "--vmax"})


def normalize_cli_argv(argv: list[str] | None) -> list[str] | None:
    """兼容以负号开头的数值参数（如 --ticks -8,-4,-2,0,2,4,8），避免 argparse 误判为未知短选项。"""
    if argv is None:
        return None
    out: list[str] = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in _NEG_VALUE_FLAGS and i + 1 < len(argv) and argv[i + 1].startswith("-"):
            nxt = argv[i + 1]
            # 确认下一个 token 像负数或负数列表（如 -8 / -8,-4,0），而非另一个长选项 --foo
            if len(nxt) >= 2 and (nxt[1].isdigit() or nxt[1] == "."):
                out.append(f"{tok}={nxt}")
                i += 2
                continue
        out.append(tok)
        i += 1
    return out


def parse_unique_classes_spec(
    raw_spec: str = "",
    json_path: Path | None = None,
) -> list[dict[str, object]]:
    """解析唯一值栅格地类规格（支持 --classes '10:林地:#2F7D4F,...' 或 --classes-json，纯标准库可单测）。"""
    items: list[dict[str, object]] = []
    if json_path is not None:
        data = json.loads(Path(json_path).expanduser().resolve(strict=True).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, (list, tuple)) and len(v) >= 2:
                    lbl, hx = str(v[0]).strip(), str(v[1]).strip()
                elif isinstance(v, dict):
                    lbl, hx = str(v.get("label", "")).strip(), str(v.get("color", "")).strip()
                else:
                    raise ValueError(f"唯一值字典项格式无效：{k!r} -> {v!r}")
                if not lbl:
                    raise ValueError(f"唯一值地类 {k!r} 缺少中文标签")
                items.append({"value": str(k).strip(), "label": lbl, "rgb": list(parse_hex_color(hx))})
        elif isinstance(data, list):
            for entry in data:
                if not isinstance(entry, dict) or "value" not in entry:
                    raise ValueError(f"唯一值列表项缺少 value 字段：{entry!r}")
                lbl = str(entry.get("label", "")).strip()
                if not lbl:
                    raise ValueError(f"唯一值地类 {entry['value']!r} 缺少中文标签")
                hx = str(entry.get("color", "")).strip()
                items.append({"value": str(entry["value"]).strip(), "label": lbl, "rgb": list(parse_hex_color(hx))})
        else:
            raise ValueError("--classes-json 顶层必须为列表或字典")
    elif raw_spec.strip():
        for part in raw_spec.split(","):
            seg = part.strip()
            if not seg:
                continue
            pieces = seg.split(":")
            if len(pieces) != 3:
                raise ValueError(f"--classes 每项须为 编码:标签:#RRGGBB：{seg!r}")
            code, lbl, hx = pieces[0].strip(), pieces[1].strip(), pieces[2].strip()
            if not code or not lbl:
                raise ValueError(f"--classes 编码与标签均不能为空：{seg!r}")
            items.append({"value": code, "label": lbl, "rgb": list(parse_hex_color(hx))})
    if not items:
        raise ValueError("unique 模式必须通过 --classes 或 --classes-json 至少声明 1 个地类")
    return items


def unique_raster_layer(
    lyr,
    classes_spec: list[dict[str, object]],
    *,
    field: str = "Value",
    nodata_hex: str | None = None,
    transparency: float = 0.0,
    rename: str | None = None,
) -> dict[str, object]:
    """用 CIMRasterUniqueValueColorizer 设置离散地类唯一值配色（只保留声明类别，杜绝裸数字漏进图例）。"""
    if arcpy is None or cim is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")
    if not (0.0 <= transparency <= 100.0):
        raise ValueError(f"transparency 必须在 [0, 100]：{transparency}")
    if not classes_spec:
        raise ValueError("unique 模式至少需要 1 个类别规格")

    sym = lyr.symbology
    if hasattr(sym, "updateColorizer"):
        try:
            sym.updateColorizer("RasterUniqueValueColorizer")
            lyr.symbology = sym
        except Exception:
            pass

    dcim = lyr.getDefinition("V3")
    colz = cim.CreateCIMObjectFromClassName("CIMRasterUniqueValueColorizer", "V3")
    if hasattr(colz, "fieldName"):
        colz.fieldName = field
    if hasattr(colz, "useDefaultColor"):
        colz.useDefaultColor = False
    if hasattr(colz, "isDefaultColorVisible"):
        colz.isDefaultColorVisible = False
    colz.noDataColor = _make_cim_rgb(parse_hex_color(nodata_hex), 100.0) if nodata_hex else _make_cim_rgb((255, 255, 255), 0.0)

    grp = cim.CreateCIMObjectFromClassName("CIMRasterUniqueValueGroup", "V3")
    grp.heading = ""
    cim_classes = []
    for sp in classes_spec:
        cl = cim.CreateCIMObjectFromClassName("CIMRasterUniqueValueClass", "V3")
        cl.values = [str(sp["value"])]
        cl.label = str(sp["label"])
        cl.visible = True
        rgb = sp["rgb"]
        cl.color = _make_cim_rgb((int(rgb[0]), int(rgb[1]), int(rgb[2])), 100.0)
        cim_classes.append(cl)
    grp.classes = cim_classes
    colz.groups = [grp]
    dcim.colorizer = colz
    if transparency > 0:
        dcim.transparency = float(transparency)
    lyr.setDefinition(dcim)

    if rename and rename.strip():
        lyr.name = rename.strip()

    rb = lyr.getDefinition("V3")
    rb_colz = getattr(rb, "colorizer", None)
    rb_type = type(rb_colz).__name__ if rb_colz is not None else "None"
    rb_classes = [c for g in (getattr(rb_colz, "groups", None) or []) for c in (getattr(g, "classes", None) or [])]
    if rb_type != "CIMRasterUniqueValueColorizer" or len(rb_classes) != len(classes_spec):
        raise RuntimeError(
            f"唯一值栅格读回校验失败：type={rb_type}, 期望 {len(classes_spec)} 类，实得 {len(rb_classes)} 类"
        )

    return {
        "layer": lyr.name,
        "mode": "unique",
        "field": field,
        "class_count": len(rb_classes),
        "classes": [{"values": list(c.values or []), "label": c.label} for c in rb_classes],
        "transparency": float(getattr(rb, "transparency", 0.0) or 0.0),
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
    parser.add_argument("--layer", required=True, help="目标栅格图层名称")
    parser.add_argument("--mode", choices=("classify", "stretch", "unique"), default="classify", help="渲染模式：classify（分级）、stretch（连续拉伸）或 unique（唯一值地类）")
    parser.add_argument("--palette", default="imhof_topo", choices=sorted(PALETTES), help="内置柔和/科研色带（默认 imhof_topo）")
    parser.add_argument("--classes", default="7", help="classify 模式自动分级数（默认 7）；unique 模式可传 '编码:中文名:#RRGGBB,...'")
    parser.add_argument("--classes-json", default=None, help="unique 模式可选：唯一值类别规格 JSON 文件路径")
    parser.add_argument("--breaks", default="", help="classify 模式可选：逗号分隔手动上界（如 200,400,600,800）")
    parser.add_argument("--vmin", type=float, default=None, help="stretch 模式可选：自定义拉伸下限（不改原始像元统计）")
    parser.add_argument("--vmax", type=float, default=None, help="stretch 模式可选：自定义拉伸上限（不改原始像元统计）")
    parser.add_argument("--ticks", default="", help="stretch 模式可选：逗号分隔图例刻度（至少 3 个，支持负数如 -8,-4,0,4,8）")
    parser.add_argument("--tick-count", type=int, default=5, help="stretch 模式自动刻度数（默认 5，至少 3）")
    parser.add_argument("--colors", default="", help="可选：逗号分隔十六进制色带（覆盖 --palette）")
    parser.add_argument("--nodata-color", default="", help="可选：NoData 填充色（如 #ECE9E3 区分云/缺测与白纸底，默认透明）")
    parser.add_argument("--transparency", type=float, default=0.0, help="图层透明度 0–100（如 DEM 叠山体阴影用 20）")
    parser.add_argument("--rename", "--display-name", dest="rename", default="", help="可选：同步重命名栅格图层为中文图例标题（如 '高程 (m)'，免另写重命名脚本）")
    parser.add_argument("--field", default="Value", help="classify / unique 模式字段名（默认 Value）")
    raw_argv = sys.argv[1:] if argv is None else argv
    args = parser.parse_args(normalize_cli_argv(raw_argv))

    if arcpy is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")

    manual_uppers = [float(x.strip()) for x in args.breaks.split(",") if x.strip()] or None
    manual_ticks = [float(x.strip()) for x in args.ticks.split(",") if x.strip()] or None
    custom_hexes = [x.strip() for x in args.colors.split(",") if x.strip()] or None

    proj_path = Path(args.project).expanduser().resolve(strict=True)
    aprx = arcpy.mp.ArcGISProject(str(proj_path))
    try:
        maps = [m for m in aprx.listMaps() if m.name == args.map]
        if len(maps) != 1:
            raise ValueError(f"地图必须唯一：{args.map}")
        lyrs = [l for l in maps[0].listLayers() if l.name == args.layer]
        if len(lyrs) != 1:
            raise ValueError(f"栅格图层必须唯一：{args.layer}")

        if args.mode == "unique":
            u_raw = "" if args.classes_json else (args.classes if ":" in str(args.classes) else "")
            u_specs = parse_unique_classes_spec(u_raw, Path(args.classes_json) if args.classes_json else None)
            res = unique_raster_layer(
                lyrs[0],
                u_specs,
                field=args.field,
                nodata_hex=args.nodata_color.strip() or None,
                transparency=args.transparency,
                rename=args.rename.strip() or None,
            )
        elif args.mode == "stretch":
            n_stops = int(args.classes) if str(args.classes).strip().isdigit() else 7
            res = stretch_raster_layer(
                lyrs[0],
                palette=args.palette,
                stops=n_stops,
                vmin=args.vmin,
                vmax=args.vmax,
                n_ticks=args.tick_count,
                manual_ticks=manual_ticks,
                custom_hexes=custom_hexes,
                nodata_hex=args.nodata_color.strip() or None,
                transparency=args.transparency,
                rename=args.rename.strip() or None,
            )
        else:
            n_cls = int(args.classes)
            res = classify_raster_layer(
                lyrs[0],
                palette=args.palette,
                classes=n_cls,
                manual_uppers=manual_uppers,
                custom_hexes=custom_hexes,
                field=args.field,
                nodata_hex=args.nodata_color.strip() or None,
                transparency=args.transparency,
                rename=args.rename.strip() or None,
            )
        aprx.save()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    finally:
        del aprx


if __name__ == "__main__":
    sys.exit(main())
