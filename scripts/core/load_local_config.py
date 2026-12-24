#!/usr/bin/env python3
"""零配置自动探测本机 ArcGIS Pro 解释器，并可选读取外部本机配置（不在 Skill 内硬编码个人路径）。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

ENV_VAR = "ARCGIS_PRO_CARTOGRAPHY_CONFIG"
DEFAULT_CONFIG_REL = Path(".config") / "arcgis-pro-cartography" / "config.json"
PRO_PYTHON_REL = Path("bin") / "Python" / "envs" / "arcgispro-py3" / "python.exe"
MCP_SERVER_NAME = "arcgis-pro-bridge"
MCP_REPO_URL = "https://github.com/Sangwxx/ArcGIS-Pro-Bridge-MCP-Server"
COMMON_PRO_DIRS = (
    Path(r"C:\Program Files\ArcGIS\Pro"),
    Path(r"D:\Program Files\ArcGIS\Pro"),
    Path(r"E:\Program Files\ArcGIS\Pro"),
    Path(r"C:\ArcGIS\Pro"),
    Path(r"D:\ArcGIS\Pro"),
    Path(r"E:\ArcGIS\Pro"),
)


def resolve_config_path(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_val = os.environ.get(ENV_VAR, "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    return (Path.home() / DEFAULT_CONFIG_REL).resolve()


def _is_placeholder(value: str) -> bool:
    v = value.strip()
    return not v or (v.startswith("<") and v.endswith(">"))


def _python_in_pro_dir(pro_dir: Path) -> Path:
    return pro_dir / PRO_PYTHON_REL


def _discover_from_registry() -> tuple[str | None, str | None]:
    """在 Windows 上从注册表 HKLM/HKCU\\SOFTWARE\\ESRI\\ArcGISPro 读取 InstallDir。"""
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None, None

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\ESRI\ArcGISPro") as key:
                install_dir, _ = winreg.QueryValueEx(key, "InstallDir")
        except OSError:
            continue
        text = str(install_dir or "").strip()
        if not text:
            continue
        pro_path = Path(text).resolve()
        py_path = _python_in_pro_dir(pro_path)
        if py_path.is_file():
            return str(pro_path), str(py_path)
    return None, None


def discover_arcgis_pro() -> tuple[str | None, str | None, str | None]:
    """按注册表 -> 常见默认目录顺序自动探测本机 ArcGIS Pro 与 ArcPy Python。"""
    reg_dir, reg_py = _discover_from_registry()
    if reg_py:
        return reg_dir, reg_py, "registry"

    for cand in COMMON_PRO_DIRS:
        py_path = _python_in_pro_dir(cand)
        if py_path.is_file():
            return str(cand.resolve()), str(py_path.resolve()), "default_path"

    return None, None, None


def _find_uv_executable() -> str | None:
    """查找本机 uv 可执行文件（先查 PATH，再查常见用户安装目录）。"""
    found = shutil.which("uv")
    if found:
        return found

    home = Path.home()
    candidates = [
        home / ".local" / "bin" / "uv.exe",
        home / ".cargo" / "bin" / "uv.exe",
        home / ".local" / "bin" / "uv",
    ]
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        candidates.insert(1, Path(local_app_data) / "Programs" / "uv" / "uv.exe")

    for cand in candidates:
        if cand.is_file():
            return str(cand.resolve())
    return None


def discover_mcp_prerequisites(check_paths: bool = True) -> dict[str, object]:
    """只读探测安装 arcgis-pro-bridge MCP 所需的前置工具（git / uv / Python 3.11+）。"""
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 11)
    info: dict[str, object] = {
        "server_name": MCP_SERVER_NAME,
        "repo_url": MCP_REPO_URL,
        "python_version": py_ver,
        "python_311_plus": py_ok,
        "git_ready": None,
        "git_path": None,
        "uv_ready": None,
        "uv_path": None,
        "missing_prerequisites": [],
    }
    if not check_paths:
        return info

    git_path = shutil.which("git")
    uv_path = _find_uv_executable()
    info["git_ready"] = bool(git_path)
    info["git_path"] = git_path
    info["uv_ready"] = bool(uv_path)
    info["uv_path"] = uv_path

    missing: list[str] = []
    if not py_ok:
        missing.append("python>=3.11")
    if not git_path:
        missing.append("git")
    if not uv_path:
        missing.append("uv")
    info["missing_prerequisites"] = missing
    return info


def inspect_local_config(
    config_path: Path,
    check_paths: bool = True,
    strict_refs: bool = False,
) -> dict[str, object]:
    result: dict[str, object] = {
        "config_path": str(config_path),
        "config_exists": config_path.is_file(),
        "env_var": ENV_VAR,
        "arcgis_pro_dir": None,
        "arcgis_pro_python": None,
        "arcgis_pro_python_ready": False,
        "discovery_source": None,
        "arcgis_mcp_config": None,
        "arcgis_mcp_config_ready": False,
        "mcp_setup": discover_mcp_prerequisites(check_paths=check_paths),
        "output_policy": {},
        "map_defaults": {},
        "warnings": [],
    }
    warnings: list[str] = result["warnings"]  # type: ignore[assignment]
    data: dict[str, object] = {}
    had_stale_config_path = False

    if config_path.is_file():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
            else:
                warnings.append("配置文件根节点必须为 JSON 对象")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            warnings.append(f"配置文件解析失败：{exc}")

    # 1. 可选外部配置（显式配置优先）
    cfg_dir = str(data.get("arcgis_pro_dir") or "").strip()
    cfg_py = str(data.get("arcgis_pro_python") or "").strip()
    if not _is_placeholder(cfg_dir):
        result["arcgis_pro_dir"] = cfg_dir
        if check_paths and not Path(cfg_dir).is_dir():
            warnings.append(f"arcgis_pro_dir 目录不存在：{cfg_dir}")
            had_stale_config_path = True
        if _is_placeholder(cfg_py):
            cfg_py = str(_python_in_pro_dir(Path(cfg_dir)))

    if not _is_placeholder(cfg_py):
        result["arcgis_pro_python"] = cfg_py
        py_ok = Path(cfg_py).is_file()
        result["arcgis_pro_python_ready"] = py_ok
        if py_ok:
            result["discovery_source"] = "config"
        elif check_paths:
            warnings.append(f"arcgis_pro_python 不存在：{cfg_py}")
            had_stale_config_path = True

    # 2. 环境变量（ARCGIS_PRO_PYTHON / ARCGIS_PRO_DIR）
    env_py = os.environ.get("ARCGIS_PRO_PYTHON", "").strip()
    if env_py and not _is_placeholder(env_py):
        if Path(env_py).is_file():
            if not result["arcgis_pro_python_ready"]:
                result["arcgis_pro_python"] = env_py
                result["arcgis_pro_python_ready"] = True
                result["discovery_source"] = "env_fallback" if had_stale_config_path else "env"
        elif check_paths:
            warnings.append(f"环境变量 ARCGIS_PRO_PYTHON 指向的解释器不存在：{env_py}")

    env_dir = os.environ.get("ARCGIS_PRO_DIR", "").strip()
    if env_dir and not _is_placeholder(env_dir):
        env_dir_path = Path(env_dir)
        if env_dir_path.is_dir():
            if not result["arcgis_pro_dir"]:
                result["arcgis_pro_dir"] = env_dir
            if not result["arcgis_pro_python_ready"]:
                cand_py = _python_in_pro_dir(env_dir_path)
                if cand_py.is_file():
                    result["arcgis_pro_dir"] = env_dir
                    result["arcgis_pro_python"] = str(cand_py)
                    result["arcgis_pro_python_ready"] = True
                    result["discovery_source"] = "env_fallback" if had_stale_config_path else "env"
                elif check_paths:
                    warnings.append(f"环境变量 ARCGIS_PRO_DIR 下未找到 ArcPy 解释器：{cand_py}")
        elif check_paths:
            warnings.append(f"环境变量 ARCGIS_PRO_DIR 指向的目录不存在：{env_dir}")

    # 3. 零配置自动探测（Windows 注册表 -> 常见安装路径）
    if not result["arcgis_pro_python_ready"] and check_paths:
        auto_dir, auto_py, auto_src = discover_arcgis_pro()
        if auto_py:
            result["arcgis_pro_dir"] = auto_dir
            result["arcgis_pro_python"] = auto_py
            result["arcgis_pro_python_ready"] = True
            result["discovery_source"] = (
                f"{auto_src}_fallback" if had_stale_config_path else auto_src
            )

    if not result["arcgis_pro_python_ready"] and check_paths and not warnings:
        warnings.append(
            "未自动探测到本机 ArcGIS Pro Python；可设置环境变量 ARCGIS_PRO_PYTHON / ARCGIS_PRO_DIR，"
            "或参考 assets/local-config.example.json 创建可选本机配置文件。"
        )

    # 4. 可选 MCP 配置路径（未设置时不产生告警）
    cfg_mcp = str(data.get("arcgis_mcp_config") or "").strip()
    env_mcp = os.environ.get("ARCGIS_MCP_CONFIG", "").strip()
    mcp_path = env_mcp if (env_mcp and not _is_placeholder(env_mcp)) else (
        cfg_mcp if not _is_placeholder(cfg_mcp) else ""
    )
    if mcp_path:
        result["arcgis_mcp_config"] = mcp_path
        mcp_ok = Path(mcp_path).expanduser().is_file()
        result["arcgis_mcp_config_ready"] = mcp_ok
        if check_paths and not mcp_ok:
            warnings.append(f"arcgis_mcp_config 不存在：{mcp_path}")

    # 5. 兼容旧版可选 reference_dirs（缺省不要求、不报错；仅 --strict-refs 时对缺失目录告警）
    raw_refs = data.get("reference_dirs")
    if isinstance(raw_refs, list) and raw_refs:
        ref_dirs: list[dict[str, object]] = []
        for raw_dir in raw_refs:
            text = str(raw_dir).strip()
            if _is_placeholder(text):
                continue
            exists = Path(text).exists() if check_paths else None
            ref_dirs.append({"path": text, "exists": exists})
            if strict_refs and check_paths and not exists:
                warnings.append(f"参考目录不存在：{text}")
        if ref_dirs:
            result["reference_dirs"] = ref_dirs

    result["output_policy"] = data.get("output_policy") if isinstance(data.get("output_policy"), dict) else {}
    result["map_defaults"] = data.get("map_defaults") if isinstance(data.get("map_defaults"), dict) else {}
    return result


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 10):
        print("ERROR: 需要 Python 3.10+", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", help="显式指定可选本机配置文件路径")
    parser.add_argument("--check", action="store_true", help="显式核查路径并自动探测本机安装（默认已开启）")
    parser.add_argument("--no-check", action="store_true", help="仅解析配置，跳过磁盘路径核查与自动探测")
    parser.add_argument(
        "--strict-refs",
        action="store_true",
        help="若旧配置声明了 reference_dirs 且目录不存在，则输出告警（默认静默记录不告警）",
    )
    args = parser.parse_args(argv)

    cfg_path = resolve_config_path(args.config)
    report = inspect_local_config(
        cfg_path,
        check_paths=not args.no_check,
        strict_refs=args.strict_refs,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
