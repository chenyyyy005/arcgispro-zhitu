# 在线底图清单(URL/坐标系/Key 要求)

> 来源:CCTool `Data/Layers/ImageLayer/*.lyrx` 资源池提炼。所有 URL 用 `{z}/{x}/{y}`(或 Pro 专用 `{level}/{row}/{col}`)占位符,Key 用 `__API_KEY__` 占位。
> Pro 的 CIMStandardServiceConnection 的 URL 用 `{level}`(缩放级)、`{row}`(行)、`{col}`(列);XYZ 通用记法是 `{z}/{x}/{y}`,两者对应关系:`{z}={level}`、`{x}={col}`、`{y}={row}`。

---

## 一、影像底图(卫星/航拍)

### 1. Esri World Imagery Wayback(历史影像,无需 Key)— 最稳妥

- **性质**:Esri 公开服务,全球覆盖,数百个历史时间点
- **Key**:无需
- **坐标系**:球面墨卡托(EPSG:3857)
- **WMTS Capabilities**:`https://wayback-a.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/WMTS/1.0.0/WMTSCapabilities.xml`
- **加载方式**:从 WMTS Capabilities XML 查日期和期号（如 `WB_2024_R12`），`scripts/basemap/load_wayback_history.py` 支持 `--date YYYY-MM-DD`、`--latest` 与 `--nearest YYYY-MM-DD`，默认生成稳定的 XYZ 瓦片 `.lyrx`（仅在显式传 `--wmts` 时使用 WMTS 备选连接，避免 Pro 白屏）
- **时间点查询**:正则 `Wayback\s(\d{4}-\d{2}-\d{2})` 从 Capabilities XML 的 Layer Title 提取

### 1b. Esri 实时影像/街道/地形(无需 Key,XYZ 瓦片)

- **性质**:Esri 公开服务,实时全球底图(非历史影像)
- **Key**:无需
- **坐标系**:球面墨卡托(EPSG:3857)
- **⚠️ 域名要求**:必须用 `server.arcgisonline.com`,`services.arcgisonline.com` 在国内会 SSL 握手失败

| 底图 | id | URL 模板 |
|------|-----|---------|
| 卫星影像 | `esri_imagery` | `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{level}/{row}/{col}` |
| 街道地图 | `esri_street` | `https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{level}/{row}/{col}` |
| 地形地图 | `esri_topo` | `https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{level}/{row}/{col}` |
| 自然地图 | `esri_natgeo` | `https://server.arcgisonline.com/ArcGIS/rest/services/NatGeo_World_Map/MapServer/tile/{level}/{row}/{col}` |

### 2. 天地图-影像地图(球面墨卡托,需 Key)

- **Key**:**需,且必须是「服务端」类型**(见下方 ⚠️)
- **坐标系**:球面墨卡托(`img_w`,EPSG:3857)
- **URL 模板**:`https://t0.tianditu.gov.cn/img_w/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=img&STYLE=default&FORMAT=tiles&TILEMATRIXSET=w&TILEMATRIX={level}&TILEROW={row}&TILECOL={col}&tk=__API_KEY__`
- **图层名(Pro 显示)**:天地图-影像地图(球面墨卡托投影)
- **子域名**:`t0`-`t7` 均可(负载均衡),脚本默认 `t0`,可轮询加速
- **注记图(叠加用)**:天地图-影像注记,`LAYER=cia`,`TILEMATRIXSET=w`

> **⚠️ 天地图 Key 类型(实战踩坑)**:
> - 「浏览器端」Key:ArcGIS Pro 桌面端请求会被 **403 拒绝**(错误码 301012「权限类型错误」),lyrx 加载后白屏
> - 「服务端」Key:Pro 可正常获取瓦片 ✅
> - 用户在 `https://console.tianditu.gov.cn` → 我的应用 → 修改应用类型为「服务端」
> - 检测方法:不带 User-Agent 请求瓦片 URL,200=服务端(可用),403=浏览器端(不可用)

### 3. Google 影像(非官方直连,无需 Key)

- **性质**:非官方接口,稳定性无保证,仅技术展示
- **Key**:无需(但属灰色使用)
- **坐标系**:球面墨卡托
- **URL 模板**(CCTool 用的镜像):`https://gac-geo.googlecnapps.club/maps/vt?lyrs=s&x={col}&y={row}&z={level}`
  - `lyrs=s` 卫星影像,`h` 街道,`m` 地图,`p` 地形
- **官方 mt 瓦片**:`https://mt0.google.com/vt/lyrs=s&x={x}&y={y}&z={z}`(`mt0`-`mt3` 子域)

### 4. MapBox 影像(需 token)

- **Key**:**需**(MapBox access token,`https://www.mapbox.com` 申请)
- **坐标系**:球面墨卡托
- **URL 模板**:`https://api.mapbox.com/styles/v1/mapbox-official/ckpqknefy216x17t9b07w8xmf/tiles/{z}/{x}/{y}?access_token=__API_KEY__`
  - 或标准卫星样式:`https://api.mapbox.com/styles/v1/mapbox/satellite-v9/tiles/{z}/{x}/{y}?access_token=__API_KEY__`
