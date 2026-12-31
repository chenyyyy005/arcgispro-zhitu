---
name: arcgispro-zhitu
description: "ArcGIS Pro 空间分析与出版级制图工作流：数据盘点、矢量栅格分析、符号配色、区位图、地块折点图则、在线底图、海报主题与终稿自检导出。需要用 ArcGIS Pro 或 ArcPy 执行分析、制图、批量出图、加载在线底图或套用样式时触发。不用于 QGIS、纯网页可视化、国土建库上报工具或 PPT 与思维导图制作。"
license: GPL-3.0
compatibility: "Windows + ArcGIS Pro 3.x（已实测 3.7，含 ArcPy Python 3.x）；执行本地 ArcGIS Pro 任务时优先引导安装并接入 arcgis-pro-bridge MCP（需 Python 3.11+ 与 uv），用户选择跳过时可零配置自动探测并降级直连本机 ArcPy（可选独立复查脚本 scripts/core/check_runtime.py 另需 Python mcp 包）。macOS/Linux 不支持本地 ArcPy，纯配置与底图 .lyrx 生成脚本支持 Python 3.10+。需要在线底图时依赖外网与对应服务 Key（优先读本机环境变量，不写入 Skill）。"
metadata:
  version: "1.4.0"
---

# ArcGIS Pro 工作流与制图

将空间分析与制图需求落成可复现的 ArcGIS Pro 副本工程与验收合格的成图，避免跳步出图、覆盖原稿、漏检图面缺陷和反复排查本机路径。

## 启用时 MCP 检测

每次启用本 Skill 后，在进入模式路由或读取业务文档前，先完成一次只读 MCP 检测：

1. 检查当前宿主工具列表是否已挂载 `arcgis-pro-bridge` 工具（如 `health_check`、`inspect_project_context`、`execute_arcpy_code`），并静默运行 `scripts/core/check_mcp.py`（已挂载时加 `--host-mounted`）。
2. 按输出的 `status` 立即分流（详细说明见 [运行与配置](references/runtime-and-config.md)）：
   - `host_mounted_verify_required`：立即调用 `health_check(timeout_seconds=30)` 验证服务与 ArcPy 可用；通过后进入任务，失败则调用 `detect_arcgis_environment` 或 `doctor` 排查。
   - `installed_not_mounted` / `configured_broken` / `repo_partial_needs_sync`：告知用户本机已存在 MCP 但未在客户端生效或配置失效，先按输出的片段完成接入、重启客户端或补跑 `uv sync`，不重复克隆。
   - `not_installed`（需本地 ArcGIS Pro / ArcPy 的任务）：停住并进入步骤 2 的安装依赖环节；纯标准库离线脚本（如仅生成 `.lyrx` 底图或配置检查）顺带一句提示状态即可，不阻断。

## 模式路由

先判断当前请求属于哪条主线，只读取对应参考资料，不预读无关文档：

| 任务类型 | 必读参考 | 按需脚本/资源 |
| --- | --- | --- |
| 运行、MCP 检测与装依赖 | [运行与配置](references/runtime-and-config.md) | `scripts/core/check_mcp.py`、`setup_dependencies.py` |
| 数据盘点与空间分析 | [分析工作流](references/analysis-workflows.md) | `references/cartography/arcpy-analysis-snippets.md` |
| 专题图、作业与论文插图 | [制图规范与自检](references/cartographic-standards.md)、[图型与布局](references/cartography-guide.md) | `scripts/core/build_editorial_layout.py`、`export_layout.py` |
| 符号、栅格分级与主题 | [符号与主题](references/symbology-and-themes.md) | `scripts/symbology/`、`scripts/poster_theme/` |
| 区位图、折点图则与底图 | [专项地图与底图](references/special-maps.md) | `scripts/location/`、`scripts/vertex_export/`、`scripts/basemap/` |

## 核心工作流

按顺序推进，纯数据分析任务在步骤 5 结束，不增加制图步骤：

1. **环境自检与 MCP 复核**：承接上方「启用时 MCP 检测」的结果，确认本机 ArcGIS Pro/ArcPy 与执行通道就绪（如需单独核查本机配置与前置工具，可运行 `scripts/core/load_local_config.py --check`）。
2. **安装依赖（按需触发的授权闸门）**：
   - `arcgis-pro-bridge` 已通过 `health_check` 且不缺本次所需可选包：直接跳过本步进入步骤 3。
   - 上述检测返回 `not_installed` / `repo_partial_needs_sync`（且任务需运行本地 ArcGIS Pro / ArcPy），或缺少本次必需的可选 Python 包（如区位图 DEM 图例缺 `Pillow`、独立复查缺 `mcp`）：读 [运行与配置](references/runtime-and-config.md)，先运行 `scripts/core/setup_dependencies.py` 生成只读安装计划并**在此停住等待用户选择与授权**。用户授权后以 `--apply` 执行安装与自动复检，并按输出的 JSON/TOML 片段配置宿主重启验收；用户明确跳过 MCP 且本机 ArcPy 可用时，再降级直连本机 ArcPy 继续。
   - 仅运行纯标准库离线脚本（如生成 `.lyrx` 底图文件或检查配置）：跳过本步，不阻断。
