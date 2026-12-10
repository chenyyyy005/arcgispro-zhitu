# -*- coding: utf-8 -*-
"""relief_dem.py — 区位图3 DEM 地形底图合成（村域×zoom 窗口，ArcPy Python）。

移植自 study-area-map skill 的 relief_compose.py（其合成数学移植自 R 版
study-area-map.skill, MIT, relief_rgb()）：先按高程分箱上色——分级边界由这份
DEM 自身 2-98 分位推整数级差，不沿用别处边界；再乘以归一到均值 1 的山影系数，
输出三波段 8bit RGB 栅格。相乘而非 alpha 叠压：alpha 会把颜色冲向灰，相乘只改
明暗，分级边界与饱和度都保留。

双窗口（v4 起；v5 aspect 对齐布局主图框）：DEM 渲染窗口 = 村域 × --render-zoom
（默认 2.0 = 200%，分级统计与山影基于该更大区域），显示窗口 = 村域 × --zoom
（默认 1.5 = 150%，出图视野），均中心不变、再按 --aspect 只向外扩到视图纵横比
（v5 默认 0.8914 = A3 模板主图框 245.75/275.58mm 竖版——相机与渲染窗口同形，
DEM 全覆盖出图视野；旧 1.5 横向预览口径已废弃）。显示窗口必须落在渲染
窗口内（render-zoom ≥ zoom，否则自动抬平）。输出 .legend.json 的 window =
显示窗口（build_map3.py 以它为唯一缩放真相源），另附 render_window 供追溯。

用法（ArcPy Python）:
  python scripts/location/relief_dem.py --dem D:/DEM/dem_study_area.tif --village 火星村

DEM 要求（前置输入问用户时就按这个口径）：
  1. 30m 级：ASTER GDEM v3 / Copernicus GLO-30 均可；
  2. 覆盖村域×render-zoom 渲染窗口（默认×2；1 度瓦片单张常不够，需镶嵌相邻
     瓦片，盖不住会被断言拦下）；
  3. 单栅格输入：本地 tif 路径或工程里的栅格图层名，多瓦片先镶嵌成一个；
  4. 坐标系/格式不限（脚本自动投影到村图层坐标系），高程单位米。

输出：
  <out>              三波段 8bit RGB 栅格（默认 默认GDB/QWT3_DEM）
  <out>.legend.json  窗口+分级+色带（build_map3 缩放与后续图例用）
"""
import argparse
import json
import math
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

try:
    import arcpy
    import arcpy.sa
except ImportError:
    arcpy = None

try:
    import numpy as np
except ImportError:
    np = None

STEPS = [0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 25, 50, 100, 125, 200, 250, 500, 1000]

# 六条高程色带锚点（与 study-area-map skill 同源；skill 需自包含，此处带副本，
# 改色带锚点时两处同步）。
HYPSO_ANCHORS = {
    "terrain": ["#6BA857", "#A6CB7E", "#DED28A", "#EEBB6C", "#DB8756", "#AF5138"],
    "arid":    ["#9DBE86", "#C6CE95", "#E3D6A0", "#DFB87E", "#C08E62", "#9A6B4C"],
    "alpine":  ["#3F7A4E", "#7CA063", "#B0B382", "#C3AE8E", "#B69C90", "#D8CEC6"],
    "muted":   ["#A6C79A", "#C8D9AE", "#E7E2BE", "#EFD5AF", "#E0B6A0", "#C99287"],
    "cvd":     ["#2E6F6B", "#67998C", "#AFC0A0", "#E4CE96", "#D79A5B", "#9C6134"],
    "gray":    ["#E8E8E8", "#C6C6C6", "#A6A6A6", "#868686", "#686868", "#4B4B4C"],
}


def _srgb_to_linear(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(c):
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


_MAT = [[0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041]]
_WP = (0.95047, 1.00000, 1.08883)


def rgb_to_lab(rgb):
    lin = [_srgb_to_linear(c) for c in rgb]
    xyz = [sum(_MAT[i][j] * lin[j] for j in range(3)) for i in range(3)]
    f = []
    for i, v in enumerate(xyz):
        t = _WP[i]
        f.append((v / t) ** (1 / 3) if v / t > 0.008856 else 7.787 * (v / t) + 16 / 116)
    return (116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2]))


