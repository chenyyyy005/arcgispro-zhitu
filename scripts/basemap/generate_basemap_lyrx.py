# -*- coding: utf-8 -*-
"""
generate_basemap_lyrx.py - 生成在线底图的 .lyrx 图层文件(Key 作参数传入,不硬编码)

支持:
  1. 预置底图清单(天地图/高德/Google/MapBox/Esri 海洋地形等),用 --basemap <id> 选
  2. 自定义 XYZ 瓦片 URL(--custom-url + --layer-name)
  3. 自定义 WMTS 服务(--custom-wmts + --layer-name)
  4. 自定义 AGS MapServer(--custom-ags + --layer-name)

API Key 安全:预置模板用 __API_KEY__ 占位符,优先从本机环境变量读取 Key
(TIANDITU_KEY / MAPBOX_ACCESS_TOKEN / AMAP_KEY),避免在命令行或聊天记录中暴露明文;
--key 仅作显式覆盖保留。生成的 lyrx 文件留在用户工作目录,skill 包内无任何真实 Key。

用法(Windows 用 py -3，macOS/Linux 用 python3):
    # 天地图影像(优先读取环境变量 TIANDITU_KEY)
    py -3 generate_basemap_lyrx.py --basemap tianditu_img -o <工作目录>/tianditu_img.lyrx

    # 高德影像(可不传 Key)
    py -3 generate_basemap_lyrx.py --basemap gaode_img -o <工作目录>/gaode.lyrx

    # Esri 世界海洋底图(无需 Key)
    py -3 generate_basemap_lyrx.py --basemap esri_ocean -o <工作目录>/ocean.lyrx

    # 自定义 XYZ 瓦片
    py -3 generate_basemap_lyrx.py --custom-url "https://example.com/{z}/{x}/{y}.png" --layer-name 自定义底图 -o out.lyrx

    # 生成并加载到显式工程副本底层(禁用 CURRENT)
    "<arcgispro-py3>/python.exe" generate_basemap_lyrx.py --basemap tianditu_img -o <工作目录>/img.lyrx --load-to-map --project <工作目录>/copy.aprx
"""
import argparse
import json
import os
import sys
import re

ELEVATION_URI = "CIMPATH=__/ground_surface.json"

