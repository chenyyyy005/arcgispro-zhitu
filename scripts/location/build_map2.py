# -*- coding: utf-8 -*-
"""区位图2（目标村在全镇的位置）构建脚本（步骤4 固化）。

分工模式：先在工程中建好「区位图2」，本脚本负责全部图层构建，幂等可重跑。
图层结构(上→下)：火星村高亮 / 行政区村(镇内全部村灰线+村名标注,已排除目标村防双标注) /
行政区乡(镇界=玫红虚线+双粉晕渐变突出,--no-gradient 关闭为灰细线) / 天地图注记/矢量。

v2 改进（2026-08 实测回灌）:
  - 普通村层排除目标村（双标注叠字修复）
  - 内置镇界渐变突出（复用同目录 county_border_style.py，套用失败自动回退灰线）

用法（ArcPy Python）:
  python scripts/location/build_map2.py --map 区位图2 --source-map 地图 --town 花园镇 --village 火星村

参数:
  --map          目标地图名（默认「区位图2」，须已存在）
  --source-map   数据源地图名（默认「地图」，含 行政区乡/行政区村）
  --town         目标乡镇名（必填）
  --village      目标村名（必填）
  --town-code    镇代码（9位，如 420921100）。缺省时自动由村名反查 ZLDWDM 取前9位，查不到则报错
  --basemap      直接复用用户提供的天地图矢量图层名（如 天地图-矢量；v9 首选）：
                 先在目标地图按名找，找不到再从源地图按名复制；指定后不再自动
                 生成 lyrx 底图（--anno 不再生效）
  --lyrx-dir     天地图 lyrx 目录（缺省自动取 工程目录/lyrx 或系统临时目录）。仅未传 --basemap 时的回退路径，
                 需含 tdt_vec.lyrx
  --no-basemap   不检查/不补底图（--basemap 与 --no-basemap 互斥，--basemap 优先）
  --anno         加载天地图矢量注记（v7 起默认关闭：避免与目标村红高亮标注重叠）
  --no-screenshot 不导出验证截图

已固化的坑:
  1. 定义查询一律 lyr.definitionQuery 属性赋值（CIM definitionQuery 静默失效）。
  2. 缩放取「行政区村」图层 Describe extent 投影到视图 SR（防底图把坐标系带成 3857 后 zoom 飞走）。
  3. 同源复制两层先改名消歧再定位（见 build_map1.py 注释）。
  4. 标注颜色路径: lc.textSymbol.symbol(字号height).symbol.symbolLayers 的 CIMSolidFill。
"""
import sys, os, argparse, datetime, tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import arcpy


def fail(msg, code=2):
    print("[FAIL] " + msg)
    sys.exit(code)


def set_sym(lyr, stroke=None, fill=None, transparency=None):
    """stroke=(R,G,B,宽度pt) fill=(R,G,B,Alpha0-100) 透明填充=(0,0,0,0)"""
    cim = lyr.getDefinition("V3")
    for sl in cim.renderer.symbol.symbol.symbolLayers:
        cls = sl.__class__.__name__
        if cls == "CIMSolidStroke" and stroke:
            sl.width = stroke[3]
            sl.color.values = list(stroke[:3]) + [100]
        elif cls == "CIMSolidFill" and fill:
            sl.color.values = list(fill)
    lyr.setDefinition(cim)
    if transparency is not None:
        lyr.transparency = transparency


def set_label(lyr, expression, size, rgb):
    lyr.showLabels = True
    cim = lyr.getDefinition("V3")
    if not cim.labelClasses:
        print("  [提示] 「{}」无默认标注类，请手动或通过 CIM 补标注".format(lyr.name))
        return
    lc = cim.labelClasses[0]
    lc.expression = expression
    lc.expressionEngine = "Arcade"
    txt = lc.textSymbol.symbol          # CIMTextSymbol
    txt.height = size                   # 字号(pt)
    poly = txt.symbol                   # CIMPolygonSymbol（文字面填充）
    ok = False
    for sl in poly.symbolLayers:
        if sl.__class__.__name__ == "CIMSolidFill":
            sl.color.values = list(rgb) + [100]
            ok = True
    if not ok:
        print("  [提示] 「{}」标注颜色未改（字号/表达式已生效）".format(lyr.name))
    lyr.setDefinition(cim)