3. **盘点事实与示范材料**：读取明确的 `.aprx`、图层/表、字段、CRS、数据范围与关键计数。用户给出示范文件或任务说明时先读取并对照，不凭文件名猜字段、年份或统计口径。
4. **图目分析与开工确认（制图类必经闸门）**：进入制图前先列出拟出图清单（张数、主题、图型、坐标系、版式与输出位置），确认默认单图独立成图或按需采用学术多子图/指定模板。**若用户已明确指令“直接开始制图/不要停在确认”**，简要汇报清单后直接开工；否则在此停住等待确认。
5. **副本保护与分析处理**：原始工程与原始数据默认只读。先 `saveACopy` 创建可写工程副本，关闭原引用再重新打开副本；需要改写字段或几何时先复制要素到工作 GDB。优先使用结构化空间工具，其余走显式工程路径的 ArcPy，不在后台使用 `CURRENT` 或 `activeView`。
6. **符号、标注与布局装配（优先调用脚手架）**：按 [制图规范与自检](references/cartographic-standards.md) 与 [图型与布局](references/cartography-guide.md) 选型配色（涉中国国界须采用自然资源部最新标准底图），避免从零手写大段 CIM V3：
   - 空间前处理（CSV 转点、密集路网 SQL 提纯、DEM 山影、Excel/CSV 挂接、OD 矩阵分档建线）用 `scripts/core/prep_layers.py`（`csv-points` / `extract` / `hillshade` / `table-join` / `od-lines`）。
   - 矢量单符号（含面/线双层外框与道路连贯绘制）用 `scripts/symbology/vector_symbols.py`，矢量分级设色（S3）用 `scripts/symbology/classify_vector.py`，栅格分级与连续拉伸用 `scripts/symbology/classify_raster.py`（`--mode classify|stretch`、`--rename`）。
   - 版面装配用 `scripts/core/build_editorial_layout.py`（学术经纬网选 `journal_a4_landscape` / `journal_bottom_legend`，杂志侧栏选 `sidebar_a4_landscape` / `a4_portrait`）；「图在左图例在右」直传 `--legend-pos right`、「图在上图例在下」传 `--legend-pos bottom`，换 A3/16:9/自定义画幅传 `--page-size` 配合 `--overwrite-layout`，禁止手写 `changePageSize` 挪元素。
   - 活比例尺精修用 `scripts/core/setup_scalebar.py`，图例去噪、均衡分栏与连续色带保护用 `scripts/core/clean_legend.py`；手写 CIM 前先读 [Pro CIM 铁律](references/cartography/pro-cim-gotchas.md)。
7. **最小验收草图与过程留痕**：先导出低分辨率草图（推荐 100–150 dpi，排查溢出可加 `--allow-overflow`）并内嵌查看（禁止启动桌面 GUI 键鼠接管工具），保存过程截图留痕。只修草图暴露的问题，避免草图阶段反复输出大图。
8. **硬红线预检与终稿导出**：运行 `scripts/core/export_layout.py --preflight-only --strict-carto` 检查断链、文本溢出、比例尺整刻度/单位、图例噪声/错位与元素碰撞，再对照 [制图规范与自检](references/cartographic-standards.md) 逐条核验。硬红线任一项不通过不交付终稿，修复复检后按交付用途导出（屏显/汇报 150–300 dpi，印刷/投稿 300–600 dpi 或矢量 PDF），并从交付目录复开工程核查可迁移性。

## 关键边界

- 原始工程与原始数据未经授权不得覆盖或删除；所有输出放在当前任务对应的独立目录，不散落到临时位置。
- 下载外部 MCP 仓库、安装 `git`/`uv` 等前置软件或修改宿主 MCP 配置前必须先获用户授权，不得静默执行。
- 后台 ArcPy 每次调用都是独立子进程，跨步结果必须落盘到工作 GDB 或文件；不声称读到了未保存的 GUI 状态。
- 绝不把任何真实 API Key 或个人绝对路径写进 Skill 文件；在线底图 Key 仅通过参数或环境变量在运行时传入。
- 业务专题渲染器（如规划地类、统计分级）不得被艺术主题覆盖；艺术主题仅作用于背景和道路水系绿地等辅助层。
- 国土建库、三调/用地用海编码统计、报批 TXT、界址点表、地类回推、GDB 规程质检和 CAD 导出交给 `guotu-gis`（目录 `国土规划工具箱`）。

## 交付与下一步

交付时报告：工程副本路径、成图与数据清单、执行/数据/视觉/迁移四类验证实况（未检查的如实标明）、参数口径与局限。

若本轮交付了阶段性或最终成图，且用户未提前指定后续动作，在回复末尾给出下列可选下一步（按实际状态挑最多三条）：

| 阶段完成状态 | 候选下一步 | 说明与代价 |
| --- | --- | --- |
| 图目分析完成 | 开始按清单制图（推荐） | 创建工程副本并出第一批草图留痕 |
| 终稿成图验收完成 | 制作汇报 PPT | 交给 PPT 制作能力衔接，沿用本批成品图，不修改 GIS 工程 |
| 终稿成图验收完成 | 生成手写风格思维导图 | 交给独立手写导图能力衔接，需单独确认凭据与样式目录 |
| 终稿成图验收完成 | 导出高分辨投稿备份（TIF/矢量 PDF） | 按期刊要求以 300–600 dpi 或嵌字体矢量 PDF 重导，不改工程 |
