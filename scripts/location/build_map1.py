# -*- coding: utf-8 -*-
"""区位图1（目标乡镇在全县的位置）构建脚本（步骤3 固化）。

设计分工：新建地图 + 加载底图建议先在工程副本中建好目标地图（或由本脚本
--add-basemap 自动补）；本脚本负责后续全部图层构建：复制图层、改名、CIM 符号、
定义查询、标注、县界渐变、缩放到全县、可选导出验证截图。幂等可重跑（先清理同名层再重建）。

图层结构(上→下)：县界(玫红虚线+双粉晕渐变,--no-gradient 关闭为灰细线) / 其他乡镇 /
行政区乡(红高亮) / 天地图注记/矢量。

v2 改进（2026-08）:
  - 内置县界渐变边框（与区位图2 镇界同款，复用同目录 county_border_style.py，
    套用失败自动回退灰细线）；无全量县域 FC 时自动由行政区乡源要素类融合生成。

用法（ArcPy Python）:
  python scripts/location/build_map1.py --map 区位图1 --source-map 地图 --town 花园镇

参数:
  --map          目标地图名（默认「区位图1」，须已存在）
  --source-map   数据源地图名（默认「地图」，含 行政区乡 图层）
  --town         目标乡镇名（必填）
  --county-fc    全量县域FC路径（优先级：--county-fc > 源地图「县域_完整」图层 >
                 默认GDB/县域_完整 > 自动由行政区乡融合生成）
  --basemap      直接复用用户提供的天地图矢量图层名（如 天地图-矢量；v9 首选）：
                 先在目标地图按名找，找不到再从源地图按名复制；指定后不再自动
                 生成 lyrx 底图（工程里已有现成底图时不重复构造，--anno 不再生效）
  --lyrx-dir     天地图 lyrx 目录（缺省自动取 工程目录/lyrx 或系统临时目录）。仅未传 --basemap 时的回退路径，
                 需含 tdt_vec.lyrx
  --no-basemap   不检查/不补底图（--basemap 与 --no-basemap 互斥，--basemap 优先）
  --anno         加载天地图矢量注记（v7 起默认关闭：避免与目标要素红高亮标注重叠）
  --no-gradient  关闭县界渐变突出（默认开启：玫红虚线+粉晕，关闭后县界为灰细线）
  --no-screenshot 不导出验证截图（默认导出到工程 exports/ 下）

已固化的坑（详见 SKILL.md 红线）:
  1. CIM cim.definitionQuery= 赋值静默失效 -> 一律用 lyr.definitionQuery 属性。
  2. 底图把地图坐标系带成 3857 后，按数据坐标系坐标 zoom 会飞走 -> 缩放一律
     取「其他乡镇」图层 Describe extent（自带数据 SR），四点投影到当前视图 SR 后 setExtent。
  3. CIM 颜色 values=[R,G,B,Alpha]：RGB 0-255，Alpha 0-100。
  4. Dissolve 输入必须是无定义查询过滤的原始要素类路径（经查询图层融合结果被污染，
     实测教训），故县域融合一律用 lyr_src.dataSource。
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
    """通过 CIM 标注类设置文本符号颜色与字号。"""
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
        print("  [提示] 「{}」标注符号未找到 CIMSolidFill，颜色未改（字号/表达式已生效）".format(lyr.name))
    lyr.setDefinition(cim)


def zoom_to_layer_extent(av, lyr):
    """取图层 Describe extent（自带数据 SR），投影到活动视图 SR 后 setExtent——规避坐标系坑。"""
    e = arcpy.Describe(lyr).extent
    sr_view = av.camera.getExtent().spatialReference
    lons_pts = [arcpy.PointGeometry(arcpy.Point(x, y), e.spatialReference).projectAs(sr_view)
                for x, y in [(e.XMin, e.YMin), (e.XMax, e.YMin), (e.XMax, e.YMax), (e.XMin, e.YMax)]]
    xs = [p.centroid.X for p in lons_pts]
    ys = [p.centroid.Y for p in lons_pts]
    ext = arcpy.Extent(min(xs), min(ys), max(xs), max(ys))
    ext.spatialReference = sr_view
    av.camera.setExtent(ext)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--map", default="区位图1")
    p.add_argument("--source-map", default="地图")
    p.add_argument("--town", required=True)
    p.add_argument("--county-fc", default=None,
                   help="全量县域FC路径（优先级：--county-fc > 源地图「县域_完整」图层 > 默认GDB/县域_完整 > 自动融合）")
    p.add_argument("--basemap", default=None,
                   help="直接复用用户提供的天地图矢量图层名（如 天地图-矢量）：目标地图找不到则从源地图复制；指定后不再走 lyrx 自动生成")
    p.add_argument("--lyrx-dir", default=None,
                   help="天地图 lyrx 目录（默认取 工程目录/lyrx 或系统临时目录）")
    p.add_argument("--no-basemap", action="store_true")
    p.add_argument("--anno", action="store_true",
                   help="加载天地图矢量注记（v7 起默认关闭，避免与目标要素标注重叠）")
    p.add_argument("--no-gradient", action="store_true",
                   help="关闭县界渐变突出（默认开启：玫红虚线+粉晕）")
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
    lyr_src = next((l for l in src.listLayers() if getattr(l, "name", "") == "行政区乡"), None)
    if lyr_src is None:
        fail("源地图「{}」中找不到「行政区乡」图层。".format(a.source_map))

    # ---- 2. 幂等清理：移除已有的构建产物 ----
    for l in list(tgt.listLayers()):
        try:
            n = l.name
        except Exception:
            continue
        if n in ("其他乡镇", "行政区乡", "县界", "天地图-矢量地图(球面墨卡托投影)",
                 "天地图-矢量注记(球面墨卡托投影)"):
            tgt.removeLayer(l)
            print("清理旧图层:", n)

    # ---- 3. 底图（v9 优先直接复用用户提供的天地图矢量图层，lyrx 自动生成为回退）----
    # v9 动机：工程里往往已有现成天地图矢量底图（如「天地图-矢量」，可能是用户手动
    # 加载的，含自定义透明度/显隐配置），直接复用即可，不必再走 online-basemap-loader
    # 构造 lyrx（省 Key 校验与下载等待）。优先级：--basemap 按名复用 > lyrx 自动补。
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
            # v8 起区位图1/2 默认不加载矢量注记——底图自带注记与目标要素红高亮标注重叠，
            # 视觉混乱（实测：汪洛/女儿港等 OSM 注记盖在湛鲁村红标注上）。需要时显式 --anno。
            tgt.addLayer(arcpy.mp.LayerFile(vec_p), "BOTTOM")
            if a.anno:
                anno_p = os.path.join(lyrx_dir, "tdt_vec_anno.lyrx")
                if not os.path.exists(anno_p):
                    fail("注记 lyrx 缺失（{}），先跑步骤1生成。".format(anno_p))
                tgt.addLayer(arcpy.mp.LayerFile(anno_p), "BOTTOM")
                print("已补天地图底图（注记在上）")
            else:
                print("已补天地图矢量底图（默认无注记；加 --anno 显式开启）")

    # ---- 4. 复制行政区乡 ×2：高亮层 + 其他乡镇层 ----
    # 坑：两次 addLayer 同源后两层同名，必须先给顶层改名消歧再按名定位高亮层；
    #     否则 next('行政区乡') 与 listLayers()[0] 会指向同一对象，另一层漏设保持默认。
    tgt.addLayer(lyr_src)                      # 先加 -> 位于下方，作红色高亮层
    tgt.addLayer(lyr_src)                      # 再加 -> 位于顶层
    l_others = tgt.listLayers()[0]
    l_others.name = "其他乡镇"                  # 立即改名，消除同名歧义
    l_hi = next(l for l in tgt.listLayers() if getattr(l, "name", "") == "行政区乡")
    if l_hi is l_others:
        fail("层对象定位失败：其他乡镇/行政区乡 指向同一图层，请检查 TOC。")

    # ---- 5. 符号 + 定义查询（属性赋值，勿走 CIM definitionQuery）----
    set_sym(l_others, stroke=(100, 100, 100, 3), fill=(0, 0, 0, 0))
    l_others.definitionQuery = "XZQMC <> '{}'".format(a.town)
    set_sym(l_hi, stroke=(139, 0, 0, 1.5), fill=(230, 0, 0, 100), transparency=60)
    l_hi.definitionQuery = "XZQMC = '{}'".format(a.town)
    print("符号/定义查询完成: 其他乡镇(灰线+排除{}) | 行政区乡(红高亮+仅{})".format(a.town, a.town))

    # ---- 5.5 县界渐变突出（默认开启，--no-gradient 关闭为灰细线）----
    # 与区位图2 的镇界渐变同款（复用同目录 county_border_style：玫红虚线主线+双粉晕）。
    # 县域面来源优先级（v3，2026-09 依用户要求：直接用用户提供的图层，不重复建数据）：
    #   1) --county-fc 显式指定的路径；
    #   2) 源地图中已有的「县域_完整」图层（按其 dataSource 添加，直接复用用户数据）；
    #   3) 默认GDB\县域_完整（兼容旧工程）；
    #   4) 均无 -> 由行政区乡源要素类现场融合生成兜底
    #      （Dissolve 输入必须是原始要素类路径，勿用带查询的图层——融合结果会被污染）。
    l_cty_src = next((l for l in src.listLayers()
                      if getattr(l, "name", "") == "县域_完整"), None)
    if a.county_fc:
        if not arcpy.Exists(a.county_fc):
            fail("--county-fc 指定的路径不存在: {}".format(a.county_fc))
        l_cty = tgt.addDataFromPath(a.county_fc)
        print("县界层: 按 --county-fc 添加 {}".format(a.county_fc))
    elif l_cty_src is not None:
        l_cty = tgt.addDataFromPath(l_cty_src.dataSource)
        print("县界层: 直接复用源地图「县域_完整」图层({})".format(l_cty_src.dataSource))
    else:
        county_fc = os.path.join(aprx.defaultGeodatabase, "县域_完整")
        if not arcpy.Exists(county_fc):
            try:
                arcpy.management.Dissolve(lyr_src.dataSource, county_fc)
                print("已融合生成县域面:", county_fc)
            except Exception as ex:
                fail("县域融合失败（{}）：请在源地图放入「县域_完整」图层，或用 --county-fc 指定路径。".format(ex))
        l_cty = tgt.addDataFromPath(county_fc)
        print("县界层: 添加 {}".format(county_fc))
    try:
        l_cty.name = "县界"
    except Exception:
        pass
    if not a.no_gradient:
        try:
            import county_border_style as _cbs
            _ok = _cbs.apply_to_layer(l_cty)
            print("县界渐变突出:", "OK" if _ok else "FAIL(回读不符,回退灰线)")
            if not _ok:
                set_sym(l_cty, stroke=(120, 120, 120, 1), fill=(0, 0, 0, 0))
        except Exception as ex:
            print("[提示] 渐变套用异常({}), 回退灰细线".format(ex))
            set_sym(l_cty, stroke=(120, 120, 120, 1), fill=(0, 0, 0, 0))
    else:
        set_sym(l_cty, stroke=(120, 120, 120, 1), fill=(0, 0, 0, 0))

    # ---- 6. 标注（灰 11pt / 深红 13pt）----
    set_label(l_others, "$feature.XZQMC", 11, (100, 100, 100))
    set_label(l_hi, "$feature.XZQMC", 13, (192, 0, 0))
    print("标注完成")

    # ---- 7. 缩放到全县（图层 extent 投影到视图 SR，规避坐标系坑）----
    av = aprx.activeView
    if av is None or getattr(av, "map", None) is None or av.map.name != tgt.name:
        print("[提示] 当前活动视图不是「{}」，跳过缩放——请切换活动视图或在副本布局中设置相机范围。".format(a.map))
    else:
        zoom_to_layer_extent(av, l_others)
        print("已缩放到全县范围")

    print("图层顺序(上→下):", [getattr(l, "name", "?") for l in tgt.listLayers()])

    # ---- 8. 验证截图 ----
    if not a.no_screenshot:
        if av is None or getattr(av, "map", None) is None or av.map.name != tgt.name:
            print("[提示] 跳过截图（活动视图非目标地图）")
        else:
            out_dir = os.path.join(aprx.homeFolder, "exports")
            os.makedirs(out_dir, exist_ok=True)
            out = os.path.join(out_dir, "{}_{}.png".format(
                a.map, datetime.datetime.now().strftime("%H%M%S")))
            av.exportToPNG(out, 1200, 800)
            print("验证截图:", out)

    print("[OK] 区位图1 构建完成（town={}）".format(a.town))


if __name__ == "__main__":
    main()
