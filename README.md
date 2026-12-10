<p align="center">
  <img src="./assets/readme/hero.svg" width="100%" alt="arcgispro-zhitu — ArcGIS Pro 空间分析与出版级制图工作流（副本隔离、零配置探测 ArcPy、终稿预检）">
</p>

面向 **ArcGIS Pro 3.x / ArcPy** 的空间分析与制图 Agent Skill：通过**工程副本隔离、零配置环境探测、确定性底图/符号脚本与终稿预检**，减少覆盖原工程、经纬网 `60″` 进位、底图 `403`/SSL 失败与反复返工。

## 快速安装

1. **让 Agent 安装（推荐）**：向你的 Agent 发送：
   > 请帮我安装这个 Skill：`https://github.com/chenyyyy005/arcgispro-zhitu`
2. **命令行安装**：
   ```text
   npx skills add chenyyyy005/arcgispro-zhitu
   ```
   （`npx` 为可选安装方式，需要 Node.js；Node.js 并非本 Skill 运行依赖。）
3. **手动安装**：将仓库目录（命名为 `arcgispro-zhitu`）复制到 Agent 全局或项目 Skill 目录即可。

> **专项布局模板说明**：公开仓库不含带特定地区或个人路径的 `.pagx` 布局文件；使用区位图/地块折点批量出图脚本时，请在本地工程副本准备好对应命名的布局（详见 `references/special-maps.md`）。

## 工作流与硬红线

<p align="center">
  <img src="./assets/readme/workflow.gif" width="100%" alt="arcgispro-zhitu 四阶段副本安全工作流：零配置探测与盘点、图目确认与 saveACopy 副本隔离、符号底图装配、预检门禁导出">
</p>

<sub>静态可编辑源文件：<a href="./assets/readme/workflow.svg"><code>assets/readme/workflow.svg</code></a></sub>

## 你会得到什么

- **可迁移工程副本与工作 GDB**：原始 `.aprx` 与源数据保持只读，中间与最终成果落盘至独立任务目录。
- **验收合格的成品图件**：按用途导出 PNG、TIF 或嵌字体矢量 PDF，附低分过程草图与参数口径说明。
- **即用在线底图与样式产物**：可直接加载的 `.lyrx`（Esri Wayback 历史影像、天地图、高德、MapBox）及 `.stylx` 符号与 18 套海报主题。
- **结构化核验记录**：区分已实测与未检查项的执行、数据、视觉和迁移四类核查实况。

## 自然语言触发示例

- 「盘点这份研究区地理数据库，先列出专题图目与配色计划，确认后再出图」
- 「在工程副本中完成分级设色布局，做导出前预检并输出 300 dpi PNG 和矢量 PDF」
- 「加载 2020 年 Esri Wayback 历史卫星影像底图，为该乡镇制作区位图」
- 「把指定 `.stylx` 样式库套用到现状图层，或仅给背景与路网应用 `japanese_ink` 海报主题」

## 配置与密钥

- **零配置开箱即用**：`scripts/core/load_local_config.py` 自动按 `ARCGIS_PRO_PYTHON` / `ARCGIS_PRO_DIR` 环境变量与 Windows 注册表 `HKLM/HKCU\SOFTWARE\ESRI\ArcGISPro\InstallDir` 定位 ArcGIS Pro 内置 ArcPy。
- **可选外部配置**：如需固定自定义安装目录或个人偏好，可复制 `assets/local-config.example.json` 至 `~/.config/arcgis-pro-cartography/config.json`（或通过 `ARCGIS_PRO_CARTOGRAPHY_CONFIG` 指定路径），全部字段可选。
- **在线底图 API Key（按需）**：Esri 影像、海洋、山影与 Wayback **免 Key**；天地图（须选「服务器端」应用类型）、MapBox、高德通过本机环境变量（`TIANDITU_KEY`、`MAPBOX_ACCESS_TOKEN`、`AMAP_KEY`）在运行时注入，绝不写入 Skill、配置 JSON 或对话日志。

## 兼容平台与依赖

| 维度 | 支持与实测状态 |
| --- | --- |
| Windows + ArcGIS Pro 3.x | **已支持**（已实测 Windows + ArcGIS Pro 3.7 内置 ArcPy；其余 3.x 预期兼容、待实机验证） |
| macOS / Linux | **不支持本地 ArcPy**（ArcGIS Pro 仅 Windows 版）；纯 Python 配置检查与 `.lyrx` 生成支持 Python 3.10+（非 Windows 待实机验证） |
| 运行方式 | 同时支持 `arcgis-pro-bridge` MCP 与无 Bridge 降级（直接调用本机 ArcPy Python） |
| 可选 Python 包 | `check_runtime.py` 需 `mcp`；`make_dem_legend_png.py` 需 `Pillow`；其余纯配置与底图脚本仅用标准库 |
| 宿主能力 | 宿主中立，无子 Agent 环境可由主 Agent 独立完成 |

## 数据流向与边界

- **本地分析与制图（默认离线）**：空间分析、渲染、标注、布局与导出均在本机 ArcGIS Pro 进程运行，**零业务数据外发**。
- **可选在线底图（仅显式调用时联网）**：请求 Esri（`wayback-a.maptiles.arcgis.com`、`server.arcgisonline.com`）或用户指定的天地图/MapBox/高德瓦片接口，**不上传本地矢量、栅格或 `.aprx`**；含 Key 的 `.lyrx` 仅输出到用户工作目录。
- **不适用范围与相邻 Skill**：不用于 QGIS、纯 Web 地图前端、PPT 或思维导图。国土规划建库、三调/用地用海统计、勘界回推、界址点表、部委报批 TXT、动态维护 GDB 质检与按符号导 CAD 由相邻 Skill [`guotu-gis`](https://github.com/chenyyyy005/guotu-gis) 负责。

## 测试与排查

```text
# 离线自检（无需启动 ArcGIS Pro，24 条纯标准库属性测试）
py -3 scripts/core/load_local_config.py --check
py -3 scripts/basemap/generate_basemap_lyrx.py --list
py -3 -m unittest discover -s tests -v

# 已安装 ArcGIS Pro 时的布局预检
"<arcgispro-py3>/python.exe" scripts/core/export_layout.py --project <工程副本.aprx> --layout <布局名> --preflight-only
```

<details>
<summary>常见问题排查（点击展开）</summary>

- **未自动找到 ArcPy Python**：运行 `load_local_config.py --check` 查看探测来源；非标准路径或克隆 conda 环境可设 `ARCGIS_PRO_PYTHON` 环境变量。
- **天地图白屏或报 `403`（`301012`）**：在天地图控制台将 Key 类型从「浏览器端」切为「服务器端」，再用无 `User-Agent` 的单瓦片请求复测。
- **Esri SSL 失败或 Wayback 白屏**：统一用 `server.arcgisonline.com`，Wayback 使用 `load_wayback_history.py` 默认 XYZ 瓦片 `.lyrx`。
- **`.stylx` 字符标记显示方块**：检查符号引用的 `fontFamilyName` 并补装对应字体后重开工程。

</details>

## 许可协议

- 本 Skill 采用 **GNU GPL-3.0** 协议发布（详见 [LICENSE](./LICENSE)）。
- 在线底图 `.lyrx` 结构与 Wayback 思路参考开源项目 CCTool（LGPL-3.0），对应来源声明保留在 [assets/basemap/lgpl-notice.txt](./assets/basemap/lgpl-notice.txt)。

---

如果这套工作流在 ArcGIS Pro 出图时帮上了忙，欢迎点个 Star 收藏；遇到问题或想补常用底图，直接提 Issue 就行。
