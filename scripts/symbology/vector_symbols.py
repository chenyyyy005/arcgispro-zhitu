#!/usr/bin/env python3
"""统一矢量符号化、声明式图层排序与跨坐标系自动投影脚手架（ArcGIS Pro 3.x CIM V3）。

解决弱模型手写大段 CIM 时的四类高频坑：
1. 面要素只描边误赋 CIMLineSymbol 退化成灰面 -> 严格构造只含 CIMSolidStroke 的 CIMPolygonSymbol；
2. 双层套线道路/铁路 index 0 写反只见外描边 -> 严格按 [顶层主色/白虚线, 底层外描边] 排栈；
3. 多个面要素叠加栅格时默认不透明盖死底图 -> 支持显式 fill_alpha（如 12–30%）与清晰描边；
4. 跨坐标系图层与模板 Blank.gdb 污染 -> 检测到安全隐患自动建项目内 work.gdb 并按需 Project。
"""

from __future__ import annotations

import argparse
import hashlib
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

HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
VALID_KINDS = ("auto", "polygon", "line", "point")
VALID_SHAPES = ("circle", "square", "triangle", "inv_triangle", "diamond", "star")
UNSAFE_GDB_MARKERS = (
    "arctoolbox",
    "routingservices",
    "blank.gdb",
    "program files\\arcgis",
    "program files/arcgis",
    "\\resources\\arctoolbox",
    "/resources/arctoolbox",
)


def parse_hex_color(value: str) -> tuple[int, int, int]:
    """解析 #RRGGBB 或 RRGGBB 十六进制颜色（纯标准库可单测）。"""
    m = HEX_RE.match((value or "").strip())
    if not m:
        raise ValueError(f"无效十六进制颜色：{value!r}（需为 #RRGGBB）")
    h = m.group(1)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def is_unsafe_default_gdb(gdb_path: str | Path | None) -> bool:
    """判断 GDB 路径是否落入 ArcGIS Pro 安装目录或模板 Blank.gdb 等禁止写入位置。"""
    if not gdb_path:
        return True
    s = str(gdb_path).strip()
    if not s:
        return True
    norm = s.replace("\\", "/").lower()
    for marker in UNSAFE_GDB_MARKERS:
        if marker.replace("\\", "/") in norm:
            return True
    # 检测常见的 Pro 安装目录结构（.../bin/... 或 .../Resources/...）
    if "/resources/" in norm and norm.endswith(".gdb"):
        return True
    return False


def resolve_safe_work_gdb_path(
    project_path: str | Path,
    explicit_gdb: str | Path | None = None,
    aprx_default_gdb: str | Path | None = None,
) -> Path:
    """决定安全的可写工作 GDB 路径：优先 --work-gdb，其次安全的 defaultGeodatabase，否则落到工程同目录 work.gdb。"""
    if explicit_gdb:
        target = Path(explicit_gdb).expanduser().resolve()
        if is_unsafe_default_gdb(target):
            raise ValueError(f"拒绝写入受保护或 Pro 安装目录 GDB：{target}")
        if target.suffix.lower() != ".gdb":
            raise ValueError(f"--work-gdb 必须以 .gdb 结尾：{target}")
        return target

    if aprx_default_gdb and not is_unsafe_default_gdb(aprx_default_gdb):
        cand = Path(aprx_default_gdb).expanduser().resolve()
        if cand.suffix.lower() == ".gdb":
            return cand

    proj = Path(project_path).expanduser().resolve()
    return proj.parent / "work.gdb"


def ensure_safe_work_gdb(aprx, project_path: str | Path, explicit_gdb: str | Path | None = None) -> Path:
    """在 ArcPy 环境中确保工作 GDB 存在且安全，同时把不安全的 defaultGeodatabase 切回工程内 work.gdb。"""
    if arcpy is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")
    cur_default = getattr(aprx, "defaultGeodatabase", None)
    cur_exists = bool(cur_default and arcpy.Exists(str(cur_default)))
    target = resolve_safe_work_gdb_path(
        project_path,
        explicit_gdb=explicit_gdb,
        aprx_default_gdb=cur_default if cur_exists else None,
    )
    if not arcpy.Exists(str(target)):
        target.parent.mkdir(parents=True, exist_ok=True)
        arcpy.management.CreateFileGDB(str(target.parent), target.name)
    if is_unsafe_default_gdb(cur_default) or explicit_gdb:
        try:
            aprx.defaultGeodatabase = str(target)
        except Exception:
            pass
    return target


