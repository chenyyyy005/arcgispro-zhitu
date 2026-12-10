# -*- coding: utf-8 -*-
"""区位图3（目标村×150%范围·DEM 地形版）构建脚本（v3，全面替换白模版）。

分工：先跑 scripts/location/relief_dem.py 合成 QWT3_DEM（三波段 RGB 地形栅格）+
.legend.json（窗口真相源），再由本脚本完成全部图层组装。

层级结构(上→下)：{村}村高亮（红边无填充，村域透出 DEM） / 行政区村（黑虚线
+村名标注） / QWT3_DEM（分级设色×山影地形） / QWT3_白底（白盘兜 NODATA 透明洞）

样式来源（实战验证过的可靠手法，规避坑7家族的显示刷新缺陷）：
  - 村高亮/村界两个 lyrx 模板嫁接（assets/location/highlight_village_template.lyrx、
    assets/location/boundary_dash_template.lyrx），嫁接后就地改属性（fill 透明/红描边），
    不新建 CIM 对象；
  - QWT3_DEM 裸加载（MakeRasterLayer）；
  - QWT3_白底 裸加载后就地改白（防深色主题，兼兜 DEM 的 NODATA 透明洞）。

用法（ArcPy Python）:
  python scripts/location/build_map3.py --map 区位图3 --source-map 地图 --village 火星村

前置条件：
  1. 「{map}」已存在；源图有 行政区村；
  2. relief_dem.py 已跑过：QWT3_DEM + .legend.json 就位（--relief 指路）。

已固化关键坑：
  1. CIM 手写渲染器改动数值正确但视图可能不刷新 → 模板嫁接+只改既有对象属性；
  2. Describe.extent 忽略定义查询；本脚本窗口不取 Describe，一律读 legend.json；
  3. camera.setExtent 会话性失灵 → setExtent 后回读包含性自检，失败时打印
     WGS84 四至兜底参数；
  4. 跨地图/裸加载层名可能与 _vN 后缀FC对不上 → 按 dataSource 匹配 rename；
  5. FC 被 schema lock 占用删不掉（坑12）→ relief_dem 侧已改 _vN 重建，
     本脚本按 --relief 实际路径加载，不受影响。
"""
import argparse
import datetime
import json
import math
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import arcpy

GRAFT_TPL = ["highlight_village_template.lyrx", "boundary_dash_template.lyrx"]


def fail(msg, code=2):
    print("[FAIL] " + msg)
    sys.exit(code)


