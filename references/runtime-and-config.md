# 运行环境、MCP 检测、依赖安装与外部配置

上级入口：[SKILL.md](../SKILL.md)

## 启用时 MCP 检测

每次启用本 Skill 时，优先运行纯标准库脚本 `scripts/core/check_mcp.py` 查清本机与客户端的 `arcgis-pro-bridge` MCP 状态（只读、零网络、默认退出码 `0`）：

```text
# 启用静默检测（若当前宿主工具列表已见 health_check 等工具，追加 --host-mounted）
py -3 scripts/core/check_mcp.py
py -3 scripts/core/check_mcp.py --host-mounted

# 可选：显式指定 MCP 配置文件或本地仓库目录；加 --probe 执行真实 stdio ping + health_check
py -3 scripts/core/check_mcp.py --config "<mcp_config.json>" --probe
py -3 scripts/core/check_mcp.py --mcp-dir "<MCP安装目录>" --require-ready
```

按返回的 `status` 分流处理：

| `status` | 含义 | Agent 处理动作 |
| --- | --- | --- |
| `host_mounted_verify_required` | 当前宿主已挂载 `arcgis-pro-bridge` | 立即调用 `health_check(timeout_seconds=30)`；通过即开工，失败则调 `detect_arcgis_environment` / `doctor` 排查 |
| `installed_not_mounted` | 本机已装好仓库与 `.venv`（或配置有效），但客户端未生效 | 直接展示 `client_config_snippets`，提醒写入宿主配置并重启/刷新客户端后复检，不重复克隆 |
| `configured_broken` | 找到 MCP 配置文件，但解析失败、缺段或启动命令/脚本路径失效 | 报告 `mcp_config.error`，引导修复配置路径或补跑 `setup_dependencies.py --apply` |
| `repo_partial_needs_sync` | 已找到仓库目录但缺少 `.venv` | 经用户确认后执行 `setup_dependencies.py --mcp-dir "<目录>" --apply` 完成 `uv sync` |
| `not_installed` | 未挂载且本机未检测到 MCP 仓库与配置 | 本地 ArcGIS Pro 任务先停住进入下方「安装依赖环节」；纯标准库离线脚本顺带提示不阻断 |
| `unsupported_platform` | 非 Windows 系统 | 提示本地 ArcGIS Pro/MCP 仅支持 Windows，仅执行纯标准库离线脚本 |

## 安装依赖环节（计划 → 授权 → 执行 → 复检）

所有依赖按必要性分为三层；**默认先只读生成计划，获用户明确授权后再安装**，不破坏 ArcGIS Pro 默认只读 conda 环境，也不静默改写宿主配置。

