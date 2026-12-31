#!/usr/bin/env python3
"""制图高频前处理三合一脚手架：CSV 空间化与投影拆层、密集要素按 SQL 提纯、DEM 投影与山体阴影生成。

所有输出强制落入项目内安全工作 GDB（拒绝污染源数据目录或 Pro 安装目录 Blank.gdb），返回精确要素计数与统计 JSON。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

_CORE_DIR = Path(__file__).resolve().parent
_SYMB_DIR = _CORE_DIR.parent / "symbology"
for _p in (str(_CORE_DIR), str(_SYMB_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import vector_symbols  # noqa: E402

try:
    import arcpy
except ImportError:
    arcpy = None

X_FIELD_CANDIDATES = ("lon", "lng", "long", "longitude", "x", "经度", "coord_x", "point_x")
Y_FIELD_CANDIDATES = ("lat", "latitude", "y", "纬度", "coord_y", "point_y")


def detect_xy_fields(headers: list[str], x_field: str | None = None, y_field: str | None = None) -> tuple[str, str]:
    """根据表头自动识别经纬度/XY 字段名（纯标准库可单测）。"""
    clean_headers = [h.strip() for h in headers if h and h.strip()]
    if not clean_headers:
        raise ValueError("CSV 表头为空")
    lookup = {h.lower(): h for h in clean_headers}

    if x_field:
        if x_field in clean_headers:
            xf = x_field
        elif x_field.lower() in lookup:
            xf = lookup[x_field.lower()]
        else:
            raise ValueError(f"CSV 中未找到 X 字段：{x_field!r}；现有字段：{clean_headers}")
    else:
        xf = next((lookup[c] for c in X_FIELD_CANDIDATES if c in lookup), "")
        if not xf:
            raise ValueError(f"无法自动识别经度/X 字段，请显式传 --x-field；现有字段：{clean_headers}")

    if y_field:
        if y_field in clean_headers:
            yf = y_field
        elif y_field.lower() in lookup:
            yf = lookup[y_field.lower()]
        else:
            raise ValueError(f"CSV 中未找到 Y 字段：{y_field!r}；现有字段：{clean_headers}")
    else:
        yf = next((lookup[c] for c in Y_FIELD_CANDIDATES if c in lookup), "")
        if not yf:
            raise ValueError(f"无法自动识别纬度/Y 字段，请显式传 --y-field；现有字段：{clean_headers}")

    if xf == yf:
        raise ValueError(f"X 与 Y 字段不能相同：{xf!r}")
    return (xf, yf)


def parse_extract_rules(raw_rules: list[str]) -> list[tuple[str, str]]:
    """解析 'out_name:SQL_WHERE' 提纯规则列表（纯标准库可单测）。"""
    if not raw_rules:
        raise ValueError("至少需要一条 --rule（格式：out_name:SQL_WHERE）")
    parsed: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in raw_rules:
        text = (item or "").strip()
        if ":" not in text:
            raise ValueError(f"规则缺少冒号分隔符（应为 out_name:SQL_WHERE）：{item!r}")
        out_name, where = text.split(":", 1)
        out_name = out_name.strip()
        where = where.strip()
        if not out_name or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", out_name):
            raise ValueError(f"输出要素类名须为 ASCII 标识符（字母/下划线开头）：{out_name!r}")
        if not where:
            raise ValueError(f"规则 {out_name} 的 SQL 条件为空")
        if out_name in seen:
            raise ValueError(f"规则输出名重复：{out_name}")
        seen.add(out_name)
        parsed.append((out_name, where))
    return parsed


def _col_letters_to_idx(ref: str) -> int:
    col_str = "".join(ch for ch in ref if ch.isalpha()).upper()
    idx = 0
    for ch in col_str:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def read_table_rows(table_path: str | Path, sheet_index: int = 1) -> list[list[str]]:
    """纯标准库读取 .csv 或 .xlsx 工作表为二维字符串矩阵（正确处理稀疏空单元格，纯标准库可单测）。"""
    p = Path(table_path).expanduser().resolve(strict=True)
    ext = p.suffix.lower()
    if ext == ".csv":
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            return [[cell.strip() for cell in row] for row in csv.reader(f)]
    if ext != ".xlsx":
        raise ValueError(f"暂仅支持 .csv 或 .xlsx 表格：{p.name}")

    with zipfile.ZipFile(p, "r") as zf:
        sst: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root:
                sst.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        sheet_xml_path = f"xl/worksheets/sheet{max(1, int(sheet_index))}.xml"
        if sheet_xml_path not in zf.namelist():
            sheets = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not sheets:
                raise ValueError(f"工作簿中未找到任何工作表：{p.name}")
            sheet_xml_path = sheets[0]
        sheet = ET.fromstring(zf.read(sheet_xml_path))

        rows: list[list[str]] = []
        for r_el in sheet.iter():
            if not r_el.tag.endswith("}row"):
                continue
            row_map: dict[int, str] = {}
            max_c = -1
            for c_el in r_el:
                if not c_el.tag.endswith("}c"):
                    continue
                ref = c_el.attrib.get("r", "")
                cidx = _col_letters_to_idx(ref) if ref else (max_c + 1)
                ctype = c_el.attrib.get("t", "")
                if ctype == "inlineStr":
                    val = "".join(t.text or "" for t in c_el.iter() if t.tag.endswith("}t"))
                else:
                    v_el = next((ch for ch in c_el if ch.tag.endswith("}v")), None)
                    raw_v = v_el.text if v_el is not None and v_el.text is not None else ""
                    val = sst[int(raw_v)] if (ctype == "s" and raw_v.isdigit() and int(raw_v) < len(sst)) else raw_v
                row_map[cidx] = val.strip()
                if cidx > max_c:
                    max_c = cidx
            if max_c >= 0:
                rows.append([row_map.get(i, "") for i in range(max_c + 1)])
        return rows


def parse_od_tiers(raw_tiers: list[str]) -> list[tuple[str, float, float | None]]:
    """解析 OD 流量分档规则：name:min_val 或 name:min_val:max_val（左闭右开，纯标准库可单测）。"""
    if not raw_tiers:
        raise ValueError("至少需要一条 --tier（格式：out_name:min_val 或 out_name:min_val:max_val）")
    out: list[tuple[str, float, float | None]] = []
    seen: set[str] = set()
    for item in raw_tiers:
        parts = [x.strip() for x in (item or "").split(":")]
        if len(parts) not in (2, 3):
            raise ValueError(f"无效 --tier 格式：{item!r}（应为 name:min 或 name:min:max）")
        name = parts[0]
        if not name or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
            raise ValueError(f"OD 分档输出名须为 ASCII 标识符：{name!r}")
        if name in seen:
            raise ValueError(f"OD 分档名重复：{name}")
        seen.add(name)
        lo = float(parts[1])
        hi = float(parts[2]) if len(parts) == 3 and parts[2] != "" else None
        if hi is not None and hi <= lo:
            raise ValueError(f"OD 分档 {name} 上限 {hi} 必须大于下限 {lo}")
        out.append((name, lo, hi))
    return out


def extract_od_matrix_edges(
    rows: list[list[str]],
    *,
    undirected: bool = True,
) -> dict[str, object]:
    """从方阵或含尾部附表的 Excel/CSV 中精准提取首块 N×N 城际 OD 有效边并自动忽略附表行（纯标准库可单测）。"""
    if len(rows) < 2:
        raise ValueError("OD 矩阵行数不足")
    header = rows[0]
    col_nodes: list[tuple[int, str]] = []
    for cidx in range(1, len(header)):
        nm = header[cidx].strip()
        if not nm:
            break
        col_nodes.append((cidx, nm))
    if len(col_nodes) < 2:
        raise ValueError("OD 矩阵首行未能识别至少 2 个节点列名")
    node_set = {nm for _, nm in col_nodes}

    pair_vals: dict[tuple[str, str], float] = {}
    matched_rows = 0
    ignored_extra_rows = 0
    for r in rows[1:]:
        row_node = r[0].strip() if r else ""
        if not row_node or row_node not in node_set:
            if any(cell.strip() for cell in r):
                ignored_extra_rows += 1
            # 遇到不在表头节点集内的附表块后即停止扫描，避免把下半张“相对量/新闻数目”表混入
            if matched_rows >= 2:
                ignored_extra_rows += max(0, len(rows) - 1 - matched_rows - ignored_extra_rows)
                break
            continue
        matched_rows += 1
        for cidx, col_node in col_nodes:
            if col_node == row_node or cidx >= len(r):
                continue
            cell = r[cidx].strip()
            if not cell:
                continue
            try:
                val = float(cell)
            except ValueError:
                continue
            if val <= 0:
                continue
            key = tuple(sorted((row_node, col_node))) if undirected else (row_node, col_node)
            if key not in pair_vals or val > pair_vals[key]:
                pair_vals[key] = val

    edges = sorted(((a, b, v) for (a, b), v in pair_vals.items()), key=lambda x: (-x[2], x[0], x[1]))
    return {
        "nodes": [nm for _, nm in col_nodes],
        "matched_matrix_rows": matched_rows,
        "ignored_extra_rows": ignored_extra_rows,
        "total_nonzero_edges": len(edges),
        "edges": edges,
    }


def _ensure_gdb(work_gdb: Path) -> Path:
    gdb = work_gdb.expanduser().resolve()
    if vector_symbols.is_unsafe_default_gdb(gdb):
        raise ValueError(f"拒绝写入受保护或 Pro 安装目录 GDB：{gdb}")
    if gdb.suffix.lower() != ".gdb":
        raise ValueError(f"--work-gdb 必须以 .gdb 结尾：{gdb}")
    if not arcpy.Exists(str(gdb)):
        gdb.parent.mkdir(parents=True, exist_ok=True)
        arcpy.management.CreateFileGDB(str(gdb.parent), gdb.name)
    return gdb


def _resolve_spatial_ref(spec: str | None):
    if not spec or not spec.strip():
        return None
    tok = spec.strip()
    if tok.isdigit():
        return arcpy.SpatialReference(int(tok))
    p = Path(tok).expanduser()
    if p.exists() or arcpy.Exists(tok):
        sr = getattr(arcpy.Describe(str(p if p.exists() else tok)), "spatialReference", None)
        if sr is None or not getattr(sr, "name", ""):
            raise ValueError(f"参考数据缺少有效坐标系：{tok}")
        return sr
    return arcpy.SpatialReference(tok)


def _same_sr(sr1, sr2) -> bool:
    if sr1 is None or sr2 is None:
        return True
    c1 = int(getattr(sr1, "factoryCode", 0) or 0)
    c2 = int(getattr(sr2, "factoryCode", 0) or 0)
    return (c1 > 0 and c1 == c2) or (getattr(sr1, "name", "") == getattr(sr2, "name", ""))


def cmd_csv_points(args) -> dict[str, object]:
    csv_path = Path(args.csv).expanduser().resolve(strict=True)
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        headers = next(reader, [])
        source_rows = sum(1 for row in reader if any(cell.strip() for cell in row))
    x_field, y_field = detect_xy_fields(headers, args.x_field, args.y_field)

    if arcpy is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")
    gdb = _ensure_gdb(Path(args.work_gdb))
    arcpy.env.overwriteOutput = True

    in_sr = arcpy.SpatialReference(int(args.in_epsg))
    target_sr = _resolve_spatial_ref(args.target_sr)
    raw_fc = str(gdb / f"{args.out_name}_raw") if target_sr is not None else str(gdb / args.out_name)

    # 关键：z_field 必须传 None（传空字符串 "" 会触发 ERROR 000840 字段无效）
    arcpy.management.XYTableToPoint(str(csv_path), raw_fc, x_field, y_field, None, in_sr)

    final_fc = str(gdb / args.out_name)
    projected = False
    if target_sr is not None and not _same_sr(in_sr, target_sr):
        arcpy.management.Project(raw_fc, final_fc, target_sr)
        arcpy.management.Delete(raw_fc)
        projected = True
    elif raw_fc != final_fc:
        arcpy.management.Rename(raw_fc, final_fc)

    total_count = int(arcpy.management.GetCount(final_fc)[0])
    splits: list[dict[str, object]] = []
    if args.rule:
        for sub_name, where in parse_extract_rules(args.rule):
            sub_fc = str(gdb / sub_name)
            arcpy.analysis.Select(final_fc, sub_fc, where)
            splits.append({"name": sub_name, "where": where, "fc": sub_fc, "count": int(arcpy.management.GetCount(sub_fc)[0])})

    return {
        "command": "csv-points",
        "csv": str(csv_path),
        "source_rows": source_rows,
        "xy_fields": [x_field, y_field],
        "out_fc": final_fc,
        "count": total_count,
        "projected": projected,
        "target_sr": getattr(target_sr, "name", None) if target_sr else in_sr.name,
        "splits": splits,
    }


def cmd_extract(args) -> dict[str, object]:
    rules = parse_extract_rules(args.rule)
    if arcpy is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")
    gdb = _ensure_gdb(Path(args.work_gdb))
    arcpy.env.overwriteOutput = True

    in_fc = str(Path(args.in_fc).expanduser().resolve()) if Path(args.in_fc).exists() else args.in_fc
    src_desc = arcpy.Describe(in_fc)
    src_sr = getattr(src_desc, "spatialReference", None)
    target_sr = _resolve_spatial_ref(args.target_sr)
    source_count = int(arcpy.management.GetCount(in_fc)[0])

    outputs: list[dict[str, object]] = []
    for out_name, where in rules:
        dst_fc = str(gdb / out_name)
        if target_sr is not None and not _same_sr(src_sr, target_sr):
            tmp_fc = str(gdb / f"{out_name}_tmp_sel")
            arcpy.analysis.Select(in_fc, tmp_fc, where)
            arcpy.management.Project(tmp_fc, dst_fc, target_sr)
            arcpy.management.Delete(tmp_fc)
            proj_flag = True
        else:
            arcpy.analysis.Select(in_fc, dst_fc, where)
            proj_flag = False
        outputs.append(
            {
                "name": out_name,
                "where": where,
                "fc": dst_fc,
                "count": int(arcpy.management.GetCount(dst_fc)[0]),
                "projected": proj_flag,
            }
        )

    return {
        "command": "extract",
        "in_fc": in_fc,
        "source_count": source_count,
        "work_gdb": str(gdb),
        "outputs": outputs,
    }


def cmd_hillshade(args) -> dict[str, object]:
    if arcpy is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")
    gdb = _ensure_gdb(Path(args.work_gdb))
    arcpy.env.overwriteOutput = True
    arcpy.CheckOutExtension("Spatial")

    dem_src = str(Path(args.dem).expanduser().resolve()) if Path(args.dem).exists() else args.dem
    src_desc = arcpy.Describe(dem_src)
    src_sr = getattr(src_desc, "spatialReference", None)
    target_sr = _resolve_spatial_ref(args.target_sr)

    dem_out = str(gdb / f"{args.out_prefix}_proj")
    projected = False
    if target_sr is not None and not _same_sr(src_sr, target_sr):
        cell_arg = str(args.cell_size) if args.cell_size and args.cell_size > 0 else "#"
        arcpy.management.ProjectRaster(dem_src, dem_out, target_sr, "BILINEAR", cell_arg)
        dem_use = dem_out
        projected = True
    else:
        dem_use = dem_src

    hs_out = str(gdb / f"{args.out_prefix}_hillshade")
    hs = arcpy.sa.Hillshade(dem_use, azimuth=float(args.azimuth), altitude=float(args.altitude), model_shadows="NO_SHADOWS", z_factor=float(args.z_factor))
    hs.save(hs_out)

    r_raw = arcpy.Raster(dem_src)
    r_use = arcpy.Raster(dem_use)
    return {
        "command": "hillshade",
        "source_dem": dem_src,
        "dem_out": dem_use,
        "hillshade_out": hs_out,
        "projected": projected,
        "raw_min": round(float(r_raw.minimum), 4),
        "raw_max": round(float(r_raw.maximum), 4),
        "use_min": round(float(r_use.minimum), 4),
        "use_max": round(float(r_use.maximum), 4),
        "target_sr": getattr(target_sr, "name", None) if target_sr else getattr(src_sr, "name", None),
    }


def cmd_table_join(args) -> dict[str, object]:
    rows = read_table_rows(args.table, sheet_index=args.sheet)
    if len(rows) < 2:
        raise ValueError("属性表至少需要表头和 1 行数据")
    header = [h.strip() for h in rows[0]]
    if args.table_key not in header:
        raise ValueError(f"属性表缺少关联键列 {args.table_key!r}；现有：{header}")
    if args.value_field not in header:
        raise ValueError(f"属性表缺少数值列 {args.value_field!r}；现有：{header}")
    k_idx = header.index(args.table_key)
    v_idx = header.index(args.value_field)

    mapping: dict[str, object] = {}
    for r in rows[1:]:
        if k_idx >= len(r) or v_idx >= len(r):
            continue
        k = r[k_idx].strip()
        raw_v = r[v_idx].strip()
        if not k or raw_v == "":
            continue
        if args.field_type == "LONG":
            mapping[k] = int(round(float(raw_v)))
        elif args.field_type == "DOUBLE":
            mapping[k] = float(raw_v)
        else:
            mapping[k] = raw_v

    if arcpy is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")
    gdb = _ensure_gdb(Path(args.work_gdb))
    arcpy.env.overwriteOutput = True

    in_fc = str(Path(args.in_fc).expanduser().resolve()) if Path(args.in_fc).exists() else args.in_fc
    src_sr = getattr(arcpy.Describe(in_fc), "spatialReference", None)
    target_sr = _resolve_spatial_ref(args.target_sr)
    out_fc = str(gdb / args.out_name)

    projected = False
    if target_sr is not None and not _same_sr(src_sr, target_sr):
        arcpy.management.Project(in_fc, out_fc, target_sr)
        projected = True
    else:
        arcpy.management.CopyFeatures(in_fc, out_fc)

    existing_fields = {f.name for f in arcpy.ListFields(out_fc)}
    if args.out_field in existing_fields:
        arcpy.management.DeleteField(out_fc, args.out_field)
    arcpy.management.AddField(out_fc, args.out_field, args.field_type)

    total = 0
    matched = 0
    missing_keys: list[str] = []
    numeric_pairs: list[tuple[str, float]] = []
    with arcpy.da.UpdateCursor(out_fc, [args.fc_key, args.out_field]) as cur:
        for row in cur:
            total += 1
            key = str(row[0] or "").strip()
            if key in mapping:
                row[1] = mapping[key]
                matched += 1
                if args.field_type in ("LONG", "DOUBLE"):
                    numeric_pairs.append((key, float(mapping[key])))
            else:
                row[1] = None
                missing_keys.append(key)
            cur.updateRow(row)

    res: dict[str, object] = {
        "command": "table-join",
        "out_fc": out_fc,
        "out_field": args.out_field,
        "projected": projected,
        "total_features": total,
        "matched": matched,
        "missing_keys": missing_keys,
    }
    if numeric_pairs:
        numeric_pairs.sort(key=lambda x: -x[1])
        res["min"] = min(v for _, v in numeric_pairs)
        res["max"] = max(v for _, v in numeric_pairs)
        res["top3"] = [[k, v] for k, v in numeric_pairs[:3]]
    return res


def cmd_od_lines(args) -> dict[str, object]:
    rows = read_table_rows(args.matrix, sheet_index=args.sheet)
    tiers = parse_od_tiers(args.tier)
    parsed = extract_od_matrix_edges(rows, undirected=not args.directed)

    if arcpy is None:
        raise RuntimeError("必须在 ArcGIS Pro 内置 ArcPy Python 环境中运行")
    gdb = _ensure_gdb(Path(args.work_gdb))
    arcpy.env.overwriteOutput = True

    nodes_src = str(Path(args.nodes_fc).expanduser().resolve()) if Path(args.nodes_fc).exists() else args.nodes_fc
    src_sr = getattr(arcpy.Describe(nodes_src), "spatialReference", None)
    target_sr = _resolve_spatial_ref(args.target_sr)
    if target_sr is not None and not _same_sr(src_sr, target_sr):
        nodes_proj = str(gdb / f"{args.nodes_out_name}")
        arcpy.management.Project(nodes_src, nodes_proj, target_sr)
        use_sr = target_sr
    else:
        nodes_proj = nodes_src
        use_sr = src_sr

    coords: dict[str, tuple[float, float]] = {}
    with arcpy.da.SearchCursor(nodes_proj, [args.node_field, "SHAPE@XY"]) as cur:
        for nm, xy in cur:
            if nm and xy:
                coords[str(nm).strip()] = (float(xy[0]), float(xy[1]))

    tier_outputs: list[dict[str, object]] = []
    drawn_keys: set[tuple[str, str]] = set()
    all_edges: list[tuple[str, str, float]] = parsed["edges"]  # type: ignore[assignment]
    for tname, lo, hi in tiers:
        sub_edges = [e for e in all_edges if e[2] >= lo and (hi is None or e[2] < hi)]
        out_fc = str(gdb / tname)
        arcpy.management.CreateFeatureclass(str(gdb), tname, "POLYLINE", spatial_reference=use_sr)
        arcpy.management.AddField(out_fc, "SRC", "TEXT", field_length=40)
        arcpy.management.AddField(out_fc, "DST", "TEXT", field_length=40)
        arcpy.management.AddField(out_fc, "FLOW", "DOUBLE")
        written = 0
        with arcpy.da.InsertCursor(out_fc, ["SHAPE@", "SRC", "DST", "FLOW"]) as cur:
            for a, b, v in sub_edges:
                if a in coords and b in coords:
                    p1 = arcpy.Point(*coords[a])
                    p2 = arcpy.Point(*coords[b])
                    cur.insertRow([arcpy.Polyline(arcpy.Array([p1, p2]), use_sr), a, b, float(v)])
                    written += 1
                    drawn_keys.add((a, b))
        tier_outputs.append(
            {
                "name": tname,
                "fc": out_fc,
                "min": lo,
                "max": hi,
                "count": written,
                "flow_sum": round(sum(e[2] for e in sub_edges), 2),
            }
        )

    weak_edges = [e for e in all_edges if (e[0], e[1]) not in drawn_keys]
    return {
        "command": "od-lines",
        "work_gdb": str(gdb),
        "nodes_count": len(coords),
        "matched_matrix_rows": parsed["matched_matrix_rows"],
        "ignored_extra_rows": parsed["ignored_extra_rows"],
        "total_nonzero_edges": parsed["total_nonzero_edges"],
        "drawn_edges": len(drawn_keys),
        "filtered_weak_edges": len(weak_edges),
        "tiers": tier_outputs,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_csv = sub.add_parser("csv-points", help="CSV 经纬度转点、可选投影与按 SQL 拆多层")
    p_csv.add_argument("--csv", required=True, help="只读 CSV 源文件路径")
    p_csv.add_argument("--work-gdb", required=True, help="项目内安全工作 GDB 路径")
    p_csv.add_argument("--out-name", required=True, help="主输出点要素类名（ASCII 标识符）")
    p_csv.add_argument("--x-field", default=None, help="经度/X 字段名（缺省自动识别 Lon/Longitude/X/经度）")
    p_csv.add_argument("--y-field", default=None, help="纬度/Y 字段名（缺省自动识别 Lat/Latitude/Y/纬度）")
    p_csv.add_argument("--in-epsg", type=int, default=4326, help="CSV 输入坐标系 EPSG（默认 4326）")
    p_csv.add_argument("--target-sr", default=None, help="目标坐标系（EPSG 如 32650 或参考图层路径）")
    p_csv.add_argument("--rule", action="append", default=[], help="可选拆层规则（可重复），格式 out_name:SQL_WHERE")

    p_ext = sub.add_parser("extract", help="按 SQL 从密集矢量图层一次提纯出多个要素类")
    p_ext.add_argument("--in-fc", required=True, help="只读源矢量路径")
    p_ext.add_argument("--work-gdb", required=True, help="项目内安全工作 GDB 路径")
    p_ext.add_argument("--target-sr", default=None, help="可选目标坐标系（EPSG 或参考图层路径）")
    p_ext.add_argument("--rule", action="append", required=True, help="提纯规则（可重复），格式 out_name:SQL_WHERE")

    p_hs = sub.add_parser("hillshade", help="DEM 投影（按需）并生成山体阴影落入工作 GDB")
    p_hs.add_argument("--dem", required=True, help="只读源 DEM 栅格路径")
    p_hs.add_argument("--work-gdb", required=True, help="项目内安全工作 GDB 路径")
    p_hs.add_argument("--out-prefix", default="dem", help="输出要素名前缀（默认 dem）")
    p_hs.add_argument("--target-sr", default=None, help="可选目标投影坐标系（EPSG 或参考图层路径）")
    p_hs.add_argument("--cell-size", type=float, default=0.0, help="可选投影后像元大小（如 30 米，0 表示自动）")
    p_hs.add_argument("--azimuth", type=float, default=315.0, help="方位角（默认 315）")
    p_hs.add_argument("--altitude", type=float, default=45.0, help="高度角（默认 45）")
    p_hs.add_argument("--z-factor", type=float, default=1.0, help="高程缩放系数（默认 1.0）")

    p_join = sub.add_parser("table-join", help="Excel/CSV 属性表按键无损挂接到工作 GDB 要素类并核验匹配率")
    p_join.add_argument("--in-fc", required=True, help="只读源矢量路径")
    p_join.add_argument("--work-gdb", required=True, help="项目内安全工作 GDB 路径")
    p_join.add_argument("--out-name", required=True, help="输出要素类名")
    p_join.add_argument("--table", required=True, help="只读 .xlsx / .csv 属性表路径")
    p_join.add_argument("--sheet", type=int, default=1, help="xlsx 工作表序号（1-based，默认 1）")
    p_join.add_argument("--fc-key", required=True, help="矢量关联键字段名（如 NAME）")
    p_join.add_argument("--table-key", required=True, help="表格关联键列名（如 name）")
    p_join.add_argument("--value-field", required=True, help="表格待挂接数值列名（如 班次总量）")
    p_join.add_argument("--out-field", required=True, help="写入工作 GDB 的新字段名（ASCII，如 BANCI）")
    p_join.add_argument("--field-type", choices=("LONG", "DOUBLE", "TEXT"), default="DOUBLE")
    p_join.add_argument("--target-sr", default=None, help="可选目标投影坐标系（EPSG 如 4548 或参考图层路径）")

    p_od = sub.add_parser("od-lines", help="从城际 OD 矩阵自动识别首块方阵去重并按阈值分档生成 OD 线要素类")
    p_od.add_argument("--matrix", required=True, help="只读 .xlsx / .csv OD 矩阵路径")
    p_od.add_argument("--sheet", type=int, default=1, help="xlsx 工作表序号（1-based，默认 1）")
    p_od.add_argument("--nodes-fc", required=True, help="只读节点点要素路径")
    p_od.add_argument("--node-field", default="NAME", help="节点名称字段（默认 NAME）")
    p_od.add_argument("--nodes-out-name", default="od_nodes_proj", help="投影节点副本名（默认 od_nodes_proj）")
    p_od.add_argument("--work-gdb", required=True, help="项目内安全工作 GDB 路径")
    p_od.add_argument("--target-sr", default=None, help="可选目标投影坐标系（EPSG 如 4548）")
    p_od.add_argument("--directed", action="store_true", help="按有向边保留（默认无向对称去重）")
    p_od.add_argument("--tier", action="append", required=True, help="分档规则（可重复），格式 out_name:min 或 out_name:min:max")

    args = parser.parse_args(argv)
    if args.command == "csv-points":
        res = cmd_csv_points(args)
    elif args.command == "extract":
        res = cmd_extract(args)
    elif args.command == "hillshade":
        res = cmd_hillshade(args)
    elif args.command == "table-join":
        res = cmd_table_join(args)
    else:
        res = cmd_od_lines(args)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