def zoom_to_query_extent(av, fc, where, pad=1.05):
    """按查询过滤后的要素范围缩放。
    坑：arcpy.Describe(图层).extent 返回要素类全量范围、忽略 definitionQuery——
    有定义查询的图层缩放必须用 SearchCursor 按条件自行计算范围。"""
    sr_data = arcpy.Describe(fc).spatialReference
    xmin = ymin = 1e99; xmax = ymax = -1e99; n = 0
    with arcpy.da.SearchCursor(fc, ["SHAPE@"], where) as cur:
        for (g,) in cur:
            if g is None:
                continue
            e = g.extent
            xmin = min(xmin, e.XMin); ymin = min(ymin, e.YMin)
            xmax = max(xmax, e.XMax); ymax = max(ymax, e.YMax)
            n += 1
    if n == 0:
        fail("范围计算失败，查询无结果: " + where)
    sr_view = av.camera.getExtent().spatialReference
    pts = [arcpy.PointGeometry(arcpy.Point(x, y), sr_data).projectAs(sr_view)
           for x, y in [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]]
    xs = [p.centroid.X for p in pts]; ys = [p.centroid.Y for p in pts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    w = (max(xs) - min(xs)) * pad / 2; h = (max(ys) - min(ys)) * pad / 2
    ext = arcpy.Extent(cx - w, cy - h, cx + w, cy + h)
    ext.spatialReference = sr_view
    av.camera.setExtent(ext)
    print("过滤范围({}要素, 数据SR): {:.1f},{:.1f} ~ {:.1f},{:.1f}".format(n, xmin, ymin, xmax, ymax))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--map", default="区位图2")
    p.add_argument("--source-map", default="地图")
    p.add_argument("--town", required=True)
    p.add_argument("--village", required=True)
    p.add_argument("--town-code", default=None)
    p.add_argument("--basemap", default=None,
                   help="直接复用用户提供的天地图矢量图层名（如 天地图-矢量）：目标地图找不到则从源地图复制；指定后不再走 lyrx 自动生成")
    p.add_argument("--lyrx-dir", default=None,
                   help="天地图 lyrx 目录（默认取 工程目录/lyrx 或系统临时目录）")
    p.add_argument("--no-basemap", action="store_true")
    p.add_argument("--anno", action="store_true",
                   help="加载天地图矢量注记（v7 起默认关闭，避免与目标村红高亮标注重叠）")
    p.add_argument("--no-gradient", action="store_true",
                   help="关闭镇界渐变突出（默认开启：玫红虚线+粉晕）")
    p.add_argument("--no-screenshot", action="store_true")
    a = p.parse_args()

    aprx = arcpy.mp.ArcGISProject("CURRENT")
    if a.lyrx_dir:
        lyrx_dir = a.lyrx_dir
    else:
        cand_dir = os.path.join(aprx.homeFolder, "lyrx") if getattr(aprx, "homeFolder", None) else ""
        lyrx_dir = cand_dir if (cand_dir and os.path.isdir(cand_dir)) else tempfile.gettempdir()

    # ---- 1. 定位目标地图与源图层 ----
    tgt = next((m for m in aprx.listMaps(a.map)), None)
    if tgt is None:
        fail("地图「{}」不存在。请先在工程中新建该地图再运行本脚本。".format(a.map))
    src = next((m for m in aprx.listMaps(a.source_map)), None)
    if src is None:
        fail("源地图「{}」不存在。".format(a.source_map))
    l_town_src = next((l for l in src.listLayers() if getattr(l, "name", "") == "行政区乡"), None)
    l_vill_src = next((l for l in src.listLayers() if getattr(l, "name", "") == "行政区村"), None)
    if l_town_src is None or l_vill_src is None:
        fail("源地图「{}」中找不到「行政区乡/行政区村」图层。".format(a.source_map))

    # ---- 2. 镇代码：显式传入或由村名反查 ----
    code = a.town_code
    if not code:
        fc_path = None
        try:
            fc_path = l_vill_src.dataSource
        except Exception:
            pass
        where = "ZLDWMC = '{}'".format(a.village)
        cands = []
        if fc_path:
            try:
                with arcpy.da.SearchCursor(fc_path, ["ZLDWDM"], where) as cur:
                    cands = [r[0] for r in cur]
            except Exception as ex:
                print("[提示] 反查镇代码失败（{}），尝试 --town-code 显式传入".format(ex))
        uniq = sorted(set(str(c)[:9] for c in cands))
        if len(uniq) == 1:
            code = uniq[0]
            print("由村名「{}」反查镇代码: {}（共{}条村记录）".format(a.village, code, len(cands)))
        else:
            fail("无法唯一确定镇代码（候选：{}）。请显式传 --town-code 9位镇代码。".format(uniq or "无"))
    print("镇代码:", code)

    # ---- 3. 幂等清理 ----
    for l in list(tgt.listLayers()):
        try:
            n = l.name
        except Exception:
            continue
        if n in ("{}村高亮".format(a.village), "行政区村", "行政区乡",
                 "天地图-矢量地图(球面墨卡托投影)", "天地图-矢量注记(球面墨卡托投影)"):
            tgt.removeLayer(l)
            print("清理旧图层:", n)

    # ---- 4. 底图（v9 优先直接复用用户提供的天地图矢量图层，lyrx 自动生成为回退）----
    # v9 动机与优先级同 build_map1.py：--basemap 按名复用 > lyrx 自动补。
    if a.basemap:
        l_bm = next((l for l in tgt.listLayers() if getattr(l, "name", "") == a.basemap), None)
        if l_bm is None:
            l_bm_src = next((l for l in src.listLayers() if getattr(l, "name", "") == a.basemap), None)
            if l_bm_src is not None:
                # 跨地图复制：FC 层优先 dataSource 路径添加（防 addLayer 偶发加错/丢层）；
                # 服务层（天地图 WMTS/切片，dataSource 为 http URL）addDataFromPath 会报
                # 「AUTOMATIC 失败，可能需要提供更具体的 web_service_type」（2026-08 实测），
                # 捕获后回退图层对象 addLayer 复制（服务层无此风险）。
                try:
                    tgt.addDataFromPath(l_bm_src.dataSource)
                except Exception:
                    tgt.addLayer(l_bm_src)
                l_bm = next((l for l in tgt.listLayers() if getattr(l, "name", "") == a.basemap), None)
            if l_bm is None:
                fail("--basemap 指定的图层「{}」在目标地图与源地图「{}」中均未找到。".format(a.basemap, a.source_map))
            print("底图: 已从源地图复制「{}」".format(a.basemap))
        else:
            print("底图: 直接复用目标地图已有图层「{}」".format(a.basemap))
    else:
        has_tdt = any("天地图" in getattr(l, "name", "") for l in tgt.listLayers())
        if not has_tdt and not a.no_basemap:
            vec_p = os.path.join(lyrx_dir, "tdt_vec.lyrx")
            if not os.path.exists(vec_p):
                fail("底图 lyrx 缺失（{}），先跑步骤1生成，或改传 --basemap 复用已有图层。".format(vec_p))
            # v8 起区位图1/2 默认不加载矢量注记——底图自带注记与目标村红高亮标注重叠。
            tgt.addLayer(arcpy.mp.LayerFile(vec_p), "BOTTOM")
            if a.anno:
                anno_p = os.path.join(lyrx_dir, "tdt_vec_anno.lyrx")
                if not os.path.exists(anno_p):
                    fail("注记 lyrx 缺失（{}），先跑步骤1生成。".format(anno_p))
                tgt.addLayer(arcpy.mp.LayerFile(anno_p), "BOTTOM")
                print("已补天地图底图（注记在上）")
            else:
                print("已补天地图矢量底图（默认无注记；加 --anno 显式开启）")

    # ---- 5. 组装图层(上→下)：村高亮 / 行政区村 / 行政区乡 ----
    # 坑：跨地图 addLayer(wrapper) 偶发加错层/丢层（实测出现过第三层加成同名村层）。
    #     改用源图层 dataSource 路径 addDataFromPath 直接添加，按添加顺序（TOP）倒排：
    ds_town = l_town_src.dataSource
    ds_vill = l_vill_src.dataSource
    tgt.addDataFromPath(ds_town)      # 先加 -> 位于下方（镇界）
    tgt.addDataFromPath(ds_vill)      # 中层（镇内全部村）
    tgt.addDataFromPath(ds_vill)      # 顶层 -> 村高亮（后改名）
    l_hi = tgt.listLayers()[0]
    l_hi.name = "{}村高亮".format(a.village)
    l_allv = next(l for l in tgt.listLayers() if getattr(l, "name", "") == "行政区村")
    l_town = next(l for l in tgt.listLayers() if getattr(l, "name", "") == "行政区乡")
    names_now = [getattr(x, "name", "") for x in tgt.listLayers()]
    for need in ("{}村高亮".format(a.village), "行政区村", "行政区乡"):
        if need not in names_now:
            fail("图层「{}」未就位，当前图层: {}".format(need, names_now))

    # ---- 6. 符号 + 查询 + 标注 ----
    set_sym(l_town, stroke=(120, 120, 120, 0.75), fill=(0, 0, 0, 0))
    l_town.definitionQuery = "XZQMC = '{}'".format(a.town)

    # ---- 镇界渐变突出（默认开启，--no-gradient 关闭后为灰细线）----
    # 复用 county_border_style 的渐变描边（玫红虚线主线+双粉晕），
    # 把「所在乡镇边界」在村域图上作为最高级界线醒目标出。
    if not a.no_gradient:
        try:
            import county_border_style as _cbs
            _ok = _cbs.apply_to_layer(l_town)
            print("镇界渐变突出:", "OK" if _ok else "FAIL(回读不符,回退灰线)")
            if not _ok:
                set_sym(l_town, stroke=(120, 120, 120, 0.75), fill=(0, 0, 0, 0))
        except Exception as ex:
            print("[提示] 渐变套用异常({}), 回退灰细线".format(ex))
            set_sym(l_town, stroke=(120, 120, 120, 0.75), fill=(0, 0, 0, 0))

    set_sym(l_allv, stroke=(100, 100, 100, 2), fill=(0, 0, 0, 0))
    # 排除目标村：普通村层与高亮层同标会叠字（2026-08 实测双标注）
    l_allv.definitionQuery = "ZLDWDM LIKE '{}%' AND ZLDWMC <> '{}'".format(code, a.village)
    set_label(l_allv, "$feature.ZLDWMC", 10, (0, 0, 0))

    set_sym(l_hi, stroke=(139, 0, 0, 1.5), fill=(230, 0, 0, 100), transparency=60)
    l_hi.definitionQuery = "ZLDWMC = '{}'".format(a.village)
    set_label(l_hi, "$feature.ZLDWMC", 13, (192, 0, 0))
    print("符号/查询/标注完成: 村高亮(红) | 行政区村(镇内{}*) | 行政区乡(镇界灰线)".format(code))

    # ---- 7. 缩放到镇域（行政区村 extent，投影到视图 SR）----
    av = aprx.activeView
    if av is None or getattr(av, "map", None) is None or av.map.name != tgt.name:
        print("[提示] 当前活动视图不是「{}」，跳过缩放与截图。".format(a.map))
    else:
        zoom_to_query_extent(av, ds_town, "XZQMC = '{}'".format(a.town))
        print("已缩放到镇域范围")
        if not a.no_screenshot:
            out_dir = os.path.join(aprx.homeFolder, "exports")
            os.makedirs(out_dir, exist_ok=True)
            out = os.path.join(out_dir, "{}_{}.png".format(
                a.map, datetime.datetime.now().strftime("%H%M%S")))
            av.exportToPNG(out, 1200, 800)
            print("验证截图:", out)

    print("[OK] 区位图2 构建完成（town={} village={} code={}）".format(a.town, a.village, code))


if __name__ == "__main__":
    main()
