<p align="center">
  <img src="./assets/readme/hero.svg" width="100%" alt="arcgispro-zhitu — ArcGIS Pro 空间分析与制图 Skill">
</p>

这是一个用于 **ArcGIS Pro 3.x 和 ArcPy** 的空间分析与制图 Skill。启用时会先检查本机和客户端的 ArcGIS Pro MCP 状态，再自动定位本机 ArcPy 并复制出可写的工程副本，通过内置的 CSV/路网/山影/表挂接/OD 流线前处理、矢量单符号与 S3 分级、栅格分级与连续拉伸、参数化多画幅多风格布局、活比例尺与图例均衡分栏脚本完成制图；导出前还会自动检查图层断链、文本与图例溢出、分级归一化失效、元素碰撞以及比例尺和图例细节，减少改坏原工程和反复返工的情况。

## 安装

1. **让 Agent 安装（推荐）**：直接发给你的 Agent：
   > 请帮我安装这个 Skill：`https://github.com/chenyyyy005/arcgispro-zhitu`
2. **命令行安装**：
   ```text
   npx skills add chenyyyy005/arcgispro-zhitu
   ```
   `npx` 安装方式需要 Node.js；如果用其他方式安装，本 Skill 运行本身不依赖 Node.js。
3. **手动安装**：把整个仓库目录（重命名为 `arcgispro-zhitu`）复制到 Agent 的全局或项目 Skill 目录即可。

> 注意：公开仓库里不含带个人路径或特定地区的 `.pagx` 布局文件。如果要运行区位图或地块折点批量出图脚本，请先在本地工程副本里准备好对应名称的布局，命名规则见 [`references/special-maps.md`](./references/special-maps.md)。

## 安装依赖

