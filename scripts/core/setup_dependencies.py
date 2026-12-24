#!/usr/bin/env python3
"""ArcGIS Pro 制图 Skill 依赖检查与授权安装工具（纯标准库，默认只读预览，不传 --apply 绝不改动系统）。"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import load_local_config  # noqa: E402

MCP_DIR_ENV_VAR = "ARCGIS_MCP_DIR"
DEFAULT_MCP_DIR_NAME = "ArcGIS-Pro-Bridge-MCP-Server"
MCP_REPO_GIT_URL = f"{load_local_config.MCP_REPO_URL}.git"

OPTIONAL_PACKAGES: dict[str, dict[str, str]] = {
    "pillow": {
        "pip_name": "Pillow",
        "import_name": "PIL",
        "purpose": "仅区位图 DEM 图例导出（scripts/location/make_dem_legend_png.py）需要",
    },
    "mcp": {
        "pip_name": "mcp",
        "import_name": "mcp",
        "purpose": "仅独立复查脚本（scripts/core/check_runtime.py）需要；已装 MCP 时可直接复用其 .venv",
    },
}


def _is_windows() -> bool:
    return os.name == "nt"


def _in_virtualenv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix) or hasattr(sys, "real_prefix")


def resolve_mcp_dir(explicit: str | None = None) -> Path:
    """按 --mcp-dir > 环境变量 ARCGIS_MCP_DIR > <home>/tools/ArcGIS-Pro-Bridge-MCP-Server 解析目录。"""
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_val = os.environ.get(MCP_DIR_ENV_VAR, "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    return (Path.home() / "tools" / DEFAULT_MCP_DIR_NAME).resolve()


def parse_optional_packages(raw: str | None) -> list[str]:
    """解析并白名单校验 --optional 参数。"""
    if not raw or not raw.strip():
        return []
    seen: list[str] = []
    invalid: list[str] = []
    for token in raw.split(","):
        key = token.strip().lower()
        if not key:
            continue
        if key not in OPTIONAL_PACKAGES:
            invalid.append(token.strip())
            continue
        if key not in seen:
            seen.append(key)
    if invalid:
        allowed = ", ".join(sorted(OPTIONAL_PACKAGES))
        raise ValueError(f"不支持的可选依赖包：{', '.join(invalid)}；允许值：{allowed}")
    return seen


def _inspect_mcp_dir(mcp_dir: Path) -> dict[str, object]:
    exists = mcp_dir.exists()
    is_file = mcp_dir.is_file()
    is_dir = mcp_dir.is_dir()
    is_empty = True
    if is_dir:
        try:
            is_empty = next(mcp_dir.iterdir(), None) is None
        except OSError:
            is_empty = False

    repo_present = is_dir and (mcp_dir / "arcgis_mcp_server.py").is_file()
    bat_present = is_dir and (mcp_dir / "start-mcp-server.bat").is_file()

    venv_python: str | None = None
    if is_dir:
        for rel in (Path(".venv") / "Scripts" / "python.exe", Path(".venv") / "bin" / "python"):
            cand = mcp_dir / rel
            if cand.is_file():
                venv_python = str(cand.resolve())
                break

    conflict = is_file or (is_dir and not is_empty and not repo_present)
    return {
        "path": str(mcp_dir),
        "exists": exists,
        "is_empty": is_empty,
        "repo_present": repo_present,
        "bat_present": bat_present,
        "venv_ready": bool(venv_python),
        "venv_python": venv_python,
        "conflict": conflict,
    }


def _inspect_optional_packages(mcp_state: dict[str, object]) -> dict[str, dict[str, object]]:
    status: dict[str, dict[str, object]] = {}
    for key, meta in OPTIONAL_PACKAGES.items():
        spec = importlib.util.find_spec(meta["import_name"])
        installed = spec is not None
        reusable_via_mcp_venv = key == "mcp" and bool(mcp_state.get("venv_ready"))
        status[key] = {
            "pip_name": meta["pip_name"],
            "import_name": meta["import_name"],
            "installed_in_current_python": installed,
            "reusable_via_mcp_venv": reusable_via_mcp_venv,
            "ready": installed or reusable_via_mcp_venv,
            "purpose": meta["purpose"],
        }
    return status


def _toml_string(value: str) -> str:
    if "'" not in value and "\n" not in value and "\r" not in value:
        return f"'{value}'"
    return json.dumps(value, ensure_ascii=False)


def build_client_config_snippets(mcp_dir: Path) -> dict[str, object]:
    """生成宿主中立的 MCP stdio 配置片段（JSON 与 TOML，含 Windows PATH 隔离兜底）。"""
    mcp_dir_str = str(mcp_dir)
    bat_path = str(mcp_dir / "start-mcp-server.bat")
    venv_py = str(mcp_dir / ".venv" / "Scripts" / "python.exe")
    server_py = str(mcp_dir / "arcgis_mcp_server.py")

    return {
        "json_uv": {
            "mcpServers": {
                load_local_config.MCP_SERVER_NAME: {
                    "command": "uv",
                    "args": ["run", "arcgis_mcp_server.py"],
                    "cwd": mcp_dir_str,
                }
            }
        },
        "json_bat_windows_gui": {
            "mcpServers": {
                load_local_config.MCP_SERVER_NAME: {
                    "command": "cmd",
                    "args": ["/c", bat_path],
                }
            }
        },
        "json_venv_python": {
            "mcpServers": {
                load_local_config.MCP_SERVER_NAME: {
                    "command": venv_py,
                    "args": [server_py],
                }
            }
        },
        "toml_uv": (
            f"[mcp_servers.{load_local_config.MCP_SERVER_NAME}]\n"
            'command = "uv"\n'
            'args = ["run", "arcgis_mcp_server.py"]\n'
            f"cwd = {_toml_string(mcp_dir_str)}\n"
        ),
    }


def _pip_install_command(pip_name: str) -> list[str]:
    cmd = [sys.executable, "-m", "pip", "install"]
    if not _in_virtualenv():
        cmd.append("--user")
    cmd.append(pip_name)
    return cmd


def build_dependency_plan(
    *,
    mcp_dir: Path,
    config_path: Path | None = None,
    skip_mcp: bool = False,
    optional_packages: list[str] | None = None,
    allow_non_windows: bool = False,
) -> dict[str, object]:
    """只读收集本机环境与依赖状态，并生成结构化安装计划（不修改任何文件或软件）。"""
    cfg_path = config_path if config_path is not None else load_local_config.resolve_config_path()
    local_report = load_local_config.inspect_local_config(cfg_path, check_paths=True)
    mcp_prereqs: dict[str, object] = local_report["mcp_setup"]  # type: ignore[assignment]
    mcp_state = _inspect_mcp_dir(mcp_dir)
    optional_status = _inspect_optional_packages(mcp_state)
    requested_optional = list(optional_packages or [])

    actions: list[dict[str, object]] = []
    blockers: list[str] = []
    windows = _is_windows()

    # 1. 系统运行时：ArcGIS Pro（不可脚本自动安装）
    if not windows and not skip_mcp and not allow_non_windows:
        blockers.append(
            "当前非 Windows 平台，ArcGIS Pro 与 arcgis-pro-bridge MCP 仅支持 Windows；"
            "若仅需纯标准库脚本或可选 Python 包，请加 --skip-mcp。"
        )
    if windows and not local_report.get("arcgis_pro_python_ready"):
        actions.append(
            {
                "id": "arcgis_pro_runtime",
                "scope": "system",
                "status": "manual_required",
                "description": (
                    "未探测到 ArcGIS Pro 内置 ArcPy；请确认已安装 ArcGIS Pro 3.x，"
                    "或通过环境变量 ARCGIS_PRO_PYTHON / ARCGIS_PRO_DIR 指定安装位置。"
                ),
                "command": None,
                "cwd": None,
            }
        )

    # 2. 推荐依赖：arcgis-pro-bridge MCP
    if skip_mcp:
        actions.append(
            {
                "id": "mcp_bridge",
                "scope": "mcp",
                "status": "skipped",
                "description": "已按 --skip-mcp 跳过 arcgis-pro-bridge MCP 安装；本地任务可降级直连本机 ArcPy。",
                "command": None,
                "cwd": None,
            }
        )
    else:
        if mcp_state["conflict"]:
            blockers.append(
                f"目标目录非空且不含 arcgis_mcp_server.py，拒绝覆盖：{mcp_dir}；请改用空目录通过 --mcp-dir 指定。"
            )

        missing_tools: list[str] = list(mcp_prereqs.get("missing_prerequisites") or [])  # type: ignore[arg-type]
        if not mcp_prereqs.get("python_311_plus") and not mcp_state["venv_ready"]:
            blockers.append(
                f"当前 Python 版本为 {mcp_prereqs.get('python_version')}，arcgis-pro-bridge MCP 需要 Python 3.11+。"
            )
        if not mcp_prereqs.get("git_ready") and not mcp_state["repo_present"]:
            blockers.append(
                "未检测到 git；请先安装 Git（例如在终端执行 winget install Git.Git）后再克隆 MCP 仓库。"
            )
            actions.append(
                {
                    "id": "install_git",
                    "scope": "prerequisite",
                    "status": "manual_required",
                    "description": "安装 Git 后重开终端，以便克隆 ArcGIS-Pro-Bridge-MCP-Server 仓库。",
                    "command": ["winget", "install", "Git.Git"],
                    "cwd": None,
                }
            )
        if not mcp_prereqs.get("uv_ready") and not mcp_state["venv_ready"]:
            blockers.append(
                "未检测到 uv；请先安装 uv（PowerShell 执行 irm https://astral.sh/uv/install.ps1 | iex "
                "或 winget install astral-sh.uv）后重开终端。"
            )
            actions.append(
                {
                    "id": "install_uv",
                    "scope": "prerequisite",
                    "status": "manual_required",
                    "description": "安装 uv 包管理器后重开终端，用于同步 MCP 虚拟环境依赖。",
                    "command": ["winget", "install", "astral-sh.uv"],
                    "cwd": None,
                }
            )

        git_cmd = str(mcp_prereqs.get("git_path") or "git")
        uv_cmd = str(mcp_prereqs.get("uv_path") or "uv")

        if mcp_state["repo_present"]:
            actions.append(
                {
                    "id": "clone_mcp_repo",
                    "scope": "mcp",
                    "status": "done",
                    "description": f"已检测到现有仓库，幂等跳过克隆：{mcp_dir}",
                    "command": None,
                    "cwd": None,
                }
            )
        else:
            actions.append(
                {
                    "id": "clone_mcp_repo",
                    "scope": "mcp",
                    "status": "planned",
                    "description": f"克隆开源仓库 {MCP_REPO_GIT_URL} 至 {mcp_dir}",
                    "command": [git_cmd, "clone", MCP_REPO_GIT_URL, str(mcp_dir)],
                    "cwd": None,
                }
            )

        actions.append(
            {
                "id": "sync_mcp_venv",
                "scope": "mcp",
                "status": "done" if mcp_state["venv_ready"] else "planned",
                "description": (
                    f"已检测到 MCP 虚拟环境：{mcp_state['venv_python']}"
                    if mcp_state["venv_ready"]
                    else "在 MCP 仓库目录执行 uv sync，安装 mcp[cli] 至独立 .venv（不改动系统与 ArcPy 环境）"
                ),
                "command": None if mcp_state["venv_ready"] else [uv_cmd, "sync"],
                "cwd": None if mcp_state["venv_ready"] else str(mcp_dir),
            }
        )

        actions.append(
            {
                "id": "register_mcp_in_client",
                "scope": "mcp",
                "status": "manual_required",
                "description": (
                    "将 client_config_snippets 中对应格式的配置写入当前 AI 客户端的 MCP 配置文件并重启，"
                    "随后调用 ping 与 health_check 验证连通（本脚本不自动改写宿主配置）。"
                ),
                "command": None,
                "cwd": None,
            }
        )
        _ = missing_tools

    # 3. 按需可选 Python 包
    for pkg_key in requested_optional:
        pkg_info = optional_status[pkg_key]
        pip_name = str(pkg_info["pip_name"])
        if pkg_info["installed_in_current_python"]:
            actions.append(
                {
                    "id": f"install_optional_{pkg_key}",
                    "scope": "optional_python",
                    "status": "done",
                    "description": f"当前 Python 环境已安装 {pip_name}，跳过安装。",
                    "command": None,
                    "cwd": None,
                }
            )
        else:
            actions.append(
                {
                    "id": f"install_optional_{pkg_key}",
                    "scope": "optional_python",
                    "status": "planned",
                    "description": f"在当前 Python 环境按需安装 {pip_name}（{pkg_info['purpose']}）",
                    "command": _pip_install_command(pip_name),
                    "cwd": None,
                }
            )

    planned_count = sum(1 for item in actions if item["status"] == "planned")
    return {
        "mode": "plan",
        "platform": sys.platform,
        "is_windows": windows,
        "arcgis_pro_python_ready": bool(local_report.get("arcgis_pro_python_ready")),
        "arcgis_pro_python": local_report.get("arcgis_pro_python"),
        "discovery_source": local_report.get("discovery_source"),
        "mcp_prerequisites": mcp_prereqs,
        "mcp_dir": mcp_state,
        "optional_packages": optional_status,
        "requested_optional": requested_optional,
        "skip_mcp": skip_mcp,
        "planned_action_count": planned_count,
        "blockers": blockers,
        "actions": actions,
        "client_config_snippets": build_client_config_snippets(mcp_dir),
    }


def apply_dependency_plan(plan: dict[str, object]) -> dict[str, object]:
    """在用户授权后执行计划中 status=='planned' 的安装步骤，并在完成后自动复检。"""
    result = dict(plan)
    result["mode"] = "apply"
    result["executed"] = []
    result["ok"] = False

    blockers: list[str] = list(plan.get("blockers") or [])  # type: ignore[arg-type]
    if blockers:
        result["failed_step"] = "preflight_blockers"
        result["recovery_hint"] = "请先按 blockers 补齐前置工具或更换空目录后重试，或加 --skip-mcp 跳过 MCP 安装。"
        return result

    mcp_dir_path = Path(str(plan["mcp_dir"]["path"]))  # type: ignore[index]
    executed: list[dict[str, object]] = result["executed"]  # type: ignore[assignment]

    for action in plan["actions"]:  # type: ignore[index]
        if action["status"] != "planned":
            continue
        cmd = action.get("command")
        if not isinstance(cmd, list) or not cmd:
            continue

        if action["id"] == "clone_mcp_repo":
            mcp_dir_path.parent.mkdir(parents=True, exist_ok=True)

        cwd = action.get("cwd")
        try:
            proc = subprocess.run(
                cmd,
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                check=False,
            )
        except OSError as exc:
            executed.append(
                {
                    "id": action["id"],
                    "command": cmd,
                    "cwd": cwd,
                    "returncode": -1,
                    "stderr_tail": str(exc),
                }
            )
            result["failed_step"] = action["id"]
            result["recovery_hint"] = f"无法启动命令 {cmd[0]}；请确认可执行文件存在并重试。"
            return result

        step_record = {
            "id": action["id"],
            "command": cmd,
            "cwd": cwd,
            "returncode": proc.returncode,
            "stdout_tail": (proc.stdout or "")[-600:].strip(),
            "stderr_tail": (proc.stderr or "")[-800:].strip(),
        }
        executed.append(step_record)
        if proc.returncode != 0:
            result["failed_step"] = action["id"]
            result["recovery_hint"] = (
                f"步骤 {action['id']} 执行失败（退出码 {proc.returncode}）；"
                "保留已完成产物，修复报错原因后重新运行相同命令即可幂等续跑。"
            )
            return result

    # 安装后复检
    post_mcp = _inspect_mcp_dir(mcp_dir_path)
    post_optional = _inspect_optional_packages(post_mcp)
    verify_errors: list[str] = []
    if not plan["skip_mcp"]:
        if not post_mcp["repo_present"]:
            verify_errors.append(f"复检失败：未在 {mcp_dir_path} 找到 arcgis_mcp_server.py")
        if not post_mcp["venv_ready"]:
            verify_errors.append(f"复检失败：未在 {mcp_dir_path} 找到已同步的 .venv Python")
    for pkg_key in plan["requested_optional"]:  # type: ignore[index]
        if not post_optional[pkg_key]["installed_in_current_python"]:
            verify_errors.append(f"复检失败：当前 Python 仍未检测到 {OPTIONAL_PACKAGES[pkg_key]['pip_name']}")

    result["post_check"] = {
        "mcp_dir": post_mcp,
        "optional_packages": post_optional,
        "verify_errors": verify_errors,
    }
    if verify_errors:
        result["failed_step"] = "post_check"
        result["recovery_hint"] = "安装命令已返回 0，但复检未通过；请检查网络、目标目录权限或当前 Python 环境。"
        return result

    result["ok"] = True
    return result


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 10):
        print("ERROR: 需要 Python 3.10+", file=sys.stderr)
        return 1

    parser = argparse.ArgumentParser(
        description="检查并按需安装 ArcGIS Pro 制图 Skill 依赖（默认只读预览，传 --apply 才执行安装）。"
    )
    parser.add_argument(
        "--mcp-dir",
        default=None,
        help="arcgis-pro-bridge MCP 仓库安装目录（默认读 ARCGIS_MCP_DIR 或 <用户目录>/tools/ArcGIS-Pro-Bridge-MCP-Server）",
    )
    parser.add_argument("--config", default=None, help="可选：显式指定本机配置文件路径")
    parser.add_argument(
        "--skip-mcp",
        action="store_true",
        help="跳过 arcgis-pro-bridge MCP 仓库克隆与 uv sync（仅检查环境或安装可选 Python 包）",
    )
    parser.add_argument(
        "--optional",
        default="",
        help="逗号分隔的可选 Python 包白名单：pillow,mcp（按需安装，默认不装）",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="在用户确认安装计划后执行实际安装步骤并自动复检（默认仅输出只读计划）",
    )
    parser.add_argument(
        "--allow-non-windows",
        action="store_true",
        help="允许在非 Windows 系统上生成/执行 MCP 克隆计划（仅用于测试或预下载）",
    )
    args = parser.parse_args(argv)

    try:
        optional_pkgs = parse_optional_packages(args.optional)
    except ValueError as exc:
        parser.error(str(exc))

    mcp_dir = resolve_mcp_dir(args.mcp_dir)
    cfg_path = load_local_config.resolve_config_path(args.config) if args.config else None
    plan = build_dependency_plan(
        mcp_dir=mcp_dir,
        config_path=cfg_path,
        skip_mcp=args.skip_mcp,
        optional_packages=optional_pkgs,
        allow_non_windows=args.allow_non_windows,
    )

    if not args.apply:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0

    outcome = apply_dependency_plan(plan)
    print(json.dumps(outcome, ensure_ascii=False, indent=2))
    if outcome["ok"]:
        return 0
    return 2 if outcome.get("failed_step") == "preflight_blockers" else 1


if __name__ == "__main__":
    sys.exit(main())