- **图层名**:MapBox影像

### 5. 高德影像(无需 Key,但合规应配)

- **Key**:非必需(瓦片直连 URL 不强校验 Key)
- **坐标系**:球面墨卡托(GCJ-02 偏移,非 WGS-84,在中国境外会偏移)
- **URL 模板**:`https://webst01.is.autonavi.com/appmaptile?style=6&x={col}&y={row}&z={level}`
  - `style=6` 影像,`7` 地形,`8` 矢量
  - 子域 `webst01`-`webst04`
- **注**:高德瓦片是 GCJ-02 加密坐标,与 WGS-84 叠加会有数十米偏移,工程测绘慎用
- **高德路网(叠加用)**:`https://wprd01.is.autonavi.com/appmaptile?x={col}&y={row}&z={level}&lang=zh_cn&size=1&scl=2&style=8&ltype=11`

### 6. 星图地球(需 Key)

- **Key**:**需**(星图地球平台 Key)
- **坐标系**:球面墨卡托
- **URL**:需用户从星图地球控制台获取(CCTool 的 lyrx 是 VectorTile 样式,较复杂,建议用户自填)

### 7. 福建天地图2026年月度影像(需 Key,地方服务)

- **Key**:**需**(福建天地图平台 Key)
- **坐标系**:球面墨卡托
- **性质**:福建省天地图月度更新影像(地方增值服务)
- **注记图**:福建天地图2026年月度影像图注记

---

## 二、矢量/标注底图

### 天地图矢量/地形(球面墨卡托,需 Key)

| 图层 | LAYER 参数 | TILEMATRIXSET | URL 模板(替换 LAYER/SET) |
|------|-----------|---------------|--------------------------|
| 矢量地图 | `vec` | `w` | `https://t0.tianditu.gov.cn/vec_w/wmts?...&LAYER=vec&TILEMATRIXSET=w&...&tk=__API_KEY__` |
| 矢量注记 | `cva` | `w` | 同上,LAYER=cva |
| 地形地图 | `ter` | `w` | 同上,LAYER=ter |
| 地形注记 | `cta` | `w` | 同上,LAYER=cta |
| 影像注记 | `cia` | `w` | 同上,LAYER=cia |

- **经纬度投影变体**:URL 用 `_c` 后缀、`TILEMATRIXSET=c`(EPSG:4326),如 `https://t0.tianditu.gov.cn/img_c/wmts?...`

---

## 三、特殊主题底图(Esri 公开,无需 Key)

### 1. 世界海洋底图(World Ocean Base)

- **Key**:无需
- **服务类型**:推荐 `server.arcgisonline.com` XYZ 瓦片（`generate_basemap_lyrx.py` 默认），备选 ArcGIS Server MapServer(`CIMAGSServiceConnection`)
- **URL**:`https://server.arcgisonline.com/ArcGIS/rest/services/Ocean/World_Ocean_Base/MapServer/tile/{level}/{row}/{col}`
- **用途**:海洋/海岸带规划,含海底地形地名

### 2. 地形底图(Hillshade 山体阴影)

- **Key**:无需
- **服务类型**:推荐 `server.arcgisonline.com` XYZ 瓦片（`generate_basemap_lyrx.py` 默认），备选 ArcGIS Server MapServer
- **URL**:`https://server.arcgisonline.com/ArcGIS/rest/services/Elevation/World_Hillshade/MapServer/tile/{level}/{row}/{col}`
- **用途**:地形可视化,与矢量底图叠加增强立体感
- **注**:CCTool 的「地形底图」lyrx 是组合图层(地形表面 VectorTile + Hillshade),结构较复杂

---

## 四、坐标系速查

| 坐标系 | EPSG | 用途 | 天地图后缀 | Pro 地图框 |
|--------|------|------|-----------|-----------|
| 球面墨卡托 | 3857 | 绝大多数在线底图 | `_w` | 默认 Web 地图 |
| WGS-84 经纬度 | 4326 | 部分注记/经纬度底图 | `_c` | 需显式设 |
| GCJ-02 | - | 高德/腾讯(中国偏移坐标) | - | 不建议工程测绘用 |

**规则**:Pro 的 XYZ 瓦片底图(CIMStandardServiceConnection)不显式声明 CRS,Pro 按 URL 服务约定按墨卡托切片处理。若底图与地图框 CRS 不一致,Pro 自动重投影(性能略降,极少数情况会错位)。

---

## 五、子域名轮询(加速技巧)

大多数瓦片服务提供多子域(`t0`-`t7` / `mt0`-`mt3` / `webst01`-`webst04`)做负载均衡。单子域加载慢时,脚本可轮询子域:
- 天地图:`t0`/`t1`/.../`t7`
- Google:`mt0`/`mt1`/`mt2`/`mt3`
- 高德:`webst01`/`webst02`/`webst03`/`webst04`

但 Pro 的 lyrx 一个 serviceConnection 只能绑一个 URL,轮询需在 URL 模板里写死一个子域,或生成多个 lyrx 轮换。本 skill 默认用首个子域(`t0`/`webst01`)。
