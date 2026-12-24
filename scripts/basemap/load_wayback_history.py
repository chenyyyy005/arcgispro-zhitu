# -*- coding: utf-8 -*-
"""
load_wayback_history.py - 生成 Esri World Imagery Wayback 历史影像 lyrx

输入一个日期(从 list_wayback_dates.py 拿到),生成对应的 .lyrx 图层文件,
可直接拖入 ArcGIS Pro,或用 arcpy 添加到当前地图。

⚠️ 重要变更(v1.1): 用 CIMStandardServiceConnection(XYZ 瓦片) 替代 CIMWMTSServiceConnection,
  因为 WMTS 方式在 Pro 中加载后空白,XYZ 方式实测可靠。
  XYZ URL 从 WMTS ResourceURL 模板转换而来。

用法(Windows 用 py -3，macOS/Linux 用 python3):
    # 先列出可用日期
    py -3 list_wayback_dates.py --latest

    # 生成指定日期的 lyrx(推荐 XYZ 方式)
    py -3 load_wayback_history.py --date 2024-11-18 --output <工作目录>/wayback.lyrx

    # 生成 WMTS 方式(备选,可能在 Pro 中空白)
    py -3 load_wayback_history.py --date 2024-11-18 --output <工作目录>/wayback.lyrx --wmts

    # 生成并加载到显式工程副本底层(禁用 CURRENT)
    "<arcgispro-py3>/python.exe" load_wayback_history.py --date 2024-11-18 -o <工作目录>/wayback.lyrx --load-to-map --project <工作目录>/copy.aprx

    # 不联网,直接用 identifier(WB_2024_R12)生成
    py -3 load_wayback_history.py --identifier WB_2024_R12 --output <工作目录>/wayback.lyrx
"""
import argparse
import json
import os
import sys
from datetime import datetime

# 复用 list_wayback_dates.py 的解析能力
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from list_wayback_dates import fetch_capabilities, parse_releases

# ============ CONFIG ============
WAYBACK_CAPABILITIES_URL = "https://wayback-a.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/WMTS/1.0.0/WMTSCapabilities.xml"
ELEVATION_URI = "CIMPATH=__/ground_surface.json"
# ================================


def slugify(name):
    """把图层名转成 URL-safe slug(用于 CIMPATH URI)。中文/特殊字符->下划线。"""
    import re
    s = re.sub(r"[^a-zA-Z0-9]", "_", name).strip("_")
    s = re.sub(r"_+", "_", s).lower()
    return s or "layer"


def convert_wayback_xyz_url(tile_template):
    """把 WMTS ResourceURL 模板转换为 Pro 的 {level}/{row}/{col} 格式。
    
    输入示例: https://wayback.maptiles.arcgis.com/.../WMTS/1.0.0/{TileMatrixSet}/MapServer/tile/26334/{TileMatrix}/{TileRow}/{TileCol}
    输出示例: https://wayback.maptiles.arcgis.com/.../WMTS/1.0.0/default028mm/MapServer/tile/26334/{level}/{row}/{col}
    """
    url = tile_template
    url = url.replace("{TileMatrixSet}", "default028mm")
    url = url.replace("{TileMatrix}", "{level}")
    url = url.replace("{TileRow}", "{row}")
    url = url.replace("{TileCol}", "{col}")
    return url


