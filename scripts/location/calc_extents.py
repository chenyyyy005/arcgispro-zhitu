# -*- coding: utf-8 -*-
"""计算区位图三图套所需的全部范围参数（步骤2 固化脚本）。

用法（ArcPy Python）:
  python scripts/location/calc_extents.py --town 花园镇 --village 火星村

  可选参数：
    --map 地图名          图层所在地图名，默认取当前活动地图
    --town-layer 名称     乡镇图层名，默认「行政区乡」（乡镇名字段 XZQMC）
    --village-layer 名称  村图层名，默认「行政区村」（村名字段 ZLDWMC、村代码 ZLDWDM）
    --zoom 倍数           村详图范围放大倍数（中心不变、边长×倍数），默认 1.5

输出：人类可读摘要 + 末尾一行 JSON（EXTENTS_JSON=...），供后续步骤程序化取数。
  字段：county/town/village/village_detail（数据坐标系 extent 字典）、
        crs{wkid,name}、town_code、villages_in_town（数量）。
  注：区位图3 的最终窗口以 relief_dem.py 输出的 .legend.json 为准（真相源），
  此处 village_detail 仅作参考核对。

校验（任一失败即退出码 2 并给出诊断）：
  1. 图层存在；2. 目标乡镇唯一；3. 目标村唯一且隶属目标镇（村代码前9位=镇代码）。
"""
import sys, json, argparse

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import arcpy


def fail(msg):
    print("[FAIL] " + msg)
    sys.exit(2)


def fmt(e):
    return "XMin={:.2f} YMin={:.2f} XMax={:.2f} YMax={:.2f}".format(
        e.XMin, e.YMin, e.XMax, e.YMax)


def ext_dict(e):
    return {"xmin": round(e.XMin, 2), "ymin": round(e.YMin, 2),
            "xmax": round(e.XMax, 2), "ymax": round(e.YMax, 2)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--town", required=True, help="目标乡镇名（如 花园镇）")
    p.add_argument("--village", required=True, help="目标村名（如 火星村）")
    p.add_argument("--map", default=None, help="图层所在地图名，默认活动地图")
    p.add_argument("--town-layer", default="行政区乡")
    p.add_argument("--village-layer", default="行政区村")
    p.add_argument("--zoom", type=float, default=1.5, help="村详图范围放大倍数")
    a = p.parse_args()

    aprx = arcpy.mp.ArcGISProject("CURRENT")
    m = aprx.activeMap if not a.map else aprx.listMaps(a.map)[0]

    # ---- 1. 图层存在性 ----
    lt = next((l for l in m.listLayers() if getattr(l, "name", "") == a.town_layer), None)
    lv = next((l for l in m.listLayers() if getattr(l, "name", "") == a.village_layer), None)
    if lt is None:
        fail("地图「{}」中找不到图层「{}」；现有图层：{}".format(
            m.name, a.town_layer, [getattr(l, 'name', '?') for l in m.listLayers()]))
    if lv is None:
        fail("地图「{}」中找不到图层「{}」".format(m.name, a.village_layer))

    sr = arcpy.Describe(lt).spatialReference
    print("数据坐标系: {} | WKID: {}".format(sr.name, sr.factoryCode))

    # ---- 2. 目标乡镇唯一性 + 代码 + 范围 ----
    rows = [r for r in arcpy.da.SearchCursor(lt, ["XZQDM", "SHAPE@"],
                                             "XZQMC = '{}'".format(a.town))]
    if len(rows) != 1:
        fail("乡镇「{}」匹配 {} 条（应唯一）。请核对名称或数据。".format(a.town, len(rows)))
    town_code, g_town = rows[0][0], rows[0][1]
    e_town = g_town.extent

    # ---- 3. 全县范围（乡图层全图） ----
    e_county = arcpy.Describe(lt).extent

    # ---- 4. 目标村唯一性 + 隶属校验 + 范围 ----
    rows = [r for r in arcpy.da.SearchCursor(lv, ["ZLDWDM", "SHAPE@"],
                                             "ZLDWMC = '{}'".format(a.village))]
    if len(rows) != 1:
        fail("村「{}」匹配 {} 条（应唯一）。请核对名称或数据。".format(a.village, len(rows)))
    vill_code, g_vill = rows[0][0], rows[0][1]
    if not vill_code.startswith(town_code[:9]):
        fail("村「{}」(代码{}) 不隶属「{}」(代码{})，请检查目标。".format(
            a.village, vill_code, a.town, town_code))
    e_vill = g_vill.extent

    # ---- 5. 村详图范围（中心不变，边长×zoom） ----
    cx, cy = (e_vill.XMin + e_vill.XMax) / 2, (e_vill.YMin + e_vill.YMax) / 2
    w = (e_vill.XMax - e_vill.XMin) * a.zoom
    h = (e_vill.YMax - e_vill.YMin) * a.zoom
    e_detail = arcpy.Extent(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)

    # ---- 7. 镇内村数量（用于区位图2口径验证） ----
    n_vill = sum(1 for _ in arcpy.da.SearchCursor(
        lv, ["ZLDWDM"], "ZLDWDM LIKE '{}%'".format(town_code[:9])))

    # ---- 摘要输出 ----
    print()
    print("[全县范围]   ", fmt(e_county))
    print("[{}范围] ".format(a.town), fmt(e_town))
    print("[{}范围] ".format(a.village), fmt(e_vill))
    print("[村详图范围x{}] ".format(a.zoom), fmt(e_detail))
    print()
    print("乡镇代码:", town_code, "| 村代码:", vill_code)
    print("镇内村数量:", n_vill)

    out = {
        "crs": {"name": sr.name, "wkid": int(sr.factoryCode)},
        "county": ext_dict(e_county),
        "town": ext_dict(e_town),
        "village": ext_dict(e_vill),
        "village_detail": ext_dict(e_detail),
        "town_code": town_code,
        "villages_in_town": n_vill,
    }
    print("EXTENTS_JSON=" + json.dumps(out, ensure_ascii=False))
    print("[OK] 范围计算完成")


if __name__ == "__main__":
    main()
