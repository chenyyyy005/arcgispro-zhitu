#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_layout.py —— 区位图布局合成

前提：已在工程副本中导入或建好三面板布局（如本地自备 `区位图.pagx`），再跑本脚本完成剩余三件事：
  2) 三图框改绑地图  3) 相机设置  4) 面板标题按镇名/村名改名

用法（在 Pro 内置 ArcPy 活动工程或改写为显式工程副本后运行）：
  python scripts/location/build_layout.py --layout 区位图 --town 示例镇 --village 示例村

面板对应关系（与模板几何一致：左上小框/左下小框/右主框）：
  地图框   -> 区位图1（镇在全县）   标题_县
  地图框 1 -> 区位图2（村在全镇）   标题_镇
  地图框 2 -> 区位图3（村DEM详图）  标题_村

行为（幂等，可重复跑，跑一遍即刷新绑定/相机/标题）：
  1. 定位布局（--layout，默认 区位图）
  2. 改绑：mf.map = aprx.listMaps(name)[0]
     【坑】CIM 路 cim.map = Map对象 后 setDefinition 序列化崩溃
     ('MappingMapObject' object has no attribute 'X')，务必用 mf.map 直接赋值
  3. 相机：全县范围=行政区乡全量（或 --county-fc 县域融合层）/ 镇域=XZQMC=town /
     村窗口=默认GDB/QWT3_DEM.legend.json 的 window（无 json 回退 村要素范围中心不变×--zoom 1.5）。
     范围一律 projectAs 到各图框绑定地图的 SR（区位图1/2 因天地图底图是 3857！勿拿 4526
     坐标直怼 setExtent），四周各留 2.5% 边距；设置后按 期望比例=max(宽比,高比)×1.05 回读自检
  4. 标题：模板自带占位标题元素（标题_县/标题_镇/标题_村），text 属性直接改写；
     默认模板 "{town}在全县的位置" / "{village}在全镇的位置" / "{village}地形图"，
     --title-county/--title-town/--title-village 可整句覆盖（支持 {town}/{village} 占位符）
  5. 图例 PNG 重连：pagx 图片元素存绝对路径，换电脑模板路径失效——
     每次把名为「图例_高程」的图片元素 sourceURL 重指到本机
     工程目录/exports/dem_legend.png（make_dem_legend_png.py 生成）；
     元素缺失时 WARN（首次需用户在 Pro 插图并命名 图例_高程 后存回模板）
  6. 自检：绑定名、比例尺比值（0.9~1.12 合格）、标题文本回读
  7. 导出 150dpi PNG 验收图到 工程目录/exports/（--no-export 关闭）