def build_layer_document(release, wmts_mode=False):
    """构造 Wayback 历史影像的 lyrx JSON(dict)。

    release: dict,含 identifier/title/date/tile_template/is_latest
    wmts_mode: False=用 XYZ 瓦片方式(默认,实测可靠);True=用 WMTS 方式(备选,可能空白)
    返回:dict,可 json.dumps 成 lyrx 内容。
    """
    identifier = release["identifier"]
    title = release["title"]
    tile_template = release.get("tile_template", "")

    layer_uri = "CIMPATH=__/{slug}.json".format(slug=slugify(title))

    if wmts_mode:
        # ---- WMTS 方式(备选) ----
        service_conn = {
            "type": "CIMWMTSServiceConnection",
            "layerName": identifier,
            "version": "1.0.0",
            "serverConnection": {
                "type": "CIMProjectServerConnection",
                "anonymous": True,
                "hideUserProperty": True,
                "url": WAYBACK_CAPABILITIES_URL,
                "connectionMode": "Consumer",
                "serverType": "WMTS",
                "useDefaultStagingFolder": True,
            },
            "style": "default",
            "imageFormat": "image/jpeg",
        }
        if tile_template:
            service_conn["templateUrl"] = tile_template
    else:
        # ---- XYZ 瓦片方式(默认,实测可靠) ----
        xyz_url = convert_wayback_xyz_url(tile_template) if tile_template else ""
        if not xyz_url:
            raise RuntimeError("release 缺少 tile_template,无法生成 XYZ URL")
        service_conn = {
            "type": "CIMStandardServiceConnection",
            "description": "Esri Wayback {} ({})".format(release.get("date", ""), identifier),
            "serviceType": "1",
            "url": xyz_url,
        }

    layer_def = {
        "type": "CIMTiledServiceLayer",
        "name": title,
        "uRI": layer_uri,
        "sourceModifiedTime": {"type": "TimeInstant"},
        "useSourceMetadata": True,
        "layerElevation": {
            "type": "CIMLayerElevationSurface",
            "elevationSurfaceLayerURI": ELEVATION_URI,
        },
        "layerType": "Operational",
        "showLegends": True,
        "visibility": True,
        "displayCacheType": "Permanent",
        "maxDisplayCacheAge": 5,
        "showPopups": True,
        "serviceLayerID": -1,
        "refreshRate": -1,
        "refreshRateUnit": "esriTimeUnitsSeconds",
        "blendingMode": "Alpha",
        "allowDrapingOnIntegratedMesh": True,
        "serviceConnection": service_conn,
    }

    doc = {
        "type": "CIMLayerDocument",
        "version": "3.0.0",
        "build": 36056,
        "layers": [layer_uri],
        "layerDefinitions": [layer_def],
        "rGBColorProfile": "sRGB IEC61966-2.1",
        "cMYKColorProfile": "U.S. Web Coated (SWOP) v2",
        "elevationSurfaceLayerDefinitions": [_elevation_surface_def()],
    }
    return doc


def _elevation_surface_def():
    """地面高程面定义(固定模板,几乎所有底图 lyrx 都带)。"""
    return {
        "type": "CIMElevationSurfaceLayer",
        "name": "Ground",
        "uRI": ELEVATION_URI,
        "sourceModifiedTime": {"type": "TimeInstant"},
        "useSourceMetadata": True,
        "description": "Ground",
        "expanded": True,
        "layerType": "Operational",
        "showLegends": False,
        "visibility": True,
        "displayCacheType": "Permanent",
        "maxDisplayCacheAge": 5,
        "showPopups": True,
        "serviceLayerID": -1,
        "refreshRate": -1,
        "refreshRateUnit": "esriTimeUnitsSeconds",
        "blendingMode": "Alpha",
        "allowDrapingOnIntegratedMesh": True,
        "elevationMode": "BaseGlobeSurface",
        "verticalExaggeration": 1,
        "color": {"type": "CIMRGBColor", "values": [255, 255, 255, 100]},
        "surfaceTINShadingMode": "Smooth",
    }