def lab_to_rgb(lab):
    L, a, b = lab
    fy = (L + 16) / 116
    fx = fy + a / 500
    fz = fy - b / 200
    xyz = []
    for f, wp in ((fx, _WP[0]), (fy, _WP[1]), (fz, _WP[2])):
        xyz.append(f ** 3 * wp if f ** 3 > 0.008856 else (f - 16 / 116) / 7.787 * wp)
    lin = [xyz[0] * 3.2404542 + xyz[1] * -1.5371385 + xyz[2] * -0.4985314,
           xyz[0] * -0.9692660 + xyz[1] * 1.8760108 + xyz[2] * 0.0415560,
           xyz[0] * 0.0556434 + xyz[1] * -0.2040259 + xyz[2] * 1.0572252]
    return tuple(_linear_to_srgb(c) * 255 for c in lin)


def interp_ramp(anchors_hex, n):
    """锚点色 Lab 空间插值到 n 级（感知均匀，非线性 RGB 插值发灰）。"""
    labs = [rgb_to_lab(tuple(int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)))
            for h in anchors_hex]
    segs = len(labs) - 1
    out = []
    for i in range(n):
        t = i / (n - 1) * segs
        k = min(int(t), segs - 1)
        u = t - k
        lab = tuple(labs[k][j] + (labs[k + 1][j] - labs[k][j]) * u for j in range(3))
        out.append(lab_to_rgb(lab))
    return out


def _clean_break(v):
    """整数边界返回 int，小数边界保留精简 float（避免 step<1 时被截断）。"""
    fv = float(v)
    rv = round(fv)
    return int(rv) if abs(fv - rv) < 1e-6 else round(fv, 6)


def _percentile_sorted(sorted_vals, pct):
    """无 numpy 时的线性插值分位计算。"""
    n = len(sorted_vals)
    if n == 1:
        return float(sorted_vals[0])
    pos = (pct / 100.0) * (n - 1)
    lo = int(math.floor(pos))
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def elev_breaks(arr, n, probs=(0.02, 0.98)):
    """从 DEM 自身分位推级差边界（支持负高程、微起伏小数级差与退化平地）。
    返回 (inner_breaks 长度 n-1, 打印信息)。"""
    if n < 2:
        raise ValueError("分级数 n 必须 >= 2，当前为 {}".format(n))
    if np is not None and isinstance(arr, np.ndarray):
        vals = arr[np.isfinite(arr)]
        if vals.size == 0:
            raise SystemExit("[FAIL] 窗口内无有效像元：DEM 覆盖不到窗口或全部为 NODATA")
        z_min = float(vals.min())
        z_max = float(vals.max())
        if vals.size > 100000:
            idx = np.linspace(0, vals.size - 1, 100000).astype(int)
            vals = vals[idx]
        q_lo = float(np.percentile(vals, probs[0] * 100))
        q_hi = float(np.percentile(vals, probs[1] * 100))
    else:
        flat = [float(x) for x in arr if x is not None and math.isfinite(float(x))]
        if not flat:
            raise SystemExit("[FAIL] 窗口内无有效像元：DEM 覆盖不到窗口或全部为 NODATA")
        flat.sort()
        z_min, z_max = flat[0], flat[-1]
        q_lo = _percentile_sorted(flat, probs[0] * 100)
        q_hi = _percentile_sorted(flat, probs[1] * 100)

    if z_max - z_min <= 1e-9:
        step = 0.5
        inner = [_clean_break(z_min + (k - (n - 2) / 2.0) * step) for k in range(n - 1)]
        info = "常值高程 {:.2f} m, step {:g} -> {}".format(z_min, step, inner)
        return inner, info

    if q_hi - q_lo <= 1e-9:
        q_lo, q_hi = z_min, z_max

    target = (q_hi - q_lo) / float(n)
    mid = 0.5 * (q_lo + q_hi)
    best = None  # (score, step, inner)
    for step in STEPS:
        span_breaks = (n - 2) * step
        if span_breaks >= (z_max - z_min):
            continue
        lo_ideal = mid - 0.5 * span_breaks
        base_lo = round(lo_ideal / step) * step
        for shift in (0, 1, -1):
            lo = base_lo + shift * step
            hi = lo + span_breaks
            if lo > z_min and hi < z_max:
                cand = [_clean_break(lo + step * k) for k in range(n - 1)]
                if len(set(cand)) == n - 1 and all(cand[i] < cand[i + 1] for i in range(n - 2)):
                    score = abs(step - target) / max(target, 1e-9) + 0.05 * abs(shift)
                    if best is None or score < best[0]:
                        best = (score, step, cand)
                    break

    if best is not None:
        _, step, inner = best
    else:
        step = (q_hi - q_lo) / float(n)
        inner = [_clean_break(q_lo + step * (k + 1)) for k in range(n - 1)]
        if len(set(inner)) != n - 1 or not all(inner[i] < inner[i + 1] for i in range(n - 2)):
            step = (z_max - z_min) / float(n)
            inner = [z_min + step * (k + 1) for k in range(n - 1)]

    info = "p{:.0f}-p{:.0f} = {:.2f}-{:.2f} m, step {:g} -> {}".format(
        probs[0] * 100, probs[1] * 100, q_lo, q_hi, step, inner)
    return inner, info