# ============ 预置底图清单 ============
# 来源:CCTool Data/Layers/ImageLayer/*.lyrx 提炼。
# Key 一律用 __API_KEY__ 占位符,生成时由 --key 参数替换。
# url_type: standard(XYZ 瓦片)/ wmts / ags
# layer_type: Operational(业务层,叠底图)/ BasemapBackground(底图背景层)
BASEMAP_PRESETS = {
    # --- 天地图(需 Key,球面墨卡托 img_w/vec_w/ter_w)---
    "tianditu_img": {
        "name": "天地图-影像地图(球面墨卡托投影)",
        "url": "https://t0.tianditu.gov.cn/img_w/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=img&STYLE=default&FORMAT=tiles&TILEMATRIXSET=w&TILEMATRIX={level}&TILEROW={row}&TILECOL={col}&tk=__API_KEY__",
        "url_type": "standard",
        "layer_type": "Operational",
        "needs_key": True,
        "crs": "EPSG:3857",
        "desc": "天地图影像(球面墨卡托)",
    },
    "tianditu_img_c": {
        "name": "天地图-影像地图(经纬度投影)",
        "url": "https://t0.tianditu.gov.cn/img_c/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=img&STYLE=default&FORMAT=tiles&TILEMATRIXSET=c&TILEMATRIX={level}&TILEROW={row}&TILECOL={col}&tk=__API_KEY__",
        "url_type": "standard",
        "layer_type": "Operational",
        "needs_key": True,
        "crs": "EPSG:4326",
        "desc": "天地图影像(经纬度)",
    },
    "tianditu_vec": {
        "name": "天地图-矢量地图(球面墨卡托投影)",
        "url": "https://t0.tianditu.gov.cn/vec_w/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=vec&STYLE=default&FORMAT=tiles&TILEMATRIXSET=w&TILEMATRIX={level}&TILEROW={row}&TILECOL={col}&tk=__API_KEY__",
        "url_type": "standard",
        "layer_type": "Operational",
        "needs_key": True,
        "crs": "EPSG:3857",
        "desc": "天地图矢量",
    },
    "tianditu_ter": {
        "name": "天地图-地形地图(球面墨卡托投影)",
        "url": "https://t0.tianditu.gov.cn/ter_w/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=ter&STYLE=default&FORMAT=tiles&TILEMATRIXSET=w&TILEMATRIX={level}&TILEROW={row}&TILECOL={col}&tk=__API_KEY__",
        "url_type": "standard",
        "layer_type": "Operational",
        "needs_key": True,
        "crs": "EPSG:3857",
        "desc": "天地图地形",
    },
    "tianditu_img_anno": {
        "name": "天地图-影像注记(球面墨卡托投影)",
        "url": "https://t0.tianditu.gov.cn/cia_w/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=cia&STYLE=default&FORMAT=tiles&TILEMATRIXSET=w&TILEMATRIX={level}&TILEROW={row}&TILECOL={col}&tk=__API_KEY__",
        "url_type": "standard",
        "layer_type": "Operational",
        "needs_key": True,
        "crs": "EPSG:3857",
        "desc": "天地图影像注记(叠加在影像上)",
    },
    "tianditu_vec_anno": {
        "name": "天地图-矢量注记(球面墨卡托投影)",
        "url": "https://t0.tianditu.gov.cn/cva_w/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=cva&STYLE=default&FORMAT=tiles&TILEMATRIXSET=w&TILEMATRIX={level}&TILEROW={row}&TILECOL={col}&tk=__API_KEY__",
        "url_type": "standard",
        "layer_type": "Operational",
        "needs_key": True,
        "crs": "EPSG:3857",
        "desc": "天地图矢量注记",
    },
    # --- Google 影像(非官方直连,无需 Key)---
    "google_img": {
        "name": "Google影像",
        "url": "https://gac-geo.googlecnapps.club/maps/vt?lyrs=s&x={col}&y={row}&z={level}",
        "url_type": "standard",
        "layer_type": "BasemapBackground",
        "needs_key": False,
        "crs": "EPSG:3857",
        "desc": "Google卫星影像(非官方镜像,稳定性无保证)",
        "has_transparent_bg": True,
    },
    # --- 高德(可不传 Key,GCJ-02 偏移)---
    "gaode_img": {
        "name": "高德影像",
        "url": "https://webst01.is.autonavi.com/appmaptile?style=6&x={col}&y={row}&z={level}",
        "url_type": "standard",
        "layer_type": "Operational",
        "needs_key": False,
        "crs": "GCJ-02",
        "desc": "高德影像(GCJ-02偏移,工程测绘慎用)",
        "has_transparent_bg": True,
    },
    "gaode_vec": {
        "name": "高德矢量",
        "url": "https://webrd02.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={col}&y={row}&z={level}",
        "url_type": "standard",
        "layer_type": "Operational",
        "needs_key": False,
        "crs": "GCJ-02",
        "desc": "高德矢量(GCJ-02偏移)",
        "has_transparent_bg": True,
    },
    # --- MapBox(需 token)---
    "mapbox_img": {
        "name": "MapBox影像",
        "url": "https://api.mapbox.com/styles/v1/mapbox/satellite-v9/tiles/{z}/{x}/{y}?access_token=__API_KEY__",
        "url_type": "standard",
        "layer_type": "BasemapBackground",
        "needs_key": True,
        "crs": "EPSG:3857",
        "desc": "MapBox卫星影像",
        "has_transparent_bg": True,
    },
    # --- Esri 公开服务(无需 Key,XYZ 瓦片方式,用 server. 子域)---
    # 注意: services.arcgisonline.com 有 SSL 问题,必须用 server.arcgisonline.com
    # AGS MapServer 直连(CIMAGSServiceConnection)在国内有凭据问题,改用 XYZ 瓦片
    "esri_imagery": {
        "name": "Esri卫星影像",
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{level}/{row}/{col}",
        "url_type": "standard",
        "layer_type": "BasemapBackground",
        "needs_key": False,
        "crs": "EPSG:3857",
        "desc": "Esri全球卫星影像",
    },
    "esri_street": {
        "name": "Esri街道地图",
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{level}/{row}/{col}",
        "url_type": "standard",
        "layer_type": "BasemapBackground",
        "needs_key": False,
        "crs": "EPSG:3857",
        "desc": "Esri全球街道地图",
    },
    "esri_topo": {
        "name": "Esri地形地图",
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{level}/{row}/{col}",
        "url_type": "standard",
        "layer_type": "BasemapBackground",
        "needs_key": False,
        "crs": "EPSG:3857",
        "desc": "Esri全球地形地图",
    },
    "esri_natgeo": {
        "name": "Esri自然地图",
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/NatGeo_World_Map/MapServer/tile/{level}/{row}/{col}",
        "url_type": "standard",
        "layer_type": "BasemapBackground",
        "needs_key": False,
        "crs": "EPSG:3857",
        "desc": "Esri国家地理地图",
    },
    # 以下保留 AGS 直连方式（改用 server.arcgisonline.com 避免 services. 子域 SSL 问题）
    "esri_ocean": {
        "name": "世界海洋底图",
        "url": "https://server.arcgisonline.com/arcgis/rest/services/Ocean/World_Ocean_Base/MapServer",
        "url_type": "ags",
        "object_name": "Ocean/World_Ocean_Base",
        "layer_type": "BasemapBackground",
        "needs_key": False,
        "crs": "EPSG:3857",
        "desc": "Esri世界海洋底图(AGS直连,server子域)",
        "has_transparent_bg": True,
    },
    "esri_hillshade": {
        "name": "世界地形阴影",
        "url": "https://server.arcgisonline.com/arcgis/rest/services/Elevation/World_Hillshade/MapServer",
        "url_type": "ags",
        "object_name": "Elevation/World_Hillshade",
        "layer_type": "BasemapBackground",
        "needs_key": False,
        "crs": "EPSG:3857",
        "desc": "Esri世界山体阴影(AGS直连,server子域)",
        "has_transparent_bg": True,
    },
}