def disk(cx, cy, r, sr, segments=96):
    pts = arcpy.Array()
    for i in range(segments + 1):
        ang = 2 * math.pi * i / segments
        pts.add(arcpy.Point(cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return arcpy.Polygon(pts, sr)


def make_disk_fc(gdb, fc_name, cx, cy, r, sr):
    """幂等重建白底圆盘FC（TINT实心盘）。锁兜底（坑12）：旧FC删不掉时改带
    序号新名重建，按 dataSource 匹配 rename 回标准名。"""
    out = os.path.join(gdb, fc_name)
    if arcpy.Exists(out):
        try:
            arcpy.management.Delete(out)
        except Exception:
            i = 1
            while arcpy.Exists(os.path.join(gdb, "{}_v{}".format(fc_name, i))):
                i += 1
            out = os.path.join(gdb, "{}_v{}".format(fc_name, i))
            print("[提示] {} 删除失败(锁占用)，改建 {}".format(
                fc_name, os.path.basename(out)))
    arcpy.management.CreateFeatureclass(os.path.dirname(out), os.path.basename(out),
                                        "POLYGON", spatial_reference=sr)
    with arcpy.da.InsertCursor(out, ["SHAPE@"]) as ic:
        ic.insertRow((disk(cx, cy, r, sr),))
    return out


def find_sym(cim):
    """定位渲染器里的多边形符号对象（兼容 simple/UV）。"""
    ren = cim.renderer
    if getattr(ren, "groups", None):
        if ren.groups and ren.groups[0].classes:
            return ren.groups[0].classes[0].symbol
    if hasattr(ren, "symbol") and ren.symbol is not None:
        return ren.symbol.symbol
    return None


def tweak_symbol(lyr, strokes=None, fill=None):
    """就地修改既有符号对象属性（不改结构、不新建对象——安全模式）。
    strokes=[(R,G,B,宽pt),...]按序套现有描边；fill=(R,G,B,A0-100)。"""
    cim = lyr.getDefinition("V3")
    sym = find_sym(cim)
    if sym is None:
        fail("「{}」未找到可用符号对象".format(lyr.name))
    sts = [sl for sl in sym.symbolLayers if sl.__class__.__name__ == "CIMSolidStroke"]
    for i, st in enumerate(sts):
        if strokes and i < len(strokes):
            r, g, b, w = strokes[i]
            st.width = float(w)
            st.color.values = [r, g, b, 100]
    if fill is not None:
        for sl in sym.symbolLayers:
            if sl.__class__.__name__ == "CIMSolidFill":
                sl.color.values = list(fill)
                break
    lyr.setDefinition(cim)


def repoint(lay, actual_ds):
    """模板层dataSource重连到实际路径（跨工程复用必需）。"""
    try:
        old = lay.dataSource
    except Exception:
        return
    if old and os.path.normcase(old) != os.path.normcase(actual_ds):
        try:
            lay.updateConnectionProperties(old, actual_ds)
            print("  重连:", os.path.basename(old or ""), "->", os.path.basename(actual_ds))
        except Exception as e:
            print("  [提示] 重连失败({}), 若出图无样式异常可忽略".format(e))


def force_identity_rgb(lyr):
    """坑13：裸加载的合成RGB栅格默认被 Pro 套 PercentMinMax+useDefaultMapping
    （每次重绘按当前视图重算统计）+gamma 拉伸，逐通道改色（黄→青、红棕→暗紫红）。
    仅 stretchType=None 不够——会被 useDefaultMapping 重算覆盖，须全套关死并钉恒等端点。"""
    cim = lyr.getDefinition("V3")
    col = getattr(cim, "colorizer", None)
    if col is None or col.__class__.__name__ != "CIMRasterRGBColorizer":
        return
    col.stretchType = "None"
    col.useDefaultMapping = False
    col.useCustomStretchMinMax = False
    col.useGammaStretch = False
    col.gammaR = col.gammaG = col.gammaB = 1.0
    col.customStretchMinRed = 0; col.customStretchMaxRed = 255
    col.customStretchMinGreen = 0; col.customStretchMaxGreen = 255
    col.customStretchMinBlue = 0; col.customStretchMaxBlue = 255
    lyr.setDefinition(cim)


def project_pt(x, y, sr_from, sr_to):
    return arcpy.PointGeometry(arcpy.Point(x, y), sr_from).projectAs(sr_to).centroid


def sidecar_path(out_path):
    """与 relief_dem.py 同规则：GDB 内输出的 legend.json 放 GDB 目录外。"""
    outp = out_path.replace("\\", "/")
    if ".gdb/" in outp.lower():
        return os.path.join(os.path.dirname(outp.rstrip("/")),
                            os.path.basename(outp) + ".legend.json")
    return outp + ".legend.json"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--map", default="区位图3")
    p.add_argument("--source-map", default="地图")
    p.add_argument("--village", required=True)
    p.add_argument("--village-layer", default="行政区村")
    p.add_argument("--village-field", default="ZLDWMC")
    p.add_argument("--relief", default=None,
                   help="relief_dem 输出栅格路径（默认 默认GDB/QWT3_DEM）")
    p.add_argument("--border-width", type=float, default=6.0,
                   help="高亮村边界线宽 pt（默认 6.0）")
    p.add_argument("--label-size", type=float, default=16.0,
                   help="行政区村标注字号 pt（默认 16.0）")
    p.add_argument("--no-screenshot", action="store_true")
    a = p.parse_args()

    aprx = arcpy.mp.ArcGISProject("CURRENT")
    skill_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    asset_dir = os.path.join(skill_dir, "assets", "location")
    tpl = {fn: os.path.join(asset_dir, fn) for fn in GRAFT_TPL}
    miss = [k for k, v in tpl.items() if not os.path.exists(v)]
    if miss:
        fail("assets 缺模板: {}".format(miss))

    tgt = next((mm for mm in aprx.listMaps(a.map)), None)
    if tgt is None:
        fail("地图「{}」不存在，请先在工程中新建该地图。".format(a.map))
    src = next((mm for mm in aprx.listMaps(a.source_map)), None)
    if src is None:
        fail("源地图「{}」不存在。".format(a.source_map))
    vl = next((l for l in src.listLayers()
               if getattr(l, "name", "") == a.village_layer), None)
    if vl is None:
        fail("源地图缺「{}」图层。".format(a.village_layer))
    ds_vill = vl.dataSource
    flds = [f.name for f in arcpy.ListFields(ds_vill)]
    if a.village_field not in flds:
        fail("「{}」无字段 {}，现有: {}".format(a.village_layer, a.village_field, flds))
    n_match = sum(1 for _ in arcpy.da.SearchCursor(
        ds_vill, [a.village_field], "{} = '{}'".format(a.village_field, a.village)))
    if n_match != 1:
        fail("村「{}」匹配 {} 条（应唯一）".format(a.village, n_match))

    # ---- 1. relief 栅格 + legend（窗口唯一真相源） ----
    relief = a.relief or os.path.join(aprx.defaultGeodatabase, "QWT3_DEM")
    if not arcpy.Exists(relief):
        fail("找不到 {}。先跑 scripts/location/relief_dem.py 合成 DEM 地形，"
             "并把打印的 WROTE 路径传给 --relief。".format(relief))
    sidecar = sidecar_path(relief)
    if not os.path.exists(sidecar):
        fail("缺 {}（应与 relief_dem 输出成对出现）".format(sidecar))
    with open(sidecar, encoding="utf-8") as fh:
        legend = json.load(fh)
    wx0, wy0, wx1, wy1 = legend["window"]
    # 自定义坐标系（factoryCode=0）时 SpatialReference(0) 会失败，兜底直取村图层 SR
    if legend.get("sr_wkid"):
        sr_win = arcpy.SpatialReference(legend["sr_wkid"])
    else:
        sr_win = arcpy.Describe(ds_vill).spatialReference
    print("[window] legend 窗口 {:.0f} x {:.0f} m ({})".format(
        wx1 - wx0, wy1 - wy0, sr_win.name))

    # ---- 2. 白底圆盘（盖满 legend 窗口即可） ----
    fc_bg = make_disk_fc(aprx.defaultGeodatabase, "QWT3_白底",
                         (wx0 + wx1) / 2, (wy0 + wy1) / 2,
                         max(wx1 - wx0, wy1 - wy0) * 1.2, sr_win)

    # ---- 3. 幂等清理（含 v2 白模版残留：同心圆/OSM） ----
    hi_name = "{}村高亮".format(a.village)
    managed = {hi_name, "行政区村", "QWT3_DEM", "QWT3_白底", "QWT3_同心圆"}
    for lx in list(tgt.listLayers()):
        n = getattr(lx, "name", "")
        dsx = ""
        try:
            dsx = lx.dataSource or ""
        except Exception:
            pass
        if n in managed or n.startswith("OSM_道路水系") \
                or ("qwt3_" in os.path.normcase(dsx) and "_v" in os.path.normcase(dsx)):
            try:
                tgt.removeLayer(lx)
            except Exception:
                pass
    # 旧版残留 FC 顺手清（失败不阻断）
    for stale in ("QWT3_同心圆",):
        sp = os.path.join(aprx.defaultGeodatabase, stale)
        if arcpy.Exists(sp):
            try:
                arcpy.management.Delete(sp)
            except Exception:
                pass

    # ---- 4. 入图：模板嫁接 x2 + DEM 裸加载 + 白底 ----
    graft_plan = [
        ("highlight_village_template.lyrx", ds_vill, hi_name),
        ("boundary_dash_template.lyrx", ds_vill, None),
    ]
    for fn, ds, rename in graft_plan:
        lf = arcpy.mp.LayerFile(tpl[fn])
        lay = lf.listLayers()[0]
        repoint(lay, ds)
        if rename:
            try:
                lay.name = rename
            except Exception:
                pass
        tgt.addLayer(lay)
        print("嫁接:", fn)
    rlyr = arcpy.management.MakeRasterLayer(relief, "QWT3_DEM").getOutput(0)
    tgt.addLayer(rlyr, "BOTTOM")
    tgt.addDataFromPath(fc_bg)
    # 坑13：合成RGB栅格立即钉恒等色彩映射，防止 Pro 默认 DRA 拉伸逐通道改色
    for lx in list(tgt.listLayers()):
        n = getattr(lx, "name", "")
        if n == "QWT3_DEM":
            force_identity_rgb(lx)
    # 裸层改名归位：按 dataSource 匹配（坑12兜底可能产生 _vN 后缀FC）
    for lx in list(tgt.listLayers()):
        n = getattr(lx, "name", "")
        if n == "QWT3_白底":
            continue
        try:
            dsx = os.path.normcase(os.path.abspath(lx.dataSource))
        except Exception:
            continue
        if dsx == os.path.normcase(os.path.abspath(fc_bg)):
            lx.name = "QWT3_白底"

    # 就位校验
    loc = {}
    for lx in list(tgt.listLayers()):
        n = getattr(lx, "name", "")
        if n in (hi_name, "行政区村", "QWT3_DEM", "QWT3_白底"):
            loc[n] = lx
    expect = {hi_name, "行政区村", "QWT3_DEM", "QWT3_白底"}
    if set(loc.keys()) != expect:
        fail("图层未齐: 已有={} 缺={}".format(sorted(loc), sorted(expect - set(loc))))

    # ---- 5. 定义查询校正（模板携带旧案例DQ）----
    loc["行政区村"].definitionQuery = ""
    loc[hi_name].definitionQuery = "{} = '{}'".format(a.village_field, a.village)

    # ---- 6. 高亮层就地改样式：红边无填充（透出 DEM）----
    # 【坑】highlight_village_template.lyrx 旧版带 layer transparency 55（半透明填充场景遗留），
    # 嫁接后虽改为无填充，红边仍被压淡——显式置 0 兜底（v5.1 模板本体已同步改 0）。
    tweak_symbol(loc[hi_name], strokes=[(192, 0, 0, a.border_width)], fill=(0, 0, 0, 0))
    loc[hi_name].transparency = 0
    tweak_symbol(loc["QWT3_白底"], strokes=[(255, 255, 255, 0.4)],
                 fill=(255, 255, 255, 100))
    print("样式完成（高亮=红边{:g}pt无填充/透明度{:d} / 白底兜底）".format(
        a.border_width, loc[hi_name].transparency))

    # ---- 7. 层序矫正：期望 上→下 [高亮, 行政区村, QWT3_DEM, QWT3_白底] ----
    # Pro 3.4 moveLayer 仅接受 BEFORE/AFTER：白底移到 DEM 之后（更下方）实现 BOTTOM 意图
    tgt.moveLayer(loc["QWT3_白底"], loc["QWT3_DEM"], "AFTER")
    rank = {hi_name: 0, "行政区村": 1, "QWT3_DEM": 2, "QWT3_白底": 3}
    for _pass in range(12):
        seqs = [getattr(x, "name", "") for x in tgt.listLayers()]
        rel = [nm_ for nm_ in seqs if nm_ in rank]
        if rel == sorted(rel, key=lambda k: rank[k]):
            break
        swapped = False
        for i in range(len(rel) - 1):
            if rank[rel[i]] > rank[rel[i + 1]]:
                tgt.moveLayer(loc[rel[i + 1]], loc[rel[i]], "AFTER")
                swapped = True
                break
        if not swapped:
            break
    print("层序:", [getattr(x, "name", "") for x in tgt.listLayers()])

    # ---- 8. 标注开关确保 + 字号设置 + 保存 ----
    try:
        loc["行政区村"].showLabels = True
        cim_lb = loc["行政区村"].getDefinition("V3")
        if cim_lb.labelClasses:
            lc0 = cim_lb.labelClasses[0]
            lc0.textSymbol.symbol.height = float(a.label_size)
            loc["行政区村"].setDefinition(cim_lb)
    except Exception:
        pass
    aprx.save()

    # ---- 9. 缩放：legend 窗口（唯一真相源）+ 回读自检 ----
    av = aprx.activeView
    if av is None or getattr(av, "map", None) is None or av.map.name != tgt.name:
        bl = project_pt(wx0, wy0, sr_win, arcpy.SpatialReference(4326))
        tr = project_pt(wx1, wy1, sr_win, arcpy.SpatialReference(4326))
        print("[提示] 活动视图非「{}」。WGS84参考: {:.4f},{:.4f} ~ {:.4f},{:.4f}"
              .format(a.map, bl.X, bl.Y, tr.X, tr.Y))
    else:
        sr_view = av.camera.getExtent().spatialReference
        pj = [project_pt(x, y, sr_win, sr_view) for x, y in
              [(wx0, wy0), (wx1, wy0), (wx1, wy1), (wx0, wy1)]]
        xs = [q.X for q in pj]
        ys = [q.Y for q in pj]
        e2 = arcpy.Extent(min(xs), min(ys), max(xs), max(ys))
        e2.spatialReference = sr_view
        av.camera.setExtent(e2)
        aprx.save()
        # 坑9自检：setExtent 会话性失灵时回读范围不包含目标窗口
        ea = av.camera.getExtent()
        tol = (e2.XMax - e2.XMin) * 0.05
        ok = (ea.XMin <= e2.XMin + tol and ea.XMax >= e2.XMax - tol and
              ea.YMin <= e2.YMin + tol and ea.YMax >= e2.YMax - tol)
        if not ok:
            bl = project_pt(e2.XMin, e2.YMin, sr_view, arcpy.SpatialReference(4326))
            tr = project_pt(e2.XMax, e2.YMax, sr_view, arcpy.SpatialReference(4326))
            print("[警告] 相机缩放疑未生效（坑9）。补一发:\n"
                  "  推荐范围(wkid=4326): xmin={:.4f} ymin={:.4f} "
                  "xmax={:.4f} ymax={:.4f}".format(bl.X, bl.Y, tr.X, tr.Y))
        else:
            print("缩放自检通过: scale {:.0f}".format(av.camera.scale))
        if not a.no_screenshot:
            out_dir = os.path.join(aprx.homeFolder, "exports")
            os.makedirs(out_dir, exist_ok=True)
            out = os.path.join(out_dir, "{}_{}.png".format(
                a.map.replace("_test", ""),
                datetime.datetime.now().strftime("%H%M%S")))
            av.exportToPNG(out, 1200, 800)
            print("验证截图:", out)

    print("[OK] 区位图3 构建完成（village={} relief={}）".format(a.village, relief))


if __name__ == "__main__":
    main()