def safe_gdb_fc_name(name: str, prefix: str = "proj_") -> str:
    """把任意中文/含符号图层名转为合法 FileGDB 要素类名（稳定哈希防重名）。"""
    cleaned = re.sub(r"[^0-9A-Za-z_]", "_", name or "layer").strip("_")
    cleaned = re.sub(r"_+", "_", cleaned)[:32]
    digest = hashlib.sha1((name or "").encode("utf-8")).hexdigest()[:6]
    base = f"{prefix}{cleaned}_{digest}" if cleaned else f"{prefix}{digest}"
    if base[0].isdigit():
        base = "f_" + base
    return base


def _parse_dash(raw) -> list[float] | None:
    if raw is None or raw == "" or raw == []:
        return None
    if isinstance(raw, str):
        vals = [float(x.strip()) for x in raw.split(",") if x.strip()]
    elif isinstance(raw, (list, tuple)):
        vals = [float(x) for x in raw]
    else:
        raise ValueError(f"无效虚线模板：{raw!r}")
    if not vals or any(v <= 0 or math.isnan(v) or math.isinf(v) for v in vals):
        raise ValueError(f"虚线模板必须为正数列表：{raw!r}")
    return vals


def normalize_layer_spec(spec: dict[str, object]) -> dict[str, object]:
    """校验并规范化单条矢量符号规格（纯标准库可单测）。"""
    if not isinstance(spec, dict):
        raise ValueError("图层规格必须为 JSON 对象")
    name = str(spec.get("name") or spec.get("layer") or "").strip()
    if not name:
        raise ValueError("图层规格缺少必需字段 name")

    kind = str(spec.get("kind") or spec.get("geom") or "auto").strip().lower()
    if kind not in VALID_KINDS:
        raise ValueError(f"图层 {name} 的 kind 无效：{kind!r}（可选：{', '.join(VALID_KINDS)}）")

    fill_raw = spec.get("fill")
    fill_rgb = parse_hex_color(str(fill_raw)) if fill_raw else None
    fill_alpha = float(spec.get("fill_alpha", 100.0 if fill_rgb else 0.0))
    if not (0.0 <= fill_alpha <= 100.0):
        raise ValueError(f"图层 {name} 的 fill_alpha 必须在 [0, 100]：{fill_alpha}")

    stroke_raw = spec.get("stroke")
    stroke_rgb = parse_hex_color(str(stroke_raw)) if stroke_raw else None
    stroke_alpha = float(spec.get("stroke_alpha", 100.0))
    if not (0.0 <= stroke_alpha <= 100.0):
        raise ValueError(f"图层 {name} 的 stroke_alpha 必须在 [0, 100]：{stroke_alpha}")
    stroke_width = float(spec.get("stroke_width", 0.9 if stroke_rgb else 0.0))
    if stroke_width < 0:
        raise ValueError(f"图层 {name} 的 stroke_width 不能为负：{stroke_width}")

    casing_raw = spec.get("casing")
    casing_rgb = parse_hex_color(str(casing_raw)) if casing_raw else None
    casing_alpha = float(spec.get("casing_alpha", 95.0))
    if not (0.0 <= casing_alpha <= 100.0):
        raise ValueError(f"图层 {name} 的 casing_alpha 必须在 [0, 100]：{casing_alpha}")
    casing_width = float(spec.get("casing_width", stroke_width + 1.4 if casing_rgb else 0.0))
    if casing_rgb and casing_width <= stroke_width:
        casing_width = stroke_width + 1.0

    shape = str(spec.get("shape") or "circle").strip().lower()
    if shape not in VALID_SHAPES:
        raise ValueError(f"图层 {name} 的 shape 无效：{shape!r}（可选：{', '.join(VALID_SHAPES)}）")
    size = float(spec.get("size", 5.6))
    if size <= 0:
        raise ValueError(f"图层 {name} 的 size 必须大于 0：{size}")

    dash = _parse_dash(spec.get("dash"))
    railway = bool(spec.get("railway", False))
    transparency = float(spec.get("transparency", 0.0))
    if not (0.0 <= transparency <= 100.0):
        raise ValueError(f"图层 {name} 的 transparency 必须在 [0, 100]：{transparency}")

    label = str(spec.get("label") or "").strip() or name
    rename = str(spec.get("rename") or "").strip() or None
    visible = spec.get("visible", None)
    if visible is not None:
        visible = bool(visible)

    return {
        "name": name,
        "rename": rename,
        "kind": kind,
        "fill_rgb": fill_rgb,
        "fill_alpha": fill_alpha,
        "stroke_rgb": stroke_rgb,
        "stroke_alpha": stroke_alpha,
        "stroke_width": stroke_width,
        "casing_rgb": casing_rgb,
        "casing_alpha": casing_alpha,
        "casing_width": casing_width,
        "dash": dash,
        "railway": railway,
        "shape": shape,
        "size": size,
        "label": label,
        "transparency": transparency,
        "visible": visible,
    }