def slugify(name):
    """图层名 -> URL-safe slug(用于 CIMPATH URI)。"""
    s = re.sub(r"[^a-zA-Z0-9]", "_", name).strip("_")
    s = re.sub(r"_+", "_", s).lower()
    return s or "layer"


def normalize_xyz_url(url):
    """把通用 {z}/{x}/{y} 转成 Pro 的 {level}/{row}/{col}。"""
    # 注意顺序:先 col/row/level(避免 x/y/z 互相干扰)
    url = url.replace("{col}", "{__COL__}")
    url = url.replace("{x}", "{__COL__}")
    url = url.replace("{row}", "{__ROW__}")
    url = url.replace("{y}", "{__ROW__}")
    url = url.replace("{level}", "{__LEVEL__}")
    url = url.replace("{z}", "{__LEVEL__}")
    url = url.replace("{__COL__}", "{col}")
    url = url.replace("{__ROW__}", "{row}")
    url = url.replace("{__LEVEL__}", "{level}")
    return url


def build_standard_connection(url_template, description):
    """CIMStandardServiceConnection(XYZ 瓦片)。"""
    return {
        "type": "CIMStandardServiceConnection",
        "description": description,
        "serviceType": "1",
        "url": url_template,
    }


def build_ags_connection(object_name, url):
    """CIMAGSServiceConnection(ArcGIS Server MapServer)。"""
    # serverConnection.url 取服务根(arcgis/services),如
    # https://server.arcgisonline.com/arcgis/rest/services/Ocean/...
    # -> https://server.arcgisonline.com/arcgis/services
    if "/rest/services/" in url:
        root_url = url.split("/rest/services/")[0] + "/services"
    else:
        root_url = url
    return {
        "type": "CIMAGSServiceConnection",
        "objectName": object_name,
        "objectType": "MapServer",
        "url": url,
        "serverConnection": {
            "type": "CIMInternetServerConnection",
            "anonymous": True,
            "hideUserProperty": True,
            "url": root_url,
        },
    }