| 依赖层级 | 组件 | 何时需要 | 获取与安装方式 |
| --- | --- | --- | --- |
| 系统运行时（人工安装） | Windows + ArcGIS Pro 3.x（内置 `arcgispro-py3` 含 `arcpy`、`numpy`） | 一切本地空间分析与制图任务 | 用户自行安装并激活 ArcGIS Pro；`arcpy` 不通过 `pip`/`uv` 安装 |
| 推荐桥接依赖（MCP） | `git` + Python 3.11+ + `uv` + [`ArcGIS-Pro-Bridge-MCP-Server`](https://github.com/Sangwxx/ArcGIS-Pro-Bridge-MCP-Server)（MIT，`uv sync` 安装 `mcp[cli]>=1.9.4`） | 本地分析、工程/GDB 盘点、断链排查、后台 ArcPy 与可选当前窗口 Add-in | 先由脚本预览计划，授权后加 `--apply` 自动克隆并同步 `.venv` |
| 按需可选 Python 包 | `Pillow`（`PIL`）、`mcp` | 仅 `make_dem_legend_png.py` 需 `Pillow`；仅 `check_runtime.py` 需 `mcp`（已装 MCP 时可直接复用其 `.venv`） | 仅在本次任务用到且缺失时，通过 `--optional pillow,mcp --apply` 安装到当前用户 Python/venv |

### 一、只读预览与授权决策

1. 承接上方 `scripts/core/check_mcp.py` 检测结果：若 `status` 为 `host_mounted_verify_required` 且调用 `health_check(timeout_seconds=30)` 通过，同时不缺本次所需可选包，直接跳过安装进入盘点。
2. 若检测返回 `not_installed` / `repo_partial_needs_sync`（且需执行本地 ArcGIS Pro / ArcPy 任务）或缺少本次所需可选包，先运行只读计划预览脚本（不传 `--apply` 绝不写入或安装）：
   ```text
   py -3 scripts/core/setup_dependencies.py
   py -3 scripts/core/setup_dependencies.py --mcp-dir "<MCP安装目录>" --optional pillow
   ```
3. 向用户展示脚本输出的 `blockers`、`actions` 与目标安装目录，并提供两个选项等待授权：
   - **选项 1（推荐）：授权执行依赖安装**。获批后执行下方 `--apply` 命令自动完成克隆、依赖同步与复检，再按输出的宿主配置片段完成接入。
   - **选项 2：暂不安装 MCP，改走本机 ArcPy 直连**。仅在用户明确跳过且 `arcgis_pro_python_ready` 为真时继续，交付时如实注明未使用 MCP。
4. 仅运行纯标准库离线脚本（如 `generate_basemap_lyrx.py`）时不阻断，顺带一句提示后续做本地制图时建议安装 MCP。

### 二、授权执行与失败恢复

若预览 `blockers` 提示缺少系统前置工具，先请用户补齐后重开终端（或在获授权后执行）：
- 缺 `git`：`winget install Git.Git`
- 缺 `uv`：PowerShell 执行 `irm https://astral.sh/uv/install.ps1 | iex` 或 `winget install astral-sh.uv`

前置工具就位且用户确认目录后，执行授权安装并自动复检：

```text
# 安装 arcgis-pro-bridge MCP（克隆仓库 + uv sync + 复检）
py -3 scripts/core/setup_dependencies.py --mcp-dir "<MCP安装目录>" --apply

# 同时按需安装可选 Python 包（白名单：pillow、mcp）
py -3 scripts/core/setup_dependencies.py --mcp-dir "<MCP安装目录>" --optional pillow,mcp --apply

# 跳过 MCP，仅补装可选 Python 包
py -3 scripts/core/setup_dependencies.py --skip-mcp --optional pillow --apply
```

- **安全与幂等**：脚本拒绝覆盖非空且非目标仓库的目录；已克隆的仓库跳过 `git clone` 直接复核；若某步因网络或权限中断，保留已完成产物并输出 `failed_step` 与 `recovery_hint`，修复后重跑同一命令即可续跑。
- **手动等价命令**（适合自行操作）：
  ```text
  git clone https://github.com/Sangwxx/ArcGIS-Pro-Bridge-MCP-Server.git "<MCP安装目录>"
  cd "<MCP安装目录>"
  uv sync
  ```

### 三、接入宿主与连通验收

`setup_dependencies.py` 会在 `client_config_snippets` 输出已填好绝对路径的配置片段。配置应写入宿主的 MCP 配置文件，不要复制到终端直接运行；服务端由宿主按 `stdio` 自动拉起，无需手动常驻终端窗口：

- JSON 格式客户端（通用 `mcpServers` 结构）：
  ```json
  {
    "mcpServers": {
      "arcgis-pro-bridge": {
        "command": "uv",
        "args": ["run", "arcgis_mcp_server.py"],
        "cwd": "<MCP安装目录>"
      }
    }
  }
  ```
- TOML 格式客户端（通用 `mcp_servers` 结构）：
  ```toml
  [mcp_servers.arcgis-pro-bridge]
  command = "uv"
  args = ["run", "arcgis_mcp_server.py"]
  cwd = "<MCP安装目录>"
  ```
- Windows GUI 宿主若因 PATH 隔离找不到 `uv`，改用批处理或虚拟环境 Python 绝对路径（二者任选其一）：
  - `command`: `"cmd"`, `args`: `["/c", "<MCP安装目录>\\start-mcp-server.bat"]`
  - `command`: `"<MCP安装目录>\\.venv\\Scripts\\python.exe"`, `args`: `["<MCP安装目录>\\arcgis_mcp_server.py"]`

保存配置后完全重启 AI 客户端或刷新 MCP 列表，在对话中依次调用 `ping` 与 `health_check(timeout_seconds=30)` 核实链路与 ArcPy 正常。若 ArcGIS Pro 装在非默认目录导致探测失败，在 MCP `env` 补充 `ARCGIS_PRO_PYTHON` 或 `ARCGIS_PRO_INSTALL_DIR`。

## 零配置探测与可选外部配置

本机安装路径、ArcPy 解释器与可选输出习惯不写进 Skill 目录，按以下优先级解析（默认零配置即可运行）：

1. **显式配置覆盖**（全部字段可选）：`--config` 参数 → 环境变量 `ARCGIS_PRO_CARTOGRAPHY_CONFIG` → `~/.config/arcgis-pro-cartography/config.json`。仅需固定自定义路径时，可参考 `assets/local-config.example.json` 创建。
2. **环境变量覆盖**：`ARCGIS_PRO_PYTHON`（直接指定解释器）或 `ARCGIS_PRO_DIR`（推导 `bin/Python/envs/arcgispro-py3/python.exe`）。
3. **自动探测兜底**：读取 Windows 注册表 `HKLM/HKCU\SOFTWARE\ESRI\ArcGISPro\InstallDir` 及常见安装路径定位内置 ArcPy Python。
4. 新任务先静默运行 `scripts/core/load_local_config.py --check`，一次确认 ArcPy 解释器与 `mcp_setup`（`git`/`uv`/Python 版本）状态（未配置外部 JSON 时正常退出并输出探测结果）。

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
- **专项脚本复查**：需要独立复查 MCP 配置与真实 ArcPy 工程读取时，可在安装了 Python `mcp` 包的环境（或 MCP 仓库 `.venv`）中运行 `scripts/core/check_runtime.py --config <json_or_toml> --project <aprx> --report <新json>`（同时支持 JSON `mcpServers` 与 TOML `mcp_servers`，支持 `ARCGIS_MCP_CONFIG`、`--timeout` 与 `--overwrite`）。