def _c(cls_name: str):
    return cim.CreateCIMObjectFromClassName(cls_name, "V3")


def _rgb(rgb: tuple[int, int, int], alpha: float = 100.0):
    c = _c("CIMRGBColor")
    c.values = [float(rgb[0]), float(rgb[1]), float(rgb[2]), float(alpha)]
    return c


def _stroke(rgb: tuple[int, int, int], width: float, alpha: float = 100.0, dash: list[float] | None = None):
    st = _c("CIMSolidStroke")
    st.enable = True
    st.color = _rgb(rgb, alpha)
    st.width = float(width)
    st.capStyle = "Butt" if dash else "Round"
    st.joinStyle = "Round"
    if dash:
        eff = _c("CIMGeometricEffectDashes")
        eff.dashTemplate = [float(x) for x in dash]
        eff.lineDashEnding = "HalfPattern"
        eff.controlPointEnding = "NoConstraint"
        st.effects = [eff]
    return st


def _fill(rgb: tuple[int, int, int], alpha: float = 100.0):
    fl = _c("CIMSolidFill")
    fl.enable = True
    fl.color = _rgb(rgb, alpha)
    return fl


def _symref(sym):
    ref = _c("CIMSymbolReference")
    ref.symbol = sym
    return ref


def _marker_rings(shape: str) -> list[list[list[float]]]:
    if shape == "star":
        pts = []
        for i in range(10):
            ang = math.radians(90.0 + i * 36.0)
            rad = 5.0 if i % 2 == 0 else 2.2
            pts.append([rad * math.cos(ang), rad * math.sin(ang)])
        pts.append(pts[0])
        return [pts]
    if shape == "diamond":
        return [[[0.0, 4.8], [4.4, 0.0], [0.0, -4.8], [-4.4, 0.0], [0.0, 4.8]]]
    if shape == "square":
        return [[[-4.0, -4.0], [-4.0, 4.0], [4.0, 4.0], [4.0, -4.0], [-4.0, -4.0]]]
    if shape == "triangle":
        return [[[0.0, 4.8], [4.5, -3.6], [-4.5, -3.6], [0.0, 4.8]]]
    if shape == "inv_triangle":
        return [[[0.0, -4.8], [4.5, 3.6], [-4.5, 3.6], [0.0, -4.8]]]
    pts = [[4.4 * math.cos(2.0 * math.pi * i / 24.0), 4.4 * math.sin(2.0 * math.pi * i / 24.0)] for i in range(25)]
    return [pts]