def build_wmts_connection(layer_name, capabilities_url, image_format="image/jpeg"):
    """CIMWMTSServiceConnection(WMTS 标准协议)。"""
    return {
        "type": "CIMWMTSServiceConnection",
        "layerName": layer_name,
        "version": "1.0.0",
        "serverConnection": {
            "type": "CIMProjectServerConnection",
            "anonymous": True,
            "hideUserProperty": True,
            "url": capabilities_url,
            "connectionMode": "Consumer",
            "serverType": "WMTS",
            "useDefaultStagingFolder": True,
        },
        "style": "default",
        "imageFormat": image_format,
    }


def build_layer_definition(name, url_type, service_conn, layer_type, has_transparent_bg=False, description=""):
    """构造 CIMTiledServiceLayer 图层定义。"""
    layer_uri = "CIMPATH=__/{slug}.json".format(slug=slugify(name))
    layer_def = {
        "type": "CIMTiledServiceLayer",
        "name": name,
        "uRI": layer_uri,
        "sourceModifiedTime": {"type": "TimeInstant"},
        "useSourceMetadata": True,
        "description": description or name,
        "layerElevation": {
            "type": "CIMLayerElevationSurface",
            "elevationSurfaceLayerURI": ELEVATION_URI,
        },
        "layerType": layer_type,
        "showLegends": True,
        "visibility": True,
        "displayCacheType": "Permanent",
        "maxDisplayCacheAge": 5,
        "showPopups": True,
        "serviceLayerID": -1,
        "refreshRate": -1,
        "refreshRateUnit": "esriTimeUnitsSeconds",
        "blendingMode": "Alpha",
        "allowDrapingOnIntegratedMesh": (url_type != "standard" or not has_transparent_bg),
        "serviceConnection": service_conn,
    }
    # 透明背景底图(Google/MapBox/高德)带 transparentColor/backgroundColor
    if has_transparent_bg:
        bg = {"type": "CIMRGBColor", "values": [0, 0, 0, 100]}
        layer_def["transparentColor"] = bg
        layer_def["backgroundColor"] = bg
    return layer_def, layer_uri


def _elevation_surface_def():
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


def build_layer_document(name, url_type, service_conn, layer_type, has_transparent_bg=False, description=""):
    """构造完整 CIMLayerDocument。"""
    layer_def, layer_uri = build_layer_definition(
        name, url_type, service_conn, layer_type, has_transparent_bg, description
    )
    return {
        "type": "CIMLayerDocument",
        "version": "3.0.0",
        "build": 36056,
        "layers": [layer_uri],
        "layerDefinitions": [layer_def],
        "rGBColorProfile": "sRGB IEC61966-2.1",
        "cMYKColorProfile": "U.S. Web Coated (SWOP) v2",
        "elevationSurfaceLayerDefinitions": [_elevation_surface_def()],
    }


def resolve_key_from_env(basemap_id):
    """按预置底图类型从环境变量读取 API Key，避免明文进命令行与日志。"""
    if basemap_id.startswith("tianditu_"):
        candidates = ("TIANDITU_KEY",)
    elif basemap_id.startswith("mapbox_"):
        candidates = ("MAPBOX_ACCESS_TOKEN", "MAPBOX_TOKEN")
    elif basemap_id.startswith("gaode_"):
        candidates = ("AMAP_KEY", "GAODE_KEY")
    else:
        return "", ()
    for var in candidates:
        val = os.environ.get(var, "").strip()
        if val:
            return val, candidates
    return "", candidates


def inject_key(url, key):
    """把 URL 模板里的 __API_KEY__ 替换成运行时读取的真实 Key。"""
    if not key:
        return url
    return url.replace("__API_KEY__", key)


