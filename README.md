# arcgispro-zhitu（ArcGIS Pro 空间分析与制图）

## 解决什么问题

面向需要用 ArcGIS Pro / ArcPy 完成空间分析、专题制图、区位图、地块折点图则或在线底图加载的用户，将易出错的工程副本保护、环境探测、符号/标注装配、在线底图生成与终稿预检收敛为可复现的确定性流程，减少覆盖原工程、经纬网 `60″` 进位、底图 403/SSL 失败与反复返工。

## 你会得到什么

- **可迁移工程副本与工作 GDB**：保留原始 `.aprx` 与源数据只读，中间与最终成果落盘至独立任务目录。
- **验收合格的成品图件**：按用途导出 PNG、TIF 或嵌字体矢量 PDF，并附过程草图与参数口径说明。
- **即用型在线底图与样式产物**：可直接加载的 `.lyrx` 底图文件（含 Esri Wayback 历史影像、天地图、高德、MapBox）及 `.stylx` 完整符号套用结果。
- **结构化核验报告**：区分已实测与未检查项的执行、数据、视觉和迁移四类核查实况。

## 安装

1. **让 Agent 安装（推荐）**：向你的 Agent 发送：
   「请帮我安装这个 Skill：`https://github.com/chenyyyy005/arcgispro-zhitu`」
2. **使用命令安装**：
   ```text
   npx skills add chenyyyy005/arcgispro-zhitu
   ```
   （`npx` 仅作为可选安装入口，需要 Node.js；Node.js 并非本 Skill 运行依赖。）
3. **手动安装**：将仓库目录（命名为 `arcgispro-zhitu`）复制到你的 Agent 全局或项目 Skill 目录即可。

> **专项布局模板说明**：公开仓库不含带特定地区/个人路径的 `.pagx` 布局文件（如区位图三面板模板、重点地块图则模板）；使用区位图/地块折点批量出图脚本时，请先在本地 ArcGIS Pro 工程副本中准备好对应命名的布局（详见 `references/special-maps.md`）。

## 配置与密钥

- **零配置开箱即用**：无需手动创建任何配置文件。`scripts/core/load_local_config.py` 会按 `ARCGIS_PRO_PYTHON` / `ARCGIS_PRO_DIR` 环境变量与 Windows 注册表 `HKLM/HKCU\SOFTWARE\ESRI\ArcGISPro\InstallDir` 自动定位本机 ArcGIS Pro 内置 ArcPy。
- **可选外部配置文件**：如需固定自定义安装路径或个人输出偏好，可将 `assets/local-config.example.json` 复制到 `~/.config/arcgis-pro-cartography/config.json`（或通过环境变量 `ARCGIS_PRO_CARTOGRAPHY_CONFIG` 指定路径），所有字段均为可选。
- **在线底图 API Key（按需）**：
  - Esri 影像、海洋、山影与 World Imagery Wayback 历史影像**无需 Key**。
  - 天地图（须选「服务器端」应用类型）、MapBox、高德通过本机环境变量（`TIANDITU_KEY`、`MAPBOX_ACCESS_TOKEN`、`AMAP_KEY`）在运行时注入；密钥绝不写入 Skill 目录、配置 JSON 或对话日志。若未来面向桌面端公开发布并希望提供图形化录入界面，可按需接入独立的 `credential-ui` 凭据输入页。

## 如何使用（自然语言触发示例）

直接用自然语言描述分析或制图目标即可触发：

- 「帮我盘点这份研究区地理数据库，并先列出一份专题图目与配色计划，确认后再画图」
- 「在工程副本中用 ArcPy 完成分级设色布局，做导出前预检并输出 300 dpi PNG 和矢量 PDF」
- 「为这个乡镇和村庄制作三面板区位图，并加载 2020 年 Esri Wayback 历史卫星影像底图」
- 「把指定 `.stylx` 样式库完整套用到现状图层，或只给背景和路网应用 `japanese_ink` 海报主题」

## 依赖、支持平台与宿主能力

