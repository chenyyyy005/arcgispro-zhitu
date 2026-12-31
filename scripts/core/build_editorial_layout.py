#!/usr/bin/env python3
"""一键装配出版级 ArcGIS Pro 布局（支持杂志编辑风与顶刊学术经纬网风双体系）。

内置 4 套开箱即用预设（不千图一面）：
- sidebar_a4_landscape : 暖米白杂志侧栏横版（A4 横，规划汇报/综合专题/展示型）
- a4_portrait          : 暖米白杂志竖版（A4 竖，南北狭长区域）
- journal_a4_landscape : 顶刊学术单图横版（纯白洁净底 + 居中主标题 + 经典经纬网刻度 + 框内比例尺与指北针 + 右侧独立图例）
- journal_bottom_legend: 顶刊宽幅主图 + 底部多栏图例（纯白洁净底 + 经典经纬网刻度 + 下方 3 栏横向图例，适合东西扁长研究区）
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

_CORE_DIR = Path(__file__).resolve().parent
_SYMB_DIR = _CORE_DIR.parent / "symbology"
for _p in (str(_CORE_DIR), str(_SYMB_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import clean_legend  # noqa: E402
import setup_scalebar  # noqa: E402
import vector_symbols  # noqa: E402

try:
    import arcpy
    from arcpy import cim
except ImportError:
    arcpy = None
    cim = None

NICE_SCALE_MANTISSAS = (1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 6.0, 7.5, 8.0, 10.0)
GRATICULE_CANDIDATES_DEG = (
    1.0 / 60.0,
    2.0 / 60.0,
    3.0 / 60.0,
    5.0 / 60.0,
    6.0 / 60.0,
    10.0 / 60.0,
    15.0 / 60.0,
    20.0 / 60.0,
    30.0 / 60.0,
    1.0,
    2.0,
    3.0,
    5.0,
    10.0,
    15.0,
    20.0,
    30.0,
)

LAYOUT_PRESETS: dict[str, dict[str, object]] = {
    "sidebar_a4_landscape": {
        "style_family": "editorial",
        "legend_pos": "right",
        "page_w": 297.0,
        "page_h": 210.0,
        "page_bg": (250, 249, 245, 100.0),
        "map_bg": (246, 244, 238, 100.0),
        "map_box": (12.0, 11.0, 191.0, 199.0),
        "card_box": (199.0, 11.0, 285.0, 199.0),
        "north_box": (177.0, 180.0, 186.0, 193.5),
        "title_align": "left",
        "kicker_xy": (207.0, 192.5),
        "title_xy": (207.0, 186.5),
        "title_size": 15.0,
        "title_max_chars": 10,
        "accent_line": (207.0, 169.0, 232.0, 169.0),
        "title_divider": (207.0, 164.0, 277.0, 164.0),
        "legend_box": (207.0, 54.0, 277.0, 159.0),
        "legend_max_h": 102.0,
        "legend_columns": 1,
        "legend_card_bg": False,
        "footer_divider": (207.0, 50.5, 277.0, 50.5),
        "scalebar_xy": (207.0, 36.0),
        "scalebar_in_frame": False,
        "meta_xy": (207.0, 29.0),
        "default_graticule": "none",
    },
    "a4_portrait": {
        "style_family": "editorial",
        "legend_pos": "bottom",
        "page_w": 210.0,
        "page_h": 297.0,
        "page_bg": (250, 249, 245, 100.0),
        "map_bg": (246, 244, 238, 100.0),
        "map_box": (12.0, 74.0, 198.0, 266.0),
        "card_box": (12.0, 11.0, 198.0, 68.0),
        "north_box": (184.0, 247.0, 193.0, 260.5),
        "title_align": "left",
        "kicker_xy": (12.0, 286.5),
        "title_xy": (12.0, 280.5),
        "title_size": 15.0,
        "title_max_chars": 22,
        "accent_line": (12.0, 271.5, 42.0, 271.5),
        "title_divider": None,
        "legend_box": (18.0, 16.0, 130.0, 63.0),
        "legend_max_h": 46.0,
        "legend_columns": 2,
        "legend_card_bg": False,
        "footer_divider": None,
        "scalebar_xy": (136.0, 46.0),
        "scalebar_in_frame": False,
        "meta_xy": (136.0, 34.0),
        "default_graticule": "none",
    },
    "journal_a4_landscape": {
        "style_family": "journal",
        "legend_pos": "right",
        "page_w": 297.0,
        "page_h": 210.0,
        "page_bg": None,
        "map_bg": (255, 255, 255, 100.0),
        "map_box": (16.0, 17.0, 212.0, 178.0),
        "card_box": None,
        "north_box": (196.0, 159.0, 206.0, 173.5),
        "title_align": "center",
        "kicker_xy": None,
        "title_xy": (148.5, 198.0),
        "title_size": 14.5,
        "title_max_chars": 28,
        "accent_line": None,
        "title_divider": None,
        "legend_box": (224.0, 22.0, 288.0, 178.0),
        "legend_max_h": 152.0,
        "legend_columns": 1,
        "legend_card_bg": False,
        "footer_divider": None,
        "scalebar_xy": (22.0, 22.0),
        "scalebar_in_frame": True,
        "meta_xy": None,
        "default_graticule": "auto",
    },
    "journal_bottom_legend": {
        "style_family": "journal",
        "legend_pos": "bottom",
        "page_w": 297.0,
        "page_h": 210.0,
        "page_bg": None,
        "map_bg": (255, 255, 255, 100.0),
        "map_box": (18.0, 62.0, 279.0, 182.0),
        "card_box": None,
        "north_box": (262.0, 163.0, 272.0, 177.5),
        "title_align": "center",
        "kicker_xy": None,
        "title_xy": (148.5, 198.5),
        "title_size": 14.5,
        "title_max_chars": 28,
        "accent_line": None,
        "title_divider": None,
        "legend_box": (18.0, 8.0, 279.0, 53.0),
        "legend_max_h": 46.0,
        "legend_columns": 3,
        "legend_card_bg": True,
        "footer_divider": None,
        "scalebar_xy": (24.0, 67.0),
        "scalebar_in_frame": True,
        "meta_xy": None,
        "default_graticule": "auto",
    },
}

PAGE_SIZES_MM: dict[str, tuple[float, float]] = {
    "a4": (297.0, 210.0),
    "a4_landscape": (297.0, 210.0),
    "a4_portrait": (210.0, 297.0),
    "a3": (420.0, 297.0),
    "a3_landscape": (420.0, 297.0),
    "a3_portrait": (297.0, 420.0),
    "16x9": (338.67, 190.5),
    "widescreen": (338.67, 190.5),
}


def parse_page_size(spec: str) -> tuple[float, float]:
    """解析页面尺寸：支持 a4/a4_portrait/a3/a3_portrait/16x9 或 WxH（mm，如 180x128）。"""
    tok = (spec or "").strip().lower()
    if tok in PAGE_SIZES_MM:
        return PAGE_SIZES_MM[tok]
    if "x" in tok:
        parts = tok.split("x", 1)
        try:
            w, h = float(parts[0].strip()), float(parts[1].strip())
        except ValueError as exc:
            raise ValueError(f"无效页面尺寸：{spec!r}（示例：a4 / a3 / 16x9 / 180x128）") from exc
        if not (100.0 <= w <= 1200.0 and 100.0 <= h <= 1200.0):
            raise ValueError(f"自定义页面尺寸（mm）须在 100..1200 范围内：{w}×{h}")
        return (round(w, 2), round(h, 2))
    raise ValueError(f"未知 --page-size：{spec!r}；可选：{', '.join(sorted(PAGE_SIZES_MM))} 或 WxH（mm）")


def build_layout_spec(
    preset_name: str,
    *,
    page_size: str | None = None,
    legend_pos: str | None = None,
) -> dict[str, object]:
    """根据预设风格、页面尺寸（--page-size）与图例方位（--legend-pos right|bottom）参数化生成零碰撞版面坐标。"""
    if preset_name not in LAYOUT_PRESETS:
        raise ValueError(f"未知预设：{preset_name!r}")
    base = dict(LAYOUT_PRESETS[preset_name])
    eff_lpos = (legend_pos or str(base["legend_pos"])).strip().lower()
    if eff_lpos not in ("right", "bottom"):
        raise ValueError(f"--legend-pos 仅支持 right 或 bottom：{legend_pos!r}")

    if not page_size and eff_lpos == base["legend_pos"]:
        return base

    pw, ph = parse_page_size(page_size) if page_size else (float(base["page_w"]), float(base["page_h"]))
    family = str(base["style_family"])

    if family == "journal":
        if eff_lpos == "right":
            mx = max(10.0 if pw < 220.0 else 14.0, round(pw * 0.048, 1))
            mb = max(11.0 if ph < 160.0 else 15.0, round(ph * 0.080, 1))
            top_band = max(17.0 if ph < 160.0 else 24.0, round(ph * 0.135, 1))
            leg_w = max(44.0 if pw < 220.0 else 56.0, min(86.0, round(pw * 0.225, 1)))
            grat_gap = 11.0 if pw < 220.0 else 14.5
            map_x2 = round(pw - mx - leg_w - grat_gap, 1)
            map_y2 = round(ph - top_band, 1)
            if map_x2 - mx < 60.0 or map_y2 - mb < 52.0:
                raise ValueError(f"页面 {pw}×{ph} mm 过窄，无法装配学术左图右图例版面")
            return {
                "style_family": "journal",
                "legend_pos": "right",
                "page_w": pw,
                "page_h": ph,
                "page_bg": None,
                "map_bg": (255, 255, 255, 100.0),
                "map_box": (mx, mb, map_x2, map_y2),
                "card_box": None,
                "north_box": (round(map_x2 - 15.0, 1), round(map_y2 - 18.0, 1), round(map_x2 - 5.5, 1), round(map_y2 - 4.0, 1)),
                "title_align": "center",
                "kicker_xy": None,
                "title_xy": (round(pw / 2.0, 1), round(ph - max(7.0 if ph < 160.0 else 9.0, top_band * 0.34), 1)),
                "title_size": 16.0 if pw >= 360.0 else (12.0 if pw < 220.0 else 14.5),
                "title_max_chars": 34 if pw >= 330.0 else (20 if pw < 220.0 else 28),
                "accent_line": None,
                "title_divider": None,
                "legend_box": (round(map_x2 + grat_gap, 1), round(mb + 3.0, 1), round(pw - mx + 3.0, 1), map_y2),
                "legend_max_h": round(map_y2 - mb - 5.0, 1),
                "legend_columns": 1,
                "legend_card_bg": False,
                "footer_divider": None,
                "scalebar_xy": (round(mx + 5.0, 1), round(mb + 4.5, 1)),
                "scalebar_in_frame": True,
                "meta_xy": None,
                "default_graticule": "auto",
            }
        # journal + bottom
        mx = max(11.0 if pw < 220.0 else 16.0, round(pw * 0.055, 1))
        top_band = max(16.0 if ph < 160.0 else 24.0, round(ph * 0.125, 1))
        leg_h = max(25.0 if ph < 160.0 else 38.0, min(62.0, round(ph * 0.215, 1)))
        grat_gap_b = 8.5 if ph < 160.0 else 11.0
        leg_y1 = 5.0 if ph < 160.0 else 8.0
        leg_y2 = round(leg_y1 + leg_h, 1)
        map_y1 = round(leg_y2 + grat_gap_b, 1)
        map_y2 = round(ph - top_band, 1)
        map_x2 = round(pw - mx, 1)
        if map_x2 - mx < 60.0 or map_y2 - map_y1 < 50.0:
            raise ValueError(f"页面 {pw}×{ph} mm 过小，无法装配学术上图下图例版面")
        return {
            "style_family": "journal",
            "legend_pos": "bottom",
            "page_w": pw,
            "page_h": ph,
            "page_bg": None,
            "map_bg": (255, 255, 255, 100.0),
            "map_box": (mx, map_y1, map_x2, map_y2),
            "card_box": None,
            "north_box": (round(map_x2 - 17.0, 1), round(map_y2 - 19.0, 1), round(map_x2 - 7.0, 1), round(map_y2 - 4.5, 1)),
            "title_align": "center",
            "kicker_xy": None,
            "title_xy": (round(pw / 2.0, 1), round(ph - max(9.5, top_band * 0.36), 1)),
            "title_size": 16.0 if pw >= 360.0 else 14.5,
            "title_max_chars": 34 if pw >= 330.0 else 28,
            "accent_line": None,
            "title_divider": None,
            "legend_box": (mx, leg_y1, map_x2, leg_y2),
            "legend_max_h": round(leg_h + 1.0, 1),
            "legend_columns": 3 if (map_x2 - mx) >= 210.0 else 2,
            "legend_card_bg": True,
            "footer_divider": None,
            "scalebar_xy": (round(mx + 6.0, 1), round(map_y1 + 5.0, 1)),
            "scalebar_in_frame": True,
            "meta_xy": None,
            "default_graticule": "auto",
        }

    # editorial family
    pad = max(8.0, round(min(pw, ph) * 0.052, 1))
    gap = max(6.0, round(min(pw, ph) * 0.032, 1))
    if eff_lpos == "right":
        card_w = max(66.0, min(112.0, round(pw * 0.295, 1)))
        map_x2 = round(pw - pad - card_w - gap, 1)
        map_y2 = round(ph - pad, 1)
        cx1, cy1, cx2, cy2 = round(map_x2 + gap, 1), pad, round(pw - pad, 1), map_y2
        in_pad = max(6.0, round(card_w * 0.092, 1))
        ix1, ix2 = round(cx1 + in_pad, 1), round(cx2 - in_pad, 1)
        tsize = 15.5 if card_w >= 95.0 else (15.0 if card_w >= 82.0 else 12.0)
        tmax = max(8, int(round((ix2 - ix1) / (tsize * 0.44))))
        footer_y = round(cy1 + max(33.0, min(40.0, ph * 0.19)), 1)
        title_div_y = round(cy2 - (35.0 if ph >= 170.0 else 28.0), 1)
        return {
            "style_family": "editorial",
            "legend_pos": "right",
            "page_w": pw,
            "page_h": ph,
            "page_bg": (250, 249, 245, 100.0),
            "map_bg": (246, 244, 238, 100.0),
            "map_box": (pad, pad, map_x2, map_y2),
            "card_box": (cx1, cy1, cx2, cy2),
            "north_box": (round(map_x2 - 14.0, 1), round(map_y2 - 19.0, 1), round(map_x2 - 5.0, 1), round(map_y2 - 5.5, 1)),
            "title_align": "left",
            "kicker_xy": (ix1, round(cy2 - 6.0, 1)),
            "title_xy": (ix1, round(cy2 - 12.0, 1)),
            "title_size": tsize,
            "title_max_chars": tmax,
            "accent_line": (ix1, round(title_div_y + 4.5, 1), round(ix1 + min(26.0, (ix2 - ix1) * 0.42), 1), round(title_div_y + 4.5, 1)),
            "title_divider": (ix1, title_div_y, ix2, title_div_y),
            "legend_box": (ix1, round(footer_y + 3.5, 1), ix2, round(title_div_y - 4.5, 1)),
            "legend_max_h": round(max(30.0, title_div_y - footer_y - 10.0), 1),
            "legend_columns": 1,
            "legend_card_bg": False,
            "footer_divider": (ix1, footer_y, ix2, footer_y),
            "scalebar_xy": (ix1, round(cy1 + max(20.0, (footer_y - cy1) * 0.62), 1)),
            "scalebar_in_frame": False,
            "meta_xy": (ix1, round(cy1 + max(15.0, (footer_y - cy1) * 0.44), 1)),
            "default_graticule": "none",
        }
    # editorial + bottom
    top_title = 28.0
    card_h = max(48.0, min(68.0, round(ph * 0.21, 1)))
    cy1, cy2 = pad, round(pad + card_h, 1)
    map_y1, map_y2 = round(cy2 + gap, 1), round(ph - top_title, 1)
    x1, x2 = pad, round(pw - pad, 1)
    leg_x2 = round(x1 + (x2 - x1) * 0.62, 1)
    return {
        "style_family": "editorial",
        "legend_pos": "bottom",
        "page_w": pw,
        "page_h": ph,
        "page_bg": (250, 249, 245, 100.0),
        "map_bg": (246, 244, 238, 100.0),
        "map_box": (x1, map_y1, x2, map_y2),
        "card_box": (x1, cy1, x2, cy2),
        "north_box": (round(x2 - 14.0, 1), round(map_y2 - 19.0, 1), round(x2 - 5.0, 1), round(map_y2 - 5.5, 1)),
        "title_align": "left",
        "kicker_xy": (x1, round(ph - 9.5, 1)),
        "title_xy": (x1, round(ph - 15.5, 1)),
        "title_size": 15.0,
        "title_max_chars": 24,
        "accent_line": (x1, round(ph - 24.5, 1), round(x1 + 30.0, 1), round(ph - 24.5, 1)),
        "title_divider": None,
        "legend_box": (round(x1 + 6.0, 1), round(cy1 + 5.0, 1), leg_x2, round(cy2 - 5.0, 1)),
        "legend_max_h": round(card_h - 11.0, 1),
        "legend_columns": 2 if (leg_x2 - x1) >= 95.0 else 1,
        "legend_card_bg": False,
        "footer_divider": None,
        "scalebar_xy": (round(leg_x2 + 6.0, 1), round(cy1 + card_h * 0.56, 1)),
        "scalebar_in_frame": False,
        "meta_xy": (round(leg_x2 + 6.0, 1), round(cy1 + card_h * 0.34, 1)),
        "default_graticule": "none",
    }


def compute_nice_map_scale(
    extent_w_m: float,
    extent_h_m: float,
    frame_w_mm: float,
    frame_h_mm: float,
    margin_ratio: float = 0.04,
) -> int:
    """根据研究区真实宽高（米）与图框物理尺寸（毫米）算出整齐整数比例尺（纯标准库可单测）。"""
    if extent_w_m <= 0 or extent_h_m <= 0:
        raise ValueError("研究区范围宽高必须大于 0")
    if frame_w_mm <= 0 or frame_h_mm <= 0:
        raise ValueError("图框宽高必须大于 0")
    if not (0.0 <= margin_ratio < 0.45):
        raise ValueError(f"margin_ratio 必须在 [0, 0.45) 内：{margin_ratio}")

    usable_w_m = (frame_w_mm * (1.0 - 2.0 * margin_ratio)) / 1000.0
    usable_h_m = (frame_h_mm * (1.0 - 2.0 * margin_ratio)) / 1000.0
    raw_scale = max(extent_w_m / usable_w_m, extent_h_m / usable_h_m)

    exp = math.floor(math.log10(max(raw_scale, 1.0)))
    scale10 = 10.0**exp
    for mant in NICE_SCALE_MANTISSAS:
        cand = mant * scale10
        if cand >= raw_scale * 0.985:
            return int(round(cand))
    return int(round(10.0 ** (exp + 1)))


def compute_nice_graticule_interval(span_deg: float, target_ticks: float = 3.5) -> tuple[float, str]:
    """根据主图框经度或纬度跨度（度）算出整齐经纬网间隔及显示制式 dms/dd（纯标准库可单测）。"""
    if not isinstance(span_deg, (int, float)) or math.isnan(span_deg) or math.isinf(span_deg) or span_deg <= 0:
        raise ValueError(f"经纬度跨度必须为正数：{span_deg}")
    ideal = float(span_deg) / max(target_ticks, 1.5)
    best = min(GRATICULE_CANDIDATES_DEG, key=lambda c: abs(math.log(c / ideal)))
    mode = "dd" if best >= 1.0 else "dms"
    # 保留完整浮点精度（如 20/60=1/3），避免四舍五入截断导致出现 116°19'59" 误差
    return (float(best), mode)


def _is_safe_title_split(text: str, idx: int) -> bool:
    """禁止在括号内部（如（10 m））、英文词/数字内部或数字与单位之间断行。"""
    if idx <= 0 or idx >= len(text):
        return False
    depth = 0
    for ch in text[:idx]:
        if ch in "（([【":
            depth += 1
        elif ch in "）)]】" and depth > 0:
            depth -= 1
    if depth > 0:
        return False
    left, right = text[idx - 1], text[idx]
    if left.isascii() and right.isascii() and (left.isalnum() or left in ".-") and (right.isalnum() or right == "."):
        return False
    # 防止在 "10 m" / "3 h" / "500 m" 的空格处把数字和单位劈成两行
    if left == " " and idx >= 2 and text[idx - 2].isascii() and text[idx - 2].isdigit() and right.isascii() and right.isalpha():
        return False
    return True


def wrap_title(title: str, max_chars_per_line: int = 10) -> str:
    """若单行标题超过安全字数，优先在标点、连接词或破折号处自然折成两行（避免劈开括号、数字单位或词组）。"""
    text = (title or "").strip()
    if "\n" in text or len(text) <= max_chars_per_line:
        return text
    strong_seps = ("、", "，", "：", " ", "·", "—", "–", "-", "）", ")")
    soft_seps = ("与", "及", "和", "的")
    low_bound = max(3, max_chars_per_line - 5)
    high_bound = min(max_chars_per_line, len(text) - 1)
    for idx in range(high_bound, low_bound, -1):
        if text[idx - 1] in strong_seps and _is_safe_title_split(text, idx):
            return text[:idx].rstrip() + "\n" + text[idx:].lstrip()
    for idx in range(high_bound, low_bound, -1):
        if text[idx - 1] in soft_seps and _is_safe_title_split(text, idx):
            return text[:idx].rstrip() + "\n" + text[idx:].lstrip()
    for idx in range(max_chars_per_line + 1, min(max_chars_per_line + 4, len(text))):
        if (text[idx - 1] in strong_seps or text[idx - 1] in soft_seps) and _is_safe_title_split(text, idx):
            return text[:idx].rstrip() + "\n" + text[idx:].lstrip()
    split_at = min(max_chars_per_line, (len(text) + 1) // 2)
    for offset in range(0, len(text)):
        for cand in (split_at - offset, split_at + offset):
            if 2 <= cand <= len(text) - 2 and _is_safe_title_split(text, cand):
                return text[:cand].rstrip() + "\n" + text[cand:].lstrip()
    return text[:split_at] + "\n" + text[split_at:]


def wrap_meta_text(text: str, max_width_mm: float, font_size_pt: float = 6.8) -> str:
    """按信息卡片可用宽度自动折行落款文本，防止 PointText 右端探出 InfoCard 边界（纯标准库可单测）。"""
    raw = (text or "").replace("\\n", "\n").strip()
    if not raw or max_width_mm <= 10.0:
        return raw
    # 经验字宽：1 个中文全角字符约 font_size_pt * 0.365 mm，ASCII 半角约占 0.55 个全角单位
    max_units = max(10.0, float(max_width_mm) / max(float(font_size_pt) * 0.365, 1.0))

    def _vis_units(s: str) -> float:
        return sum(1.0 if ord(ch) > 127 else 0.55 for ch in s)

    seps = ("｜", "|", "；", ";", "，", "、", " ")
    out_lines: list[str] = []
    for line in raw.splitlines():
        cur = line.strip()
        if not cur:
            continue
        while _vis_units(cur) > max_units:
            acc = 0.0
            limit_idx = len(cur)
            for idx, ch in enumerate(cur):
                acc += 1.0 if ord(ch) > 127 else 0.55
                if acc > max_units:
                    limit_idx = max(1, idx)
                    break
            cut = -1
            for idx in range(limit_idx, max(1, limit_idx // 2) - 1, -1):
                if cur[idx - 1] in seps:
                    cut = idx
                    break
            if cut <= 0:
                cut = limit_idx
            head = cur[:cut].rstrip(" ｜|；;，、")
            tail = cur[cut:].lstrip(" ｜|；;，、")
            if not head:
                head = cur[:limit_idx]
                tail = cur[limit_idx:].lstrip()
            out_lines.append(head)
            cur = tail
            if not cur:
                break
        if cur:
            out_lines.append(cur)
    return "\n".join(out_lines)


def compute_north_arrow_candidates(
    map_box: tuple[float, float, float, float],
    north_w: float = 9.5,
    north_h: float = 14.0,
    pad_x: float = 5.0,
    pad_y: float = 4.5,
    skip_corners: tuple[str, ...] = (),
) -> list[tuple[str, tuple[float, float, float, float]]]:
    """生成主图框四角指北针候选包围盒（按右上→左上→右下→左下排序，自动跳过被框内比例尺占用的角）。"""
    x1, y1, x2, y2 = (float(map_box[0]), float(map_box[1]), float(map_box[2]), float(map_box[3]))
    nw = max(6.0, float(north_w))
    nh = max(8.0, float(north_h))
    px = max(2.5, float(pad_x))
    py = max(2.5, float(pad_y))
    all_cands: list[tuple[str, tuple[float, float, float, float]]] = [
        ("top_right", (round(x2 - px - nw, 2), round(y2 - py - nh, 2), round(x2 - px, 2), round(y2 - py, 2))),
        ("top_left", (round(x1 + px, 2), round(y2 - py - nh, 2), round(x1 + px + nw, 2), round(y2 - py, 2))),
        ("bottom_right", (round(x2 - px - nw, 2), round(y1 + py, 2), round(x2 - px, 2), round(y1 + py + nh, 2))),
        ("bottom_left", (round(x1 + px, 2), round(y1 + py, 2), round(x1 + px + nw, 2), round(y1 + py + nh, 2))),
    ]
    skip = set(skip_corners)
    return [(name, box) for name, box in all_cands if name not in skip]


def _choose_north_arrow_box(
    mf,
    m,
    map_box: tuple[float, float, float, float],
    default_north_box: tuple[float, float, float, float],
    focus_lyr,
    *,
    corner_mode: str = "auto",
    scalebar_in_frame: bool = False,
) -> tuple[tuple[float, float, float, float], str, int]:
    """检测研究区主体在主图框四角的几何覆盖，优先将指北针放到 0 碰撞留白角（避免压盖地图主体）。"""
    nw = max(6.0, float(default_north_box[2]) - float(default_north_box[0]))
    nh = max(8.0, float(default_north_box[3]) - float(default_north_box[1]))
    skip = ("bottom_left",) if scalebar_in_frame else ()
    all_cands = compute_north_arrow_candidates(map_box, north_w=nw, north_h=nh, skip_corners=())
    cand_map = dict(all_cands)

    if corner_mode != "auto":
        return (cand_map.get(corner_mode, default_north_box), corner_mode, 0)

    cands = [c for c in all_cands if c[0] not in skip]
    if not cands:
        return (default_north_box, "top_right", 0)

    # 选择检测图层：优先 focus_lyr（若为矢量），否则取地图中首个可见面要素层
    probe_lyr = focus_lyr if (focus_lyr is not None and getattr(focus_lyr, "isFeatureLayer", False)) else None
    if probe_lyr is None:
        for lyr in m.listLayers():
            if not getattr(lyr, "isFeatureLayer", False) or not bool(getattr(lyr, "visible", True)):
                continue
            try:
                if str(getattr(arcpy.Describe(lyr.dataSource), "shapeType", "")).lower() == "polygon":
                    probe_lyr = lyr
                    break
            except Exception:
                continue

    if probe_lyr is None:
        return (cands[0][1], cands[0][0], 0)

    try:
        cam_ext = mf.camera.getExtent()
        cam_sr = getattr(cam_ext, "spatialReference", None)
        fw = max(float(map_box[2]) - float(map_box[0]), 1.0)
        fh = max(float(map_box[3]) - float(map_box[1]), 1.0)
        pad_mm = 3.5

        corner_polys: dict[str, tuple[tuple[float, float, float, float], object]] = {}
        hits: dict[str, int] = {name: 0 for name, _ in cands}
        for name, box in cands:
            mx0 = cam_ext.XMin + ((box[0] - pad_mm - map_box[0]) / fw) * cam_ext.width
            mx1 = cam_ext.XMin + ((box[2] + pad_mm - map_box[0]) / fw) * cam_ext.width
            my0 = cam_ext.YMin + ((box[1] - pad_mm - map_box[1]) / fh) * cam_ext.height
            my1 = cam_ext.YMin + ((box[3] + pad_mm - map_box[1]) / fh) * cam_ext.height
            poly = arcpy.Polygon(
                arcpy.Array(
                    [
                        arcpy.Point(mx0, my0),
                        arcpy.Point(mx1, my0),
                        arcpy.Point(mx1, my1),
                        arcpy.Point(mx0, my1),
                    ]
                ),
                cam_sr,
            )
            corner_polys[name] = ((mx0, my0, mx1, my1), poly)

        cursor_kwargs = {"spatial_reference": cam_sr} if cam_sr is not None else {}
        with arcpy.da.SearchCursor(probe_lyr.dataSource, ["SHAPE@"], **cursor_kwargs) as cur:
            for idx, (geom,) in enumerate(cur):
                if geom is None:
                    continue
                ge = geom.extent
                for name, ((cx0, cy0, cx1, cy1), cpoly) in corner_polys.items():
                    if ge.XMax < cx0 or ge.XMin > cx1 or ge.YMax < cy0 or ge.YMin > cy1:
                        continue
                    if not geom.disjoint(cpoly):
                        hits[name] += 1
                if idx >= 4000:
                    break

        for name, box in cands:
            if hits[name] == 0:
                return (box, name, 0)
        best_name, best_box = min(cands, key=lambda item: hits[item[0]])
        return (best_box, best_name, int(hits[best_name]))
    except Exception:
        return (cands[0][1], cands[0][0], 0)


def _c(cls_name: str):
    return cim.CreateCIMObjectFromClassName(cls_name, "V3")


def _rgb(r: int, g: int, b: int, a: float = 100.0):
    c = _c("CIMRGBColor")
    c.values = [float(r), float(g), float(b), float(a)]
    return c


def _stroke(r: int, g: int, b: int, width: float, a: float = 100.0, dash: list[float] | None = None):
    s = _c("CIMSolidStroke")
    s.enable = True
    s.color = _rgb(r, g, b, a)
    s.width = float(width)
    s.capStyle = "Butt" if dash else "Round"
    s.joinStyle = "Round"
    if dash:
        eff = _c("CIMGeometricEffectDashes")
        eff.dashTemplate = [float(x) for x in dash]
        eff.lineDashEnding = "HalfPattern"
        eff.controlPointEnding = "NoConstraint"
        s.effects = [eff]
    return s


def _fill(r: int, g: int, b: int, a: float = 100.0):
    f = _c("CIMSolidFill")
    f.enable = True
    f.color = _rgb(r, g, b, a)
    return f


def _symref(sym):
    ref = _c("CIMSymbolReference")
    ref.symbol = sym
    return ref


def _poly_sym(layers: list):
    ps = _c("CIMPolygonSymbol")
    ps.symbolLayers = layers
    return _symref(ps)


def _line_sym(layers: list):
    ls = _c("CIMLineSymbol")
    ls.symbolLayers = layers
    return _symref(ls)


def _text_sym(
    font: str = "Microsoft YaHei",
    size: float = 9.0,
    color: tuple[int, int, int, float] = (34, 39, 45, 100.0),
    bold: bool = False,
    halo_size: float = 0.0,
):
    ts = _c("CIMTextSymbol")
    ts.fontFamilyName = font
    ts.fontStyleName = "Bold" if bold else "Regular"
    ts.height = float(size)
    poly = _c("CIMPolygonSymbol")
    poly.symbolLayers = [_fill(*color)]
    ts.symbol = poly
    if halo_size > 0:
        ts.haloSize = float(halo_size)
        hpoly = _c("CIMPolygonSymbol")
        hpoly.symbolLayers = [_fill(250, 248, 242, 92.0)]
        ts.haloSymbol = hpoly
    return _symref(ts)


def _rect_geom(box: tuple[float, float, float, float]):
    x1, y1, x2, y2 = box
    return arcpy.Polygon(
        arcpy.Array([arcpy.Point(x1, y1), arcpy.Point(x2, y1), arcpy.Point(x2, y2), arcpy.Point(x1, y2)])
    )


def _add_rect(aprx, lyt, box, fill_rgba=None, stroke_rgba=None, stroke_w=0.5, name="Rect"):
    el = aprx.createGraphicElement(lyt, _rect_geom(box), name=name)
    d = el.getDefinition("V3")
    layers = []
    if stroke_rgba is not None and stroke_w > 0:
        layers.append(_stroke(stroke_rgba[0], stroke_rgba[1], stroke_rgba[2], stroke_w, stroke_rgba[3]))
    if fill_rgba is not None:
        layers.append(_fill(*fill_rgba))
    d.graphic.symbol = _poly_sym(layers)
    el.setDefinition(d)
    return el


def _add_line(aprx, lyt, coords: tuple[float, float, float, float], rgba, width=0.6, name="Line"):
    x1, y1, x2, y2 = coords
    geom = arcpy.Polyline(arcpy.Array([arcpy.Point(x1, y1), arcpy.Point(x2, y2)]))
    el = aprx.createGraphicElement(lyt, geom, name=name)
    d = el.getDefinition("V3")
    d.graphic.symbol = _line_sym([_stroke(rgba[0], rgba[1], rgba[2], width, rgba[3])])
    el.setDefinition(d)
    return el


def _add_text(
    aprx,
    lyt,
    xy: tuple[float, float],
    text: str,
    size: float,
    color: tuple[int, int, int, float],
    *,
    bold: bool = False,
    font: str = "Microsoft YaHei",
    line_gap: float = 0.0,
    align: str = "left",
    name: str = "Text",
):
    x, y = xy
    el = aprx.createTextElement(
        lyt,
        arcpy.Point(x, y),
        "POINT",
        text,
        text_size=size,
        font_family_name=font,
        font_style_name="Bold" if bold else "Regular",
        name=name,
    )
    d = el.getDefinition("V3")
    d.anchor = "TopMidPoint" if align == "center" else "TopLeftCorner"
    d.graphic.symbol = _text_sym(font=font, size=size, color=color, bold=bold)
    if line_gap:
        d.graphic.symbol.symbol.lineGap = line_gap
    el.setDefinition(d)
    el.elementPositionX = x
    el.elementPositionY = y
    return el


def _recolor_black_cim(obj, rgb: tuple[int, int, int]):
    if obj is None:
        return
    if hasattr(obj, "color") and getattr(obj, "color", None) is not None:
        vals = getattr(obj.color, "values", None)
        if isinstance(vals, list) and len(vals) >= 3 and max(vals[:3]) < 40:
            alpha = vals[3] if len(vals) > 3 else 100.0
            obj.color = _rgb(rgb[0], rgb[1], rgb[2], alpha)
    for attr in ("symbol", "pointSymbol", "markerGraphics", "symbolLayers"):
        sub = getattr(obj, attr, None)
        if isinstance(sub, list):
            for child in sub:
                _recolor_black_cim(child, rgb)
        elif sub is not None:
            _recolor_black_cim(sub, rgb)


def _fix_north_arrow_cim(nacim, rgb: tuple[int, int, int]) -> bool:
    """柔和化指北针配色并修复 Pro 3.x 多层 CIMCharacterMarker 在 (0,0) 重叠成重影的坑（返回是否触发了防重影错位）。"""
    _recolor_black_cim(nacim, rgb)
    ps = getattr(nacim, "pointSymbol", None)
    sym = getattr(ps, "symbol", None) if ps is not None else None
    slayers = list(getattr(sym, "symbolLayers", None) or [])
    char_layers = [sl for sl in slayers if "CharacterMarker" in type(sl).__name__]
    if len(char_layers) < 2:
        return False
    zero_stacked = [
        sl
        for sl in char_layers
        if abs(float(getattr(sl, "offsetX", 0.0) or 0.0)) < 0.5
        and abs(float(getattr(sl, "offsetY", 0.0) or 0.0)) < 0.5
    ]
    if len(zero_stacked) >= 2:
        zero_stacked[0].offsetY = 14.0
        zero_stacked[1].offsetY = -8.0
        return True
    return False


def _build_graticule_cim(
    lon_deg: float,
    lat_deg: float,
    *,
    gcs_wkid: int = 4326,
    mode: str = "dms",
    font_size: float = 7.4,
    show_lines: bool = True,
):
    """纯 CIM V3 构造顶刊经典经纬网（无需任何外部 .pagx 模板文件）。"""
    g = _c("CIMGraticule")
    g.name = "经典经纬网"
    g.isAutoScaled = False
    g.isVisible = True
    g.useMapClipShape = True
    g.edgeMinimumLength = 25
    g.maxInteriorAngle = 150
    g.geographicCoordinateSystem = {"wkid": int(gcs_wkid), "latestWkid": int(gcs_wkid)}
    g.neatlineSymbol = _line_sym([_stroke(45, 55, 68, 0.85, 100.0)])

    if mode == "dd":
        dyn = '<dyn type="grid" units="dd" decimalPlaces="0" showDirections="True"/>'
    else:
        dyn = (
            '<dyn type="grid" units="dms" decimalPlaces="0" '
            'showDirections="True" showZeroMinutes="False" showZeroSeconds="False"/>'
        )

    def _make_pattern(step: float):
        pat = _c("CIMGridPattern")
        pat.interval = float(step)
        pat.start = 0
        pat.stop = 1
        pat.gap = 0
        return pat

    def _make_tick_line(orientation: str, step: float):
        gl = _c("CIMGridLine")
        gl.name = "刻度"
        gl.elementType = "Tick"
        gl.gridLineOrientation = orientation
        gl.pattern = _make_pattern(step)
        gl.symbol = None
        for attr in ("fromTick", "toTick"):
            tk = _c("CIMExteriorTick")
            tk.isVisible = True
            tk.length = 1.8
            tk.offset = 0.0
            tk.drawPerpendicular = False
            tk.symbol = _line_sym([_stroke(48, 58, 70, 0.65, 100.0)])
            setattr(gl, attr, tk)
        return gl

    def _make_label_line(orientation: str, step: float):
        gl = _c("CIMGridLine")
        gl.name = "标注"
        gl.elementType = "Label"
        gl.gridLineOrientation = orientation
        gl.pattern = _make_pattern(step)
        gl.symbol = _line_sym([_stroke(160, 170, 182, 0.32, 36.0, dash=[2.0, 2.0])]) if show_lines else None
        for attr in ("fromTick", "toTick"):
            tk = _c("CIMExteriorTick")
            tk.isVisible = False
            tk.length = 1.8
            tk.offset = 0.0
            ge = _c("CIMGridEndpoint")
            # drawLabelsParallel=False 使上下经度横排、左右纬度紧凑竖排，不侵入右侧图例
            ge.drawLabelsParallel = False
            ge.edgeVisibilityFilter = "All"
            ge.lineSelection = 7
            ge.offset = 1.5
            ge.position = 2
            tpl = _c("CIMSimpleGridLabelTemplate")
            tpl.dynamicStringTemplate = dyn
            lbl_sym = _text_sym("Arial", font_size, (48, 58, 70, 100.0), bold=False)
            # 左右纬度标注旋转 90° 竖排紧贴图框，绝不侵入右侧图例栏
            if orientation == "EastWest":
                lbl_sym.symbol.angle = 90.0
            tpl.symbol = lbl_sym
            ge.gridLabelTemplate = tpl
            tk.gridEndpoint = ge
            setattr(gl, attr, tk)
        return gl

    g.gridLines = [
        _make_tick_line("EastWest", lat_deg),
        _make_tick_line("NorthSouth", lon_deg),
        _make_label_line("EastWest", lat_deg),
        _make_label_line("NorthSouth", lon_deg),
    ]
    return g


def _apply_graticule_to_frame(mf, m, graticule_mode: str, show_lines: bool) -> dict[str, object] | None:
    """根据地图框实际地理跨度计算整齐间隔并挂载原生 CIMGraticule。"""
    if graticule_mode == "none":
        return None
    cam_ext = mf.camera.getExtent()
    wgs84 = arcpy.SpatialReference(4326)
    try:
        geo_ext = cam_ext.projectAs(wgs84)
    except Exception:
        geo_ext = cam_ext
    lon_span = max(abs(float(geo_ext.XMax) - float(geo_ext.XMin)), 0.02)
    lat_span = max(abs(float(geo_ext.YMax) - float(geo_ext.YMin)), 0.02)
    lon_step, auto_lon_mode = compute_nice_graticule_interval(lon_span)
    lat_step, auto_lat_mode = compute_nice_graticule_interval(lat_span)
    eff_mode = graticule_mode if graticule_mode in ("dms", "dd") else ("dd" if (auto_lon_mode == "dd" and auto_lat_mode == "dd") else "dms")

    gcs_wkid = 4326
    sr = getattr(m, "spatialReference", None)
    if sr is not None:
        code = int(getattr(sr, "GCSCode", 0) or 0)
        if code > 0:
            gcs_wkid = code

    g = _build_graticule_cim(
        lon_step,
        lat_step,
        gcs_wkid=gcs_wkid,
        mode=eff_mode,
        font_size=7.4,
        show_lines=show_lines,
    )
    mfcim = mf.getDefinition("V3")
    mfcim.grids = [g]
    mf.setDefinition(mfcim)
    return {
        "mode": eff_mode,
        "lon_interval_deg": lon_step,
        "lat_interval_deg": lat_step,
        "gcs_wkid": gcs_wkid,
        "show_lines": bool(show_lines),
    }


DEFAULT_PRO_BASEMAP_NAMES = frozenset(
    {"topographic", "world topographic map", "world hillshade", "地形图", "世界地形图", "世界山体阴影"}
)


def _strip_default_pro_basemaps(m) -> list[str]:
    """移除 Blank.aprx/createMap 默认注入的 Topographic 底图（仅当已有专题层且名称匹配默认底图，不误删用户底图）。"""
    lyrs = list(m.listLayers())
    has_thematic = any(not getattr(l, "isBasemapLayer", False) and not getattr(l, "isGroupLayer", False) for l in lyrs)
    if not has_thematic:
        return []
    removed: list[str] = []
    for lyr in lyrs:
        nm = str(getattr(lyr, "name", "") or "")
        if getattr(lyr, "isBasemapLayer", False) and nm.strip().lower() in DEFAULT_PRO_BASEMAP_NAMES:
            m.removeLayer(lyr)
            removed.append(nm)
    return removed


def _ensure_outer_mask(
    aprx,
    m,
    focus_lyr,
    work_gdb: Path,
    mask_alpha: float = 70.0,
    mask_rgb: tuple[int, int, int] = (248, 246, 240),
) -> tuple[str, str]:
    """在安全工作 GDB 生成研究区外柔雾逆掩膜与外轮廓，绝不污染源数据或 Pro 安装目录。"""
    arcpy.env.overwriteOutput = True
    boundary_fc = str(work_gdb / "editorial_outer_boundary")
    box_fc = str(work_gdb / "editorial_outer_box")
    mask_fc = str(work_gdb / "editorial_outer_mask")

    arcpy.management.Dissolve(focus_lyr.dataSource, boundary_fc)
    desc = arcpy.Describe(boundary_fc)
    ext = desc.extent
    pad = max(ext.width, ext.height) * 0.6
    box_poly = arcpy.Polygon(
        arcpy.Array(
            [
                arcpy.Point(ext.XMin - pad, ext.YMin - pad),
                arcpy.Point(ext.XMax + pad, ext.YMin - pad),
                arcpy.Point(ext.XMax + pad, ext.YMax + pad),
                arcpy.Point(ext.XMin - pad, ext.YMax + pad),
            ]
        ),
        desc.spatialReference,
    )
    arcpy.management.CopyFeatures([box_poly], box_fc)
    arcpy.analysis.Erase(box_fc, boundary_fc, mask_fc)

    for old_name in ("区外淡化蒙版", "研究区外轮廓"):
        for lyr in list(m.listLayers()):
            if lyr.name == old_name:
                m.removeLayer(lyr)

    mask_lyr = m.addDataFromPath(mask_fc)
    mask_lyr.name = "区外淡化蒙版"
    d_mask = mask_lyr.getDefinition("V3")
    r_mask = _c("CIMSimpleRenderer")
    r_mask.symbol = _poly_sym([_fill(int(mask_rgb[0]), int(mask_rgb[1]), int(mask_rgb[2]), mask_alpha)])
    r_mask.label = "区外淡化蒙版"
    d_mask.renderer = r_mask
    mask_lyr.setDefinition(d_mask)

    bnd_lyr = m.addDataFromPath(boundary_fc)
    bnd_lyr.name = "研究区外轮廓"
    d_bnd = bnd_lyr.getDefinition("V3")
    r_bnd = _c("CIMSimpleRenderer")
    r_bnd.symbol = _poly_sym([_stroke(46, 54, 62, 1.35, 95.0), _stroke(int(mask_rgb[0]), int(mask_rgb[1]), int(mask_rgb[2]), 2.5, 55.0)])
    r_bnd.label = "研究区边界"
    d_bnd.renderer = r_bnd
    bnd_lyr.setDefinition(d_bnd)

    # 把蒙版与外轮廓按合理位置排布（外轮廓置于顶部参考，蒙版尽量压在矢量下/栅格上）
    all_lyrs = m.listLayers()
    first_raster = next((l for l in all_lyrs if getattr(l, "isRasterLayer", False)), None)
    if first_raster is not None and first_raster != mask_lyr:
        m.moveLayer(first_raster, mask_lyr, "BEFORE")
    if len(all_lyrs) >= 2 and all_lyrs[0] != bnd_lyr:
        m.moveLayer(all_lyrs[0], bnd_lyr, "BEFORE")
    return mask_lyr.name, bnd_lyr.name


def _configure_halo_labels(
    lyr,
    field_name: str,
    font_family: str,
    font_size: float,
    where_clause: str = "",
):
    lyr.showLabels = True
    d = lyr.getDefinition("V3")
    if d.labelClasses:
        lc = d.labelClasses[0]
        lc.expression = f"$feature.{field_name}"
        lc.expressionEngine = "Arcade"
        if where_clause.strip():
            # 实测铁律：筛选标注用 CIMLabelClass.whereClause，绝不用 layer.definitionQuery（否则面图层会挖出灰洞）
            lc.whereClause = where_clause.strip()
        lc.textSymbol = _text_sym(
            font=font_family,
            size=font_size,
            color=(36, 42, 48, 100.0),
            bold=False,
            halo_size=1.35,
        )
        lyr.setDefinition(d)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="可写 .aprx 副本路径")
    parser.add_argument("--map", required=True, help="源地图名称")
    parser.add_argument("--layout", default="Layout_A4_Editorial", help="新建布局名称（默认 Layout_A4_Editorial）")
    parser.add_argument("--overwrite-layout", action="store_true", help="若同名布局已存在则先删除再重建（草图迭代免手写删布局脚本）")
    parser.add_argument("--preset", choices=sorted(LAYOUT_PRESETS), default="sidebar_a4_landscape")
    parser.add_argument("--legend-pos", choices=("right", "bottom"), default=None, help="直白覆盖图例方位：right（图在左、图例在右）或 bottom（图在上、图例在下）")
    parser.add_argument("--page-size", default=None, help="可选自定义画幅：a4 / a4_portrait / a3 / a3_portrait / 16x9 / WxH（mm，如 180x128）；禁止手写 changePageSize 挪元素")
    parser.add_argument("--title", required=True, help="地图主标题")
    parser.add_argument("--kicker", default="", help="可选：眉标小字（杂志风预设生效）")
    parser.add_argument("--accent-color", default="#924E30", help="可选：杂志风眉标与装饰线强调色（默认 #924E30；同系列多图可按专题切换）")
    parser.add_argument("--meta", default="", help="可选：底部落款（多行用 \\n 分隔）")
    parser.add_argument("--focus-layer", default=None, help="可选：用于居中定焦和自动算比例尺的主体图层")
    parser.add_argument("--scale", default="auto", help="地图比例尺：整数（如 450000）或 auto（默认自动算整齐整数）")
    parser.add_argument("--margin-ratio", type=float, default=0.04, help="auto 比例尺每侧留白比例（默认 0.04，范围 0.0–0.35）")
    parser.add_argument("--outer-mask", action="store_true", help="按 --focus-layer 在安全工作 GDB 生成研究区外柔雾逆掩膜")
    parser.add_argument("--keep-basemap", action="store_true", help="保留 Pro 默认注入的 Topographic 底图（默认自动清理模板残留默认底图，不影响用户手动加载的底图）")
    parser.add_argument("--work-gdb", default=None, help="可选：逆掩膜等中间成果工作 GDB（默认自动避开 Pro 安装目录）")
    parser.add_argument(
        "--graticule",
        choices=("preset", "auto", "none", "dms", "dd"),
        default="preset",
        help="经纬网模式：preset（学术预设默认 auto、杂志预设默认 none）、auto、dms、dd、none",
    )
    parser.add_argument("--no-graticule-lines", action="store_true", help="仅显示外框经纬网刻度与标注，隐藏图内浅虚线")
    parser.add_argument("--scalebar-backdrop", action="store_true", help="强制给活比例尺加柔和半透明白衬底")
    parser.add_argument("--no-scalebar-backdrop", action="store_true", help="禁用框内比例尺白衬底")
    parser.add_argument("--label-layer", default=None, help="可选：开启暖白晕圈标注的图层名称")
    parser.add_argument("--label-field", default="Name", help="标注字段名（默认 Name）")
    parser.add_argument("--label-where", default="", help="可选：标注 SQL 过滤条件（写入 CIMLabelClass.whereClause，不影响面渲染）")
    parser.add_argument("--label-size", type=float, default=8.2, help="标注字号 pt（默认 8.2）")
    parser.add_argument("--legend-title", default="图例", help="图例标题（默认 图例）")
    parser.add_argument("--legend-columns", type=int, default=0, help="图例列数（0 表示跟随预设，journal_bottom_legend 默认 3）")
    parser.add_argument("--legend-include", default="", help="可选：图例白名单（逗号分隔）")
    parser.add_argument("--legend-exclude", default="", help="可选：图例排除项（逗号分隔）")
    parser.add_argument("--legend-order", default="", help="可选：图例排序（逗号分隔）")
    parser.add_argument("--legend-rename-json", default=None, help="可选：图例重命名 JSON 文件")
    parser.add_argument("--scalebar-lang", choices=("en", "zh"), default="en", help="比例尺单位语言：en(km/m) 或 zh(公里/米)")
    parser.add_argument("--scalebar-style", choices=("alternating", "line", "single"), default="alternating")
    parser.add_argument(
        "--north-corner",
        choices=("auto", "top_right", "top_left", "bottom_right", "bottom_left"),
        default="auto",
        help="指北针角落位置：auto（默认自动检测研究区几何并落到无压盖留白角）或手工指定四角",
    )
    parser.add_argument("--font", default="Microsoft YaHei", help="主字体（默认 Microsoft YaHei）")
    parser.add_argument("--export-draft", default=None, help="可选：构建后直接导出 120 dpi 草图 PNG 路径")
    args = parser.parse_args(argv)

    if arcpy is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")

    preset = build_layout_spec(args.preset, page_size=args.page_size, legend_pos=args.legend_pos)
    proj_path = Path(args.project).expanduser().resolve(strict=True)
    aprx = arcpy.mp.ArcGISProject(str(proj_path))
    try:
        maps = [m for m in aprx.listMaps() if m.name == args.map]
        if len(maps) != 1:
            raise ValueError(f"地图必须唯一：{args.map}；现有：{[m.name for m in aprx.listMaps()]}")
        m = maps[0]

        # 自动清理 Pro Blank.aprx 默认注入的 Topographic 底图（不误删用户主动加载的在线底图）
        if not args.keep_basemap:
            _strip_default_pro_basemaps(m)

        # 开启 Maplex 引擎 + 预设对应的洁净地图背景
        mcim = m.getDefinition("V3")
        mcim.generalPlacementProperties = _c("CIMMaplexGeneralPlacementProperties")
        map_bg: tuple[int, int, int, float] = preset["map_bg"]  # type: ignore[assignment]
        mcim.backgroundColor = _rgb(int(map_bg[0]), int(map_bg[1]), int(map_bg[2]), float(map_bg[3]))
        m.setDefinition(mcim)

        focus_lyr = None
        if args.focus_layer:
            matches = [l for l in m.listLayers() if l.name == args.focus_layer]
            if len(matches) != 1:
                raise ValueError(f"--focus-layer 必须唯一匹配：{args.focus_layer}")
            focus_lyr = matches[0]
        else:
            focus_lyr = next((l for l in m.listLayers() if l.isFeatureLayer and l.visible), None)

        used_work_gdb: Path | None = None
        if args.outer_mask:
            if focus_lyr is None:
                raise ValueError("启用 --outer-mask 时必须存在有效的面要素 --focus-layer")
            used_work_gdb = vector_symbols.ensure_safe_work_gdb(
                aprx, proj_path, Path(args.work_gdb) if args.work_gdb else None
            )
            mask_rgb = (255, 255, 255) if preset["style_family"] == "journal" else (248, 246, 240)
            _ensure_outer_mask(aprx, m, focus_lyr, used_work_gdb, mask_rgb=mask_rgb)

        if args.label_layer:
            lbl_lyrs = [l for l in m.listLayers() if l.name == args.label_layer]
            if len(lbl_lyrs) != 1:
                raise ValueError(f"--label-layer 必须唯一匹配：{args.label_layer}")
            _configure_halo_labels(
                lbl_lyrs[0],
                args.label_field,
                args.font,
                args.label_size,
                where_clause=args.label_where,
            )

        existing_layouts = [l for l in aprx.listLayouts() if l.name == args.layout]
        if existing_layouts:
            if args.overwrite_layout:
                for old_lyt in existing_layouts:
                    aprx.deleteItem(old_lyt)
            else:
                raise ValueError(f"布局已存在：{args.layout}；请加 --overwrite-layout 或换用新名称")

        accent_rgb = vector_symbols.parse_hex_color(args.accent_color)
        accent_rgba = (accent_rgb[0], accent_rgb[1], accent_rgb[2], 100.0)

        page_w = float(preset["page_w"])
        page_h = float(preset["page_h"])
        lyt = aprx.createLayout(page_w, page_h, "MILLIMETER", args.layout)

        # 1. 页面背景与信息卡片（杂志风有暖米白底与细框卡片；顶刊学术风保持纯白纸面）
        if preset["page_bg"] is not None:
            _add_rect(aprx, lyt, (0.0, 0.0, page_w, page_h), fill_rgba=preset["page_bg"], stroke_w=0.0, name="PageBg")
        if preset["card_box"] is not None:
            _add_rect(
                aprx,
                lyt,
                preset["card_box"],
                fill_rgba=(253, 252, 249, 100.0),
                stroke_rgba=(188, 184, 174, 80.0),
                stroke_w=0.45,
                name="InfoCard",
            )

        # 2. 主图框定焦、整数比例尺与可选经纬网
        map_box: tuple[float, float, float, float] = preset["map_box"]  # type: ignore[assignment]
        mf = lyt.createMapFrame(_rect_geom(map_box), m, "MainMapFrame")
        frame_w_mm = map_box[2] - map_box[0]
        frame_h_mm = map_box[3] - map_box[1]

        if focus_lyr is not None:
            ext = arcpy.Describe(focus_lyr.dataSource).extent
            mf.camera.setExtent(ext)
            mf.camera.X = (ext.XMin + ext.XMax) / 2.0
            mf.camera.Y = (ext.YMin + ext.YMax) / 2.0
            if args.scale.strip().lower() == "auto":
                sr = getattr(ext, "spatialReference", None)
                if sr is not None and getattr(sr, "type", "") == "Projected":
                    mpu = float(getattr(sr, "metersPerUnit", 1.0) or 1.0)
                    mf.camera.scale = compute_nice_map_scale(
                        ext.width * mpu,
                        ext.height * mpu,
                        frame_w_mm,
                        frame_h_mm,
                        margin_ratio=args.margin_ratio,
                    )
                else:
                    raw = float(mf.camera.scale)
                    exp = math.floor(math.log10(max(raw, 1.0)))
                    mf.camera.scale = int(math.ceil(raw / (10.0 ** max(exp - 1, 0))) * (10.0 ** max(exp - 1, 0)))
            else:
                mf.camera.scale = int(round(float(args.scale)))
        elif args.scale.strip().lower() != "auto":
            mf.camera.scale = int(round(float(args.scale)))

        mfcim = mf.getDefinition("V3")
        mfcim.graphicFrame.borderSymbol = _line_sym([_stroke(48, 56, 66, 0.85, 100.0)])
        mfcim.graphicFrame.backgroundSymbol = _poly_sym([_fill(*map_bg)])
        mf.setDefinition(mfcim)

        eff_grat_mode = str(preset["default_graticule"]) if args.graticule == "preset" else args.graticule
        grat_res = _apply_graticule_to_frame(mf, m, eff_grat_mode, show_lines=not args.no_graticule_lines)

        # 3. 柔和深炭灰指北针（自动检测无压盖留白角 + 消除 CIMCharacterMarker 重影；全满幅时自动加浅白衬底）
        north_box_chosen, north_corner_chosen, north_hits = _choose_north_arrow_box(
            mf,
            m,
            map_box,
            preset["north_box"],
            focus_lyr,
            corner_mode=args.north_corner,
            scalebar_in_frame=bool(preset["scalebar_in_frame"]),
        )
        na_styles = aprx.listStyleItems("ArcGIS 2D", "NORTH_ARROW")
        if na_styles:
            if north_hits > 0:
                _add_rect(
                    aprx,
                    lyt,
                    (
                        north_box_chosen[0] - 2.0,
                        north_box_chosen[1] - 1.5,
                        north_box_chosen[2] + 2.0,
                        north_box_chosen[3] + 1.5,
                    ),
                    fill_rgba=(255, 255, 255, 86.0),
                    stroke_rgba=(202, 208, 216, 75.0),
                    stroke_w=0.4,
                    name="NorthArrowBackdrop",
                )
            na_chosen = next((s for s in na_styles if any(k in s.name for k in ("北 1", "North 1", "1"))), na_styles[0])
            na_el = lyt.createMapSurroundElement(_rect_geom(north_box_chosen), "NORTH_ARROW", mf, na_chosen, "NorthArrow")
            nacim = na_el.getDefinition("V3")
            _fix_north_arrow_cim(nacim, (50, 58, 68))
            na_el.setDefinition(nacim)

        # 4. 标题、眉标与分隔线
        if args.kicker.strip() and preset["kicker_xy"] is not None:
            _add_text(
                aprx,
                lyt,
                preset["kicker_xy"],
                args.kicker.strip(),
                7.4,
                accent_rgba,
                bold=True,
                font=args.font,
                name="KickerText",
            )
        wrapped_title = wrap_title(args.title, int(preset["title_max_chars"]))
        _add_text(
            aprx,
            lyt,
            preset["title_xy"],
            wrapped_title,
            float(preset["title_size"]),
            (28, 35, 44, 100.0),
            bold=True,
            font=args.font,
            line_gap=3.4 if "\n" in wrapped_title else 0.0,
            align=str(preset["title_align"]),
            name="TitleText",
        )
        if preset["accent_line"] is not None:
            _add_line(aprx, lyt, preset["accent_line"], accent_rgba, width=1.4, name="AccentRule")
        if preset["title_divider"] is not None:
            _add_line(aprx, lyt, preset["title_divider"], (212, 208, 198, 90.0), width=0.5, name="TitleDivider")
        if preset["footer_divider"] is not None:
            _add_line(aprx, lyt, preset["footer_divider"], (212, 208, 198, 90.0), width=0.5, name="FooterDivider")

        # 5. 零 AI 味同行图例（复用 clean_legend，支持学术多栏与重开不复活）
        rename_map = None
        if args.legend_rename_json:
            rename_map = json.loads(Path(args.legend_rename_json).read_text(encoding="utf-8"))
        eff_cols = args.legend_columns if args.legend_columns > 0 else int(preset["legend_columns"])
        leg_res = clean_legend.polish_legend_on_layout(
            aprx,
            lyt,
            mf,
            name="MapLegend",
            box_mm=preset["legend_box"],
            title=args.legend_title,
            include_layers=[x.strip() for x in args.legend_include.split(",") if x.strip()] or None,
            exclude_layers=[x.strip() for x in args.legend_exclude.split(",") if x.strip()] or None,
            order_layers=[x.strip() for x in args.legend_order.split(",") if x.strip()] or None,
            rename_map=rename_map,
            font_family=args.font,
            card_bg=bool(preset["legend_card_bg"]),
            columns=eff_cols,
            max_height_mm=float(preset["legend_max_h"]),
        )

        # 6. 原生整数活比例尺（框内比例尺默认加柔和半透明白衬底防山影干扰）
        sb_xy: tuple[float, float] = preset["scalebar_xy"]  # type: ignore[assignment]
        want_backdrop = args.scalebar_backdrop or (bool(preset["scalebar_in_frame"]) and not args.no_scalebar_backdrop)
        sb_backdrop_el = None
        sb_backdrop_pad = 12.5 if args.scalebar_lang == "zh" else 9.0
        if want_backdrop:
            # 先按理论条长预估衬底尺寸，稍后按真实 box 精确收口（中文“公里”两字加宽右边距）
            spec_est = setup_scalebar.compute_nice_scalebar(frame_w_mm, float(mf.camera.scale), label_lang=args.scalebar_lang)
            est_w = float(spec_est["expected_bar_mm"]) + sb_backdrop_pad + 2.0
            sb_backdrop_el = _add_rect(
                aprx,
                lyt,
                (sb_xy[0] - 2.5, sb_xy[1] - 1.8, sb_xy[0] + est_w, sb_xy[1] + 8.6),
                fill_rgba=(255, 255, 255, 90.0),
                stroke_rgba=(202, 208, 216, 85.0),
                stroke_w=0.45,
                name="ScaleBarBackdrop",
            )
        sb_res = setup_scalebar.apply_scalebar_to_layout(
            aprx,
            lyt,
            mf,
            name="LiveScaleBar",
            x_mm=sb_xy[0],
            y_mm=sb_xy[1],
            style_kind=args.scalebar_style,
            label_lang=args.scalebar_lang,
            font_family=args.font,
        )
        if sb_backdrop_el is not None:
            bx, by, bw, bh = sb_res["box_mm"]
            sb_backdrop_el.elementPositionX = bx - 2.5
            sb_backdrop_el.elementPositionY = by - 1.6
            sb_backdrop_el.elementWidth = bw + sb_backdrop_pad
            sb_backdrop_el.elementHeight = max(bh + 3.2, 8.6)

        # 7. 底部克制元信息落款（杂志预设默认展示并按卡片宽度自动折行防冲出，学术预设仅在显式传 --meta 时添加）
        scale_int = int(round(float(mf.camera.scale)))
        sr_name = getattr(m.spatialReference, "name", "") or "未声明"
        if preset["meta_xy"] is not None:
            default_meta = f"比例尺  1 : {scale_int:,}\n坐标系  {sr_name}"
            meta_raw = args.meta.replace("\\n", "\n").strip() if args.meta.strip() else default_meta
            if preset["card_box"] is not None:
                avail_meta_w = float(preset["card_box"][2]) - float(preset["meta_xy"][0]) - 4.0
                meta_text = wrap_meta_text(meta_raw, avail_meta_w, font_size_pt=6.8)
            else:
                meta_text = meta_raw
            _add_text(
                aprx,
                lyt,
                preset["meta_xy"],
                meta_text,
                6.8,
                (104, 110, 118, 100.0),
                bold=False,
                font=args.font,
                line_gap=1.9,
                name="MetaText",
            )
        elif args.meta.strip():
            avail_meta_w = float(map_box[2]) - float(map_box[0])
            meta_text = wrap_meta_text(args.meta, avail_meta_w, font_size_pt=6.8)
            _add_text(
                aprx,
                lyt,
                (map_box[0], 7.5),
                meta_text,
                6.8,
                (104, 110, 118, 100.0),
                bold=False,
                font=args.font,
                line_gap=1.8,
                name="MetaText",
            )

        aprx.save()

        draft_out = None
        if args.export_draft:
            dp = Path(args.export_draft).expanduser().resolve()
            dp.parent.mkdir(parents=True, exist_ok=True)
            fmt = arcpy.mp.CreateExportFormat("PNG", str(dp))
            fmt.resolution = 120
            lyt.export(fmt)
            draft_out = str(dp)

        print(
            json.dumps(
                {
                    "project": str(proj_path),
                    "layout": lyt.name,
                    "preset": args.preset,
                    "style_family": preset["style_family"],
                    "legend_pos": preset["legend_pos"],
                    "page_mm": [preset["page_w"], preset["page_h"]],
                    "map_scale": scale_int,
                    "work_gdb": str(used_work_gdb) if used_work_gdb else None,
                    "north_corner": north_corner_chosen,
                    "north_hits": north_hits,
                    "graticule": grat_res,
                    "legend": leg_res,
                    "scalebar": sb_res,
                    "draft_png": draft_out,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    finally:
        del aprx


if __name__ == "__main__":
    sys.exit(main())