def apply_subdomain(url, subdomain):
    """按需替换瓦片服务子域（如天地图 t0-t7、高德 webst01-04/webrd01-04 或自定义 {s}）。"""
    if not subdomain:
        return url
    sub = subdomain.strip()
    if not sub:
        return url
    if "{s}" in url or "{subdomain}" in url:
        return url.replace("{s}", sub).replace("{subdomain}", sub)
    if "//t0.tianditu.gov.cn/" in url:
        tdt_sub = "t{}".format(sub) if sub.isdigit() else sub
        return url.replace("//t0.tianditu.gov.cn/", "//{}.tianditu.gov.cn/".format(tdt_sub), 1)
    m = re.match(r"^(https?://)(webst|webrd)(\d+)(\.is\.autonavi\.com/)", url)
    if m:
        if sub.isdigit():
            host = "{}{:02d}".format(m.group(2), int(sub))
        else:
            host = sub
        return "{}{}{}{}".format(m.group(1), host, m.group(4), url[m.end():])
    return re.sub(r"^(https?://)([^./]+)(\.)", r"\g<1>{}\g<3>".format(sub), url, count=1)


def write_lyrx(doc, output_path):
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return output_path


def load_to_map(lyrx_path, project_path, map_name=None):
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


def list_presets():
    """打印预置底图清单。"""
    print("=" * 70)
    print("预置底图清单(--basemap <id>)")
    print("=" * 70)
    for bid, p in BASEMAP_PRESETS.items():
        key_mark = "[需Key]" if p["needs_key"] else "[免Key]"
        print("  {:<22} {} {:<8} {}".format(bid, key_mark, p["crs"], p["name"]))
    print()
    print("坐标系:EPSG:3857 球面墨卡托 / EPSG:4326 经纬度 / GCJ-02 高德偏移")
    print("需Key的底图优先读取环境变量(TIANDITU_KEY / MAPBOX_ACCESS_TOKEN),--key 仅作显式覆盖")


