# 专项地图（区位图、地块折点图则）与在线底图

上级入口：[SKILL.md](../SKILL.md)

本页涵盖三类专用制图模块，各自只在使用到对应场景时读取其深层参考和模板资源。

## 一、区位图与地形详图

适用：镇在县、村在镇、研究区位置示意图及明确需要时的 DEM 地形详图。不自动强塞三图套、在线底图或 DEM。

- 详细面板规格按需查阅：[区位图规格](location/map-specs.md)。
- 样式模板资源（只读复用，不改安装目录原件）：`assets/location/boundary_dash_template.lyrx`、`assets/location/highlight_village_template.lyrx`。公开版不包含自带特定地区路径的 `.pagx` 布局文件，三面板区位图布局请在本地工程副本按规格自建或导入本地自备 `.pagx`。
- 历史脚本位于 `scripts/location/`（`calc_extents.py`、`build_map1.py`、`build_map2.py`、`build_map3.py`、`build_layout.py`、`county_border_style.py`、`find_dem.py`、`relief_dem.py`、`make_dem_legend_png.py`、`verify_tdt_key.py`）。注意其中部分脚本使用 `CURRENT` 活动工程，后台 Bridge 模式下不要直接强跑 `CURRENT` 脚本，应复用其算法并用显式工程副本 ArcPy 执行。

执行要点：
1. 核实行政区代码与隶属关系，同名乡镇/村用代码区分；单/双面板不硬套三面板模板。
2. 三面板可用 `arcgis_project.importDocument("<本地自备区位图.pagx>")` 导入副本或在副本内新建三图框布局，先建好目标地图与 CRS 再绑定 `mf.map = target_map`，替换真实标题与范围。
3. 明确需要地形时，先校验 DEM 原始像元、垂直单位与有效覆盖再生成断点图例图片并绑定（若模板内图片元素 `图例_高程` 含占位路径，务必重连到本次生成的 PNG 或在不需 DEM 时隐藏/移除），不硬写固定分辨率（如不默认声称 30 m）。

## 二、重点地块折点图则批量出图

适用：逐要素批量生成带主图、缩略图、折点坐标标注与属性表的地块图则 PNG。不用于普通专题图或村庄现状图。

- 布局模板说明：公开版不包含特定地区的 `.pagx` 文件；运行前请在工程副本中导入本地自备 `.pagx` 布局模板（命名为 `重点地块图则` 或通过 `--layout` 指定）。
- 既有两阶段参考脚本：`scripts/vertex_export/stage1_config.py`、`scripts/vertex_export/stage2_export.py`（含 `CURRENT` 逻辑，后台执行时改以显式工程副本 ArcPy 复现步骤）。

执行要点：
1. **先复制源数据到工作 GDB 再重连**：该流程会新增字段与中间标注要素，单独另存 `.aprx` 不足以保护原数据。
2. 导入 `.pagx` 模板后，先就绪主图与缩略图数据、CRS 及业务符号，再绑定图框；清除模板中可能残留的示例地名与署名。
3. 先导出代表性样张（最密地块、最长名称、最小地块、边界地块）自检并向用户确认，得到明确确认后再执行逐页批量导出；按稳定要素 ID 检查漏页与重页。

## 三、在线底图与 Esri Wayback 历史影像

适用：在 ArcGIS Pro 地图中加载在线影像、矢量、地形底图或历史年份卫星影像。

- 底图完整清单与 URL：[在线底图目录](basemap/basemap-catalog.md)
- `.lyrx` 连接结构说明：[WMTS 与 lyrx 格式](basemap/wmts-lyrx-format.md)
- Key 申请与权限排查：[底图 Key 指南](basemap/api-key-guide.md)
- 模板资源：`assets/basemap/lyrx-templates/`（所有模板仅含占位符，无真实 Key）。

两步加载法（避免外部 Python 解释器无法操作 Pro 工程与 `addDataFromPath` 缺 `.name` 坑）：
1. **生成 `.lyrx`**：
   - Esri Wayback 历史影像（免 Key）：先运行 `scripts/basemap/list_wayback_dates.py --latest` 查日期，再运行 `scripts/basemap/load_wayback_history.py --date <YYYY-MM-DD> -o <工作目录/wayback.lyrx>`（默认 XYZ 瓦片，稳定；不用 `--wmts` 除非确需）。
   - 天地图 / 高德 / Esri / 自定义瓦片：先在本机设置环境变量（`TIANDITU_KEY` / `MAPBOX_ACCESS_TOKEN` / `AMAP_KEY`），再运行 `scripts/basemap/generate_basemap_lyrx.py --basemap <id> -o <工作目录/out.lyrx>`（`--key` 仅作显式覆盖，不在对话贴明文）。可用 `--list` 查看全部预置 ID。
2. **ArcPy 加载到底层**：在工程副本中用 `arcpy.mp.LayerFile(lyrx_path)` 加 `target_map.addLayer(lyr_file, "BOTTOM")` 并保存工程（或传 `--load-to-map --project <工程副本.aprx>`）。

避坑与安全红线：
- **天地图必须用服务端 Key**：浏览器端 Key 在 ArcGIS Pro 中会返回 403（错误码 `301012`）；可用无 User-Agent 的单瓦片 HTTP 请求测试（200 可用，403 需在控制台切换应用类型）。
- **Esri 瓦片域名**：统一用 `server.arcgisonline.com`，不用易 SSL 失败的 `services.` 子域。
- **高德坐标系**：高德瓦片存在 GCJ-02 偏移，工程测量与精确定位慎用；在线底图多为 EPSG:3857，注意地图框坐标系匹配。
- **零密钥入库**：Key 优先通过本机环境变量（`TIANDITU_KEY` / `MAPBOX_ACCESS_TOKEN` / `AMAP_KEY`）读取，生成的含 Key `.lyrx` 留在用户工作目录，绝不放回 Skill 目录，也不把真实 Key 贴入对话。