def _build_symbol_ref(norm: dict[str, object], geom_kind: str):
    if geom_kind == "polygon":
        sym = _c("CIMPolygonSymbol")
        layers = []
        # 顶层（index 0）放主描边，次层放可选双层外轮廓（如影像底图白外框或局部放大框黑外框），底层放可选半透填充；面只描边时绝不加 CIMSolidFill
        if norm["stroke_rgb"] is not None and norm["stroke_width"] > 0:
            layers.append(_stroke(norm["stroke_rgb"], norm["stroke_width"], norm["stroke_alpha"], norm["dash"]))
        if norm["casing_rgb"] is not None and norm["casing_width"] > 0:
            layers.append(_stroke(norm["casing_rgb"], norm["casing_width"], norm["casing_alpha"]))
        if norm["fill_rgb"] is not None and norm["fill_alpha"] > 0:
            layers.append(_fill(norm["fill_rgb"], norm["fill_alpha"]))
        if not layers:
            layers.append(_stroke((46, 54, 62), 0.9, 100.0))
        sym.symbolLayers = layers
        return _symref(sym)

    if geom_kind == "line":
        sym = _c("CIMLineSymbol")
        layers = []
        if norm["railway"]:
            # 经典黑白相间铁轨：顶层白短虚线 + 底层炭灰实线（index 0 在最上）
            main_rgb = norm["stroke_rgb"] or (52, 58, 66)
            w = max(float(norm["stroke_width"] or 1.6), 1.4)
            top_st = _stroke((255, 255, 255), max(w - 0.65, 0.7), 100.0, dash=norm["dash"] or [5.0, 5.0])
            top_st.name = "inner_core"
            bot_st = _stroke(main_rgb, w, norm["stroke_alpha"])
            bot_st.name = "outer_casing"
            layers.extend([top_st, bot_st])
        else:
            main_rgb = norm["stroke_rgb"] or norm["fill_rgb"] or (68, 76, 86)
            w = float(norm["stroke_width"] or 1.0)
            # 双层套线严格遵守 index 0 在最顶层：[主色, 底层外描边]
            top_st = _stroke(main_rgb, w, norm["stroke_alpha"], norm["dash"])
            top_st.name = "inner_core"
            layers.append(top_st)
            if norm["casing_rgb"] is not None and norm["casing_width"] > 0:
                bot_st = _stroke(norm["casing_rgb"], norm["casing_width"], norm["casing_alpha"])
                bot_st.name = "outer_casing"
                layers.append(bot_st)
        sym.symbolLayers = layers
        return _symref(sym)

    if geom_kind == "point":
        sym = _c("CIMPointSymbol")
        vm = _c("CIMVectorMarker")
        vm.enable = True
        vm.size = float(norm["size"])
        vm.frame = {"xmin": -5.0, "ymin": -5.0, "xmax": 5.0, "ymax": 5.0}
        mg = _c("CIMMarkerGraphic")
        ps = _c("CIMPolygonSymbol")
        p_layers = []
        stroke_rgb = norm["stroke_rgb"] or (255, 255, 255)
        stroke_w = float(norm["stroke_width"]) if norm["stroke_width"] > 0 else 0.85
        fill_rgb = norm["fill_rgb"] or (46, 54, 64)
        fill_a = float(norm["fill_alpha"]) if norm["fill_rgb"] else 100.0
        p_layers.append(_stroke(stroke_rgb, stroke_w, norm["stroke_alpha"]))
        p_layers.append(_fill(fill_rgb, fill_a))
        ps.symbolLayers = p_layers
        mg.symbol = ps
        mg.geometry = {"rings": _marker_rings(str(norm["shape"]))}
        vm.markerGraphics = [mg]
        sym.symbolLayers = [vm]
        return _symref(sym)

    raise ValueError(f"不支持的矢量几何类型：{geom_kind}")


def _detect_layer_geom(lyr) -> str:
    if getattr(lyr, "isRasterLayer", False):
        raise ValueError(
            f"图层 {lyr.name} 是栅格图层，请使用 scripts/symbology/classify_raster.py 处理栅格渲染，并从 vector_symbols.py 规格中移除该层"
        )
    desc = arcpy.Describe(lyr.dataSource)
    st = str(getattr(desc, "shapeType", "") or "").lower()
    if "polygon" in st:
        return "polygon"
    if "polyline" in st or "line" in st:
        return "line"
    if "point" in st:
        return "point"
    raise ValueError(f"图层 {lyr.name} 不是标准点/线/面矢量（shapeType={st!r}）")


def _maybe_project_layer(lyr, target_sr, work_gdb: Path) -> dict[str, object] | None:
    """若图层坐标系与目标地图不一致，投影副本到安全工作 GDB 并重绑数据源，绝不改源文件。"""
    if target_sr is None or not getattr(target_sr, "name", ""):
        return None
    desc = arcpy.Describe(lyr.dataSource)
    src_sr = getattr(desc, "spatialReference", None)
    if src_sr is None or not getattr(src_sr, "name", ""):
        return None
    src_code = int(getattr(src_sr, "factoryCode", 0) or 0)
    dst_code = int(getattr(target_sr, "factoryCode", 0) or 0)
    if (src_code and dst_code and src_code == dst_code) or (src_sr.name == target_sr.name):
        return None

    out_fc = str(work_gdb / safe_gdb_fc_name(lyr.name, prefix="proj_"))
    arcpy.env.overwriteOutput = True
    arcpy.management.Project(lyr.dataSource, out_fc, target_sr)
    old_conn = lyr.connectionProperties
    new_conn = {
        "connection_info": {"database": str(work_gdb)},
        "dataset": Path(out_fc).name,
        "workspace_factory": "File Geodatabase",
    }
    lyr.updateConnectionProperties(old_conn, new_conn, validate=True)
    return {
        "layer": lyr.name,
        "from_sr": src_sr.name,
        "to_sr": target_sr.name,
        "projected_fc": out_fc,
    }