def _auto_projected_wkid(lon, lat):
    """纯数学 EPSG 推算：中国范围（经度 [73.5, 136.5] 且纬度 [3.0, 54.0]）返回 CGCS2000 3度带 Zone 25-45（4513-4533），
    范围外返回 WGS84 UTM（32601-32660 / 32701-32760）。"""
    lon_f, lat_f = float(lon), float(lat)
    if not (math.isfinite(lon_f) and math.isfinite(lat_f)):
        raise ValueError("无效经纬度坐标: lon={!r}, lat={!r}".format(lon, lat))
    if not (-180.0 <= lon_f <= 180.0 and -90.0 <= lat_f <= 90.0):
        raise ValueError("经纬度越界: lon={!r}, lat={!r}".format(lon, lat))
    if 73.5 <= lon_f <= 136.5 and 3.0 <= lat_f <= 54.0:
        cm = max(75, min(135, int(math.floor((lon_f + 1.5) / 3.0)) * 3))
        return 4513 + (cm - 75) // 3
    zone = max(1, min(60, int(math.floor((lon_f + 180.0) / 6.0)) + 1))
    return (32600 if lat_f >= 0.0 else 32700) + zone


def _auto_projected_sr(ext, base_sr):
    """地理坐标窗口 -> 自动投影坐标系（中国内 CGCS2000 3 度带，范围外 WGS84 UTM）。"""
    if ext.spatialReference and ext.spatialReference.factoryCode != 4326:
        ext = ext.projectAs(arcpy.SpatialReference(4326))
    cx = (ext.XMin + ext.XMax) / 2.0
    cy = (ext.YMin + ext.YMax) / 2.0
    wkid = _auto_projected_wkid(cx, cy)
    return arcpy.SpatialReference(wkid)


def _find_raster_layer(aprx, name):
    for m in aprx.listMaps():
        for lyr in m.listLayers():
            if getattr(lyr, "name", "") == name and lyr.isRasterLayer:
                return lyr
    return None


def resolve_dem(aprx, spec):
    """DEM 三种给法：本地栅格路径 / 工程栅格图层名。返回 Raster 对象。"""
    low = spec.lower()
    if low.endswith((".tif", ".tiff", ".img", ".dat", ".bil", ".jpg", ".png")) \
            or ".gdb" in low or low.endswith(".crf"):
        if not arcpy.Exists(spec):
            raise SystemExit("[FAIL] DEM 路径不存在: {}".format(spec))
        return arcpy.Raster(spec)
    lyr = _find_raster_layer(aprx, spec)
    if lyr is not None:
        return arcpy.Raster(lyr.dataSource)
    raise SystemExit("[FAIL] 无法解析 DEM: {}（给本地栅格路径或工程栅格图层名）".format(spec))


def _copy_sr(ext, sr):
    e = arcpy.Extent(ext.XMin, ext.YMin, ext.XMax, ext.YMax)
    e.spatialReference = sr  # 丢失 SR 会让 projectAs 静默失败
    return e


def zoom_window(ext, zoom):
    """中心不变、边长×zoom。"""
    cx, cy = (ext.XMin + ext.XMax) / 2, (ext.YMin + ext.YMax) / 2
    hw = (ext.XMax - ext.XMin) / 2 * zoom
    hh = (ext.YMax - ext.YMin) / 2 * zoom
    return _copy_sr(arcpy.Extent(cx - hw, cy - hh, cx + hw, cy + hh),
                    ext.spatialReference)


