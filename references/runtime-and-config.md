# 运行环境、ArcPy 通道与外部配置

上级入口：[SKILL.md](../SKILL.md)

## 零配置探测与可选外部配置

本机安装路径、ArcPy 解释器与可选输出习惯不写进 Skill 目录，按以下优先级解析（默认零配置即可运行）：

1. **显式配置覆盖**（全部字段可选）：`--config` 参数 → 环境变量 `ARCGIS_PRO_CARTOGRAPHY_CONFIG` → `~/.config/arcgis-pro-cartography/config.json`。仅需固定自定义路径时，可参考 `assets/local-config.example.json` 创建。
2. **环境变量覆盖**：`ARCGIS_PRO_PYTHON`（直接指定解释器）或 `ARCGIS_PRO_DIR`（推导 `bin/Python/envs/arcgispro-py3/python.exe`）。
3. **自动探测兜底**：读取 Windows 注册表 `HKLM/HKCU\SOFTWARE\ESRI\ArcGISPro\InstallDir` 及常见安装路径定位内置 ArcPy Python。
4. 新任务先静默运行 `py -3 scripts/core/load_local_config.py --check`，一次确认本机 ArcPy 解释器路径与就绪状态（未配置外部 JSON 时正常退出并输出探测结果）。

## 本机 ArcPy 执行通道

1. **直连运行**：本地空间分析、数据盘点、符号渲染、版面装配与导出均直接通过探测到的 ArcGIS Pro 内置 Python（`"<arcgispro-py3>/python.exe"`）执行，无需额外安装或配置外部 MCP 服务。
2. **显式打开工程副本**：所有脚本使用 `arcpy.mp.ArcGISProject(r"<工程副本绝对路径.aprx>")` 显式打开目标副本；不要依赖桌面活动工程或未保存的界面状态。
3. **合并批处理以减少冷启动**：ArcPy 每次拉起独立子进程约消耗数秒冷启动开销；多图或连续分析步骤尽量合并在同一次脚本执行中按顺序完成，避免碎步反复拉起子进程，且不要在父进程持有 `.aprx` 句柄的同时启动子进程修改同一工程（否则 `aprx.save()` 会触发文件锁 `OSError`）。
4. **纯离线标准库脚本**：`scripts/core/load_local_config.py` 与 `scripts/basemap/` 下生成 `.lyrx` 底图文件的脚本仅依赖 Python 3.10+ 标准库，不要求启动 ArcGIS Pro。

## 按需可选依赖

| 依赖 | 何时需要 | 说明 |
| --- | --- | --- |
| Windows + ArcGIS Pro 3.x（内置 `arcgispro-py3`，含 `arcpy`、`numpy`） | 一切本地空间分析与制图任务 | 由用户自行安装并激活 ArcGIS Pro；`arcpy` 不通过 `pip` 安装，也不改动 Pro 默认只读 conda 环境 |
| `Pillow`（`PIL`） | 仅运行 `scripts/location/make_dem_legend_png.py` 导出区位图 DEM 图例时需要 | 仅在本次任务实际用到且缺失时，向用户确认后再安装到当前可用 Python 环境 |

## 进程、副本与许可边界

- **禁止 GUI 关键字与键鼠接管**：后台每次调用都是独立子进程，不使用 `CURRENT` 或 `activeView`，也禁止调用桌面键鼠自动化工具；中间检查一律导出图像后内嵌读取。
- **副本保护**：原始 `.aprx` 与源数据只读。`saveACopy` 后原对象仍指向旧文件，必须释放旧引用并从副本路径重新打开再编辑。涉及增删字段或几何修复前，先把涉及图层复制到独立工作 GDB 并重连数据源。
- **新建工程**：不把 `ArcGISProject("NEW")` 当作通用建工程接口；新工程从空白模板或已有可复用工程另存副本。
- **扩展许可**：调用 Spatial Analyst、Network Analyst 等工具前先用 `arcpy.CheckExtension` 检查，只签出本次实际用到的扩展；注意在 ArcGIS Pro 3.7 独立进程脚本末尾不要强行调用 `arcpy.CheckInExtension("Spatial")`（实测可能触发访问冲突，进程退出时会自动释放）。
- **路径与对象区分**：传给 ArcPy 的路径先用 `Path.resolve()` 规范分隔符；独立 `Table` 与图层接口不同，不对 `Table` 调用图层专属方法。
