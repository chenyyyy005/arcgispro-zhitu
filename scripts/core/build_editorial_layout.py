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
        "legend_box": (207.0, 50.0, 277.0, 159.0),
        "legend_max_h": 106.0,
        "legend_columns": 1,
        "legend_card_bg": False,
        "footer_divider": (207.0, 46.5, 277.0, 46.5),
        "scalebar_xy": (207.0, 32.0),
        "scalebar_in_frame": False,
        "meta_xy": (207.0, 25.5),
        "default_graticule": "none",
    },
    "a4_portrait": {
        "style_family": "editorial",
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
        "legend_columns": 1,
        "legend_card_bg": False,
        "footer_divider": None,
        "scalebar_xy": (136.0, 46.0),
        "scalebar_in_frame": False,
        "meta_xy": (136.0, 34.0),
        "default_graticule": "none",
    },
    "journal_a4_landscape": {
        "style_family": "journal",
        "page_w": 297.0,
        "page_h": 205.0,
        "page_bg": None,
        "map_bg": (255, 255, 255, 100.0),
        "map_box": (16.0, 17.0, 212.0, 174.0),
        "card_box": None,
        "north_box": (196.0, 155.0, 206.0, 169.5),
        "title_align": "center",
        "kicker_xy": None,
        "title_xy": (148.5, 193.5),
        "title_size": 14.5,
        "title_max_chars": 28,
        "accent_line": None,
        "title_divider": None,
        "legend_box": (224.0, 22.0, 288.0, 174.0),
        "legend_max_h": 148.0,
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


def wrap_title(title: str, max_chars_per_line: int = 10) -> str:
    """若单行标题超过安全字数，优先在标点、连接词或破折号处自然折成两行（避免劈开词组）。"""
    text = (title or "").strip()
    if "\n" in text or len(text) <= max_chars_per_line:
        return text
    strong_seps = ("、", "，", "：", " ", "·", "—", "–", "-")
    soft_seps = ("与", "及", "和", "的")
    low_bound = max(3, max_chars_per_line - 5)
    high_bound = min(max_chars_per_line, len(text) - 1)
    for idx in range(high_bound, low_bound, -1):
        if text[idx - 1] in strong_seps:
            return text[:idx].rstrip() + "\n" + text[idx:].lstrip()
    for idx in range(high_bound, low_bound, -1):
        if text[idx - 1] in soft_seps:
            return text[:idx].rstrip() + "\n" + text[idx:].lstrip()
    for idx in range(max_chars_per_line + 1, min(max_chars_per_line + 3, len(text))):
        if text[idx - 1] in strong_seps:
            return text[:idx].rstrip() + "\n" + text[idx:].lstrip()
    split_at = min(max_chars_per_line, (len(text) + 1) // 2)
    return text[:split_at] + "\n" + text[split_at:]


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


def _ensure_outer_mask(aprx, m, focus_lyr, work_gdb: Path, mask_alpha: float = 70.0) -> tuple[str, str]:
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
    r_mask.symbol = _poly_sym([_fill(248, 246, 240, mask_alpha)])
    r_mask.label = "区外淡化蒙版"
    d_mask.renderer = r_mask
    mask_lyr.setDefinition(d_mask)

    bnd_lyr = m.addDataFromPath(boundary_fc)
    bnd_lyr.name = "研究区外轮廓"
    d_bnd = bnd_lyr.getDefinition("V3")
    r_bnd = _c("CIMSimpleRenderer")
    r_bnd.symbol = _poly_sym([_stroke(46, 54, 62, 1.35, 95.0), _stroke(250, 248, 242, 2.5, 55.0)])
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
    parser.add_argument("--title", required=True, help="地图主标题")
    parser.add_argument("--kicker", default="", help="可选：眉标小字（杂志风预设生效）")
    parser.add_argument("--accent-color", default="#924E30", help="可选：杂志风眉标与装饰线强调色（默认 #924E30；同系列多图可按专题切换）")
    parser.add_argument("--meta", default="", help="可选：底部落款（多行用 \\n 分隔）")
    parser.add_argument("--focus-layer", default=None, help="可选：用于居中定焦和自动算比例尺的主体图层")
    parser.add_argument("--scale", default="auto", help="地图比例尺：整数（如 450000）或 auto（默认自动算整齐整数）")
    parser.add_argument("--margin-ratio", type=float, default=0.04, help="auto 比例尺每侧留白比例（默认 0.04，范围 0.0–0.35）")
    parser.add_argument("--outer-mask", action="store_true", help="按 --focus-layer 在安全工作 GDB 生成研究区外柔雾逆掩膜")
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
    parser.add_argument("--font", default="Microsoft YaHei", help="主字体（默认 Microsoft YaHei）")
    parser.add_argument("--export-draft", default=None, help="可选：构建后直接导出 120 dpi 草图 PNG 路径")
    args = parser.parse_args(argv)

    if arcpy is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")

    preset = LAYOUT_PRESETS[args.preset]
    proj_path = Path(args.project).expanduser().resolve(strict=True)
    aprx = arcpy.mp.ArcGISProject(str(proj_path))
    try:
        maps = [m for m in aprx.listMaps() if m.name == args.map]
        if len(maps) != 1:
            raise ValueError(f"地图必须唯一：{args.map}；现有：{[m.name for m in aprx.listMaps()]}")
        m = maps[0]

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
            _ensure_outer_mask(aprx, m, focus_lyr, used_work_gdb)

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

        # 3. 柔和深炭灰指北针（自动排查并消除 CIMCharacterMarker 重影）
        na_styles = aprx.listStyleItems("ArcGIS 2D", "NORTH_ARROW")
        if na_styles:
            na_chosen = next((s for s in na_styles if any(k in s.name for k in ("北 1", "North 1", "1"))), na_styles[0])
            na_el = lyt.createMapSurroundElement(_rect_geom(preset["north_box"]), "NORTH_ARROW", mf, na_chosen, "NorthArrow")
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

        # 7. 底部克制元信息落款（杂志预设默认展示，学术预设仅在用户显式传 --meta 时添加）
        scale_int = int(round(float(mf.camera.scale)))
        sr_name = getattr(m.spatialReference, "name", "") or "未声明"
        if preset["meta_xy"] is not None:
            default_meta = f"比例尺  1 : {scale_int:,}\n坐标系  {sr_name}"
            meta_text = args.meta.replace("\\n", "\n").strip() if args.meta.strip() else default_meta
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
            _add_text(
                aprx,
                lyt,
                (map_box[0], 7.5),
                args.meta.replace("\\n", "\n").strip(),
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
                    "map_scale": scale_int,
                    "work_gdb": str(used_work_gdb) if used_work_gdb else None,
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