def fit_aspect(ext, aspect):
    """只向外扩到目标纵横比（dx/dy = aspect，如导出 1200x800 = 1.5），不裁内容。"""
    dx, dy = ext.XMax - ext.XMin, ext.YMax - ext.YMin
    if dx / dy < aspect:
        pad = (aspect * dy - dx) / 2
        e = arcpy.Extent(ext.XMin - pad, ext.YMin, ext.XMax + pad, ext.YMax)
    else:
        pad = (dx / aspect - dy) / 2
        e = arcpy.Extent(ext.XMin, ext.YMin - pad, ext.XMax, ext.YMax + pad)
    return _copy_sr(e, ext.spatialReference)


def sidecar_path(out_path):
    """legend.json 落点：普通路径就在旁边；GDB 内输出则放 GDB 目录外，
    不往 .gdb 文件夹里塞非 GDB 文件。build_map3 用同一规则找。"""
    outp = out_path.replace("\\", "/")
    if ".gdb/" in outp.lower():
        return os.path.join(os.path.dirname(outp.rstrip("/")),
                            os.path.basename(outp) + ".legend.json")
    return outp + ".legend.json"


def main():
    p = argparse.ArgumentParser(description="区位图3 DEM 地形底图合成（村域×zoom）")
    p.add_argument("--dem", required=True, help="DEM：本地栅格路径 / 工程栅格图层名")
    p.add_argument("--village", required=True, help="目标村名（ZLDWMC）")
    p.add_argument("--source-map", default="地图", help="行政区村所在地图名")
    p.add_argument("--village-layer", default="行政区村")
    p.add_argument("--village-field", default="ZLDWMC")
    p.add_argument("--zoom", type=float, default=1.5,
                   help="显示窗口放大倍数（150%%=1.5，决定出图视野）")
    p.add_argument("--render-zoom", type=float, default=2.0,
                   help="DEM 渲染窗口放大倍数（200%%=2.0，含分级统计；须≥zoom）")
    p.add_argument("--aspect", type=float, default=0.8914,
                   help="窗口目标纵横比 dx/dy，只向外扩。默认 0.8914=A3模板主图框 245.75/275.58mm（竖版）。"
                        "v5 起对齐布局主图框；旧默认 1.5（1200x800 横向预览）已废弃")
    p.add_argument("--ramp", default="terrain", choices=sorted(HYPSO_ANCHORS),
                   help="高程色带（默认 terrain 鲜艳；muted=去饱和，压大量符号时用）")
    p.add_argument("--classes", type=int, default=5, help="分级数 5-8")
    p.add_argument("--strength", type=float, default=0.42, help="山影明暗摆幅 0.35-0.45")
    p.add_argument("--wash", type=float, default=0.0,
                   help="向白色插值比例(0-0.3;默认 0=底图即主题,上面压密集符号时可 0.2-0.3)")
    p.add_argument("--z-factor", type=float, default=1.0,
                   help="山影垂直夸张（平原小起伏可 2-3）")
    p.add_argument("--azimuth", type=float, default=315.0,
                   help="山影光源方位角（度，默认 315）")
    p.add_argument("--altitude", type=float, default=40.0,
                   help="山影光源高度角（度，默认 40）")
    p.add_argument("--breaks", help="手工内部分级边界，如 \"100,200,400\"（不给则按分位推）")
    p.add_argument("--cellsize", type=float,
                   help="输出像元大小（米），默认自适应窗口宽/1200（无 10-30m 硬夹逼）")
    p.add_argument("--max-na", type=float, default=0.10, help="窗口 NODATA 比例上限断言")
    p.add_argument("--allow-partial", action="store_true",
                   help="DEM 覆盖缺口或 NODATA 超限时仅告警并继续，不中止")
    p.add_argument("--out", help="输出栅格（默认 默认GDB/QWT3_DEM）")
    a = p.parse_args()

    if not (3 <= a.classes <= 8):
        print("[提示] 分级数建议 5-8（已按 {} 继续执行）".format(a.classes))

    aprx = arcpy.mp.ArcGISProject("CURRENT")
    src = next((mm for mm in aprx.listMaps(a.source_map)), None)
    if src is None:
        raise SystemExit("[FAIL] 源地图「{}」不存在".format(a.source_map))
    vl = next((l for l in src.listLayers()
               if getattr(l, "name", "") == a.village_layer), None)
    if vl is None:
        raise SystemExit("[FAIL] 源地图缺「{}」图层".format(a.village_layer))
    ds_vill = vl.dataSource
    flds = [f.name for f in arcpy.ListFields(ds_vill)]
    if a.village_field not in flds:
        raise SystemExit("[FAIL] 「{}」无字段 {}，现有: {}".format(
            a.village_layer, a.village_field, flds))

    where = "{} = '{}'".format(a.village_field, a.village)
    rows = [r for r in arcpy.da.SearchCursor(ds_vill, ["SHAPE@"], where)]
    if len(rows) != 1:
        # 模糊提示：同字段内包含村名的候选
        cand = [r[0] for r in arcpy.da.SearchCursor(
            ds_vill, [a.village_field],
            "{} LIKE '%{}%'".format(a.village_field, a.village))]
        raise SystemExit("[FAIL] 村「{}」匹配 {} 条（应唯一）。近似候选: {}".format(
            a.village, len(rows), cand[:8]))
    shp = rows[0][0]
    if shp is None:
        raise SystemExit("[FAIL] 村「{}」几何为空".format(a.village))

    sr = arcpy.Describe(ds_vill).spatialReference
    if sr.type != "Projected":
        sr = _auto_projected_sr(shp.extent, sr)
        shp = shp.projectAs(sr)

    # 双窗口：渲染窗口(render-zoom, DEM裁剪/分级/山影) ⊇ 显示窗口(zoom, legend/视野)
    rz = max(a.render_zoom, a.zoom)   # 显示窗口必须落在渲染窗口内
    win_render = fit_aspect(zoom_window(shp.extent, rz), a.aspect)
    win = fit_aspect(zoom_window(shp.extent, a.zoom), a.aspect)
    dx, dy = win_render.XMax - win_render.XMin, win_render.YMax - win_render.YMin
    cellsize = a.cellsize or max(0.5, round(dx / 1200.0, 2))
    print("[window] 渲染 {:.0f} x {:.0f} m (render-zoom {}) | 显示 {:.0f} x {:.0f} m "
          "(zoom {}) ({}) cell {}".format(
              dx, dy, rz, win.XMax - win.XMin, win.YMax - win.YMin, a.zoom,
              sr.name, cellsize))

    dem_ras = resolve_dem(aprx, a.dem)

    # 预裁+投影+精确裁剪到窗口：先在源 DEM 原生坐标系预裁到带缓冲的渲染窗口，
    # 避免对大范围 DEM 镶嵌整幅重投影；之后再 ProjectRaster + 精确 Clip。
    out_path = a.out or os.path.join(aprx.defaultGeodatabase, "QWT3_DEM")
    scratch = arcpy.env.scratchGDB
    dem_preclip = os.path.join(scratch, "LM_DEM_PRECLIP")
    dem_proj = os.path.join(scratch, "LM_DEM_TMP")
    dem_clip = os.path.join(scratch, "LM_DEM_CLIP")
    for pp in (dem_preclip, dem_proj, dem_clip):
        if arcpy.Exists(pp):
            arcpy.management.Delete(pp)
    env = arcpy.env
    env.extent = win_render
    env.cellSize = cellsize
    env.snapRaster = None
    env.mask = None

    proj_input = dem_ras
    try:
        dem_sr = dem_ras.spatialReference
        if dem_sr and (getattr(dem_sr, "factoryCode", 0) or getattr(dem_sr, "name", "")):
            win_poly = arcpy.Polygon(
                arcpy.Array([
                    arcpy.Point(win_render.XMin, win_render.YMin),
                    arcpy.Point(win_render.XMax, win_render.YMin),
                    arcpy.Point(win_render.XMax, win_render.YMax),
                    arcpy.Point(win_render.XMin, win_render.YMax),
                ]),
                sr,
            )
            e_nat = win_poly.projectAs(dem_sr).extent if dem_sr.name != sr.name else win_render
            src_cw = abs(float(getattr(dem_ras, "meanCellWidth", 0.0) or 0.0))
            src_ch = abs(float(getattr(dem_ras, "meanCellHeight", 0.0) or 0.0))
            pad_x = max(5.0 * src_cw, 0.05 * (e_nat.XMax - e_nat.XMin))
            pad_y = max(5.0 * src_ch, 0.05 * (e_nat.YMax - e_nat.YMin))
            nat_rect = "{} {} {} {}".format(
                e_nat.XMin - pad_x, e_nat.YMin - pad_y,
                e_nat.XMax + pad_x, e_nat.YMax + pad_y,
            )
            env.extent = None
            env.cellSize = None
            arcpy.management.Clip(dem_ras, nat_rect, dem_preclip)
            if arcpy.Exists(dem_preclip):
                proj_input = arcpy.Raster(dem_preclip)
    except Exception:
        proj_input = dem_ras
    finally:
        env.extent = win_render
        env.cellSize = cellsize

    arcpy.management.ProjectRaster(proj_input, dem_proj, sr,
                                   resampling_type="BILINEAR",
                                   cell_size=cellsize)
    rect = "{} {} {} {}".format(win_render.XMin, win_render.YMin,
                                win_render.XMax, win_render.YMax)
    arcpy.management.Clip(dem_proj, rect, dem_clip)
    dem = arcpy.Raster(dem_clip)
    # Clip 默认输出输入与窗口的交集：DEM 覆盖不到整个渲染窗口时静默缩小，出图露白边。
    # 这里显式断言交集就是渲染窗口本身。
    dx_off = abs(dem.extent.XMin - win_render.XMin) + abs(dem.extent.XMax - win_render.XMax)
    dy_off = abs(dem.extent.YMin - win_render.YMin) + abs(dem.extent.YMax - win_render.YMax)
    if dx_off > 2.5 * cellsize or dy_off > 2.5 * cellsize:
        msg = ("DEM 覆盖不到渲染窗口（缺口约 {:.0f} x {:.0f} m）："
               "换覆盖更大的 DEM 瓦片，或减小 --render-zoom".format(dx_off, dy_off))
        if a.allow_partial:
            print("[WARN] " + msg + "（已因 --allow-partial 继续）")
        else:
            print("[FAIL] " + msg)
            sys.exit(2)
    env.extent = dem.extent
    # 整型栅格（含无符号 U8/U16/U32 与有符号 S8/S16/S32）不支持 nodata_to_value=NaN：
    # 优先转 Float 栅格再以 NaN 读取，避免无符号回绕或与真实负高程哨兵冲突。
    ptype = str(dem.pixelType).upper()
    if ptype.startswith(("S", "U")):
        try:
            dem_f = arcpy.sa.Float(dem)
            arr = arcpy.RasterToNumPyArray(dem_f, nodata_to_value=np.nan).astype(np.float32)
        except Exception:
            nd = getattr(dem, "noDataValue", None)
            if ptype.startswith("U"):
                sentinel = int(nd) if (nd is not None and nd >= 0) else (255 if ptype == "U8" else 65535)
            else:
                sentinel = int(nd) if nd is not None else -32767
            arr = arcpy.RasterToNumPyArray(dem, nodata_to_value=sentinel).astype(np.float32)
            arr[arr == float(sentinel)] = np.nan
    else:
        arr = arcpy.RasterToNumPyArray(dem, nodata_to_value=np.nan)

    # NODATA 断言：窗口超出 DEM 覆盖时边缘出白条，预览图上藏在图例底下照样送印
    na_frac = float(np.mean(~np.isfinite(arr)))
    print("[DEM] {} x {} px, NODATA {:.3f}%".format(
        arr.shape[1], arr.shape[0], na_frac * 100))
    if na_frac > a.max_na:
        msg = "NODATA 超过 {:.0f}%：DEM 覆盖不到渲染窗口（换瓦片或减小 --render-zoom）".format(
            a.max_na * 100)
        if a.allow_partial:
            print("[WARN] " + msg + "（已因 --allow-partial 继续）")
        else:
            print("[FAIL] " + msg)
            sys.exit(2)

    # 分级
    if a.breaks:
        inner = [_clean_break(v) for v in a.breaks.split(",")]
        brk_info = "手工边界 " + str(inner)
    else:
        inner, brk_info = elev_breaks(arr, a.classes)
    print("[breaks] " + brk_info)

    # 色表（Lab 插值）+ wash 向白插值
    cols = interp_ramp(HYPSO_ANCHORS[a.ramp], len(inner) + 1)
    table = np.array([[c * (1 - a.wash) + 255 * a.wash for c in col] for col in cols])

    # 山影（arcpy.sa.Hillshade -> 0-255），归一到均值 1 后只作明暗系数
    hs_ras = arcpy.sa.Hillshade(dem, z_factor=a.z_factor, azimuth=a.azimuth, altitude=a.altitude)
    shade = arcpy.RasterToNumPyArray(hs_ras)
    valid = np.isfinite(arr)
    mean_shade = float(shade[valid].mean()) if valid.any() else 128.0
    f = np.ones_like(arr)
    ratio = np.where(valid, shade / max(mean_shade, 1e-6), 1.0)
    np.clip(ratio - 1.0, -1.0, 1.0, out=ratio)
    f[valid] = 1.0 + a.strength * ratio[valid]

    # 分箱上色 x 山影系数（NODATA -> 0,0,0 且三波段 nodata=0）
    idx = np.digitize(np.where(valid, arr, inner[0]), inner)
    rgb = np.zeros(arr.shape + (3,), dtype=np.float32)
    rgb[valid] = table[idx[valid]] * f[valid][:, None]
    np.clip(rgb, 0, 255, out=rgb)
    rgb = rgb.astype(np.uint8)

    # 三波段合成（各波段独立 nodata=0，掩膜像元三波段同为 0 -> 读作透明，
    # 透明处露出地图里垫底的白盘）
    out_dir = os.path.dirname(out_path)
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir)
    if arcpy.Exists(out_path):
        try:
            arcpy.management.Delete(out_path)
        except Exception:
            # 残留 schema lock 占用删不掉（坑12）：改带序号新名，调用方按打印值传 --relief
            i = 1
            while arcpy.Exists("{}_v{}".format(out_path, i)):
                i += 1
            out_path = "{}_v{}".format(out_path, i)
            print("[提示] {} 删除失败(锁占用)，改建 {}".format(
                os.path.basename(a.out or "QWT3_DEM"), os.path.basename(out_path)))
    rgb_chw = np.ascontiguousarray(rgb.transpose(2, 0, 1))
    env.outputCoordinateSystem = sr
    out_ras = arcpy.NumPyArrayToRaster(
        rgb_chw,
        arcpy.Point(dem.extent.XMin, dem.extent.YMin),
        cellsize,
        cellsize,
        value_to_nodata=0,
    )
    out_ras.save(out_path)
    for pp in [dem_preclip, dem_proj, dem_clip, hs_ras]:
        try:
            if arcpy.Exists(pp):
                arcpy.management.Delete(pp)
        except Exception:
            pass

    # legend sidecar：窗口+分级+色带（build_map3 缩放与后续图例直接用）
    clean_inner = [_clean_break(v) for v in inner]
    legend = {
        "ramp": a.ramp,
        "breaks_inner": clean_inner,
        "breaks_full": [-100000] + clean_inner + [100000],
        "colors": ["#{:02X}{:02X}{:02X}".format(
            *[int(round(c * (1 - a.wash) + 255 * a.wash)) for c in col]) for col in cols],
        "labels_alternate": [f"{clean_inner[i]:g}" if i % 2 == 0 else ""
                             for i in range(len(clean_inner))],
        "window": [win.XMin, win.YMin, win.XMax, win.YMax],
        "render_window": [win_render.XMin, win_render.YMin,
                          win_render.XMax, win_render.YMax],
        "sr_wkid": int(sr.factoryCode),
        "zoom": a.zoom,
        "render_zoom": rz,
        "nodata_pct": round(na_frac * 100, 3),
        "dem": a.dem,
    }
    sidecar = sidecar_path(out_path)
    with open(sidecar, "w", encoding="utf-8") as fh:
        json.dump(legend, fh, ensure_ascii=False, indent=1)

    print("[relief] WROTE {}".format(out_path))
    print("[relief] WROTE {}".format(sidecar))
    print("[OK] DEM 地形合成完成（把上面的 WROTE 路径传给 build_map3 --relief）")


if __name__ == "__main__":
    main()
