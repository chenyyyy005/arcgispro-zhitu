# WMTS/lyrx 格式说明(ArcGIS Pro 图层文件构造)

> 本文档说明 ArcGIS Pro 3.x 的 `.lyrx` 文件 JSON 结构,聚焦三类 `serviceConnection`,供 AI 理解如何用 Python 构造可直接加载的 lyrx。
> 来源:CCTool `Data/Layers/ImageLayer/*.lyrx` 实例提炼 + `AddHistoryMap.xaml.cs` 的 `BuildLayerDocument` 方法。

## 目录

- [一、lyrx 文件总结构](#一lyrx-文件总结构)
- [二、三类 serviceConnection](#二三类-serviceconnection核心决定-lyrx-怎么写)
- [三、图层定义完整模板（CIMTiledServiceLayer）](#三图层定义完整模板cimtiledservicelayer)
- [四、elevationSurfaceLayerDefinitions（地面高程面）](#四elevationsurfacelayerdefinitions地面高程面固定模板)
- [五、WMTS Capabilities XML 解析](#五wmts-capabilities-xml-解析esri-wayback-时间点提取)
- [六、加载 lyrx 到工程副本地图（arcpy）](#六加载-lyrx-到工程副本地图arcpy)

---

## 一、lyrx 文件总结构

`.lyrx` 是 ArcGIS Pro 的图层定义文件(CIM 3.0.0,JSON 格式),顶层结构:

```json
{
  "type": "CIMLayerDocument",
  "version": "3.0.0",
  "build": 36056,
  "layers": ["CIMPATH=__/<layer_uri>.json"],
  "layerDefinitions": [ <图层定义对象> ],
  "rGBColorProfile": "sRGB IEC61966-2.1",
  "cMYKColorProfile": "U.S. Web Coated (SWOP) v2",
  "elevationSurfaceLayerDefinitions": [ <地面高程面定义> ]
}
```

**关键字段**:
- `layers`:数组,引用 `layerDefinitions` 里各图层的 URI(字符串)
- `layerDefinitions`:数组,每个元素是一个图层定义(CIMTiledServiceLayer / CIMVectorTileLayer / CIMGroupLayer 等)
- `elevationSurfaceLayerDefinitions`:地面高程面(几乎所有底图都带,固定结构,见下方模板)

### 图层 URI 约定

- 格式:`CIMPATH=__/<slug>.json`(双下划线目录 + URL-safe slug + .json)
- slug 由图层名生成(中文/特殊字符 → 下划线),如 `world_imagery__wayback_2024_11_18_`
- 多图层(如高德地图有路网/矢量/影像三子层 + 组图层)时,每个子层有独立 URI,组图层的 `layers` 数组引用子层 URI

---

## 二、三类 serviceConnection(核心,决定 lyrx 怎么写)

### 类型 1:CIMStandardServiceConnection(标准 XYZ 瓦片,最常用)

适用于:Google / MapBox / 天地图 / 高德 —— 任何能用 `{level}/{row}/{col}` 或 `{z}/{x}/{y}` 拼瓦片 URL 的服务。

```json
"serviceConnection": {
  "type": "CIMStandardServiceConnection",
  "description": "<图层描述,通常=图层名或服务说明>",
  "serviceType": "1",
  "url": "https://t0.tianditu.gov.cn/img_w/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=img&STYLE=default&FORMAT=tiles&TILEMATRIXSET=w&TILEMATRIX={level}&TILEROW={row}&TILECOL={col}&tk=__API_KEY__"
}
```

**字段说明**:
- `serviceType`:固定 `"1"`(表示瓦片服务)
- `url`:**瓦片 URL 模板**,必须含 `{level}`(缩放级)/`{row}`(行)/`{col}`(列)占位符,Pro 加载时替换为实际瓦片坐标
  - 注意:Pro 用 `{level}/{row}/{col}`,不是通用 XYZ 的 `{z}/{x}/{y}`。对应:`z=level`、`x=col`、`y=row`
- Key 直接嵌在 URL 里(天地图的 `tk=`、MapBox 的 `access_token=`)

**可选字段**(Google/MapBox/高德等带透明背景的底图用):
```json
"transparentColor": { "type": "CIMRGBColor", "values": [0, 0, 0, 100] },
"backgroundColor": { "type": "CIMRGBColor", "values": [0, 0, 0, 100] }
```
- `values` 是 `[R, G, B, Alpha]`,Alpha 用 100(Pro 内部 = 不透明 100%)

---

### 类型 2:CIMWMTSServiceConnection(WMTS 标准协议,仅作备选)

适用于:遵循 OGC WMTS 标准的服务。注意 Esri World Imagery Wayback 在 ArcGIS Pro 中使用 WMTS 连接易出现白屏，`load_wayback_history.py` 默认已改为类型 1（XYZ `CIMStandardServiceConnection`），仅在显式加 `--wmts` 时使用本结构。

```json
"serviceConnection": {
  "type": "CIMWMTSServiceConnection",
  "layerName": "WB_2024_R12",
  "version": "1.0.0",
  "serverConnection": {
    "type": "CIMProjectServerConnection",
    "anonymous": true,
    "hideUserProperty": true,
    "url": "https://wayback-a.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/WMTS/1.0.0/WMTSCapabilities.xml",
    "connectionMode": "Consumer",
    "serverType": "WMTS",
    "useDefaultStagingFolder": true
  },
  "style": "default",
  "imageFormat": "image/jpeg"
}
```

**字段说明**:
- `layerName`:WMTS 服务的图层标识(Wayback 是 `WB_YYYY_RN`,如 `WB_2024_R12`)
- `serverConnection.url`:**WMTS Capabilities XML 的 URL**(不是单个瓦片 URL),Pro 据此解析服务的瓦片矩阵集
- `serverType`:固定 `"WMTS"`
- `imageFormat`:通常 `"image/jpeg"`(影像)或 `"image/png"`(矢量/带透明)
- `style`:通常 `"default"`

**可选 `templateUrl`**(提升性能,Wayback 用):
```json
"templateUrl": "https://wayback-a.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/tile/{level}/{row}/{col}"
```
直接给瓦片 URL 模板,省去 Pro 从 Capabilities 推导切片地址的步骤。

---

### 类型 3:CIMAGSServiceConnection(ArcGIS Server MapServer,历史参考)

适用于:ArcGIS Server MapServer REST 服务。注意国内直连 `services.arcgisonline.com` 易出现 SSL 握手失败或凭据弹窗，预置 Esri 底图在 `generate_basemap_lyrx.py` 中已统一改用 `server.arcgisonline.com` 的 XYZ 瓦片（类型 1）。

```json
"serviceConnection": {
  "type": "CIMAGSServiceConnection",
  "objectName": "Ocean/World_Ocean_Base",
  "objectType": "MapServer",
  "url": "https://server.arcgisonline.com/arcgis/rest/services/Ocean/World_Ocean_Base/MapServer",
  "serverConnection": {
    "type": "CIMInternetServerConnection",
    "anonymous": true,
    "hideUserProperty": true,
    "url": "https://server.arcgisonline.com/arcgis/services"
  }
}
```

**字段说明**:
- `objectName`:服务路径(如 `Ocean/World_Ocean_Base`、`Elevation/World_Hillshade`)
- `url`:MapServer 的 REST URL
- `serverConnection.url`:服务根 URL(`.../arcgis/services`)

---

## 三、图层定义完整模板(CIMTiledServiceLayer)

一个标准的瓦片服务图层定义(Esri Wayback 风格,去掉了可选的 metadata/attribution):

```json
{
  "type": "CIMTiledServiceLayer",
  "name": "World Imagery (Wayback 2024-11-18)",
  "uRI": "CIMPATH=__/world_imagery__wayback_2024_11_18_.json",
  "sourceModifiedTime": { "type": "TimeInstant" },
  "useSourceMetadata": true,
  "layerElevation": {
    "type": "CIMLayerElevationSurface",
    "elevationSurfaceLayerURI": "CIMPATH=__/ground_surface.json"
  },
  "layerType": "Operational",
  "showLegends": true,
  "visibility": true,
  "displayCacheType": "Permanent",
  "maxDisplayCacheAge": 5,
  "showPopups": true,
  "serviceLayerID": -1,
  "refreshRate": -1,
  "refreshRateUnit": "esriTimeUnitsSeconds",
  "blendingMode": "Alpha",
  "allowDrapingOnIntegratedMesh": true,
  "serviceConnection": { <三类之一,见上> }
}
```

**`layerType` 取值**:
- `"Operational"`:业务图层(默认,叠加在底图上,Wayback/天地图/高德用)
- `"BasemapBackground"`:底图背景层(Google/MapBox/海洋/地形用,放底图组)

**`uRI` 与 `layers` 数组的关系**:
- `layerDefinitions[].uRI` 是图层自身 URI
- 顶层 `layers` 数组引用**根图层**(组图层或单图层)的 URI
- 多图层组合(如高德地图):组图层 CIMGroupLayer 的 `layers` 数组引用各子层 URI

---

## 四、elevationSurfaceLayerDefinitions(地面高程面,固定模板)

几乎所有 lyrx 都带这个固定块(可原样复制):

```json
"elevationSurfaceLayerDefinitions": [
  {
    "type": "CIMElevationSurfaceLayer",
    "name": "地面",
    "uRI": "CIMPATH=__/ground_surface.json",
    "sourceModifiedTime": { "type": "TimeInstant" },
    "useSourceMetadata": true,
    "description": "地面",
    "expanded": true,
    "layerType": "Operational",
    "showLegends": false,
    "visibility": true,
    "displayCacheType": "Permanent",
    "maxDisplayCacheAge": 5,
    "showPopups": true,
    "serviceLayerID": -1,
    "refreshRate": -1,
    "refreshRateUnit": "esriTimeUnitsSeconds",
    "blendingMode": "Alpha",
    "allowDrapingOnIntegratedMesh": true,
    "elevationMode": "BaseGlobeSurface",
    "verticalExaggeration": 1,
    "color": { "type": "CIMRGBColor", "values": [255, 255, 255, 100] },
    "surfaceTINShadingMode": "Smooth"
  }
]
```

---

## 五、WMTS Capabilities XML 解析(Esri Wayback 时间点提取)

Esri Wayback 的历史时间点藏在 WMTSCapabilities.xml 的 `<Layer>` 节点里:

```xml
<Layer>
  <Identifier>WB_2024_R12</Identifier>
  <Title>World_Imagery (Wayback 2024-11-18)</Title>
  <ResourceURL template="https://wayback-a.maptiles.arcgis.com/.../tile/{TileMatrix}/{TileRow}/{TileCol}" />
  ...
</Layer>
```

**提取逻辑**(Python `xml.etree.ElementTree`,比正则更稳,能处理命名空间):

1. 解析 XML,找所有 `localName == "Layer"` 的节点
2. 取子节点 `Identifier`(形如 `WB_2024_R12`,必须 `WB_` 开头)
3. 取子节点 `Title`,正则 `Wayback\s(\d{4}-\d{2}-\d{2})` 提取日期
4. 取 `ResourceURL` 的 `template` 属性作为瓦片模板(可选,加速)
5. 按日期降序排列,首个标记为"最新"

**命名空间处理**:WMTS XML 通常带 `xmlns="http://www.opengis.net/wmts/1.0"` 命名空间,用 `ElementTree` 时比较 `elem.tag` 要去掉命名空间前缀(用 `elem.tag.split('}')[-1]` 或比较 `LocalName`)。

**CCTool 的做法**(`AddHistoryMap.xaml.cs:211` `ParseReleases`):用 LINQ `Descendants().Where(item => item.Name.LocalName == "Layer")` 过滤命名空间,Python 侧对应 `local_name(elem) == "Layer"`。

---

## 六、加载 lyrx 到工程副本地图(arcpy)

生成 lyrx 后,在显式工程副本路径中用 `LayerFile` + `addLayer(..., "BOTTOM")` 加载并保存（避免后台使用 `CURRENT` 与缺 `.name` 的 `addDataFromPath`）：

```python
import arcpy
aprx = arcpy.mp.ArcGISProject(r"<工程副本绝对路径.aprx>")
map_obj = aprx.listMaps()[0]
lyr_file = arcpy.mp.LayerFile(lyrx_path)
map_obj.addLayer(lyr_file, "BOTTOM")
aprx.save()
```

**Pro SDK 等价**(CCTool 用):`LayerFactory.Instance.CreateLayer(new Uri(lyrx_path), map)` + `map.MoveLayer(layer, -1)`。

**注意**:本 skill 脚本优先只生成 `.lyrx` 文件，需自动入图时使用 `--load-to-map --project <工程副本.aprx>`。