| 维度 | 支持与实测状态 |
| --- | --- |
| Windows + ArcGIS Pro 3.x | **已支持**（已实测 Windows + ArcGIS Pro 3.7 内置 ArcPy Python 3.x；其余 3.x 版本预期兼容、待实机验证） |
| macOS / Linux | **不支持本地 ArcPy**（ArcGIS Pro 仅提供 Windows 桌面版）；纯 Python 配置检查与底图 `.lyrx` 生成脚本支持 Python 3.10+（非 Windows 平台待实机验证） |
| MCP Bridge / 独立 ArcPy | 同时支持 `arcgis-pro-bridge` MCP 与无 Bridge 降级模式（直接调用本机 ArcPy Python） |
| 可选 Python 依赖 | `scripts/core/check_runtime.py` 需 `mcp` 包；`scripts/location/make_dem_legend_png.py` 需 `Pillow`；其余纯配置与底图脚本仅依赖 Python 标准库 |
| 宿主与多 Agent 能力 | 宿主中立，无子 Agent 环境时可由主 Agent 独立完成全部步骤 |

## 数据流向与外传边界

- **本地分析与制图（默认完全离线）**：空间分析、符号渲染、标注、布局与导出均在本地 ArcGIS Pro 进程内运行，**零业务数据外发**。
- **可选在线底图脚本（仅用户显式启用时联网）**：
  - Esri 公开瓦片/历史目录：请求 `wayback-a.maptiles.arcgis.com`、`server.arcgisonline.com`（免 Key，查询期号清单或生成瓦片链接）。
  - 第三方在线底图：按用户指定向天地图（`t0.tianditu.gov.cn`，附 `TIANDITU_KEY`）、MapBox（`api.mapbox.com`，附 `MAPBOX_ACCESS_TOKEN`）或高德（`webst01.is.autonavi.com`）请求瓦片或校验 Key。
  - 上述网络请求仅涉及瓦片地址与鉴权参数，**不上传本地矢量、栅格或 `.aprx` 业务数据**；含 Key 的 `.lyrx` 仅输出到用户工作目录。

## 适用边界与相邻 Skill

- 本 Skill 仅处理 ArcGIS Pro / ArcPy 空间分析、专题制图、专项图版与在线底图；原始工程与源数据默认只读，艺术主题不覆盖业务专题渲染器。
- **不适用范围**：QGIS、纯 Web 地图前端开发、PPT 汇报制作、思维导图生成。
- **相邻 Skill 分工**：国土空间规划建库、三调/用地用海编码统计、地类回推、界址点表、部委报批 TXT、三区三线占用、动态维护 GDB 规程质检与按符号导出 CAD，由相邻 Skill `guotu-gis`（目录 `国土规划工具箱`）负责。

## 测试与排查

### 离线快速自检（无需启动 ArcGIS Pro）

```text
py -3 <skill-dir>/scripts/core/load_local_config.py --check
py -3 -m py_compile <skill-dir>/scripts/core/load_local_config.py <skill-dir>/scripts/core/export_layout.py <skill-dir>/scripts/basemap/generate_basemap_lyrx.py
py -3 <skill-dir>/scripts/basemap/generate_basemap_lyrx.py --list
py -3 -m unittest discover -s <skill-dir>/tests -v
```

### 已安装 ArcGIS Pro 时的布局预检

```text
"<arcgispro-py3>/python.exe" <skill-dir>/scripts/core/export_layout.py --project <工程副本.aprx> --layout <布局名> --preflight-only
```

### 常见问题排查

- **未自动找到 ArcPy Python**：运行 `load_local_config.py --check` 查看探测结果；如安装在非标准路径或克隆 conda 环境，设置 `ARCGIS_PRO_PYTHON` 环境变量或在可选外部 `config.json` 中显式指定。
- **天地图加载白屏或报 `403`（错误码 `301012`）**：说明使用了「浏览器端」Key，在天地图控制台将应用类型切换为「服务器端」，并通过无 `User-Agent` 的单瓦片请求复测。
- **Esri 底图 SSL 失败或 Wayback 白屏**：确认使用 `server.arcgisonline.com` 域名，Wayback 使用 `scripts/basemap/load_wayback_history.py` 默认生成的 XYZ 瓦片 `.lyrx`（勿切 `--wmts`）。
- **`.stylx` 字符标记显示为方块**：符号依赖的本机字体未安装，先排查符号引用的 `fontFamilyName` 并补装对应字体后重开工程。

## 许可协议

- 本 Skill 采用 **GPL-3.0** 协议发布（详见仓库根目录 `LICENSE`）。
- 在线底图 `.lyrx` 结构与 Wayback 思路参考开源项目 CCTool（LGPL-3.0），对应来源声明保留在 `assets/basemap/lgpl-notice.txt`。
