# 运行环境与外部配置

上级入口：[SKILL.md](../SKILL.md)

## 零配置探测与可选外部配置

本机安装路径、ArcPy 解释器与可选输出习惯不写进 Skill 目录，按以下优先级解析（默认零配置即可运行）：

1. **显式配置覆盖**（全部字段可选）：`--config` 参数 → 环境变量 `ARCGIS_PRO_CARTOGRAPHY_CONFIG` → `~/.config/arcgis-pro-cartography/config.json`。仅需固定自定义路径时，可参考 `assets/local-config.example.json` 创建。
2. **环境变量覆盖**：`ARCGIS_PRO_PYTHON`（直接指定解释器）或 `ARCGIS_PRO_DIR`（推导 `bin/Python/envs/arcgispro-py3/python.exe`）。
3. **自动探测兜底**：读取 Windows 注册表 `HKLM/HKCU\SOFTWARE\ESRI\ArcGISPro\InstallDir` 及常见安装路径定位内置 ArcPy Python。
4. 新任务可先静默运行 `scripts/core/load_local_config.py --check`，快速确认 ArcPy 解释器是否就位（未配置外部 JSON 时正常退出并给出探测结果）。

## MCP Bridge 与 ArcPy 通道

1. **优先预检**：具备 `arcgis-pro-bridge` 时，先调用 `health_check(timeout_seconds=30)`，同时确认服务连通且 ArcPy 可运行。仅在失败时追加 `detect_arcgis_environment` 或 `doctor` 排查，不每次全量诊断。
2. **离线降级**：MCP 不可用但本机 ArcPy 解释器可用时，直接通过本机 ArcPy Python 执行任务脚本，并在汇报中如实说明实际执行通道，不把降级说成 MCP 已连接。
3. **盘点验证**：使用 `inspect_project_context`、`list_gis_layers`、`inspect_gdb` 盘点工程。注意 `aprx_archive` 或 `archive_metadata_only` 模式只解析归档元数据，不能证明数据源可读；交付前必须用真实 ArcPy 打开核验。
4. **结构化优先**：`buffer_features`、`clip_features` 等现有结构化工具能完成时优先调用；其余分析、符号、标注与布局走 `execute_arcpy_code`，显式传入 `project_path=<副本绝对路径>` 与 `open_current_project=false`，代码使用注入的 `arcgis_project`。

## 进程、副本与许可边界

- **禁止 GUI 关键字与键鼠接管**：后台每次调用都是独立子进程，不使用 `CURRENT` 或 `activeView`，也禁止调用桌面键鼠自动化工具；中间检查一律导出图像后内嵌读取。
- **副本保护**：原始 `.aprx` 与源数据只读。`saveACopy` 后原对象仍指向旧文件，必须释放旧引用并从副本路径重新打开再编辑。涉及增删字段或几何修复前，先把涉及图层复制到独立工作 GDB 并重连数据源。
- **新建工程**：不把 `ArcGISProject("NEW")` 当作通用建工程接口；新工程从空白模板或已有可复用工程另存副本。
- **扩展许可**：调用 Spatial Analyst、Network Analyst 等工具前先用 `arcpy.CheckExtension` 检查，只签出本次实际用到的扩展，并在 `finally` 中归还。
- **路径与对象区分**：传给 ArcPy 的路径先用 `Path.resolve()` 规范分隔符；独立 `Table` 与图层接口不同，不对 `Table` 调用图层专属方法。
- **专项脚本复查**：需要独立复查 MCP 配置与真实 ArcPy 工程读取时，可在安装了 Python `mcp` 包的环境中运行 `scripts/core/check_runtime.py --config <toml> --project <aprx> --report <新json>`（支持 `ARCGIS_MCP_CONFIG` 环境变量、`--timeout` 与 `--overwrite`）。
