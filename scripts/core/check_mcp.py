#!/usr/bin/env python3
"""Skill 启用时只读 MCP 状态检测工具（纯标准库，默认毫秒级只读；可选 --probe 做真实 stdio 探活）。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import check_runtime  # noqa: E402
import load_local_config  # noqa: E402
import setup_dependencies  # noqa: E402


def _resolve_command_executable(command: str, cwd: str | None = None) -> str | None:
    """检查 MCP 配置中的 command 在磁盘或 PATH 中是否真实存在。"""
    cmd = command.strip()
    if not cmd:
        return None

    cand = Path(cmd).expanduser()
    if cand.is_absolute() or any(sep in cmd for sep in ("/", "\\")):
        if not cand.is_absolute() and cwd:
            cand = (Path(cwd).expanduser() / cand).resolve()
        return str(cand.resolve()) if cand.is_file() else None

    found = shutil.which(cmd)
    if found:
        return found
    if cmd.lower() in {"uv", "uv.exe"}:
        return load_local_config._find_uv_executable()
    return None


def _check_explicit_script_args(args: object, cwd: str | None) -> list[str]:
    """核对 args 中显式写出的 .py / .bat 路径是否存在（忽略相对非路径参数）。"""
    missing: list[str] = []
    if not isinstance(args, list):
        return missing
    for raw in args:
        if not isinstance(raw, str):
            continue
        token = raw.strip()
        lower = token.lower()
        if not (lower.endswith(".py") or lower.endswith(".bat") or lower.endswith(".cmd")):
            continue
        p = Path(token).expanduser()
        if p.is_absolute():
            if not p.is_file():
                missing.append(token)
        elif cwd:
            rel = Path(cwd).expanduser() / p
            if not rel.is_file():
                missing.append(str(rel))
    return missing


def _derive_mcp_dir_from_config(server_cfg: dict[str, object]) -> Path | None:
    """从 MCP 配置的 cwd、args 或 .venv command 反推 ArcGIS-Pro-Bridge-MCP-Server 目录。"""
    cwd = server_cfg.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd.strip()).expanduser().resolve()

    args = server_cfg.get("args")
    if isinstance(args, list):
        for raw in args:
            if not isinstance(raw, str):
                continue
            token = raw.strip()
            lower = token.lower()
            if lower.endswith("arcgis_mcp_server.py") or lower.endswith("start-mcp-server.bat"):
                p = Path(token).expanduser()
                if p.is_absolute():
                    return p.parent.resolve()

    cmd = server_cfg.get("command")
    if isinstance(cmd, str) and cmd.strip():
        p = Path(cmd.strip()).expanduser()
        if p.is_absolute():
            parts_lower = [part.lower() for part in p.parts]
            if ".venv" in parts_lower:
                idx = parts_lower.index(".venv")
                if idx > 0:
                    return Path(*p.parts[:idx]).resolve()
    return None


async def _run_stdio_probe(server_cfg: dict[str, object], timeout: int) -> dict[str, object]:
    """显式 --probe 时对本地 MCP 服务端执行一次 ping + health_check 实时探活。"""
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        return {
            "attempted": False,
            "ok": False,
            "error": f"当前 Python 环境缺少 mcp 包（{exc}）；可改用 MCP 仓库 .venv 中的 Python 运行 --probe",
        }

    server = StdioServerParameters(
        command=str(server_cfg["command"]),
        args=[str(a) for a in (server_cfg.get("args") or [])],
        env=server_cfg.get("env") if isinstance(server_cfg.get("env"), dict) else None,
        cwd=str(server_cfg["cwd"]) if server_cfg.get("cwd") else None,
    )

    result: dict[str, object] = {"attempted": True, "ok": False, "ping": None, "health_check": None}
    try:
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                async def _call(name: str, params: dict[str, object]):
                    resp = await session.call_tool(name, params)
                    payload = resp.structuredContent
                    if payload is None:
                        text_item = next((c.text for c in resp.content if getattr(c, "type", "") == "text"), "{}")
                        payload = json.loads(text_item)
                    return resp.isError, payload

                ping_err, ping_payload = await _call("ping", {})
                result["ping"] = ping_payload
                hc_err, hc_payload = await _call("health_check", {"timeout_seconds": timeout})
                result["health_check"] = hc_payload
                hc_status = hc_payload.get("status") if isinstance(hc_payload, dict) else None
                result["ok"] = (not ping_err) and (not hc_err) and (hc_status in {"ready", "success"})
                if not result["ok"]:
                    result["error"] = f"health_check 未就绪（status={hc_status!r}）"
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"stdio 探活失败：{exc}"
    return result


def inspect_mcp_status(
    *,
    host_mounted: bool = False,
    mcp_config_path: Path | None = None,
    mcp_dir_explicit: str | None = None,
    local_config_path: Path | None = None,
) -> dict[str, object]:
    """只读检测本机与宿主视角的 arcgis-pro-bridge MCP 状态并给出确定性下一步动作。"""
    cfg_path = local_config_path if local_config_path is not None else load_local_config.resolve_config_path()
    local_report = load_local_config.inspect_local_config(cfg_path, check_paths=True)
    windows = setup_dependencies._is_windows()

    # 1. MCP 配置文件检测（--config > ARCGIS_MCP_CONFIG > local_config.arcgis_mcp_config）
    resolved_mcp_cfg = check_runtime._resolve_mcp_config(mcp_config_path)
    if resolved_mcp_cfg is None and local_report.get("arcgis_mcp_config"):
        resolved_mcp_cfg = Path(str(local_report["arcgis_mcp_config"])).expanduser()

    config_info: dict[str, object] = {
        "path": str(resolved_mcp_cfg) if resolved_mcp_cfg is not None else None,
        "exists": bool(resolved_mcp_cfg and resolved_mcp_cfg.is_file()),
        "valid": False,
        "command": None,
        "command_resolved": None,
        "command_ready": False,
        "missing_script_args": [],
        "error": None,
    }
    parsed_server_cfg: dict[str, object] | None = None
    if config_info["exists"] and resolved_mcp_cfg is not None:
        try:
            parsed_server_cfg = check_runtime._load_bridge_server_config(resolved_mcp_cfg)
            config_info["valid"] = True
            cmd_str = str(parsed_server_cfg["command"])
            cwd_str = str(parsed_server_cfg["cwd"]) if parsed_server_cfg.get("cwd") else None
            cmd_resolved = _resolve_command_executable(cmd_str, cwd_str)
            missing_args = _check_explicit_script_args(parsed_server_cfg.get("args"), cwd_str)
            config_info["command"] = cmd_str
            config_info["command_resolved"] = cmd_resolved
            config_info["command_ready"] = bool(cmd_resolved) and not missing_args
            config_info["missing_script_args"] = missing_args
            if not cmd_resolved:
                config_info["error"] = f"配置的启动命令不可用：{cmd_str}"
            elif missing_args:
                config_info["error"] = f"配置引用的脚本文件不存在：{', '.join(missing_args)}"
        except ValueError as exc:
            config_info["error"] = str(exc)
    elif mcp_config_path is not None:
        config_info["error"] = f"显式指定的 MCP 配置文件不存在：{mcp_config_path}"

    # 2. 本机 MCP 仓库与 .venv 检测
    derived_dir = _derive_mcp_dir_from_config(parsed_server_cfg) if parsed_server_cfg else None
    if mcp_dir_explicit:
        mcp_dir = setup_dependencies.resolve_mcp_dir(mcp_dir_explicit)
        mcp_dir_source = "arg"
    elif os.environ.get(setup_dependencies.MCP_DIR_ENV_VAR, "").strip():
        mcp_dir = setup_dependencies.resolve_mcp_dir(None)
        mcp_dir_source = "env"
    elif derived_dir is not None:
        mcp_dir = derived_dir
        mcp_dir_source = "mcp_config"
    else:
        mcp_dir = setup_dependencies.resolve_mcp_dir(None)
        mcp_dir_source = "default"

    mcp_dir_state = setup_dependencies._inspect_mcp_dir(mcp_dir)
    mcp_dir_state["source"] = mcp_dir_source

    # 3. 状态判定
    config_problem = (mcp_config_path is not None and not config_info["exists"]) or (
        bool(config_info["exists"]) and (not config_info["valid"] or not config_info["command_ready"])
    )

    if not windows and not host_mounted:
        status = "unsupported_platform"
        next_action = "offline_scripts_only"
        summary = "当前非 Windows 平台，不支持本地 ArcGIS Pro 与 arcgis-pro-bridge MCP；纯标准库脚本可继续使用。"
    elif host_mounted:
        status = "host_mounted_verify_required"
        next_action = "call_health_check"
        summary = "当前宿主已挂载 arcgis-pro-bridge MCP，请立即调用 health_check(timeout_seconds=30) 核实服务连通与 ArcPy 可用。"
    elif config_problem:
        status = "configured_broken"
        next_action = "repair_config_or_reinstall"
        summary = f"检测到 MCP 配置但不可用：{config_info['error']}；请修复配置路径或运行 setup_dependencies.py 重新同步。"
    elif (mcp_dir_state["repo_present"] and mcp_dir_state["venv_ready"]) or (
        config_info["valid"] and config_info["command_ready"]
    ):
        status = "installed_not_mounted"
        next_action = "register_or_restart_client"
        summary = (
            f"检测到本机已安装 arcgis-pro-bridge（{mcp_dir}），但当前客户端未挂载；"
            "请写入下方客户端配置并重启或刷新 MCP 列表，无需重复克隆下载。"
        )
    elif mcp_dir_state["repo_present"] and not mcp_dir_state["venv_ready"]:
        status = "repo_partial_needs_sync"
        next_action = "run_setup_dependencies_apply"
        summary = f"已找到仓库 {mcp_dir} 但缺少 .venv；请运行 setup_dependencies.py --mcp-dir \"{mcp_dir}\" --apply 完成依赖同步。"
    else:
        status = "not_installed"
        next_action = "guide_install_or_fallback_arcpy"
        summary = (
            "未检测到已挂载或已安装的 arcgis-pro-bridge MCP；"
            "执行本地 ArcGIS Pro 任务前请先运行 setup_dependencies.py 引导安装，或由用户明确跳过改用本机 ArcPy。"
        )

    probe_target: dict[str, object] | None = None
    if parsed_server_cfg and config_info["command_ready"]:
        probe_target = parsed_server_cfg
    elif mcp_dir_state["repo_present"] and mcp_dir_state["venv_ready"]:
        probe_target = {
            "command": str(mcp_dir_state["venv_python"]),
            "args": [str(mcp_dir / "arcgis_mcp_server.py")],
            "cwd": str(mcp_dir),
        }

    return {
        "server_name": load_local_config.MCP_SERVER_NAME,
        "repo_url": load_local_config.MCP_REPO_URL,
        "platform": sys.platform,
        "is_windows": windows,
        "host_mounted": host_mounted,
        "status": status,
        "next_action": next_action,
        "summary": summary,
        "arcgis_pro_python_ready": bool(local_report.get("arcgis_pro_python_ready")),
        "arcgis_pro_python": local_report.get("arcgis_pro_python"),
        "discovery_source": local_report.get("discovery_source"),
        "mcp_config": config_info,
        "mcp_dir": mcp_dir_state,
        "mcp_prerequisites": local_report.get("mcp_setup"),
        "client_config_snippets": setup_dependencies.build_client_config_snippets(mcp_dir),
        "_probe_target": probe_target,
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    if sys.version_info < (3, 10):
        print("ERROR: 需要 Python 3.10+", file=sys.stderr)
        return 1

    parser = argparse.ArgumentParser(
        description="Skill 启用时只读检测 arcgis-pro-bridge MCP 挂载、配置与本机安装状态。"
    )
    parser.add_argument(
        "--host-mounted",
        action="store_true",
        help="声明当前 AI 宿主工具列表已挂载 arcgis-pro-bridge 工具（如 health_check）",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="可选：显式指定 MCP 配置文件路径（JSON 或 TOML）",
    )
    parser.add_argument(
        "--mcp-dir",
        default=None,
        help="可选：显式指定 ArcGIS-Pro-Bridge-MCP-Server 安装目录",
    )
    parser.add_argument(
        "--local-config",
        type=Path,
        default=None,
        help="可选：显式指定本机 ArcGIS Pro 配置文件路径",
    )
    parser.add_argument(
        "--probe",
        action="store_true",
        help="可选：对已找到的 MCP 服务执行一次真实 stdio ping + health_check 探活（需 mcp 包）",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="--probe 模式下 health_check 超时秒数（默认 30）",
    )
    parser.add_argument(
        "--require-ready",
        action="store_true",
        help="门禁模式：未确认就绪时返回退出码 2（默认只读汇报永远返回 0）",
    )
    args = parser.parse_args(argv)

    if args.timeout <= 0:
        parser.error("--timeout 必须是正整数")

    report = inspect_mcp_status(
        host_mounted=args.host_mounted,
        mcp_config_path=args.config,
        mcp_dir_explicit=args.mcp_dir,
        local_config_path=args.local_config,
    )
    probe_target = report.pop("_probe_target", None)

    probe_ok = False
    if args.probe:
        if isinstance(probe_target, dict):
            probe_res = asyncio.run(_run_stdio_probe(probe_target, args.timeout))
        else:
            probe_res = {
                "attempted": False,
                "ok": False,
                "error": "未找到可启动的 MCP 配置或本地 .venv 服务端，跳过探活",
            }
        report["probe"] = probe_res
        probe_ok = bool(probe_res.get("ok"))

    print(json.dumps(report, ensure_ascii=False, indent=2))

    if not args.require_ready:
        return 0
    if args.probe:
        return 0 if probe_ok else 2
    return 0 if report["status"] == "host_mounted_verify_required" else 2


if __name__ == "__main__":
    sys.exit(main())
