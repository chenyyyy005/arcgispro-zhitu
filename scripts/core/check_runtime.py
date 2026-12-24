"""复查配置中的真实 MCP 连接和 ArcPy 工程读取；不修改工程或数据。"""
import argparse
import asyncio
import json
import os
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path


def _resolve_mcp_config(explicit: Path | None) -> Path | None:
    """按 --config > 环境变量 ARCGIS_MCP_CONFIG > load_local_config 顺序定位 MCP 配置文件（JSON/TOML）。"""
    if explicit is not None:
        return explicit.expanduser()
    env_val = os.environ.get("ARCGIS_MCP_CONFIG", "").strip()
    if env_val:
        return Path(env_val).expanduser()
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    try:
        from load_local_config import inspect_local_config, resolve_config_path  # type: ignore

        info = inspect_local_config(resolve_config_path(), check_paths=False)
        cfg_mcp = str(info.get("arcgis_mcp_config") or "").strip()
        if cfg_mcp:
            return Path(cfg_mcp).expanduser()
    except Exception:
        pass
    return None


def _load_bridge_server_config(cfg_path: Path) -> dict[str, object]:
    """解析 JSON（mcpServers / mcp_servers）或 TOML（mcp_servers / mcpServers）中的 arcgis-pro-bridge 段。"""
    try:
        raw_text = cfg_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"MCP 配置文件读取失败（{cfg_path}）：{exc}") from exc

    suffix = cfg_path.suffix.lower()
    parsed: object = None
    if suffix == ".json":
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"MCP JSON 配置文件解析失败（{cfg_path}）：{exc}") from exc
    elif suffix == ".toml":
        try:
            parsed = tomllib.loads(raw_text)
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"MCP TOML 配置文件解析失败（{cfg_path}）：{exc}") from exc
    else:
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            try:
                parsed = tomllib.loads(raw_text)
            except tomllib.TOMLDecodeError as exc:
                raise ValueError(f"MCP 配置文件既非有效 JSON 也非有效 TOML（{cfg_path}）：{exc}") from exc

    if not isinstance(parsed, dict):
        raise ValueError(f"MCP 配置文件根节点必须是对象（{cfg_path}）")

    servers = parsed.get("mcp_servers")
    if not isinstance(servers, dict):
        servers = parsed.get("mcpServers")
    if not isinstance(servers, dict) or not isinstance(servers.get("arcgis-pro-bridge"), dict):
        raise ValueError(
            f"MCP 配置文件缺少 mcp_servers.arcgis-pro-bridge 或 mcpServers.arcgis-pro-bridge 配置段：{cfg_path}"
        )

    config = servers["arcgis-pro-bridge"]
    if not isinstance(config.get("command"), str) or not config["command"].strip():
        raise ValueError(f"arcgis-pro-bridge 配置缺少必需的非空字符串字段 command：{cfg_path}")
    return config


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="包含 arcgis-pro-bridge 的 JSON（mcpServers）或 TOML（mcp_servers）配置路径",
    )
    parser.add_argument("--project", type=Path, help="可选：已保存的 aprx 绝对路径")
    parser.add_argument("--report", type=Path, required=True, help="JSON 检查记录输出路径")
    parser.add_argument("--timeout", type=int, default=45, help="MCP 工具调用超时秒数（默认 45）")
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的检查记录文件")
    args = parser.parse_args()

    if args.timeout <= 0:
        parser.error("--timeout 必须是正整数")

    cfg_path = _resolve_mcp_config(args.config)
    if cfg_path is None or not cfg_path.is_file():
        parser.error(
            "未找到有效的 MCP 配置文件；请通过 --config、环境变量 ARCGIS_MCP_CONFIG "
            "或本机配置中的 arcgis_mcp_config 指定存在的 JSON 或 TOML 文件"
        )
    if args.report.exists() and not args.overwrite:
        parser.error("检查记录已存在，请换用新路径或加 --overwrite")
    if args.project and (not args.project.is_file() or args.project.suffix.lower() != ".aprx"):
        parser.error("--project 必须是存在的 aprx 文件")

    try:
        config = _load_bridge_server_config(cfg_path)
    except ValueError as exc:
        parser.error(str(exc))

    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise SystemExit(
            f"缺少 Python mcp 包（{exc}），请在安装了 mcp 的环境中运行 check_runtime.py"
        ) from exc

    server = StdioServerParameters(
        command=config["command"],
        args=config.get("args") or [],
        env=config.get("env"),
        cwd=config.get("cwd"),
    )
    report = {"time_utc": datetime.now(timezone.utc).isoformat(), "checks": {}, "ok": False}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    open_mode = "w" if args.overwrite else "x"
    with args.report.open(open_mode, encoding="utf-8") as report_file:
        try:
            async with stdio_client(server) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()

                    async def call(name, parameters):
                        response = await session.call_tool(name, parameters)
                        payload = response.structuredContent
                        if payload is None:
                            payload = json.loads(next(c.text for c in response.content if c.type == "text"))
                        report["checks"][name] = payload
                        if response.isError or payload["status"] not in {"ready", "success"}:
                            raise RuntimeError(f"{name} 未通过，详情见检查记录")
                        return payload

                    await call("health_check", {"timeout_seconds": args.timeout})
                    if args.project:
                        project = str(args.project.resolve())
                        await call(
                            "inspect_project_context",
                            {
                                "project_path": project,
                                "open_current_project": False,
                                "include_source_details": False,
                                "timeout_seconds": args.timeout,
                            },
                        )
                        actual = await call(
                            "execute_arcpy_code",
                            {
                                "project_path": project,
                                "open_current_project": False,
                                "timeout_seconds": args.timeout,
                                "code": """
p = arcgis_project
broken = []
counts = {}
for m in p.listMaps():
    items = [(layer, layer.supports('DATASOURCE')) for layer in m.listLayers()]
    items += [(table, True) for table in m.listTables()]
    for item, has_source in items:
        if item.isBroken:
            broken.append(m.name + '/' + item.name)
        elif has_source and arcpy.Exists(item.dataSource):
            if arcpy.Describe(item.dataSource).dataType in ('FeatureClass', 'Table'):
                counts[m.name + '/' + item.name] = int(arcpy.management.GetCount(item.dataSource)[0])
set_result({'project': p.filePath, 'maps': len(p.listMaps()),
            'layouts': [l.name for l in p.listLayouts()],
            'broken': broken, 'readable_dataset_counts': counts})
""",
                            },
                        )
                        if actual["data"]["broken"]:
                            raise RuntimeError("ArcPy 发现断链，详情见检查记录")
                    report["ok"] = True
        finally:
            json.dump(report, report_file, ensure_ascii=False, indent=2)
    print(json.dumps({"ok": report["ok"], "report": str(args.report.resolve())}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