在本地运行 ArcGIS Pro 分析或制图时，推荐搭配开源的 [`ArcGIS-Pro-Bridge-MCP-Server`](https://github.com/Sangwxx/ArcGIS-Pro-Bridge-MCP-Server)（MIT 协议）。每次启用本 Skill 时，会先用 `scripts/core/check_mcp.py` 检查本机和当前客户端的 MCP 状态：已挂载就直接做连通核验；本机已安装但未生效会提醒写入配置或重启客户端；还没装则会先给出只读安装计划，等你确认后再安装（也可以选择跳过，改用本机 ArcPy 运行）。

- **基础环境**：Windows、ArcGIS Pro 3.x（自带 `arcpy`）、`git`、Python 3.11+ 和 `uv`
- **按需安装的 Python 包**：只有用 `make_dem_legend_png.py` 导出 DEM 图例时才需要 `Pillow`；只有单独跑 `check_runtime.py` 复查连接时才需要 `mcp`（装好 MCP 后也可以直接复用它的 `.venv`）

可以先检查状态并预览安装计划，确认没问题后再执行：

```text
# 1. 只读检测本机与客户端的 MCP 状态（可选加 --probe 实测连通）
py -3 scripts/core/check_mcp.py

# 2. 若未安装，只读检查环境并生成安装计划和客户端配置（不改动系统）
py -3 scripts/core/setup_dependencies.py --mcp-dir "<MCP安装目录>"

# 3. 确认后执行安装并自动复查（需要可选包时加上 --optional pillow,mcp）
py -3 scripts/core/setup_dependencies.py --mcp-dir "<MCP安装目录>" --apply
```

安装完成后，把输出里的 `client_config_snippets` 写进你的 AI 客户端 MCP 配置并重启，再调用 `ping` 和 `health_check` 确认连通。手动安装命令、不同客户端的配置格式以及找不到 `uv` 时的处理办法，详见 [`references/runtime-and-config.md`](./references/runtime-and-config.md)。

## 工作流程

<p align="center">
  <img src="./assets/readme/workflow.svg" width="100%" alt="arcgispro-zhitu 工作流程：检测 MCP 与安装依赖、确认图目并建立工程副本、分析配色与加底图、导出前检查与出图">
</p>

## 会产出什么

- **独立的工程副本与工作 GDB**：原始 `.aprx` 和源数据保持只读，中间结果和最终文件都存放在当前任务的独立目录里，方便整体打包迁移。
- **检查通过的成图**：按用途导出 PNG、TIF 或嵌字体矢量 PDF，附带低分辨率草图以及分类断点、比例尺等参数说明。
- **可直接加载的底图与样式**：生成 Esri Wayback 历史影像、天地图、高德、MapBox 的 `.lyrx` 底图文件，支持套用 `.stylx` 符号库和 18 套海报配色主题。
- **清楚的核查说明**：交付时列明哪些项已经实际跑通、哪些项未检查（覆盖脚本执行、数据计数、视觉检查和迁移复开），不把未测项当成已通过。

## 使用示例

- 「先看看这份研究区 GDB 里有哪些图层和字段，列出要画哪些图、怎么配色，我确认后再开始画」
- 「复制一份工程副本，按字段做分级设色并排好版面，检查没问题后导出 300 dpi PNG 和矢量 PDF」
- 「加载 2020 年 Esri Wayback 历史卫星影像当底图，给这个乡镇做一套区位图」
- 「把指定 `.stylx` 样式套到现状图层上，或者只给背景和路网换上 `japanese_ink` 海报配色」

## 配置与底图 Key

- **自动识别本机环境**：不用手动写配置文件，`scripts/core/load_local_config.py` 会依次检查 `ARCGIS_PRO_PYTHON`、`ARCGIS_PRO_DIR` 环境变量以及 Windows 注册表 `HKLM/HKCU\SOFTWARE\ESRI\ArcGISPro\InstallDir`，自动找到内置 ArcPy。
- **自定义路径（可选）**：如果 ArcGIS Pro 装在非标准目录，或想固定输出习惯，可以把 `assets/local-config.example.json` 复制到 `~/.config/arcgis-pro-cartography/config.json`（或通过 `ARCGIS_PRO_CARTOGRAPHY_CONFIG` 指定路径），里面的字段全部可选。
- **在线底图 Key（按需）**：Esri 影像、海洋、山影和 Wayback 不用 Key；天地图（应用类型须选「服务器端」）、MapBox 和高德通过本机环境变量（`TIANDITU_KEY`、`MAPBOX_ACCESS_TOKEN`、`AMAP_KEY`）在运行时读取，不会写进 Skill、配置文件或对话日志。

## 兼容范围

| 环境 | 说明 |
| --- | --- |
| Windows + ArcGIS Pro 3.x | **已支持**（已在 Windows + ArcGIS Pro 3.7 内置 ArcPy 上实测；其他 3.x 版本预期兼容，尚未逐一实机验证） |
| macOS / Linux | **不支持本地 ArcPy**（ArcGIS Pro 仅提供 Windows 版）；配置检查与 `.lyrx` 底图生成脚本使用 Python 3.10+ 标准库（非 Windows 平台待实机验证） |
| 运行通道 | 启用时自动检测 `arcgis-pro-bridge` MCP 状态，未安装则引导安装；选择跳过时，可直接调用本机 ArcPy Python |
| AI 客户端 | 不绑定特定客户端，不支持子 Agent 的环境也能单独跑完流程 |

## 隐私与适用范围

- **本地数据不上传**：空间分析、符号渲染、标注、排版和导出都在本机 ArcGIS Pro 里完成，本地矢量、栅格和 `.aprx` 不会发往外部服务器。
- **联网范围**：只有主动加载在线底图时，才会请求 Esri（`wayback-a.maptiles.arcgis.com`、`server.arcgisonline.com`）或你指定的天地图、MapBox、高德瓦片服务；如果显式选用 `google_img` 预设，则会请求非官方第三方镜像 `gac-geo.googlecnapps.club`（可用性不作保证）。包含 Key 的 `.lyrx` 只保存在你自己的工作目录。
- **不适用场景**：不用于 QGIS、纯网页地图前端、PPT 或思维导图。如果要做国土空间规划建库、三调/用地用海编码统计、勘界回推、界址点表、部委报批 TXT、动态维护 GDB 质检或按符号导 CAD，请使用相邻的 [`guotu-gis`](https://github.com/chenyyyy005/guotu-gis)。

## 自检与常见问题

```text
# 离线自检（不需要打开 ArcGIS Pro，含 56 条纯标准库属性测试）
py -3 scripts/core/check_mcp.py
py -3 scripts/core/load_local_config.py --check
py -3 scripts/core/setup_dependencies.py
py -3 scripts/basemap/generate_basemap_lyrx.py --list
py -3 -m unittest discover -s tests -v

# 已安装 ArcGIS Pro 时的布局与图面细节预检
"<arcgispro-py3>/python.exe" scripts/core/export_layout.py --project <工程副本.aprx> --layout <布局名> --preflight-only --strict-carto
```

<details>
<summary>常见问题排查（点击展开）</summary>

- **没找到 ArcPy Python**：先跑 `load_local_config.py --check` 看看识别到的路径；非标准安装目录或克隆的 conda 环境，可以设置 `ARCGIS_PRO_PYTHON` 环境变量指定解释器。
- **本机已装好 MCP 但客户端没生效**：运行 `py -3 scripts/core/check_mcp.py --mcp-dir "<MCP安装目录>"`；如果返回 `installed_not_mounted`，把输出的配置片段写入客户端并重启即可，也可以用 MCP 的 `.venv` Python 加上 `--probe` 单独测试服务端连通。
- **客户端启动不了 `arcgis-pro-bridge` MCP**：Windows 桌面客户端有时读不到用户 PATH 里的 `uv`，可以改成用仓库根目录的 `start-mcp-server.bat` 或 `.venv\Scripts\python.exe` 绝对路径启动，具体配置见 `references/runtime-and-config.md`。
- **天地图白屏或报 `403`（`301012`）**：去天地图控制台把 Key 类型从「浏览器端」改成「服务器端」，再用不带 `User-Agent` 的单瓦片请求复测。
- **Esri 报 SSL 错误或 Wayback 白屏**：统一用 `server.arcgisonline.com` 域名，Wayback 直接用 `load_wayback_history.py` 生成的默认 XYZ 瓦片 `.lyrx`。
- **`.stylx` 里的字符标记显示成方块**：查看符号引用的 `fontFamilyName`，补装对应字体后重新打开工程。

</details>

## 许可协议

- 本 Skill 使用 **GNU GPL-3.0** 协议发布（详见 [LICENSE](./LICENSE)）。
- 在线底图 `.lyrx` 模板结构与 Wayback 实现思路参考了开源项目 CCTool（LGPL-3.0），对应声明保留在 [assets/basemap/lgpl-notice.txt](./assets/basemap/lgpl-notice.txt)。

---

如果这个 Skill 在 ArcGIS Pro 出图时帮上了忙，欢迎点个 Star 收藏；遇到问题或想补常用底图，直接提 Issue 就行。