def apply_vector_specs_to_map(
    aprx,
    m,
    specs: list[dict[str, object]],
    *,
    project_path: Path,
    work_gdb: Path | None = None,
    auto_project: bool = False,
    apply_order: bool = False,
) -> dict[str, object]:
    """批量对地图中的矢量图层应用统一符号、可选跨坐标系投影与声明式排序。"""
    if arcpy is None or cim is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")

    normalized = [normalize_layer_spec(s) for s in specs]
    resolved_gdb = ensure_safe_work_gdb(aprx, project_path, work_gdb) if (auto_project or work_gdb is not None) else None

    styled = []
    projected = []
    ordered_layers = []

    for norm in normalized:
        matches = [l for l in m.listLayers() if not l.isGroupLayer and l.name == norm["name"]]
        if len(matches) != 1:
            raise ValueError(f"图层必须唯一匹配：{norm['name']}（匹配数={len(matches)}）")
        lyr = matches[0]

        if auto_project and resolved_gdb is not None:
            proj_rec = _maybe_project_layer(lyr, m.spatialReference, resolved_gdb)
            if proj_rec:
                projected.append(proj_rec)

        geom_kind = _detect_layer_geom(lyr) if norm["kind"] == "auto" else str(norm["kind"])
        sym_ref = _build_symbol_ref(norm, geom_kind)

        d = lyr.getDefinition("V3")
        rend = _c("CIMSimpleRenderer")
        rend.symbol = sym_ref
        rend.label = str(norm["label"])
        d.renderer = rend
        # 双层套线 / 铁路自动启用符号图层绘制（先统一画全部外描边，再统一画全部主线芯），彻底消除短 OSM 线段接头「红白串珠」感
        if geom_kind == "line" and (norm["railway"] or (norm["casing_rgb"] is not None and norm["casing_width"] > 0)):
            sld = _c("CIMSymbolLayerDrawing")
            sld.useSymbolLayerDrawing = True
            id_top = _c("CIMSymbolLayerIdentifier")
            id_top.symbolLayerName = "inner_core"
            id_bot = _c("CIMSymbolLayerIdentifier")
            id_bot.symbolLayerName = "outer_casing"
            sld.symbolLayers = [id_top, id_bot]
            d.symbolLayerDrawing = sld
        elif hasattr(d, "symbolLayerDrawing") and getattr(d, "symbolLayerDrawing", None) is not None:
            d.symbolLayerDrawing.useSymbolLayerDrawing = False
        if norm["transparency"] > 0:
            d.transparency = float(norm["transparency"])
        lyr.setDefinition(d)

        if norm["visible"] is not None:
            lyr.visible = bool(norm["visible"])
        if norm["rename"]:
            lyr.name = str(norm["rename"])

        # 读回确认渲染器类型与标签
        rb = lyr.getDefinition("V3")
        rb_rend = getattr(rb, "renderer", None)
        styled.append(
            {
                "layer": lyr.name,
                "geom": geom_kind,
                "renderer": type(rb_rend).__name__ if rb_rend is not None else "None",
                "label": getattr(rb_rend, "label", ""),
                "symbol_layers": len(getattr(getattr(getattr(rb_rend, "symbol", None), "symbol", None), "symbolLayers", []) or []),
            }
        )
        ordered_layers.append(lyr)

    if apply_order and len(ordered_layers) >= 2:
        # 把列表第 0 个图层放到最顶层，其余按顺序依次排在其后
        top_ref = m.listLayers()[0]
        if top_ref != ordered_layers[0]:
            m.moveLayer(top_ref, ordered_layers[0], "BEFORE")
        for prev_lyr, curr_lyr in zip(ordered_layers, ordered_layers[1:]):
            if prev_lyr != curr_lyr:
                m.moveLayer(prev_lyr, curr_lyr, "AFTER")

    return {
        "map": m.name,
        "work_gdb": str(resolved_gdb) if resolved_gdb else None,
        "styled_count": len(styled),
        "styled": styled,
        "projected": projected,
        "order_applied": bool(apply_order),
        "final_layer_order": [l.name for l in m.listLayers()],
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
    parser.add_argument("--spec-json", default=None, help="批量规格 JSON 路径（数组或 {\"layers\": [...]}）")
    parser.add_argument("--layer", default=None, help="单层模式：目标图层名")
    parser.add_argument("--kind", choices=VALID_KINDS, default="auto", help="几何类型（默认自动识别）")
    parser.add_argument("--fill", default=None, help="填充十六进制颜色（如 #C44536）")
    parser.add_argument("--fill-alpha", type=float, default=None, help="填充不透明度 0–100（面叠加栅格建议 12–32）")
    parser.add_argument("--stroke", default=None, help="描边或线主色十六进制颜色")
    parser.add_argument("--stroke-alpha", type=float, default=100.0, help="描边不透明度 0–100")
    parser.add_argument("--stroke-width", type=float, default=None, help="描边或线宽 pt")
    parser.add_argument("--casing", default=None, help="线或面双层外描边颜色（自动排在主描边下方，适配影像底图或放大框）")
    parser.add_argument("--casing-width", type=float, default=None, help="外描边线宽 pt（须大于主描边宽）")
    parser.add_argument("--casing-alpha", type=float, default=95.0, help="外描边不透明度 0–100（默认 95）")
    parser.add_argument("--dash", default=None, help="虚线模板（逗号分隔 pt，如 5,3）")
    parser.add_argument("--railway", action="store_true", help="经典黑白相间铁路套线")
    parser.add_argument("--shape", choices=VALID_SHAPES, default="circle", help="点标记几何形状")
    parser.add_argument("--size", type=float, default=5.6, help="点标记大小 pt")
    parser.add_argument("--transparency", type=float, default=0.0, help="图层整体透明度 0–100（如密集居民点 30–45）")
    parser.add_argument("--label", default=None, help="写入 CIMSimpleRenderer.label 的中文图例名")
    parser.add_argument("--rename", default=None, help="可选：同步重命名图层")
    parser.add_argument("--work-gdb", default=None, help="可选：绑定或创建安全工作 GDB（即使未启用 --auto-project 也会确保创建并切回）")
    parser.add_argument("--auto-project", action="store_true", help="坐标系与主图不一致时自动投影到工作 GDB")
    parser.add_argument("--apply-order", action="store_true", help="按 --spec-json 顺序从上到下重排图层")
    args = parser.parse_args(argv)

    if bool(args.spec_json) == bool(args.layer):
        parser.error("必须二选一指定 --spec-json（批量模式）或 --layer（单层模式）")

    if args.spec_json:
        raw = json.loads(Path(args.spec_json).read_text(encoding="utf-8"))
        specs = raw["layers"] if isinstance(raw, dict) and "layers" in raw else raw
        if not isinstance(specs, list) or not specs:
            parser.error("--spec-json 必须是非空数组或含非空 layers 列表的对象")
    else:
        one: dict[str, object] = {
            "name": args.layer,
            "kind": args.kind,
            "fill": args.fill,
            "stroke": args.stroke,
            "stroke_alpha": args.stroke_alpha,
            "casing": args.casing,
            "casing_alpha": args.casing_alpha,
            "dash": args.dash,
            "railway": args.railway,
            "shape": args.shape,
            "size": args.size,
            "transparency": args.transparency,
            "label": args.label,
            "rename": args.rename,
        }
        if args.fill_alpha is not None:
            one["fill_alpha"] = args.fill_alpha
        if args.stroke_width is not None:
            one["stroke_width"] = args.stroke_width
        if args.casing_width is not None:
            one["casing_width"] = args.casing_width
        specs = [one]

    if arcpy is None:
        raise RuntimeError("必须使用 ArcGIS Pro 内置 ArcPy Python 运行此脚本")

    proj_path = Path(args.project).expanduser().resolve(strict=True)
    aprx = arcpy.mp.ArcGISProject(str(proj_path))
    try:
        maps = [m for m in aprx.listMaps() if m.name == args.map]
        if len(maps) != 1:
            raise ValueError(f"地图必须唯一：{args.map}；现有：{[m.name for m in aprx.listMaps()]}")
        res = apply_vector_specs_to_map(
            aprx,
            maps[0],
            specs,
            project_path=proj_path,
            work_gdb=Path(args.work_gdb) if args.work_gdb else None,
            auto_project=args.auto_project,
            apply_order=args.apply_order,
        )
        aprx.save()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    finally:
        del aprx


if __name__ == "__main__":
    sys.exit(main())
