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

    args = parser.parse_args(argv)
    if args.command == "csv-points":
        res = cmd_csv_points(args)
    elif args.command == "extract":
        res = cmd_extract(args)
    else:
        res = cmd_hillshade(args)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