失败退出码 2 且带 [FAIL] 诊断。
"""
import argparse
import json
import os
import sys
import time


def fail(msg):
    print("[FAIL] " + msg)
    sys.exit(2)


def main():
    ap = argparse.ArgumentParser(description="区位图三图框布局合成")
    ap.add_argument("--layout", default="区位图", help="布局名（默认 区位图）")
    ap.add_argument("--town", required=True, help="乡镇名")
    ap.add_argument("--village", required=True, help="村名")
    ap.add_argument("--map-county", default="区位图1")
    ap.add_argument("--map-town", default="区位图2")
    ap.add_argument("--map-village", default="区位图3")
    ap.add_argument("--frame-county", default="地图框")
    ap.add_argument("--frame-town", default="地图框 1")
    ap.add_argument("--frame-village", default="地图框 2")
    ap.add_argument("--title-county", default="{town}在全县的位置")
    ap.add_argument("--title-town", default="{village}在全镇的位置")
    ap.add_argument("--title-village", default="{village}地形图")
    ap.add_argument("--town-layer", default="行政区乡")
    ap.add_argument("--village-layer", default="行政区村")
    ap.add_argument("--town-field", default="XZQMC", help="乡镇名字段")
    ap.add_argument("--village-field", default="ZLDWMC", help="村名字段")
    ap.add_argument("--county-fc", default=None, help="县域融合要素类/图层（缺省用 行政区乡 全量范围）")
    ap.add_argument("--zoom", type=float, default=1.5, help="无 legend.json 时村窗口放大倍数")
    ap.add_argument("--legend", default=None, help="QWT3_DEM.legend.json 路径（缺省 默认GDB/QWT3_DEM.legend.json）")
    ap.add_argument("--margin", type=float, default=0.025, help="图框边距比例（单侧，默认 0.025）")
    ap.add_argument("--dpi", type=int, default=150, help="验证导出分辨率（默认 150）")
    ap.add_argument("--scale-tol", type=float, default=0.12, help="相机比例尺比值自检容差（默认 0.12，即 0.88~1.12）")
    ap.add_argument("--legend-png", default=None,
                    help="DEM 高程图例 PNG 本机路径（默认 工程目录/exports/dem_legend.png）")
    ap.add_argument("--no-export", action="store_true", help="不导出验证 PNG")
    args = ap.parse_args()

    import arcpy

    aprx = arcpy.mp.ArcGISProject("CURRENT")

    # ---------- 1. 布局 ----------
    layouts = aprx.listLayouts(args.layout)
    if not layouts:
        fail(f"布局「{args.layout}」不存在——请先在工程副本中导入或创建布局并命名为 {args.layout}")
    lyt = layouts[0]

    # ---------- 2. 改绑 ----------
    maps = {m.name: m for m in aprx.listMaps()}
    frames = {}
    for f in lyt.listElements("MAPFRAME_ELEMENT"):
        frames[f.name] = f
    binding = [(args.frame_county, args.map_county, "县"),
               (args.frame_town, args.map_town, "镇"),
               (args.frame_village, args.map_village, "村")]
    for fname, mname, tag in binding:
        if fname not in frames:
            fail(f"图框「{fname}」不存在，布局实际图框: {list(frames)}")
        if mname not in maps:
            fail(f"地图「{mname}」不存在，工程实际地图: {list(maps)}")
        frames[fname].map = maps[mname]
        print(f"  改绑: {fname}({tag}) -> {mname}")

    # ---------- 3. 计算三级范围（数据 SR） ----------
    def find_layer(name):
        for m in aprx.listMaps():
            for l in m.listLayers():
                try:
                    if l.name == name and l.isFeatureLayer:
                        return l
                except Exception:
                    pass
        return None

    def union_extent(fc_path, where=None):
        ext = None
        with arcpy.da.SearchCursor(fc_path, ["SHAPE@"], where_clause=where) as cur:
            for (shp,) in cur:
                if shp is None:
                    continue
                e = shp.extent
                if ext is None:
                    ext = [e.XMin, e.YMin, e.XMax, e.YMax]
                else:
                    ext = [min(ext[0], e.XMin), min(ext[1], e.YMin),
                           max(ext[2], e.XMax), max(ext[3], e.YMax)]
        if ext is None:
            return None
        return tuple(ext)

    town_lyr = find_layer(args.town_layer)
    if town_lyr is None:
        fail(f"找不到图层「{args.town_layer}」")
    town_fc = town_lyr.dataSource
    sr_data = arcpy.Describe(town_fc).spatialReference

    # 县：优先 --county-fc / 县域_完整 图层，否则 行政区乡 全量并集
    county_src = args.county_fc
    if county_src is None:
        cand = find_layer("县域_完整")
        if cand is not None:
            county_src = cand.dataSource
    if county_src is not None and arcpy.Exists(county_src):
        ext_county = union_extent(county_src)
    else:
        ext_county = union_extent(town_fc)
    if ext_county is None:
        fail("全县范围计算失败（行政区乡无要素？）")

    ext_town = union_extent(town_fc, f"{args.town_field} = '{args.town}'")
    if ext_town is None:
        fail(f"图层「{args.town_layer}」中找不到 {args.town_field}='{args.town}' 的要素")

    # 村：优先 legend.json 的 window（与区位图3 显示窗口一致），回退 村要素×zoom
    legend = args.legend
    if legend is None:
        legend = os.path.join(aprx.defaultGeodatabase, "QWT3_DEM.legend.json")
    ext_village = None
    sr_village_wkid = None
    if os.path.exists(legend):
        try:
            with open(legend, encoding="utf-8") as f:
                lg = json.load(f)
            ext_village = tuple(lg["window"])
            if lg.get("sr_wkid"):
                sr_village_wkid = int(lg["sr_wkid"])
            print(f"  村窗口取自 legend.json: {os.path.basename(legend)}")
        except Exception as e:
            print(f"  [WARN] legend.json 读取失败({e})，回退村要素×{args.zoom}")
    if ext_village is None:
        vlyr = find_layer(args.village_layer)
        if vlyr is None:
            fail(f"找不到图层「{args.village_layer}」且无 legend.json")
        ev = union_extent(vlyr.dataSource, f"{args.village_field} = '{args.village}'")
        if ev is None:
            fail(f"图层「{args.village_layer}」中找不到 {args.village_field}='{args.village}'")
        cx, cy = (ev[0] + ev[2]) / 2, (ev[1] + ev[3]) / 2
        hw = max(ev[2] - ev[0], ev[3] - ev[1]) * args.zoom / 2
        ext_village = (cx - hw, cy - hw, cx + hw, cy + hw)

    print(f"  全县: {ext_county[0]:.0f},{ext_county[1]:.0f} ~ {ext_county[2]:.0f},{ext_county[3]:.0f}")
    print(f"  镇域: {ext_town[0]:.0f},{ext_town[1]:.0f} ~ {ext_town[2]:.0f},{ext_town[3]:.0f}")
    print(f"  村窗: {ext_village[0]:.0f},{ext_village[1]:.0f} ~ {ext_village[2]:.0f},{ext_village[3]:.0f}")

    # ---------- 3b. 逐图框设相机（投影到图框地图 SR + 边距 + 比例自检） ----------
    sr_data_sr = arcpy.SpatialReference(sr_data.factoryCode) if sr_data.factoryCode else sr_data
    sr_village_sr = arcpy.SpatialReference(sr_village_wkid) if sr_village_wkid else sr_data_sr
    page_unit_to_m = {
        "MILLIMETER": 0.001,
        "CENTIMETER": 0.01,
        "INCH": 0.0254,
        "POINT": 0.0254 / 72.0,
    }
    p_unit = str(getattr(lyt, "pageUnits", "MILLIMETER") or "MILLIMETER").upper()
    page_m_per_unit = page_unit_to_m.get(p_unit, 0.001)

    def set_camera(frame_name, ext, ext_sr=None):
        mf = frames[frame_name]
        msr = mf.map.spatialReference
        src_sr = ext_sr if ext_sr is not None else sr_data_sr
        arr = arcpy.Array([arcpy.Point(ext[0], ext[1]), arcpy.Point(ext[2], ext[1]),
                           arcpy.Point(ext[2], ext[3]), arcpy.Point(ext[0], ext[3])])
        poly = arcpy.Polygon(arr, src_sr).projectAs(msr)
        e = poly.extent
        dx = (e.XMax - e.XMin) * args.margin
        dy = (e.YMax - e.YMin) * args.margin
        mf.camera.setExtent(arcpy.Extent(e.XMin - dx, e.YMin - dy, e.XMax + dx, e.YMax + dy))
        actual = mf.camera.scale
        if getattr(msr, "type", "") == "Geographic" or not getattr(msr, "metersPerUnit", 0):
            print(f"  相机 {frame_name}: scale={actual:,.0f}（地理坐标系，跳过米制比例尺比值校验）")
            return True
        mpu = float(msr.metersPerUnit)
        w_m = (e.XMax - e.XMin) * (1 + 2 * args.margin) * mpu
        h_m = (e.YMax - e.YMin) * (1 + 2 * args.margin) * mpu
        w_page_m = mf.elementWidth * page_m_per_unit
        h_page_m = mf.elementHeight * page_m_per_unit
        if w_page_m <= 0 or h_page_m <= 0:
            print(f"  [WARN] 相机 {frame_name}: 图框尺寸非正，跳过比例尺比值校验")
            return True
        expect = max(w_m / w_page_m, h_m / h_page_m)
        if expect <= 0:
            print(f"  [WARN] 相机 {frame_name}: 退化零范围（expect=0），跳过比例尺比值校验")
            return True
        ratio = actual / expect
        lo_ok, hi_ok = 1.0 - args.scale_tol, 1.0 + args.scale_tol
        flag = "OK" if lo_ok <= ratio <= hi_ok else "需复核"
        print(f"  相机 {frame_name}: scale={actual:,.0f} 期望≈{expect:,.0f} 比值={ratio:.3f} {flag}")
        return flag == "OK"

    ok1 = set_camera(args.frame_county, ext_county, sr_data_sr)
    ok2 = set_camera(args.frame_town, ext_town, sr_data_sr)
    ok3 = set_camera(args.frame_village, ext_village, sr_village_sr)

    # ---------- 4. 面板标题 ----------
    titles = {"标题_县": args.title_county, "标题_镇": args.title_town, "标题_村": args.title_village}
    texs = {t.name: t for t in lyt.listElements("TEXT_ELEMENT")}
    for ename, template in titles.items():
        if ename not in texs:
            print(f"  [WARN] 标题元素「{ename}」不存在（模板未带？可用 pro_layout add_text 补），跳过")
            continue
        new = template.format(town=args.town, village=args.village)
        texs[ename].text = new
        back = texs[ename].text
        print(f"  标题 {ename} -> 「{back}」 {'OK' if back == new else '回读不一致!'}")

    # ---------- 5. 图例 PNG 重连（v5.3） ----------
    # pagx 的图片元素存绝对路径（Pro 另有内嵌副本 referenceURI，setDefinition 重设即刷新），
    # 换电脑模板路径失效——每次把名为「图例_高程」的图片元素重连到本机刚生成的 PNG。
    # 【坑】sourceURL 在 cim.graphic（CIMPictureGraphic）上，不在元素顶层——写错层级静默无效。
    legend_png = args.legend_png or os.path.join(os.path.dirname(aprx.filePath), "exports", "dem_legend.png")
    if os.path.exists(legend_png):
        reconnected = 0
        for el in lyt.listElements("PICTURE_ELEMENT"):
            if el.name == "图例_高程":
                cim = el.getDefinition("V3")
                url = os.path.abspath(legend_png)
                changed = getattr(cim.graphic, "sourceURL", None) != url
                cim.graphic.sourceURL = url
                el.setDefinition(cim)
                reconnected += 1
                print(f"  图例图片重连: {url} {'(已更新)' if changed else '(原本一致)'}")
        if reconnected == 0:
            print("  [WARN] 未找到名为「图例_高程」的图片元素——首次使用请在 Pro 中插入图片并命名 图例_高程 后存回模板")
    else:
        print(f"  [WARN] 图例 PNG 不存在({legend_png})——先跑 make_dem_legend_png.py")

    # ---------- 5/6. 导出验证 ----------
    if not args.no_export:
        out_dir = os.path.join(os.path.dirname(aprx.filePath), "exports")
        os.makedirs(out_dir, exist_ok=True)
        out_png = os.path.join(out_dir, f"{args.layout}_{time.strftime('%H%M%S')}.png")
        lyt.exportToPNG(out_png, resolution=args.dpi)
        print(f"验证截图: {out_png}")

    if ok1 and ok2 and ok3:
        print(f"[OK] 布局「{args.layout}」合成完成（town={args.town} village={args.village}）")
    else:
        print("[WARN] 相机自检有偏差，布局仍已设置——请看验证截图人工复核")
        sys.exit(0)


if __name__ == "__main__":
    main()