def main():
    parser = argparse.ArgumentParser(
        description="生成在线底图 .lyrx 图层文件(优先读环境变量,不硬编码密钥)"
    )
    parser.add_argument("--basemap", help="预置底图 id(用 --list 看清单)")
    parser.add_argument("--key", help="API Key 显式覆盖(推荐改用本机环境变量 TIANDITU_KEY / MAPBOX_ACCESS_TOKEN)")
    parser.add_argument("--subdomain", help="可选：替换瓦片服务子域(如天地图 t1-t7 / 高德 01-04 / 自定义 {s})")
    parser.add_argument("--custom-url", help="自定义 XYZ 瓦片 URL(含 {z}/{x}/{y} 或 {level}/{row}/{col})")
    parser.add_argument("--custom-wmts", help="自定义 WMTS Capabilities URL")
    parser.add_argument("--custom-ags", help="自定义 AGS MapServer URL")
    parser.add_argument("--layer-name", help="自定义底图的图层名(中文可)")
    parser.add_argument("--object-name", help="AGS 服务路径(如 Ocean/World_Ocean_Base)")
    parser.add_argument("--output", "-o", help="输出 .lyrx 路径")
    parser.add_argument("--load-to-map", action="store_true", help="生成后通过 LayerFile 加载到指定工程副本底层")
    parser.add_argument("--project", help="配合 --load-to-map 使用的 .aprx 工程副本路径(禁用 CURRENT)")
    parser.add_argument("--map", dest="map_name", help="配合 --load-to-map 使用的目标地图名(默认首个地图)")
    parser.add_argument("--list", action="store_true", help="列出预置底图清单后退出")
    args = parser.parse_args()

    if args.list:
        list_presets()
        return

    if not args.basemap and not args.custom_url and not args.custom_wmts and not args.custom_ags:
        print("[ERROR] 必须指定 --basemap 或 --custom-url/--custom-wmts/--custom-ags。", file=sys.stderr)
        print("        用 --list 看预置清单。", file=sys.stderr)
        sys.exit(2)

    try:
        # ----- 确定 name / url / url_type / service_conn / layer_type -----
        if args.basemap:
            if args.basemap not in BASEMAP_PRESETS:
                print("[ERROR] 未知底图 id:{}。用 --list 看清单。".format(args.basemap), file=sys.stderr)
                sys.exit(2)
            p = BASEMAP_PRESETS[args.basemap]
            name = p["name"]
            url = p["url"]
            url_type = p["url_type"]
            layer_type = p["layer_type"]
            desc = p["desc"]
            has_transparent_bg = p.get("has_transparent_bg", False)

            # Key 校验与注入（优先环境变量，不回显密钥原值）
            env_key, env_candidates = resolve_key_from_env(args.basemap)
            resolved_key = (args.key or "").strip() or env_key
            if p["needs_key"]:
                if not resolved_key or resolved_key == "__API_KEY__":
                    env_hint = " / ".join(env_candidates) if env_candidates else "对应环境变量"
                    print("[ERROR] 底图 [{}] 需要 API Key,请先在本机设置环境变量 {} (或用 --key 显式传入)。".format(name, env_hint), file=sys.stderr)
                    print("        申请与配置方法见 references/basemap/api-key-guide.md", file=sys.stderr)
                    sys.exit(2)
                url = inject_key(url, resolved_key)
            else:
                # 免 Key 底图,如果环境或参数提供了 Key 且 URL 含占位符,也注入(兼容)
                if resolved_key and "__API_KEY__" in url:
                    url = inject_key(url, resolved_key)

            if args.subdomain:
                url = apply_subdomain(url, args.subdomain)

            # 构造 serviceConnection
            if url_type == "standard":
                url = normalize_xyz_url(url)
                service_conn = build_standard_connection(url, desc)
            elif url_type == "ags":
                service_conn = build_ags_connection(p["object_name"], url)
            else:
                raise RuntimeError("未知 url_type: {}".format(url_type))

        elif args.custom_url:
            name = args.layer_name or "自定义底图"
            url = normalize_xyz_url(args.custom_url)
            if args.subdomain:
                url = apply_subdomain(url, args.subdomain)
            url_type = "standard"
            layer_type = "Operational"
            desc = args.layer_name or "自定义XYZ瓦片底图"
            has_transparent_bg = False
            service_conn = build_standard_connection(url, desc)

        elif args.custom_wmts:
            if not args.layer_name:
                print("[ERROR] --custom-wmts 必须配合 --layer-name(WMTS 图层标识)。", file=sys.stderr)
                sys.exit(2)
            name = args.layer_name
            url_type = "wmts"
            layer_type = "Operational"
            desc = "自定义WMTS服务"
            has_transparent_bg = False
            service_conn = build_wmts_connection(args.layer_name, args.custom_wmts)

        elif args.custom_ags:
            name = args.layer_name or "自定义AGS底图"
            obj = args.object_name or args.layer_name or "CustomService"
            url_type = "ags"
            layer_type = "BasemapBackground"
            desc = "自定义AGS MapServer"
            has_transparent_bg = True
            service_conn = build_ags_connection(obj, args.custom_ags)

        # ----- 构造 lyrx -----
        doc = build_layer_document(name, url_type, service_conn, layer_type, has_transparent_bg, desc)

        # ----- 写文件 -----
        if not args.output:
            args.output = os.path.abspath(slugify(name) + ".lyrx")
        write_lyrx(doc, args.output)
        print("[OK] lyrx 已生成:{}".format(args.output))
        print("     图层名:{}".format(name))

        # ----- 可选加载 -----
        if args.load_to_map:
            print("[...] 加载到工程副本地图底层 ...")
            _, loaded_map = load_to_map(args.output, args.project, args.map_name)
            print("     [OK] 已通过 LayerFile 添加到地图 [{}] 底层并保存副本。".format(loaded_map))

    except Exception as e:
        print("[ERROR] {}".format(e), file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