def find_release(releases, date=None, identifier=None, latest=False, nearest=None):
    """从 releases 列表里找指定日期、identifier、最新一期或最接近目标日期的期次。"""
    if not releases:
        return None
    if latest:
        return releases[0]
    if nearest:
        try:
            target = datetime.strptime(nearest.strip(), "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("--nearest 日期格式须为 YYYY-MM-DD: {!r}".format(nearest)) from exc
        # releases 按日期降序，距离相同时 min 返回靠前（较新）一期
        return min(
            releases,
            key=lambda r: abs((datetime.strptime(r["date"], "%Y-%m-%d") - target).days),
        )
    for r in releases:
        if date and r["date"] == date:
            return r
        if identifier and r["identifier"].upper() == identifier.upper():
            return r
    return None


def write_lyrx(doc, output_path):
    """把 lyrx dict 写成文件(UTF-8 无 BOM,缩进 2 空格)。"""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return output_path


def load_to_map(lyrx_path, project_path, map_name=None):
    """用 arcpy.mp.LayerFile 把 lyrx 添加到指定工程副本的地图底层并保存。"""
    import arcpy
    if not project_path:
        raise ValueError("--load-to-map 必须配合 --project <工程副本.aprx> 使用，禁止后台使用 CURRENT。")
    aprx = arcpy.mp.ArcGISProject(os.path.abspath(project_path))
    maps = aprx.listMaps(map_name) if map_name else aprx.listMaps()
    if not maps:
        raise RuntimeError("目标工程中未找到指定地图: {}".format(map_name or "(默认首个地图)"))
    map_obj = maps[0]
    lyr_file = arcpy.mp.LayerFile(os.path.abspath(lyrx_path))
    added = map_obj.addLayer(lyr_file, "BOTTOM")
    aprx.save()
    return added, map_obj.name


def main():
    parser = argparse.ArgumentParser(
        description="生成 Esri Wayback 历史影像 lyrx 并(可选)加载到指定工程副本地图底层"
    )
    parser.add_argument("--date", help="历史影像精确日期(YYYY-MM-DD,从 list_wayback_dates.py 拿)")
    parser.add_argument("--latest", action="store_true", help="直接选择最新一期历史影像（免先跑 list_wayback_dates.py）")
    parser.add_argument("--nearest", metavar="YYYY-MM-DD", help="选择距离指定日期最近的一期历史影像（单步匹配）")
    parser.add_argument("--identifier", help="直接用 Wayback 标识(如 WB_2024_R12),跳过日期匹配")
    parser.add_argument("--output", "-o", help="输出的 .lyrx 路径(不指定则在当前目录生成)")
    parser.add_argument("--load-to-map", action="store_true", help="生成后通过 LayerFile 加载到指定工程副本底层")
    parser.add_argument("--project", help="配合 --load-to-map 使用的 .aprx 工程副本路径(禁用 CURRENT)")
    parser.add_argument("--map", dest="map_name", help="配合 --load-to-map 使用的目标地图名(默认首个地图)")
    parser.add_argument("--wmts", action="store_true", help="用 WMTS 连接方式(备选,Pro 中可能空白);默认用 XYZ 瓦片方式")
    parser.add_argument("--refresh", action="store_true", help="强制刷新 Capabilities 缓存")
    args = parser.parse_args()

    selectors = sum(bool(x) for x in (args.date, args.identifier, args.latest, args.nearest))
    if selectors == 0:
        print("[ERROR] 必须指定 --date、--latest、--nearest 或 --identifier 之一。", file=sys.stderr)
        print("        也可先跑 list_wayback_dates.py 看可用日期。", file=sys.stderr)
        sys.exit(2)
    if selectors > 1:
        print("[ERROR] --date / --latest / --nearest / --identifier 只能选其一。", file=sys.stderr)
        sys.exit(2)
    if args.nearest:
        try:
            datetime.strptime(args.nearest.strip(), "%Y-%m-%d")
        except ValueError:
            print("[ERROR] --nearest 日期格式无效（须为 YYYY-MM-DD）：{}".format(args.nearest), file=sys.stderr)
            sys.exit(2)

    try:
        # 1. 解析 Capabilities 找对应 release(需联网;离线场景用 --identifier + 缓存)
        print("[1/4] 获取 Wayback Capabilities ...")
        xml_text, source_label = fetch_capabilities(force_refresh=args.refresh)
        releases = parse_releases(xml_text)
        print("      数据来源:{}".format(source_label))
        print("      共 {} 期".format(len(releases)))

        release = find_release(
            releases,
            date=args.date,
            identifier=args.identifier,
            latest=args.latest,
            nearest=args.nearest,
        )
        if not release:
            print("[ERROR] 未找到匹配的历史影像:", file=sys.stderr)
            if args.date:
                print("        日期 {} 不在 Wayback 时间点列表中。".format(args.date), file=sys.stderr)
                print("        Wayback 不是每天都有,是按更新批次发布的。", file=sys.stderr)
            else:
                print("        标识 {} 不存在。".format(args.identifier), file=sys.stderr)
            print("        先跑 list_wayback_dates.py 看可用日期/标识。", file=sys.stderr)
            sys.exit(1)

        print("[2/4] 匹配到:{} ({})".format(release["date"], release["identifier"]))

        # 2. 构造 lyrx(默认 XYZ 方式,--wmts 切换为 WMTS 方式)
        doc = build_layer_document(release, wmts_mode=args.wmts)
        mode_label = "WMTS(备选)" if args.wmts else "XYZ瓦片(推荐)"

        # 3. 写文件
        if not args.output:
            safe_id = release["identifier"]
            args.output = os.path.abspath("{}_{}.lyrx".format(safe_id, release["date"]))
        write_lyrx(doc, args.output)
        print("[3/4] lyrx 已生成({}):{}".format(mode_label, args.output))

        # 4. 可选加载
        if args.load_to_map:
            print("[4/4] 加载到工程副本地图底层 ...")
            _, loaded_map = load_to_map(args.output, args.project, args.map_name)
            print("      [OK] 已通过 LayerFile 添加到地图 [{}] 底层并保存副本。".format(loaded_map))
        else:
            print("[4/4] 跳过加载(--load-to-map 未设)。可用 LayerFile 加载或拖入 ArcGIS Pro。")

        print("\n[完成] 图层名:{}".format(release["title"]))

    except Exception as e:
        print("[ERROR] {}".format(e), file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
