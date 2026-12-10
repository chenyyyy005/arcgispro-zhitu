"""探测当前 Pro 工程里的 DEM（栅格）路径——v7 新增，步骤0.5 调用。

动机：relief_dem.py 接受本地 .tif 路径或工程栅格图层名。本次实测发现：
- LLM 记不清 DEM 到底在哪个工程目录；手动抄 --dem "dem_mosaic.tif"
  会落到默认 GDB 失败，再回地图查 dataSource 才能拿到真实绝对路径。
- 把探测前置到步骤0.5：扫所有地图的 raster 图层，命中一个就返回
  DEM_PATH=<abs_path>（脚本输出末行），供步骤5 直接拼 --dem 用。

用法：
  python scripts/location/find_dem.py   # 全工程扫，按关键字筛，命中多个全列
  --name <关键字>                       # 仅看含该字（不区分大小写）的图层
  --prefer-keyword                      # 强制只用关键字筛（不区分大小写），
                                        #   命中 0 时再退回到全 raster 列表
  --allow-multi                         # 命中多个不报错，全列（供后续 question 弹窗）

输出：
  命中 1 个：末行 `DEM_PATH=<abs_path>`   DEM_NAME=<lyr.name>
  命中 N 个：列表全打，末行不输出 DEM_PATH；
             --allow-multi 不传时 exit code 2 提示用 --name 缩范围或问用户
  命中 0 个：exit code 2 提示用户提供绝对路径

支持的栅格源：
  - 本地 .tif/.tiff/.img/.dat/.bil/.jpg/.png 单文件
  - GDB/.gdb 内的栅格要素类或镶嵌数据集
  - Pro 工程已加载的栅格图层（dataSource 是上面任一）

坑（实测）：
  - 镶嵌数据集（Mosaic Dataset）的 dataSource 是 GDB 根路径而非具体文件，
    arcpy.Exists(GDB\\md) 仍判定 True，可直接给 relief_dem。
  - 一些栅格图层 lyr.dataSource 含 .crf（云栅格格式），relieve_dem 也认。
  - 列表层时个别包装对象没有 .name（FeatureLayer 子类），按 try/except 跳过。
"""
import argparse
import os
import sys

import arcpy


KW_DEFAULT = ("dem", "gdem", "srtm", "dtm", "aster", "alos", "copernicus")


def _is_raster_layer(lyr):
    """判定一个 Layer 是否为栅格。listLayers 里 FeatureLayer/GroupLayer/RasterLayer 都可能混入。"""
    try:
        if lyr.isGroupLayer:
            return False
        if lyr.isFeatureLayer:
            return False
    except Exception:
        return False
    # 进一步看 dataSource 是否指向栅格
    try:
        ds = lyr.dataSource
    except Exception:
        return False
    if not ds:
        return False
    low = ds.lower()
    if low.endswith((".tif", ".tiff", ".img", ".dat", ".bil", ".jpg", ".png", ".crf")):
        return True
    if ".gdb" in low:
        return True
    return False


def _scan(aprx):
    """返回 [(lyr_name, dataSource, map_name)] 列表，去重。"""
    seen = {}  # dataSource -> (name, map)
    for m in aprx.listMaps():
        for lyr in m.listLayers():
            if not _is_raster_layer(lyr):
                continue
            try:
                ds = lyr.dataSource
                nm = lyr.name
            except Exception:
                continue
            if not ds:
                continue
            # 同源栅格去重（一个图层被加进多张地图也只算 1 次）
            key = os.path.normcase(os.path.abspath(ds)) if os.path.isabs(ds) else ds.lower()
            if key in seen:
                continue
            seen[key] = (nm, m.name, ds)
    return list(seen.values())


def _score(item, kw_set, prefer_kw):
    """命中打分：含任一关键字 +100，文件后缀是 tif/tiff +20，GDB 内 +10。"""
    nm, mp, ds = item
    blob = (nm + "|" + ds).lower()
    score = 0
    hit_kw = [k for k in kw_set if k in blob]
    if hit_kw:
        score += 100 + len(hit_kw)
    if prefer_kw and not hit_kw:
        return -1
    low = ds.lower()
    if low.endswith((".tif", ".tiff")):
        score += 20
    elif low.endswith((".img", ".crf")):
        score += 10
    if ".gdb" in low:
        score += 10
    return score


def main():
    ap = argparse.ArgumentParser(description="探测工程内 DEM 栅格路径")
    ap.add_argument("--name", default=None, help="只看含该字（不区分大小写）的图层名/路径")
    ap.add_argument("--prefer-keyword", action="store_true",
                    help="仅含关键字的才算候选，否则退回到全 raster 列表")
    ap.add_argument("--allow-multi", action="store_true",
                    help="命中多个不报错，全列；不传则 exit code 2")
    ap.add_argument("--keywords", default=",".join(KW_DEFAULT),
                    help="自定义关键字列表，逗号分隔（覆盖默认）")
    args = ap.parse_args()

    aprx = arcpy.mp.ArcGISProject("CURRENT")
    items = _scan(aprx)

    if not items:
        print("[FAIL] 工程内未找到任何栅格图层。请提供 DEM 绝对路径（含 .tif/.img/.gdb\\xxx 等格式）")
        sys.exit(2)

    # 先按 --name 过滤
    if args.name:
        nlow = args.name.lower()
        items = [it for it in items if nlow in (it[0] + "|" + it[2]).lower()]

    kw_set = tuple(k.strip().lower() for k in args.keywords.split(",") if k.strip())
    scored = [(_score(it, kw_set, args.prefer_keyword), it) for it in items]
    scored = [(s, it) for s, it in scored if s >= 0]
    if not scored:
        # 关键字模式下退回到全列表（仅非 prefer 模式）
        if args.prefer_keyword:
            print("[FAIL] --prefer-keyword 模式下无候选。降级方案：去掉 --prefer-keyword 重跑，"
                  "或在候选里挑一个")
            for nm, mp, ds in items:
                print(f"  - map={mp} layer={nm} ds={ds}")
            sys.exit(2)
        scored = [(0, it) for it in items]

    scored.sort(key=lambda x: (-x[0], x[1][0]))
    picked = [it for _, it in scored]

    print(f"[INFO] 扫描到 {len(picked)} 个栅格源（已去重）")
    for i, (nm, mp, ds) in enumerate(picked, 1):
        flag = "  * " if i == 1 else "    "
        print(f"{flag}[{i}] map={mp}  layer={nm}")
        print(f"        ds={ds}")

    if len(picked) == 1:
        nm, mp, ds = picked[0]
        print()
        print(f"DEM_NAME={nm}")
        print(f"DEM_PATH={ds}")
        print("[OK] 单候选；上面 DEM_PATH 直接给 relief_dem.py --dem 用")
        return

    if not args.allow_multi:
        print()
        print(f"[FAIL] 命中 {len(picked)} 个候选。请二选一：")
        print("  1) --name <关键字> 缩范围（如 --name aster）")
        print("  2) --allow-multi 全列出后由用户/LLM 挑一个")
        sys.exit(2)

    # --allow-multi 模式：不输出 DEM_PATH，让调用方决定
    print()
    print(f"[INFO] --allow-multi：列出 {len(picked)} 个候选，调用方自行挑一个")


if __name__ == "__main__":
    main()