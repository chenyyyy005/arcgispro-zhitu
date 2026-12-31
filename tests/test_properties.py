# -*- coding: utf-8 -*-
"""Deterministic property-based regression tests for ArcGIS_Pro制图.

Uses Python 3 standard library only (no ArcPy / Pillow / third-party deps).
Run with:
    PYTHONPYCACHEPREFIX=%TEMP%\\pycache_prop py -3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import io
import json
import math
import os
import random
import re
import runpy
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

SEED = 20261210
SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"
THEMES_DIR = SKILL_ROOT / "assets" / "poster_theme" / "themes"

HEX6_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _load_module(name: str, path: Path, extra_sys_modules: dict[str, object] | None = None):
    """Load a Python module from file path with optional temporary sys.modules stubs."""
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module {name} from {path}")
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, extra_sys_modules or {}):
        spec.loader.exec_module(mod)
    return mod


def _make_arcpy_stub() -> types.ModuleType:
    """Create a minimal stdlib-only arcpy module stub for pure-Python test runs."""
    arcpy_mod = types.ModuleType("arcpy")
    arcpy_mod.mp = types.SimpleNamespace()
    arcpy_mod.da = types.SimpleNamespace()
    arcpy_mod.management = types.SimpleNamespace()
    arcpy_mod.analysis = types.SimpleNamespace()
    arcpy_mod.cim = types.SimpleNamespace()
    arcpy_mod.sa = types.SimpleNamespace()
    arcpy_mod.env = types.SimpleNamespace(workspace="", overwriteOutput=True)
    return arcpy_mod


def _rand_token(rng: random.Random, min_len: int = 12, max_len: int = 32) -> str:
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
    return "".join(rng.choice(alphabet) for _ in range(rng.randint(min_len, max_len)))


def _rand_unicode_relpath(rng: random.Random) -> str:
    parts_pool = [
        "参考 资料",
        "arcgis pro 作业",
        "地形_图件",
        "dir with spaces",
        "中文-目录(测试)",
        "missing_sub",
        "αβγ_data",
    ]
    depth = rng.randint(1, 3)
    segs = [rng.choice(parts_pool) + f"_{rng.randint(100, 9999)}" for _ in range(depth)]
    return os.path.join(*segs)


class TestLoadLocalConfigProperties(unittest.TestCase):
    """Property 1: load_local_config.py deletion-safety & zero-config."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_load_local_config",
            SCRIPTS_DIR / "core" / "load_local_config.py",
        )

    def _run_main(self, argv: list[str], env_overrides: dict[str, str | None]):
        clean_env = {
            "ARCGIS_PRO_CARTOGRAPHY_CONFIG": "",
            "ARCGIS_PRO_PYTHON": "",
            "ARCGIS_PRO_DIR": "",
            "ARCGIS_MCP_CONFIG": "",
        }
        clean_env.update(env_overrides)
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {k: v for k, v in clean_env.items() if v is not None}, clear=False):
            for k, v in clean_env.items():
                if v is None:
                    os.environ.pop(k, None)
            with contextlib.redirect_stdout(buf):
                rc = self.mod.main(argv)
        self.assertEqual(rc, 0, f"Expected exit 0 for argv={argv}")
        data = json.loads(buf.getvalue())
        self.assertIsInstance(data, dict)
        return data

    def test_fuzz_missing_config_zero_config_and_non_windows_safety(self):
        rng = random.Random(SEED + 101)
        pro_dir, pro_py, pro_src = self.mod.discover_arcgis_pro()

        with tempfile.TemporaryDirectory() as tmp:
            for i in range(25):
                missing_cfg = os.path.join(tmp, _rand_unicode_relpath(rng), "config.json")
                self.assertFalse(os.path.exists(missing_cfg))
                if i % 2 == 0:
                    report = self._run_main(["--config", missing_cfg, "--check"], {})
                else:
                    report = self._run_main(["--check"], {"ARCGIS_PRO_CARTOGRAPHY_CONFIG": missing_cfg})

                self.assertFalse(report["config_exists"])
                self.assertNotIn("reference_dirs", report)
                if pro_py:
                    self.assertTrue(report["arcgis_pro_python_ready"])
                    self.assertEqual(report["arcgis_pro_python"], pro_py)
                    self.assertEqual(report["discovery_source"], pro_src)
                    self.assertEqual(report["warnings"], [])
                else:
                    self.assertFalse(report["arcgis_pro_python_ready"])

            # Non-Windows simulation: winreg unavailable + no common Pro dirs -> never crashes
            missing_cfg = os.path.join(tmp, "non_win", "config.json")
            with mock.patch.dict(sys.modules, {"winreg": None}), \
                 mock.patch.object(self.mod, "COMMON_PRO_DIRS", ()):
                report = self._run_main(["--config", missing_cfg, "--check"], {})
            self.assertFalse(report["config_exists"])
            self.assertFalse(report["arcgis_pro_python_ready"])
            self.assertIsNone(report["discovery_source"])

    def test_fuzz_deleted_reference_dirs_silent_and_strict(self):
        rng = random.Random(SEED + 102)
        with tempfile.TemporaryDirectory() as tmp:
            fake_py = Path(tmp) / "fake_pro_python.exe"
            fake_py.write_text("", encoding="utf-8")

            for i in range(30):
                n_refs = rng.randint(0, 5)
                refs = [os.path.join(tmp, "deleted", _rand_unicode_relpath(rng)) for _ in range(n_refs)]
                cfg_obj: dict[str, object] = {"arcgis_pro_python": str(fake_py)}
                if i % 6 != 0:  # Also test completely absent reference_dirs key
                    cfg_obj["reference_dirs"] = refs
                cfg_path = Path(tmp) / f"cfg_{i}.json"
                cfg_path.write_text(json.dumps(cfg_obj, ensure_ascii=False), encoding="utf-8")

                # Default mode: zero warnings even when all reference_dirs were deleted
                report = self._run_main(["--config", str(cfg_path), "--check"], {})
                self.assertTrue(report["config_exists"])
                self.assertTrue(report["arcgis_pro_python_ready"])
                self.assertEqual(report["warnings"], [])
                if "reference_dirs" not in cfg_obj or n_refs == 0:
                    self.assertNotIn("reference_dirs", report)
                else:
                    self.assertEqual(len(report["reference_dirs"]), n_refs)
                    for entry in report["reference_dirs"]:
                        self.assertFalse(entry["exists"])

                # --strict-refs mode: warns for missing reference_dirs, still exits 0
                strict_report = self._run_main(["--config", str(cfg_path), "--check", "--strict-refs"], {})
                if "reference_dirs" in cfg_obj and n_refs > 0:
                    self.assertEqual(len(strict_report["warnings"]), n_refs)
                else:
                    self.assertEqual(strict_report["warnings"], [])

    def test_fuzz_env_vars_and_corrupt_configs(self):
        rng = random.Random(SEED + 103)
        with tempfile.TemporaryDirectory() as tmp:
            valid_py = Path(tmp) / "env_python.exe"
            valid_py.write_text("", encoding="utf-8")
            missing_cfg = os.path.join(tmp, "absent_config.json")

            # Valid ARCGIS_PRO_PYTHON env var
            rep_valid = self._run_main(
                ["--config", missing_cfg, "--check"],
                {"ARCGIS_PRO_PYTHON": str(valid_py)},
            )
            self.assertTrue(rep_valid["arcgis_pro_python_ready"])
            self.assertEqual(rep_valid["arcgis_pro_python"], str(valid_py))
            self.assertEqual(rep_valid["discovery_source"], "env")
            self.assertEqual(rep_valid["warnings"], [])

            # Fuzz invalid ARCGIS_PRO_PYTHON & ARCGIS_PRO_DIR env vars -> explicit warning, exit 0
            for _ in range(10):
                bad_py = os.path.join(tmp, "no_such_py", _rand_unicode_relpath(rng), "python.exe")
                bad_dir = os.path.join(tmp, "no_such_dir", _rand_unicode_relpath(rng))
                rep_bad = self._run_main(
                    ["--config", missing_cfg, "--check"],
                    {"ARCGIS_PRO_PYTHON": bad_py, "ARCGIS_PRO_DIR": bad_dir},
                )
                joined = "\n".join(rep_bad["warnings"])
                self.assertIn("ARCGIS_PRO_PYTHON", joined)
                self.assertIn("ARCGIS_PRO_DIR", joined)

            # Corrupt / non-UTF-8 / non-dict JSON configs -> never crash, always exit 0
            corrupt_payloads = [
                b"\xff\xfe\x00\x80invalid-utf8",
                b"{not valid json",
                b'["array", "not", "object"]',
                b"12345",
            ]
            for idx, raw in enumerate(corrupt_payloads):
                p = Path(tmp) / f"corrupt_{idx}.json"
                p.write_bytes(raw)
                rep = self._run_main(["--config", str(p), "--check"], {})
                self.assertTrue(rep["config_exists"])
                self.assertTrue(len(rep["warnings"]) >= 1)

    def test_mcp_setup_prerequisite_discovery_and_guidance_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_cfg = os.path.join(tmp, "absent_config.json")
            fake_uv = Path(tmp) / "uv.exe"
            fake_uv.write_text("", encoding="utf-8")

            # 1. Both git & uv available -> empty missing_prerequisites (under Python 3.11+)
            with mock.patch.object(self.mod.shutil, "which", side_effect=lambda cmd: f"/bin/{cmd}"), \
                 mock.patch.object(self.mod, "_find_uv_executable", return_value=str(fake_uv)):
                rep_ready = self._run_main(["--config", missing_cfg, "--check"], {})
            mcp_ready = rep_ready["mcp_setup"]
            self.assertEqual(mcp_ready["server_name"], "arcgis-pro-bridge")
            self.assertEqual(mcp_ready["repo_url"], "https://github.com/Sangwxx/ArcGIS-Pro-Bridge-MCP-Server")
            self.assertTrue(mcp_ready["git_ready"])
            self.assertTrue(mcp_ready["uv_ready"])
            if sys.version_info >= (3, 11):
                self.assertEqual(mcp_ready["missing_prerequisites"], [])

            # 2. Missing git & uv -> reported in missing_prerequisites without polluting warnings
            with mock.patch.object(self.mod.shutil, "which", return_value=None), \
                 mock.patch.object(self.mod, "_find_uv_executable", return_value=None):
                rep_miss = self._run_main(["--config", missing_cfg, "--check"], {})
            mcp_miss = rep_miss["mcp_setup"]
            self.assertFalse(mcp_miss["git_ready"])
            self.assertFalse(mcp_miss["uv_ready"])
            self.assertIn("git", mcp_miss["missing_prerequisites"])
            self.assertIn("uv", mcp_miss["missing_prerequisites"])
            self.assertNotIn("git", "\n".join(rep_miss["warnings"]))
            self.assertNotIn("uv", "\n".join(rep_miss["warnings"]))

            # 3. --no-check skips PATH/disk probing for MCP prerequisites
            rep_nocheck = self._run_main(["--config", missing_cfg, "--no-check"], {})
            self.assertIsNone(rep_nocheck["mcp_setup"]["git_ready"])
            self.assertIsNone(rep_nocheck["mcp_setup"]["uv_ready"])
            self.assertEqual(rep_nocheck["mcp_setup"]["missing_prerequisites"], [])

        # 4. Entry-point docs include MCP onboarding and official upstream repo URL
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        runtime_text = (SKILL_ROOT / "references" / "runtime-and-config.md").read_text(encoding="utf-8")
        self.assertIn("arcgis-pro-bridge", skill_text)
        self.assertIn("references/runtime-and-config.md", skill_text)
        self.assertIn("https://github.com/Sangwxx/ArcGIS-Pro-Bridge-MCP-Server", runtime_text)
        self.assertIn("uv sync", runtime_text)


class TestGenerateBasemapLyrxProperties(unittest.TestCase):
    """Property 2: generate_basemap_lyrx.py secret non-leakage & URL canonicalization."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_generate_basemap_lyrx",
            SCRIPTS_DIR / "basemap" / "generate_basemap_lyrx.py",
        )

    def _run_cli(self, argv: list[str], env_overrides: dict[str, str]):
        out_buf, err_buf = io.StringIO(), io.StringIO()
        clean_env = {
            "TIANDITU_KEY": "",
            "MAPBOX_ACCESS_TOKEN": "",
            "MAPBOX_TOKEN": "",
            "AMAP_KEY": "",
            "GAODE_KEY": "",
        }
        clean_env.update(env_overrides)
        exit_code = 0
        with mock.patch.dict(os.environ, clean_env, clear=False), \
             mock.patch.object(sys, "argv", ["generate_basemap_lyrx.py"] + argv), \
             contextlib.redirect_stdout(out_buf), \
             contextlib.redirect_stderr(err_buf):
            try:
                self.mod.main()
            except SystemExit as exc:
                exit_code = exc.code if isinstance(exc.code, int) else 1
        return exit_code, out_buf.getvalue(), err_buf.getvalue()

    def test_fuzz_secret_non_leakage_across_tianditu_mapbox_gaode(self):
        rng = random.Random(SEED + 201)
        presets = [
            (bid, "TIANDITU_KEY")
            for bid in self.mod.BASEMAP_PRESETS
            if bid.startswith("tianditu_")
        ] + [
            (bid, "MAPBOX_ACCESS_TOKEN")
            for bid in self.mod.BASEMAP_PRESETS
            if bid.startswith("mapbox_")
        ] + [
            (bid, "AMAP_KEY")
            for bid in self.mod.BASEMAP_PRESETS
            if bid.startswith("gaode_")
        ]
        self.assertGreaterEqual(len(presets), 9)

        with tempfile.TemporaryDirectory() as tmp:
            for i in range(36):
                bid, env_var = presets[i % len(presets)]
                secret = f"SECRET_{_rand_token(rng, 16, 28)}"
                out_path = os.path.join(tmp, f"{bid}_{i}.lyrx")

                rc, stdout, stderr = self._run_cli(
                    ["--basemap", bid, "-o", out_path],
                    {env_var: secret},
                )
                self.assertEqual(rc, 0, f"Failed for {bid}: stderr={stderr}")
                self.assertNotIn(secret, stdout, f"Secret leaked to stdout for {bid}")
                self.assertNotIn(secret, stderr, f"Secret leaked to stderr for {bid}")

                raw_text = Path(out_path).read_text(encoding="utf-8")
                doc = json.loads(raw_text)
                self.assertEqual(doc["type"], "CIMLayerDocument")
                conn = doc["layerDefinitions"][0]["serviceConnection"]
                url = conn["url"]

                if self.mod.BASEMAP_PRESETS[bid]["needs_key"]:
                    self.assertIn(secret, url, f"Key not injected into URL for {bid}")
                    self.assertNotIn("__API_KEY__", raw_text)
                else:
                    self.assertNotIn("__API_KEY__", raw_text)

            # Missing key on needs_key=True preset fails cleanly with exit 2
            for bid in ("tianditu_img", "mapbox_img"):
                out_path = os.path.join(tmp, f"missing_{bid}.lyrx")
                rc, stdout, stderr = self._run_cli(["--basemap", bid, "-o", out_path], {})
                self.assertEqual(rc, 2)
                self.assertNotIn("Traceback", stderr)
                self.assertFalse(os.path.exists(out_path))

    def test_esri_url_canonicalization_and_subdomain_fuzz(self):
        rng = random.Random(SEED + 202)
        esri_ids = [bid for bid in self.mod.BASEMAP_PRESETS if bid.startswith("esri_")]
        self.assertGreaterEqual(len(esri_ids), 6)

        with tempfile.TemporaryDirectory() as tmp:
            for bid in esri_ids:
                preset_url = self.mod.BASEMAP_PRESETS[bid]["url"]
                self.assertIn("server.arcgisonline.com", preset_url)
                self.assertNotIn("services.arcgisonline.com", preset_url)

                out_path = os.path.join(tmp, f"{bid}.lyrx")
                rc, stdout, stderr = self._run_cli(["--basemap", bid, "-o", out_path], {})
                self.assertEqual(rc, 0, f"Failed for {bid}: {stderr}")
                raw = Path(out_path).read_text(encoding="utf-8")
                doc = json.loads(raw)
                self.assertIn("server.arcgisonline.com", raw)
                self.assertNotIn("services.arcgisonline.com", raw)
                conn = doc["layerDefinitions"][0]["serviceConnection"]
                self.assertIn("server.arcgisonline.com", conn["url"])

            # Fuzz --subdomain replacement on tianditu & gaode
            for _ in range(10):
                tdt_num = str(rng.randint(1, 7))
                out_tdt = os.path.join(tmp, f"tdt_sub_{tdt_num}.lyrx")
                rc, _, err = self._run_cli(
                    ["--basemap", "tianditu_vec", "--subdomain", tdt_num, "-o", out_tdt],
                    {"TIANDITU_KEY": "fake_key_sub_test"},
                )
                self.assertEqual(rc, 0, err)
                doc = json.loads(Path(out_tdt).read_text(encoding="utf-8"))
                self.assertIn(f"//t{tdt_num}.tianditu.gov.cn/", doc["layerDefinitions"][0]["serviceConnection"]["url"])

    def test_all_xyz_presets_emit_level_col_row_never_raw_zxy(self):
        """CE-2: All standard XYZ presets (especially mapbox_*) normalize {z}/{x}/{y} -> {level}/{col}/{row}."""
        xyz_presets = [
            bid for bid, cfg in self.mod.BASEMAP_PRESETS.items()
            if cfg.get("url_type") == "standard"
        ]
        self.assertIn("mapbox_img", xyz_presets)
        with tempfile.TemporaryDirectory() as tmp:
            for bid in xyz_presets:
                out_path = os.path.join(tmp, f"xyz_{bid}.lyrx")
                env = {
                    "TIANDITU_KEY": "fake_tdt_ce2",
                    "MAPBOX_ACCESS_TOKEN": "fake_mb_ce2",
                    "AMAP_KEY": "fake_amap_ce2",
                }
                rc, _, err = self._run_cli(["--basemap", bid, "-o", out_path], env)
                self.assertEqual(rc, 0, f"Preset {bid} failed: {err}")
                doc = json.loads(Path(out_path).read_text(encoding="utf-8"))
                url = doc["layerDefinitions"][0]["serviceConnection"]["url"]
                for raw_tok in ("{z}", "{x}", "{y}"):
                    self.assertNotIn(raw_tok, url, f"{bid} leaked raw placeholder {raw_tok}: {url}")
                for pro_tok in ("{level}", "{col}", "{row}"):
                    self.assertIn(pro_tok, url, f"{bid} missing ArcGIS Pro placeholder {pro_tok}: {url}")


class TestExportLayoutProperties(unittest.TestCase):
    """Property 3: export_layout.py CLI & preflight contract."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_export_layout",
            SCRIPTS_DIR / "core" / "export_layout.py",
        )

    def _make_fake_arcpy(
        self,
        *,
        present_elements: set[str],
        overflow: bool = False,
        layout_name: str = "L1",
    ):
        class _CIMNorthArrow:
            pass

        class _CIMScaleBar:
            pass

        class _CIMGraticule:
            name = "Graticule"

        class _FakeLayer:
            def __init__(self, name, broken=False):
                self.name = name
                self.isBroken = broken

        class _FakeMap:
            def __init__(self):
                self.name = "Map1"

            def listLayers(self):
                return [_FakeLayer("LayerA", broken=False)]

            def listTables(self):
                return []

        class _FakeFrame:
            def __init__(self, has_grid: bool):
                self.name = "MapFrame1"
                self.map = _FakeMap()
                self.camera = types.SimpleNamespace(scale=50000.0)
                self._has_grid = has_grid

            def getDefinition(self, _ver):
                return types.SimpleNamespace(grids=[_CIMGraticule()] if self._has_grid else [])

        class _FakeText:
            def __init__(self, name, text, is_overflowing=False):
                self.name = name
                self.text = text
                self.isOverflowing = is_overflowing

        class _FakeSurround:
            def __init__(self, name, cim_cls):
                self.name = name
                self.elementPositionX = 1.0
                self.elementPositionY = 1.0
                self._cim_cls = cim_cls

            def getDefinition(self, _ver):
                return self._cim_cls()

        class _FakeLayout:
            def __init__(self):
                self.name = layout_name
                self.pageWidth = 297.0
                self.pageHeight = 210.0
                self.pageUnits = "MILLIMETER"

            def listElements(self, kind):
                if kind == "MAPFRAME_ELEMENT":
                    return [_FakeFrame(has_grid=("grid" in present_elements))]
                if kind == "TEXT_ELEMENT":
                    if "title" in present_elements:
                        return [_FakeText("TitleText", "Map Title", is_overflowing=overflow)]
                    return [_FakeText("OverflowOnly", "", is_overflowing=True)] if overflow else []
                if kind == "LEGEND_ELEMENT":
                    return [types.SimpleNamespace(name="Legend1")] if "legend" in present_elements else []
                if kind == "MAPSURROUND_ELEMENT":
                    elems = []
                    if "north_arrow" in present_elements:
                        elems.append(_FakeSurround("NorthArrow1", _CIMNorthArrow))
                    if "scale_bar" in present_elements:
                        elems.append(_FakeSurround("ScaleBar1", _CIMScaleBar))
                    return elems
                return []

            def export(self, fmt_obj):
                Path(fmt_obj.path).write_bytes(b"\x89PNG\r\n\x1a\nFAKE")

        class _FakeExportFormat:
            def __init__(self, fmt_name, path):
                self.fmt_name = fmt_name
                self.path = path
                self.resolution = 300
                self.embedFonts = False
                self.outputAsImage = True

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.GetInstallInfo = lambda: {"Version": "3.7.0"}
        fake_arcpy.mp = types.SimpleNamespace(
            ArcGISProject=lambda _p: types.SimpleNamespace(listLayouts=lambda: [_FakeLayout()]),
            CreateExportFormat=lambda fmt_name, path: _FakeExportFormat(fmt_name, path),
        )
        return fake_arcpy

    def test_fuzz_require_elements_subsets_overflow_and_overwrite(self):
        rng = random.Random(SEED + 301)
        valid = list(self.mod.VALID_REQUIRE_ELEMENTS)

        with tempfile.TemporaryDirectory() as tmp:
            aprx_file = Path(tmp) / "dummy.aprx"
            aprx_file.write_bytes(b"APRX")

            # Fuzz 30 random subsets of --require-elements (with spacing & case variations)
            for _ in range(30):
                k = rng.randint(0, len(valid))
                subset = rng.sample(valid, k)
                raw_spec = ", ".join(
                    s.upper() if rng.random() < 0.3 else s for s in subset
                )
                argv = ["--project", str(aprx_file), "--layout", "L1", "--preflight-only"]
                if raw_spec:
                    argv += ["--require-elements", raw_spec]

                # When all required elements exist -> succeeds cleanly
                fake_ok = self._make_fake_arcpy(present_elements=set(subset))
                out_buf = io.StringIO()
                with mock.patch.object(self.mod, "arcpy", fake_ok), \
                     mock.patch.object(sys, "argv", ["export_layout.py"] + argv), \
                     contextlib.redirect_stdout(out_buf):
                    self.mod.main()
                payload = json.loads(out_buf.getvalue())
                self.assertEqual(payload["layout"], "L1")
                self.assertEqual(payload["warnings"], [])

                # When one required element is missing -> raises ValueError
                if subset:
                    drop = rng.choice(subset)
                    fake_miss = self._make_fake_arcpy(present_elements=set(subset) - {drop})
                    with mock.patch.object(self.mod, "arcpy", fake_miss), \
                         mock.patch.object(sys, "argv", ["export_layout.py"] + argv):
                        with self.assertRaises(ValueError):
                            self.mod.main()

            # --allow-overflow: aborts without flag, warns and succeeds with flag
            fake_ov = self._make_fake_arcpy(present_elements=set(valid), overflow=True)
            base_argv = ["export_layout.py", "--project", str(aprx_file), "--layout", "L1", "--preflight-only"]
            with mock.patch.object(self.mod, "arcpy", fake_ov), \
                 mock.patch.object(sys, "argv", base_argv):
                with self.assertRaises(ValueError):
                    self.mod.main()

            out_buf, err_buf = io.StringIO(), io.StringIO()
            with mock.patch.object(self.mod, "arcpy", fake_ov), \
                 mock.patch.object(sys, "argv", base_argv + ["--allow-overflow"]), \
                 contextlib.redirect_stdout(out_buf), \
                 contextlib.redirect_stderr(err_buf):
                self.mod.main()
            ov_payload = json.loads(out_buf.getvalue())
            self.assertEqual(len(ov_payload["warnings"]), 1)
            self.assertIn("[WARN]", err_buf.getvalue())

            # --overwrite: existing output raises FileExistsError without flag, succeeds with flag
            out_png = Path(tmp) / "out.png"
            out_png.write_bytes(b"OLD")
            fake_full = self._make_fake_arcpy(present_elements=set(valid), overflow=False)
            exp_argv = ["export_layout.py", "--project", str(aprx_file), "--layout", "L1", "--out", str(out_png)]
            with mock.patch.object(self.mod, "arcpy", fake_full), \
                 mock.patch.object(sys, "argv", exp_argv):
                with self.assertRaises(FileExistsError):
                    self.mod.main()

            out_buf = io.StringIO()
            with mock.patch.object(self.mod, "arcpy", fake_full), \
                 mock.patch.object(sys, "argv", exp_argv + ["--overwrite"]), \
                 contextlib.redirect_stdout(out_buf):
                self.mod.main()
            self.assertTrue(out_png.read_bytes().startswith(b"\x89PNG"))

    def test_fuzz_invalid_require_elements_fail_cleanly(self):
        rng = random.Random(SEED + 302)
        valid_set = set(self.mod.VALID_REQUIRE_ELEMENTS)
        for _ in range(25):
            bad = "bad_" + _rand_token(rng, 3, 10).lower()
            self.assertNotIn(bad, valid_set)
            # Mix valid and invalid tokens
            tokens = [rng.choice(list(valid_set)), bad] if rng.random() < 0.5 else [bad]
            rng.shuffle(tokens)
            err_buf = io.StringIO()
            with mock.patch.object(
                sys,
                "argv",
                [
                    "export_layout.py",
                    "--project",
                    "dummy.aprx",
                    "--layout",
                    "L1",
                    "--preflight-only",
                    "--require-elements",
                    ",".join(tokens),
                ],
            ), contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm:
                    self.mod.main()
            self.assertEqual(cm.exception.code, 2)
            self.assertIn(bad, err_buf.getvalue())
            self.assertNotIn("Traceback", err_buf.getvalue())


class TestReliefDemProperties(unittest.TestCase):
    """Property 4: relief_dem.py adaptive breaks & global CRS bounds."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_relief_dem",
            SCRIPTS_DIR / "location" / "relief_dem.py",
        )

    def test_fuzz_elev_breaks_flat_to_alpine(self):
        rng = random.Random(SEED + 401)
        scenarios: list[tuple[float, float, int]] = [
            # Explicit edge cases
            (10.0, 10.5, 5),      # 0.5m micro-relief flat plain
            (0.0, 1.0, 6),        # 1.0m relief
            (5.2, 8.7, 5),        # 3.5m relief
            (-154.0, 50.0, 6),    # Turpan Basin negative elevation
            (-154.0, -148.0, 5),  # All-negative gentle basin
            (0.0, 8848.0, 6),     # Full alpine range
            (120.0, 120.0, 5),    # Degenerate constant elevation
        ]
        # Fuzz 120 wide-domain ranges (flat plains 0.5..15m, hills, alpine 0..8848m)
        for _ in range(40):
            zmin = rng.uniform(-160.0, 500.0)
            relief = rng.uniform(0.5, 15.0)
            scenarios.append((zmin, zmin + relief, rng.randint(3, 8)))
        for _ in range(40):
            zmin = rng.uniform(-160.0, 2000.0)
            relief = rng.uniform(15.0, 1500.0)
            scenarios.append((zmin, zmin + relief, rng.randint(3, 8)))
        for _ in range(40):
            zmin = rng.uniform(-160.0, 1000.0)
            zmax = rng.uniform(max(zmin + 500.0, 2000.0), 8848.0)
            scenarios.append((zmin, zmax, rng.randint(3, 8)))

        for zmin, zmax, n_classes in scenarios:
            # Dense 200-sample elevation array across [zmin, zmax]
            samples = [zmin + (zmax - zmin) * i / 199.0 for i in range(200)]
            inner, info = self.mod.elev_breaks(samples, n_classes)

            self.assertEqual(len(inner), n_classes - 1, f"Bad break count for ({zmin}, {zmax}, n={n_classes})")
            self.assertEqual(len(set(inner)), n_classes - 1, f"Int-truncation collision: {inner}")
            for i in range(len(inner) - 1):
                self.assertLess(inner[i], inner[i + 1], f"Non-monotonic breaks {inner} for ({zmin}, {zmax})")

            if zmax - zmin > 1e-9:
                self.assertGreater(inner[0], zmin, f"Lowest break <= zmin: {inner} vs {zmin}")
                self.assertLess(inner[-1], zmax, f"Highest break >= zmax: {inner} vs {zmax}")
                # Verify every class bin is non-empty on the dense DEM
                counts = [0] * n_classes
                for z in samples:
                    placed = False
                    for bi, b in enumerate(inner):
                        if z <= b:
                            counts[bi] += 1
                            placed = True
                            break
                    if not placed:
                        counts[-1] += 1
                self.assertTrue(
                    all(c > 0 for c in counts),
                    f"Empty class bin {counts} for ({zmin}, {zmax}), breaks={inner}, info={info}",
                )

    def test_fuzz_global_crs_bounds(self):
        """CE-12: China CGCS2000 (4513..4533) applies ONLY inside [73.5..136.5] x [3.0..54.0]."""
        rng = random.Random(SEED + 402)
        # Explicit geographic counterexamples from CE-12 + exact box boundaries
        self.assertEqual(self.mod._auto_projected_wkid(115.86, -31.95), 32750)  # Perth -> UTM 50S
        self.assertEqual(self.mod._auto_projected_wkid(106.85, -6.21), 32748)   # Jakarta -> UTM 48S
        self.assertEqual(self.mod._auto_projected_wkid(115.0, 62.0), 32650)     # Siberia -> UTM 50N
        self.assertEqual(self.mod._auto_projected_wkid(103.8, 1.35), 32648)     # Singapore -> UTM 48N
        self.assertEqual(self.mod._auto_projected_wkid(114.3, 30.6), 4526)      # Wuhan -> CGCS2000 Zone 38

        boundary_coords = [
            (-180.0, -90.0), (-180.0, 0.0), (-180.0, 90.0),
            (180.0, -90.0), (180.0, 0.0), (180.0, 90.0),
            (73.4999, 30.0), (73.5, 39.0), (73.5, 3.0), (73.5, 2.9999),
            (105.0, 30.0), (105.0, 54.0), (105.0, 54.0001), (114.3, -30.6),
            (135.0, 48.0), (136.5, 45.0), (136.5, 3.0), (136.5, 54.0), (136.5001, 45.0),
            (0.0, 0.0), (0.0, -0.0001), (-74.0, 40.7), (151.2, -33.9),
        ]
        coords = list(boundary_coords) + [
            (rng.uniform(-180.0, 180.0), rng.uniform(-90.0, 90.0))
            for _ in range(250)
        ]

        for lon, lat in coords:
            wkid = self.mod._auto_projected_wkid(lon, lat)
            in_china = (73.5 <= lon <= 136.5) and (3.0 <= lat <= 54.0)
            if in_china:
                self.assertGreaterEqual(wkid, 4513, f"lon={lon}, lat={lat} -> {wkid}")
                self.assertLessEqual(wkid, 4533, f"lon={lon}, lat={lat} -> {wkid}")
            else:
                if lat >= 0.0:
                    self.assertGreaterEqual(wkid, 32601, f"lon={lon}, lat={lat} -> {wkid}")
                    self.assertLessEqual(wkid, 32660, f"lon={lon}, lat={lat} -> {wkid}")
                else:
                    self.assertGreaterEqual(wkid, 32701, f"lon={lon}, lat={lat} -> {wkid}")
                    self.assertLessEqual(wkid, 32760, f"lon={lon}, lat={lat} -> {wkid}")

        # Out-of-bounds / NaN / Inf raise ValueError
        for bad_lon, bad_lat in [(-180.1, 0.0), (180.1, 0.0), (0.0, -90.1), (0.0, 90.1), (math.nan, 30.0), (110.0, math.inf)]:
            with self.assertRaises(ValueError):
                self.mod._auto_projected_wkid(bad_lon, bad_lat)

    def test_auto_projected_sr_computes_center_without_extent_centroid(self):
        """CE-1: _auto_projected_sr computes extent center from XMin/XMax/YMin/YMax (no .centroid attr)."""
        rng = random.Random(SEED + 403)

        class _StrictExtent:
            __slots__ = ("XMin", "YMin", "XMax", "YMax", "spatialReference")

            def __init__(self, xmin, ymin, xmax, ymax, sr):
                self.XMin, self.YMin, self.XMax, self.YMax = xmin, ymin, xmax, ymax
                self.spatialReference = sr

            def projectAs(self, target_sr):
                # Preserve numeric bounds with target SR (simulating 4490 -> 4326)
                return _StrictExtent(self.XMin, self.YMin, self.XMax, self.YMax, target_sr)

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.SpatialReference = lambda wkid: types.SimpleNamespace(factoryCode=wkid)

        with mock.patch.object(self.mod, "arcpy", fake_arcpy):
            for i in range(25):
                cx = rng.uniform(-175.0, 175.0)
                cy = rng.uniform(-85.0, 85.0)
                hw = rng.uniform(0.01, 1.0)
                hh = rng.uniform(0.01, 1.0)
                src_wkid = 4326 if i % 2 == 0 else 4490
                ext = _StrictExtent(cx - hw, cy - hh, cx + hw, cy + hh, types.SimpleNamespace(factoryCode=src_wkid))
                self.assertFalse(hasattr(ext, "centroid"))
                sr = self.mod._auto_projected_sr(ext, ext.spatialReference)
                self.assertEqual(sr.factoryCode, self.mod._auto_projected_wkid(cx, cy))


class TestMakeDemLegendPngProperties(unittest.TestCase):
    """Property 5: make_dem_legend_png.py float labels & width scaling."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_make_dem_legend_png",
            SCRIPTS_DIR / "location" / "make_dem_legend_png.py",
        )

    def _run_with_fake_pil(self, legend_path: str, out_path: str, width: int, dpi: int = 300):
        recorded: dict[str, object] = {"texts": [], "rects": [], "size": None, "saved": None}

        class _FakeImage:
            def __init__(self, size):
                self.size = size
                recorded["size"] = size

            def save(self, path, fmt=None, dpi=None):
                recorded["saved"] = (path, fmt, dpi)
                Path(path).write_bytes(b"FAKEPNG")

        class _FakeDraw:
            def textlength(self, text, font=None):
                return float(len(text) * 10)

            def text(self, xy, text, fill=None, font=None):
                recorded["texts"].append((xy, text))

            def rectangle(self, box, fill=None, outline=None, width=1):
                recorded["rects"].append((box, fill, width))

        fake_pil = types.ModuleType("PIL")
        fake_pil.Image = types.SimpleNamespace(new=lambda mode, size, color: _FakeImage(size))
        fake_pil.ImageDraw = types.SimpleNamespace(Draw=lambda img: _FakeDraw())
        fake_pil.ImageFont = types.SimpleNamespace(
            truetype=lambda p, sz: ("ttf", p, sz),
            load_default=lambda: ("default",),
        )

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.mp = types.SimpleNamespace(
            ArcGISProject=lambda _n: types.SimpleNamespace(
                defaultGeodatabase=os.path.dirname(legend_path),
                filePath=os.path.join(os.path.dirname(out_path), "p.aprx"),
            )
        )

        out_buf = io.StringIO()
        with mock.patch.dict(sys.modules, {"PIL": fake_pil, "arcpy": fake_arcpy}), \
             mock.patch.object(
                 sys,
                 "argv",
                 [
                     "make_dem_legend_png.py",
                     "--legend",
                     legend_path,
                     "--out",
                     out_path,
                     "--width",
                     str(width),
                     "--dpi",
                     str(dpi),
                 ],
             ), contextlib.redirect_stdout(out_buf):
            self.mod.main()
        return recorded

    def test_fuzz_float_int_breaks_and_positive_width_scaling(self):
        rng = random.Random(SEED + 501)
        src = (SCRIPTS_DIR / "location" / "make_dem_legend_png.py").read_text(encoding="utf-8")
        self.assertIn("WINDIR", src)
        self.assertNotIn("%d", src.split("labels = []", 1)[1].split("H =", 1)[0])

        with tempfile.TemporaryDirectory() as tmp:
            for i in range(25):
                n_breaks = rng.randint(3, 7)
                if i % 2 == 0:
                    # Float breaks (step < 1) — would collide under %d truncation!
                    step = rng.choice([0.1, 0.2, 0.25, 0.5])
                    start = round(rng.uniform(-50.0, 200.0), 1)
                    breaks = [round(start + k * step, 6) for k in range(n_breaks)]
                else:
                    step = rng.choice([5, 10, 25, 100, 250])
                    start = rng.randint(-100, 1000)
                    breaks = [start + k * step for k in range(n_breaks)]

                colors = [[rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255)] for _ in range(n_breaks + 1)]
                lg_path = os.path.join(tmp, f"lg_{i}.json")
                Path(lg_path).write_text(
                    json.dumps({"breaks_inner": breaks, "colors": colors}),
                    encoding="utf-8",
                )

                w1 = rng.randint(150, 350)
                w2 = w1 + rng.randint(80, 400)
                rec1 = self._run_with_fake_pil(lg_path, os.path.join(tmp, f"out_{i}_1.png"), width=w1)
                rec2 = self._run_with_fake_pil(lg_path, os.path.join(tmp, f"out_{i}_2.png"), width=w2)

                # Positive layout scaling with width
                self.assertEqual(rec1["size"][0], w1)
                self.assertEqual(rec2["size"][0], w2)
                self.assertGreater(rec2["size"][1], rec1["size"][1], f"Height did not scale: {rec1['size']} vs {rec2['size']}")

                # Drawn labels preserve exact :g formatting with zero %d truncation collisions
                drawn_labels = [txt for _xy, txt in rec1["texts"][1:]]  # skip title
                expected_labels = (
                    [f"≤ {breaks[0]:g}"]
                    + [f"{breaks[k - 1]:g}–{breaks[k]:g}" for k in range(1, n_breaks)]
                    + [f"> {breaks[-1]:g}"]
                )
                self.assertEqual(drawn_labels, expected_labels)
                self.assertEqual(len(set(drawn_labels)), len(expected_labels))

    def test_fuzz_non_positive_width_or_dpi_exits_cleanly(self):
        """#23 P1: Non-positive --width or --dpi fails cleanly with exit 2 (never ZeroDivisionError)."""
        rng = random.Random(SEED + 502)
        bad_vals = [0, -1, -10, -250] + [-rng.randint(1, 5000) for _ in range(10)]
        for v in bad_vals:
            for flag, other in (("--width", ["--dpi", "300"]), ("--dpi", ["--width", "250"])):
                err_buf = io.StringIO()
                with mock.patch.object(
                    sys, "argv", ["make_dem_legend_png.py", flag, str(v)] + other
                ), contextlib.redirect_stderr(err_buf):
                    with self.assertRaises(SystemExit) as cm:
                        self.mod.main()
                self.assertEqual(cm.exception.code, 2)
                self.assertNotIn("ZeroDivisionError", err_buf.getvalue())
                self.assertNotIn("Traceback", err_buf.getvalue())


class TestNoHardcodedLocalInvariants(unittest.TestCase):
    """Property 6: No-hardcoded-local invariants across location/, vertex_export/, poster_theme/."""

    def _capture_argparse_defaults(self, script_path: Path, extra_argv: list[str]):
        """Run a script's main() up to argparse.parse_args() by stopping right at ArcGISProject."""
        class _StopAfterParse(Exception):
            pass

        captured_args = {}
        orig_parse = __import__("argparse").ArgumentParser.parse_args

        def _spy_parse(parser_self, args=None, namespace=None):
            ns = orig_parse(parser_self, args, namespace)
            captured_args["ns"] = ns
            return ns

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.mp = types.SimpleNamespace(
            ArcGISProject=mock.Mock(side_effect=_StopAfterParse)
        )
        mod = _load_module(f"prop_{script_path.stem}", script_path, {"arcpy": fake_arcpy})
        with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}), \
             mock.patch("argparse.ArgumentParser.parse_args", _spy_parse), \
             mock.patch.object(sys, "argv", [script_path.name] + extra_argv):
            with self.assertRaises(_StopAfterParse):
                mod.main()
        return captured_args["ns"]

    def test_build_map1_and_map2_no_dtmp_default(self):
        ns1 = self._capture_argparse_defaults(
            SCRIPTS_DIR / "location" / "build_map1.py",
            ["--town", "测试镇"],
        )
        ns2 = self._capture_argparse_defaults(
            SCRIPTS_DIR / "location" / "build_map2.py",
            ["--town", "测试镇", "--village", "测试村"],
        )
        self.assertIsNone(ns1.lyrx_dir)
        self.assertIsNone(ns2.lyrx_dir)
        for name in ("build_map1.py", "build_map2.py"):
            src = (SCRIPTS_DIR / "location" / name).read_text(encoding="utf-8")
            self.assertNotIn('default="D:/tmp"', src)
            self.assertNotIn("default='D:/tmp'", src)

    def test_build_layout_no_dem30m_default_title(self):
        ns = self._capture_argparse_defaults(
            SCRIPTS_DIR / "location" / "build_layout.py",
            ["--town", "测试镇", "--village", "测试村"],
        )
        self.assertNotIn("DEM 30m", ns.title_village)
        self.assertEqual(ns.title_village.format(town="测试镇", village="测试村"), "测试村地形图")

    def test_find_dem_no_hubei_tile_codes(self):
        mod = _load_module(
            "prop_find_dem",
            SCRIPTS_DIR / "location" / "find_dem.py",
            {"arcpy": _make_arcpy_stub()},
        )
        kws = {k.lower() for k in mod.KW_DEFAULT}
        self.assertNotIn("n31", kws)
        self.assertNotIn("n30", kws)

    def test_stage1_config_no_thumb_allows_omitting_xzq_cjdcq(self):
        script = str(SCRIPTS_DIR / "vertex_export" / "stage1_config.py")

        class _ReachedArcPy(Exception):
            pass

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.mp = types.SimpleNamespace(ArcGISProject=mock.Mock(side_effect=_ReachedArcPy))

        # With --no-thumb: omitting --xzq and --cjdcq MUST pass CLI validation
        with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy, "arcpy.cim": fake_arcpy.cim}), \
             mock.patch.object(sys, "argv", ["stage1_config.py", "--layer", "地块", "--out", "out_dir", "--no-thumb"]):
            with self.assertRaises(_ReachedArcPy):
                runpy.run_path(script, run_name="__main__")

        # Without --no-thumb and missing --xzq / --cjdcq: MUST fail cleanly with exit 2
        for missing_combo in (
            ["--layer", "地块", "--out", "out_dir"],
            ["--layer", "地块", "--out", "out_dir", "--xzq", "XZQ"],
            ["--layer", "地块", "--out", "out_dir", "--cjdcq", "CJDCQ"],
        ):
            err_buf = io.StringIO()
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy, "arcpy.cim": fake_arcpy.cim}), \
                 mock.patch.object(sys, "argv", ["stage1_config.py"] + missing_combo), \
                 contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm:
                    runpy.run_path(script, run_name="__main__")
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("--no-thumb", err_buf.getvalue())

    def test_stage2_export_dynamic_zero_padding_width(self):
        rng = random.Random(SEED + 601)
        script = str(SCRIPTS_DIR / "vertex_export" / "stage2_export.py")

        # First verify missing --confirm-passed exits non-zero cleanly
        with mock.patch.object(sys, "argv", ["stage2_export.py", "--layer", "L", "--out", "out"]):
            with self.assertRaises(SystemExit) as cm:
                runpy.run_path(script, run_name="__main__")
        self.assertNotEqual(cm.exception.code, 0)

        # Fuzz N across [1..10000] including powers of 10 boundaries
        test_counts = [1, 9, 10, 99, 100, 999, 1000, 9999, 10000] + [
            rng.randint(1, 10000) for _ in range(10)
        ]

        with tempfile.TemporaryDirectory() as tmp:
            for n_rows in test_counts:
                exported_paths: list[str] = []

                class _FakeExtent:
                    XMin, YMin, XMax, YMax = 0.0, 0.0, 10.0, 10.0
                    width, height = 10.0, 10.0

                fake_geom = types.SimpleNamespace(extent=_FakeExtent())
                rows = [(idx, fake_geom) for idx in range(1, n_rows + 1)]

                fake_lyr = types.SimpleNamespace(name="地块")
                fake_map = types.SimpleNamespace(listLayers=lambda _w="*": [fake_lyr])
                fake_mf = types.SimpleNamespace(
                    name="地图框",
                    map=fake_map,
                    camera=types.SimpleNamespace(setExtent=lambda _e: None),
                )
                fake_lyt = types.SimpleNamespace(
                    name="重点地块图则",
                    listElements=lambda kind: [fake_mf] if kind == "MAPFRAME_ELEMENT" else [],
                    exportToPNG=lambda path, resolution=300: exported_paths.append(path),
                )

                class _CursorCtx:
                    def __enter__(self):
                        return iter(rows)

                    def __exit__(self, *a):
                        return False

                fake_arcpy = _make_arcpy_stub()
                fake_arcpy.mp = types.SimpleNamespace(
                    ArcGISProject=lambda _n: types.SimpleNamespace(
                        defaultGeodatabase=tmp,
                        listLayouts=lambda: [fake_lyt],
                    )
                )
                fake_arcpy.ListFields = lambda _l: []
                fake_arcpy.Describe = lambda _l: types.SimpleNamespace(OIDFieldName="OBJECTID")
                fake_arcpy.AddFieldDelimiters = lambda _l, f: f
                fake_arcpy.Extent = lambda *a: a
                fake_arcpy.Exists = lambda _p: False
                fake_arcpy.da = types.SimpleNamespace(SearchCursor=lambda _l, _f: _CursorCtx())
                fake_arcpy.management = types.SimpleNamespace(
                    SelectLayerByAttribute=lambda *a: None,
                    Delete=lambda *a: None,
                )

                out_buf = io.StringIO()
                # Slice only the final row so even N=10000 finishes in ~1ms
                argv = [
                    "stage2_export.py",
                    "--layer", "地块",
                    "--out", tmp,
                    "--no-thumb",
                    "--no-select",
                    "--confirm-passed",
                    "--row-start", str(n_rows),
                    "--row-end", str(n_rows),
                ]
                with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}), \
                     mock.patch.object(sys, "argv", argv), \
                     contextlib.redirect_stdout(out_buf):
                    runpy.run_path(script, run_name="__main__")

                self.assertEqual(len(exported_paths), 1)
                fname = os.path.basename(exported_paths[0])
                m = re.match(r"^图斑_(\d+)_OID\d+\.png$", fname)
                self.assertIsNotNone(m, f"Unexpected filename format: {fname}")
                digits = m.group(1)
                self.assertGreaterEqual(len(digits), len(str(n_rows)))
                self.assertEqual(len(digits), max(2, len(str(n_rows))))
                self.assertEqual(int(digits), n_rows)

    def test_all_18_poster_themes_parse_with_valid_hex_colors(self):
        apply_theme = _load_module(
            "prop_apply_theme",
            SCRIPTS_DIR / "poster_theme" / "apply_theme.py",
        )
        theme_files = sorted(THEMES_DIR.glob("*.json"))
        self.assertEqual(len(theme_files), 18, f"Expected 18 themes, found {len(theme_files)}")

        required_color_keys = (
            "bg",
            "text",
            "gradient_color",
            "water",
            "parks",
            "road_motorway",
            "road_primary",
            "road_secondary",
            "road_tertiary",
            "road_residential",
            "road_default",
        )
        for tf in theme_files:
            theme = apply_theme.load_theme(tf.stem, str(THEMES_DIR))
            self.assertIsInstance(theme, dict)
            for key in required_color_keys:
                self.assertIn(key, theme, f"{tf.name} missing key {key}")
                val = theme[key]
                self.assertRegex(val, HEX6_RE, f"{tf.name}[{key}] invalid hex: {val!r}")
                rgb = apply_theme.hex_to_rgb(val)
                self.assertEqual(len(rgb), 3)
                self.assertTrue(all(0 <= c <= 255 for c in rgb))

        # Fuzz hex_to_rgb round-trip + invalid strings
        rng = random.Random(SEED + 602)
        for _ in range(50):
            r, g, b = rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255)
            self.assertEqual(apply_theme.hex_to_rgb(f"#{r:02x}{g:02x}{b:02x}"), [r, g, b])
            self.assertEqual(apply_theme.hex_to_rgb(f"{r:02X}{g:02X}{b:02X}"), [r, g, b])
        for bad in ("", "#12", "#12345", "#GGGGGG", "not-a-color"):
            with self.assertRaises(ValueError):
                apply_theme.hex_to_rgb(bad)


class TestCheckRuntimeProperties(unittest.TestCase):
    """Property 7: check_runtime.py clean failure on missing config / missing TOML sections."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_check_runtime",
            SCRIPTS_DIR / "core" / "check_runtime.py",
        )

    def _run_check_runtime(self, argv: list[str], env_overrides: dict[str, str]):
        err_buf = io.StringIO()
        out_buf = io.StringIO()
        base_env = {
            "ARCGIS_MCP_CONFIG": "",
            "ARCGIS_PRO_CARTOGRAPHY_CONFIG": "",
        }
        base_env.update(env_overrides)
        with mock.patch.dict(os.environ, base_env, clear=False), \
             mock.patch.object(sys, "argv", ["check_runtime.py"] + argv), \
             contextlib.redirect_stdout(out_buf), \
             contextlib.redirect_stderr(err_buf):
            try:
                asyncio.run(self.mod.main())
                return 0, out_buf.getvalue(), err_buf.getvalue()
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
                return code, out_buf.getvalue(), err_buf.getvalue()

    def test_missing_config_and_missing_toml_sections_fail_cleanly(self):
        rng = random.Random(SEED + 701)
        with tempfile.TemporaryDirectory() as tmp:
            report_path = os.path.join(tmp, "report.json")
            missing_local = os.path.join(tmp, "no_local_config.json")

            # 1. No --config, no env, no local config
            rc, _, stderr = self._run_check_runtime(
                ["--report", report_path],
                {"ARCGIS_PRO_CARTOGRAPHY_CONFIG": missing_local},
            )
            self.assertEqual(rc, 2)
            self.assertNotIn("KeyError", stderr)
            self.assertNotIn("Traceback", stderr)
            self.assertTrue(len(stderr.strip()) > 0)

            # 2. Explicit non-existent --config paths (fuzzed)
            for _ in range(5):
                bad_cfg = os.path.join(tmp, _rand_unicode_relpath(rng), "missing.toml")
                rc, _, stderr = self._run_check_runtime(
                    ["--config", bad_cfg, "--report", report_path],
                    {"ARCGIS_PRO_CARTOGRAPHY_CONFIG": missing_local},
                )
                self.assertEqual(rc, 2)
                self.assertNotIn("KeyError", stderr)
                self.assertNotIn("Traceback", stderr)

            # 3. Missing / malformed TOML sections (fuzzed)
            bad_tomls = [
                "",
                "[other_section]\nfoo = 'bar'\n",
                "[mcp_servers]\nother = { command = 'py' }\n",
                "mcp_servers = 'not_a_table'\n",
                "[mcp_servers.arcgis-pro-bridge]\nargs = ['x']\n",  # missing command
                "[mcp_servers.arcgis-pro-bridge]\ncommand = ''\n",   # empty command
                "[[broken toml syntax ==",
            ]
            for idx, content in enumerate(bad_tomls):
                tpath = Path(tmp) / f"bad_{idx}.toml"
                tpath.write_text(content, encoding="utf-8")
                rc, _, stderr = self._run_check_runtime(
                    ["--config", str(tpath), "--report", report_path],
                    {"ARCGIS_PRO_CARTOGRAPHY_CONFIG": missing_local},
                )
                self.assertEqual(rc, 2, f"Expected clean exit 2 for bad_{idx}.toml")
                self.assertNotIn("KeyError", stderr)
                self.assertNotIn("Traceback", stderr)
                self.assertTrue(len(stderr.strip()) > 0)

            # 4. CE-14: Non-UTF-8 / GBK / random invalid byte sequences fail cleanly (no UnicodeDecodeError)
            bad_bytes_list = [
                "# 中文GBK注释\n[mcp_servers.arcgis-pro-bridge]\ncommand='py'\n".encode("gbk"),
                b"\xff\xfe\x00\x80\x81\x82",
                b"\x80\x81[mcp_servers]\n",
            ] + [
                bytes([rng.randint(0x80, 0xFF) for _ in range(rng.randint(8, 32))])
                for _ in range(10)
            ]
            for idx, raw_bytes in enumerate(bad_bytes_list):
                bpath = Path(tmp) / f"nonutf8_{idx}.toml"
                bpath.write_bytes(raw_bytes)
                rc, _, stderr = self._run_check_runtime(
                    ["--config", str(bpath), "--report", report_path],
                    {"ARCGIS_PRO_CARTOGRAPHY_CONFIG": missing_local},
                )
                self.assertEqual(rc, 2, f"Expected clean exit 2 for nonutf8_{idx}.toml")
                self.assertNotIn("UnicodeDecodeError", stderr)
                self.assertNotIn("Traceback", stderr)

    def test_json_mcp_config_parsing_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Valid JSON with mcpServers (standard desktop/IDE clients)
            valid_json = Path(tmp) / "mcp_config.json"
            valid_json.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "arcgis-pro-bridge": {
                                "command": "uv",
                                "args": ["run", "arcgis_mcp_server.py"],
                                "cwd": tmp,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            cfg = self.mod._load_bridge_server_config(valid_json)
            self.assertEqual(cfg["command"], "uv")
            self.assertEqual(cfg["args"], ["run", "arcgis_mcp_server.py"])

            # Valid JSON using snake_case mcp_servers
            valid_snake = Path(tmp) / "mcp_snake.json"
            valid_snake.write_text(
                json.dumps({"mcp_servers": {"arcgis-pro-bridge": {"command": "python.exe"}}}),
                encoding="utf-8",
            )
            self.assertEqual(self.mod._load_bridge_server_config(valid_snake)["command"], "python.exe")

            # Invalid JSON payloads fail cleanly via CLI with exit 2
            report_path = os.path.join(tmp, "report_json.json")
            missing_local = os.path.join(tmp, "no_local.json")
            bad_jsons = [
                "{broken json",
                "[]",
                json.dumps({"mcpServers": {}}),
                json.dumps({"mcpServers": {"arcgis-pro-bridge": {"args": []}}}),
                json.dumps({"mcpServers": {"arcgis-pro-bridge": {"command": "   "}}}),
            ]
            for idx, payload in enumerate(bad_jsons):
                jpath = Path(tmp) / f"bad_{idx}.json"
                jpath.write_text(payload, encoding="utf-8")
                rc, _, stderr = self._run_check_runtime(
                    ["--config", str(jpath), "--report", report_path],
                    {"ARCGIS_PRO_CARTOGRAPHY_CONFIG": missing_local},
                )
                self.assertEqual(rc, 2, f"Expected clean exit 2 for bad_{idx}.json")
                self.assertNotIn("Traceback", stderr)


class TestRound2CounterexampleProperties(unittest.TestCase):
    """Round-2 regressions: CE-13 (build_layout), CE-23/24/#23-P1 (apply_theme),
    #23-Sec2 (load_wayback_history), #23-P2 (apply_stylx_to_dltb)."""

    def test_ce13_build_layout_uses_legend_sr_wkid_and_guards_zero_extent(self):
        """CE-13: build_layout uses legend['sr_wkid'] for village extent & never ZeroDivisionErrors on zero-width extent."""
        mod = _load_module("prop_build_layout_ce13", SCRIPTS_DIR / "location" / "build_layout.py")

        with tempfile.TemporaryDirectory() as tmp:
            legend_path = Path(tmp) / "QWT3_DEM.legend.json"
            # Village extent is degenerate zero-width point in EPSG:4526 while data SR is 4490
            legend_path.write_text(
                json.dumps({"window": [500000.0, 3400000.0, 500000.0, 3400000.0], "sr_wkid": 4526}),
                encoding="utf-8",
            )
            recorded_poly_srs: list[int] = []

            class _FakeExt:
                def __init__(self, xmin, ymin, xmax, ymax):
                    self.XMin, self.YMin, self.XMax, self.YMax = xmin, ymin, xmax, ymax

            class _FakePoly:
                def __init__(self, pts, sr):
                    recorded_poly_srs.append(getattr(sr, "factoryCode", None))
                    xs = [p.X for p in pts]
                    ys = [p.Y for p in pts]
                    self.extent = _FakeExt(min(xs), min(ys), max(xs), max(ys))

                def projectAs(self, _target_sr):
                    return self

            class _FakeCam:
                def __init__(self):
                    self.scale = 10000.0

                def setExtent(self, _e):
                    pass

            def _make_frame(name):
                return types.SimpleNamespace(
                    name=name,
                    map=None,
                    camera=_FakeCam(),
                    elementWidth=200.0,
                    elementHeight=200.0,
                )

            proj_sr = types.SimpleNamespace(type="Projected", factoryCode=4526, metersPerUnit=1.0)
            data_sr = types.SimpleNamespace(type="Geographic", factoryCode=4490, metersPerUnit=0.0)
            town_lyr = types.SimpleNamespace(name="行政区乡", isFeatureLayer=True, dataSource="town.fc")
            maps = [
                types.SimpleNamespace(name="区位图1", spatialReference=proj_sr, listLayers=lambda: [town_lyr]),
                types.SimpleNamespace(name="区位图2", spatialReference=proj_sr, listLayers=lambda: []),
                types.SimpleNamespace(name="区位图3", spatialReference=proj_sr, listLayers=lambda: []),
            ]
            frames = [_make_frame("地图框"), _make_frame("地图框 1"), _make_frame("地图框 2")]
            texts = [
                types.SimpleNamespace(name="标题_县", text=""),
                types.SimpleNamespace(name="标题_镇", text=""),
                types.SimpleNamespace(name="标题_村", text=""),
            ]
            lyt = types.SimpleNamespace(
                name="区位图",
                pageUnits="MILLIMETER",
                listElements=lambda kind: (
                    frames if kind == "MAPFRAME_ELEMENT"
                    else texts if kind == "TEXT_ELEMENT"
                    else []
                ),
            )

            class _Cursor:
                def __init__(self, rows):
                    self._rows = rows

                def __enter__(self):
                    return iter(self._rows)

                def __exit__(self, *a):
                    return False

            fake_arcpy = _make_arcpy_stub()
            fake_arcpy.mp = types.SimpleNamespace(
                ArcGISProject=lambda _n: types.SimpleNamespace(
                    defaultGeodatabase=tmp,
                    filePath=os.path.join(tmp, "p.aprx"),
                    listLayouts=lambda _name=None: [lyt],
                    listMaps=lambda: maps,
                )
            )
            fake_arcpy.Describe = lambda _p: types.SimpleNamespace(spatialReference=data_sr)
            fake_arcpy.Exists = lambda _p: False
            fake_arcpy.SpatialReference = lambda wkid: types.SimpleNamespace(
                factoryCode=wkid,
                type="Geographic" if wkid == 4490 else "Projected",
                metersPerUnit=0.0 if wkid == 4490 else 1.0,
            )
            fake_arcpy.Point = lambda x, y: types.SimpleNamespace(X=x, Y=y)
            fake_arcpy.Array = lambda pts: list(pts)
            fake_arcpy.Polygon = _FakePoly
            fake_arcpy.Extent = _FakeExt
            fake_arcpy.da = types.SimpleNamespace(
                SearchCursor=lambda _fc, _flds, where_clause=None: _Cursor(
                    [(types.SimpleNamespace(extent=_FakeExt(114.0, 30.0, 114.5, 30.5)),)]
                )
            )

            out_buf = io.StringIO()
            argv = [
                "build_layout.py",
                "--town", "测试镇",
                "--village", "测试村",
                "--legend", str(legend_path),
                "--no-export",
            ]
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}), \
                 mock.patch.object(sys, "argv", argv), \
                 contextlib.redirect_stdout(out_buf):
                with self.assertRaises(SystemExit) as cm:
                    mod.main()
            self.assertEqual(cm.exception.code, 0)

            # County & town used data_sr (4490), village MUST use legend['sr_wkid'] (4526)!
            self.assertEqual(recorded_poly_srs, [4490, 4490, 4526])
            self.assertIn("expect=0", out_buf.getvalue())

    def test_ce23_ce24_apply_theme_traversal_strict_hex_nulls_and_renderer(self):
        """CE-23 + CE-24 + #23 P1: drive-relative traversal, strict hex, null widths, non-SimpleRenderer."""
        rng = random.Random(SEED + 801)
        mod = _load_module("prop_apply_theme_r2", SCRIPTS_DIR / "poster_theme" / "apply_theme.py")

        # 1. Fuzz Windows drive-relative & path-traversal theme names -> ALWAYS ValueError
        bad_names = [
            "D:evil", "C:foo", "Z:noir", "c:autumn", "../noir", "..\\noir",
            "a/b", "a\\b", "..", ".", "", "noir/../autumn", "sub:dir",
        ] + [f"{rng.choice('CDEFGH')}:{_rand_token(rng, 4, 10)}" for _ in range(10)]
        for bad in bad_names:
            with self.assertRaises(ValueError, msg=f"Traversal/drive path not rejected: {bad!r}"):
                mod.load_theme(bad, str(THEMES_DIR))

        # 2. Strict hex regex: reject signed/weird strings like "-1-2-3", "+00ff00", "#12345"
        bad_hexes = [
            "-1-2-3", "+00ff00", "-00ff00", "#-1-2-3", "#12345", "#1234567",
            "#12", "0x112233", "#GGGGGG", "", "   ", 123456, None,
        ]
        for h in bad_hexes:
            with self.assertRaises(ValueError, msg=f"Invalid hex accepted: {h!r}"):
                mod.hex_to_rgb(h)

        # Fuzz 50 valid 3-hex & 6-hex strings -> [r, g, b] in [0, 255]
        for i in range(50):
            if i % 2 == 0:
                raw = "".join(rng.choice("0123456789abcdefABCDEF") for _ in range(3))
            else:
                raw = "".join(rng.choice("0123456789abcdefABCDEF") for _ in range(6))
            token = ("#" if rng.random() < 0.5 else "") + raw
            rgb = mod.hex_to_rgb(token)
            self.assertEqual(len(rgb), 3)
            self.assertTrue(all(0 <= c <= 255 for c in rgb))

        # 3. Null width / stroke_width / keep_stroke + non-SimpleRenderer layers in apply_theme_main
        def _mk_cim_obj(cls_name, _ver="V3"):
            cls = type(cls_name, (), {})
            return cls()

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.cim = types.SimpleNamespace(CreateCIMObjectFromClassName=_mk_cim_obj)

        class _FakeLayer:
            def __init__(self, name, shape_type, renderer):
                self.name = name
                self.shape_type = shape_type
                self._cim = types.SimpleNamespace(renderer=renderer)

            def getDefinition(self, _v):
                return self._cim

            def setDefinition(self, cim):
                self._cim = cim

        # Non-SimpleRenderers (UniqueValueRenderer with no defaultSymbol/groups, ClassBreaks with empty breaks)
        uv_renderer = type("CIMUniqueValueRenderer", (), {"defaultSymbol": None, "groups": []})()
        cb_renderer = type("CIMClassBreaksRenderer", (), {"defaultSymbol": None, "breaks": []})()
        poly_lyr = _FakeLayer("公园", "Polygon", uv_renderer)
        line_lyr = _FakeLayer("道路", "Polyline", cb_renderer)

        fake_map = types.SimpleNamespace(
            name="Map1",
            listLayers=lambda: [poly_lyr, line_lyr],
            getDefinition=lambda _v: types.SimpleNamespace(backgroundColor=None),
            setDefinition=lambda _c: None,
        )
        fake_aprx = types.SimpleNamespace(
            isReadOnly=False,
            filePath="copy.aprx",
            listMaps=lambda: [fake_map],
            save=lambda: None,
        )
        fake_arcpy.Describe = lambda lyr: types.SimpleNamespace(shapeType=lyr.shape_type)

        cfg_str = json.dumps({
            "theme": "noir",
            "background": True,
            "layers": [
                {"name": "公园", "role": "parks", "stroke_width": None, "keep_stroke": None},
                {"name": "道路", "role": "road", "width": None},
            ],
        })
        out_buf = io.StringIO()
        with mock.patch.object(mod, "arcpy", fake_arcpy), contextlib.redirect_stdout(out_buf):
            summary = mod.apply_theme_main(cfg_str, str(THEMES_DIR), fake_aprx)

        self.assertEqual(len(summary["layers"]), 2)
        self.assertEqual(summary["layers"][0]["stroke_width"], 0.0)
        self.assertIs(summary["layers"][0]["keep_stroke"], False)
        self.assertEqual(summary["layers"][1]["width"], 1.0)
        self.assertEqual(type(poly_lyr._cim.renderer).__name__, "CIMSimpleRenderer")
        self.assertEqual(type(line_lyr._cim.renderer).__name__, "CIMSimpleRenderer")

    def test_load_wayback_history_latest_and_nearest_selection(self):
        """#23 Sec 2: --latest / --nearest date selection, tie-breaking, and invalid date rejection."""
        rng = random.Random(SEED + 802)
        mod = _load_module("prop_load_wayback", SCRIPTS_DIR / "basemap" / "load_wayback_history.py")

        # Descending release dates (matching Wayback Capabilities order)
        releases = [
            {"date": "2024-11-20", "identifier": "WB_2024_R12", "title": "Wayback 2024-11-20"},
            {"date": "2024-11-10", "identifier": "WB_2024_R11", "title": "Wayback 2024-11-10"},
            {"date": "2023-06-15", "identifier": "WB_2023_R06", "title": "Wayback 2023-06-15"},
            {"date": "2020-01-01", "identifier": "WB_2020_R01", "title": "Wayback 2020-01-01"},
        ]

        # --latest always selects releases[0]
        self.assertEqual(mod.find_release(releases, latest=True)["identifier"], "WB_2024_R12")
        self.assertIsNone(mod.find_release([], latest=True))

        # Exact equidistant tie (2024-11-15 is 5 days from 11-20 and 5 days from 11-10) -> prefers newer
        tied = mod.find_release(releases, nearest="2024-11-15")
        self.assertEqual(tied["date"], "2024-11-20")

        # Fuzz 40 random target dates across 2019..2026 -> ALWAYS minimizes day distance
        from datetime import date as _date, timedelta as _td
        start_d = _date(2019, 1, 1)
        rel_dates = [_date.fromisoformat(r["date"]) for r in releases]
        for _ in range(40):
            target_d = start_d + _td(days=rng.randint(0, 2600))
            got = mod.find_release(releases, nearest=target_d.isoformat())
            got_dist = abs((_date.fromisoformat(got["date"]) - target_d).days)
            min_dist = min(abs((rd - target_d).days) for rd in rel_dates)
            self.assertEqual(got_dist, min_dist)

        # Invalid date format raises ValueError in find_release & exit 2 in main()
        for bad_date in ("2024/11/15", "2024-13-01", "not-a-date", "20241115"):
            with self.assertRaises(ValueError):
                mod.find_release(releases, nearest=bad_date)
            err_buf = io.StringIO()
            with mock.patch.object(sys, "argv", ["load_wayback_history.py", "--nearest", bad_date]), \
                 contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm:
                    mod.main()
            self.assertEqual(cm.exception.code, 2)

        # Mutually exclusive selectors fail cleanly with exit 2
        for bad_argv in (
            ["load_wayback_history.py"],
            ["load_wayback_history.py", "--latest", "--nearest", "2024-11-15"],
            ["load_wayback_history.py", "--latest", "--date", "2024-11-20"],
        ):
            err_buf = io.StringIO()
            with mock.patch.object(sys, "argv", bad_argv), contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm:
                    mod.main()
            self.assertEqual(cm.exception.code, 2)

    def test_apply_stylx_split_top_level_json_with_braces_and_escapes(self):
        """#23 P2: split_top_level_json handles '{'/'}' and escaped quotes/backslashes inside JSON strings."""
        rng = random.Random(SEED + 803)
        mod = _load_module("prop_apply_stylx", SCRIPTS_DIR / "symbology" / "apply_stylx_to_dltb.py")

        tricky_strings = [
            'a { b } c',
            'nested {{{}}} braces',
            'escaped "quote" and \\" {still in string}',
            'trailing backslash \\',
            '中文 {花括号} "引号" \\\\ 反斜杠',
            '}{',
        ]
        for _ in range(30):
            k = rng.randint(1, 5)
            objs = []
            for j in range(k):
                objs.append({
                    "type": "CIMPolygonSymbol",
                    "idx": j,
                    "label": rng.choice(tricky_strings),
                    "nested": {"note": rng.choice(tricky_strings), "vals": [rng.randint(0, 255), rng.choice(tricky_strings)]},
                })
            # Concatenate with optional whitespace/nulls like .stylx CONTENT
            blob = "".join(json.dumps(o, ensure_ascii=False) + rng.choice(["", " ", "\n"]) for o in objs)
            parts = mod.split_top_level_json(blob)
            self.assertEqual(len(parts), k, f"Wrong object count for blob={blob!r}")
            parsed = [json.loads(p) for p in parts]
            self.assertEqual(parsed, objs)


class TestSetupDependenciesProperties(unittest.TestCase):
    """Property 8: setup_dependencies.py read-only plan, safety blockers, and idempotent --apply."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_setup_dependencies",
            SCRIPTS_DIR / "core" / "setup_dependencies.py",
        )

    def _run_cli(self, argv: list[str], env_overrides: dict[str, str] | None = None):
        out_buf, err_buf = io.StringIO(), io.StringIO()
        clean_env = {
            "ARCGIS_MCP_DIR": "",
            "ARCGIS_PRO_CARTOGRAPHY_CONFIG": "",
        }
        if env_overrides:
            clean_env.update(env_overrides)
        with mock.patch.dict(os.environ, clean_env, clear=False), \
             contextlib.redirect_stdout(out_buf), \
             contextlib.redirect_stderr(err_buf):
            try:
                rc = self.mod.main(argv)
            except SystemExit as exc:
                rc = exc.code if isinstance(exc.code, int) else 1
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def test_plan_mode_is_readonly_and_validates_optional_whitelist(self):
        rng = random.Random(SEED + 901)
        with tempfile.TemporaryDirectory() as tmp:
            target_dir = Path(tmp) / "fresh_mcp_dir"
            missing_cfg = str(Path(tmp) / "no_cfg.json")
            sub_spy = mock.Mock(side_effect=AssertionError("Plan mode must never run subprocesses"))

            with mock.patch.object(self.mod, "_is_windows", return_value=True), \
                 mock.patch.object(self.mod.subprocess, "run", sub_spy), \
                 mock.patch.object(self.mod.load_local_config.shutil, "which", side_effect=lambda c: f"/bin/{c}"), \
                 mock.patch.object(self.mod.load_local_config, "_find_uv_executable", return_value="/bin/uv"):
                rc, stdout, stderr = self._run_cli(
                    ["--mcp-dir", str(target_dir), "--config", missing_cfg, "--optional", " Pillow , mcp, pillow "]
                )
            self.assertEqual(rc, 0, stderr)
            self.assertFalse(target_dir.exists(), "Plan mode must not create target_dir")
            sub_spy.assert_not_called()

            data = json.loads(stdout)
            self.assertEqual(data["mode"], "plan")
            self.assertEqual(data["requested_optional"], ["pillow", "mcp"])
            snippets = data["client_config_snippets"]
            for key in ("json_uv", "json_bat_windows_gui", "json_venv_python", "toml_uv"):
                self.assertIn(key, snippets)
            self.assertEqual(
                snippets["json_uv"]["mcpServers"]["arcgis-pro-bridge"]["cwd"],
                str(target_dir.resolve()),
            )

            # Fuzz invalid --optional package names -> exit 2 without traceback
            for _ in range(12):
                bad_pkg = f"evil_{_rand_token(rng, 4, 10)}"
                rc_bad, _, err_bad = self._run_cli(
                    ["--mcp-dir", str(target_dir), "--optional", f"pillow,{bad_pkg}"]
                )
                self.assertEqual(rc_bad, 2)
                self.assertIn(bad_pkg, err_bad)
                self.assertNotIn("Traceback", err_bad)

    def test_apply_safety_blockers_and_non_windows_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_cfg = str(Path(tmp) / "no_cfg.json")
            sub_spy = mock.Mock(side_effect=AssertionError("Blocked --apply must never run subprocesses"))

            # 1. Non-empty unrelated directory -> rejected (exit 2)
            dirty_dir = Path(tmp) / "existing_user_data"
            dirty_dir.mkdir()
            (dirty_dir / "keep.txt").write_text("important", encoding="utf-8")
            with mock.patch.object(self.mod, "_is_windows", return_value=True), \
                 mock.patch.object(self.mod.subprocess, "run", sub_spy), \
                 mock.patch.object(self.mod.load_local_config.shutil, "which", side_effect=lambda c: f"/bin/{c}"), \
                 mock.patch.object(self.mod.load_local_config, "_find_uv_executable", return_value="/bin/uv"):
                rc, stdout, _ = self._run_cli(["--mcp-dir", str(dirty_dir), "--config", missing_cfg, "--apply"])
            self.assertEqual(rc, 2)
            out = json.loads(stdout)
            self.assertFalse(out["ok"])
            self.assertEqual(out["failed_step"], "preflight_blockers")
            self.assertTrue((dirty_dir / "keep.txt").is_file())

            # 2. Missing git & uv -> blocked with exit 2 and clear blockers
            clean_dir = Path(tmp) / "new_mcp"
            with mock.patch.object(self.mod, "_is_windows", return_value=True), \
                 mock.patch.object(self.mod.subprocess, "run", sub_spy), \
                 mock.patch.object(self.mod.load_local_config.shutil, "which", return_value=None), \
                 mock.patch.object(self.mod.load_local_config, "_find_uv_executable", return_value=None):
                rc2, stdout2, _ = self._run_cli(["--mcp-dir", str(clean_dir), "--config", missing_cfg, "--apply"])
            self.assertEqual(rc2, 2)
            joined = "\n".join(json.loads(stdout2)["blockers"])
            self.assertIn("git", joined)
            self.assertIn("uv", joined)

            # 3. Non-Windows platform blocks MCP install unless --skip-mcp
            with mock.patch.object(self.mod, "_is_windows", return_value=False), \
                 mock.patch.object(self.mod.subprocess, "run", sub_spy):
                rc3, stdout3, _ = self._run_cli(["--mcp-dir", str(clean_dir), "--config", missing_cfg, "--apply"])
                rc4, stdout4, _ = self._run_cli(
                    ["--mcp-dir", str(clean_dir), "--config", missing_cfg, "--skip-mcp", "--apply"]
                )
            self.assertEqual(rc3, 2)
            self.assertIn("Windows", "\n".join(json.loads(stdout3)["blockers"]))
            self.assertEqual(rc4, 0)
            self.assertTrue(json.loads(stdout4)["ok"])
            sub_spy.assert_not_called()

    def test_apply_idempotent_execution_post_check_and_failure_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            mcp_dir = Path(tmp) / "bridge_repo"
            missing_cfg = str(Path(tmp) / "no_cfg.json")
            calls: list[tuple[list[str], str | None, bool]] = []
            pil_installed = {"state": False}

            def _fake_find_spec(name: str):
                if name == "PIL":
                    return object() if pil_installed["state"] else None
                return None

            def _fake_run(cmd, cwd=None, capture_output=True, text=True, encoding=None, errors=None, shell=False, check=False):
                calls.append((list(cmd), cwd, shell))
                if cmd[0].endswith("git") and "clone" in cmd:
                    dest = Path(cmd[-1])
                    dest.mkdir(parents=True, exist_ok=True)
                    (dest / "arcgis_mcp_server.py").write_text("# stub\n", encoding="utf-8")
                    (dest / "start-mcp-server.bat").write_text("@echo off\n", encoding="utf-8")
                elif cmd[0].endswith("uv") and cmd[1] == "sync":
                    venv_py = Path(cwd) / ".venv" / "Scripts" / "python.exe"
                    venv_py.parent.mkdir(parents=True, exist_ok=True)
                    venv_py.write_text("", encoding="utf-8")
                elif "pip" in cmd and "Pillow" in cmd:
                    pil_installed["state"] = True
                return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

            with mock.patch.object(self.mod, "_is_windows", return_value=True), \
                 mock.patch.object(self.mod.subprocess, "run", side_effect=_fake_run), \
                 mock.patch.object(self.mod.importlib.util, "find_spec", side_effect=_fake_find_spec), \
                 mock.patch.object(self.mod.load_local_config.shutil, "which", side_effect=lambda c: f"/bin/{c}"), \
                 mock.patch.object(self.mod.load_local_config, "_find_uv_executable", return_value="/bin/uv"):
                # First --apply: runs git clone, uv sync, and pip install Pillow
                rc1, out1, err1 = self._run_cli(
                    ["--mcp-dir", str(mcp_dir), "--config", missing_cfg, "--optional", "pillow", "--apply"]
                )
                self.assertEqual(rc1, 0, err1)
                res1 = json.loads(out1)
                self.assertTrue(res1["ok"])
                self.assertEqual([e["id"] for e in res1["executed"]], ["clone_mcp_repo", "sync_mcp_venv", "install_optional_pillow"])
                self.assertTrue(all(shell is False for _, _, shell in calls))

                # Second --apply (idempotent rerun): zero commands executed, still ok
                calls.clear()
                rc2, out2, err2 = self._run_cli(
                    ["--mcp-dir", str(mcp_dir), "--config", missing_cfg, "--optional", "pillow", "--apply"]
                )
                self.assertEqual(rc2, 0, err2)
                res2 = json.loads(out2)
                self.assertTrue(res2["ok"])
                self.assertEqual(res2["executed"], [])
                self.assertEqual(calls, [])

            # Simulated uv sync failure preserves cloned repo & returns exit 1 with recovery hint
            fail_dir = Path(tmp) / "fail_repo"
            fail_dir.mkdir()
            (fail_dir / "arcgis_mcp_server.py").write_text("# stub\n", encoding="utf-8")
            fail_proc = subprocess.CompletedProcess(["/bin/uv", "sync"], 1, stdout="", stderr="network timeout")
            with mock.patch.object(self.mod, "_is_windows", return_value=True), \
                 mock.patch.object(self.mod.subprocess, "run", return_value=fail_proc), \
                 mock.patch.object(self.mod.load_local_config.shutil, "which", side_effect=lambda c: f"/bin/{c}"), \
                 mock.patch.object(self.mod.load_local_config, "_find_uv_executable", return_value="/bin/uv"):
                rc3, out3, _ = self._run_cli(["--mcp-dir", str(fail_dir), "--config", missing_cfg, "--apply"])
            self.assertEqual(rc3, 1)
            res3 = json.loads(out3)
            self.assertFalse(res3["ok"])
            self.assertEqual(res3["failed_step"], "sync_mcp_venv")
            self.assertIn("network timeout", res3["executed"][0]["stderr_tail"])
            self.assertTrue((fail_dir / "arcgis_mcp_server.py").is_file())

    def test_apply_ready_venv_succeeds_even_without_git_or_uv_in_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            ready_dir = Path(tmp) / "already_ready_mcp"
            ready_dir.mkdir()
            (ready_dir / "arcgis_mcp_server.py").write_text("# ready\n", encoding="utf-8")
            venv_py = ready_dir / ".venv" / "Scripts" / "python.exe"
            venv_py.parent.mkdir(parents=True, exist_ok=True)
            venv_py.write_text("", encoding="utf-8")
            missing_cfg = str(Path(tmp) / "no_cfg.json")
            sub_spy = mock.Mock(side_effect=AssertionError("Ready repo+venv should need zero subprocesses"))

            with mock.patch.object(self.mod, "_is_windows", return_value=True), \
                 mock.patch.object(self.mod.subprocess, "run", sub_spy), \
                 mock.patch.object(self.mod.load_local_config.shutil, "which", return_value=None), \
                 mock.patch.object(self.mod.load_local_config, "_find_uv_executable", return_value=None):
                rc, out, err = self._run_cli(["--mcp-dir", str(ready_dir), "--config", missing_cfg, "--apply"])

            self.assertEqual(rc, 0, err)
            res = json.loads(out)
            self.assertTrue(res["ok"])
            self.assertEqual(res["blockers"], [])
            self.assertEqual(res["executed"], [])
            sub_spy.assert_not_called()


class TestCheckMcpProperties(unittest.TestCase):
    """Property 9: check_mcp.py startup status classification, config verification, and SKILL entry contract."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_check_mcp",
            SCRIPTS_DIR / "core" / "check_mcp.py",
        )

    def _run_cli(self, argv: list[str], env_overrides: dict[str, str] | None = None):
        out_buf, err_buf = io.StringIO(), io.StringIO()
        clean_env = {
            "ARCGIS_MCP_CONFIG": "",
            "ARCGIS_MCP_DIR": "",
            "ARCGIS_PRO_CARTOGRAPHY_CONFIG": "",
        }
        if env_overrides:
            clean_env.update(env_overrides)
        with mock.patch.dict(os.environ, clean_env, clear=False), \
             contextlib.redirect_stdout(out_buf), \
             contextlib.redirect_stderr(err_buf):
            try:
                rc = self.mod.main(argv)
            except SystemExit as exc:
                rc = exc.code if isinstance(exc.code, int) else 1
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def test_status_transitions_across_host_installed_partial_missing_and_platform(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_local = str(Path(tmp) / "no_local.json")
            empty_dir = Path(tmp) / "absent_mcp"

            # 1. Host mounted -> host_mounted_verify_required; --require-ready exits 0
            with mock.patch.object(self.mod.setup_dependencies, "_is_windows", return_value=True):
                rc_h, out_h, err_h = self._run_cli(
                    ["--host-mounted", "--mcp-dir", str(empty_dir), "--local-config", missing_local, "--require-ready"]
                )
            self.assertEqual(rc_h, 0, err_h)
            rep_h = json.loads(out_h)
            self.assertEqual(rep_h["status"], "host_mounted_verify_required")
            self.assertEqual(rep_h["next_action"], "call_health_check")

            # 2. Not installed -> not_installed; default exits 0, --require-ready exits 2
            with mock.patch.object(self.mod.setup_dependencies, "_is_windows", return_value=True):
                rc_n0, out_n0, _ = self._run_cli(["--mcp-dir", str(empty_dir), "--local-config", missing_local])
                rc_n2, _, _ = self._run_cli(
                    ["--mcp-dir", str(empty_dir), "--local-config", missing_local, "--require-ready"]
                )
            self.assertEqual(rc_n0, 0)
            self.assertEqual(rc_n2, 2)
            self.assertEqual(json.loads(out_n0)["status"], "not_installed")

            # 3. Repo cloned without .venv -> repo_partial_needs_sync
            partial_dir = Path(tmp) / "partial_mcp"
            partial_dir.mkdir()
            (partial_dir / "arcgis_mcp_server.py").write_text("# stub\n", encoding="utf-8")
            with mock.patch.object(self.mod.setup_dependencies, "_is_windows", return_value=True):
                rc_p, out_p, _ = self._run_cli(["--mcp-dir", str(partial_dir), "--local-config", missing_local])
            self.assertEqual(rc_p, 0)
            self.assertEqual(json.loads(out_p)["status"], "repo_partial_needs_sync")

            # 4. Repo + .venv present without host mount -> installed_not_mounted
            venv_py = partial_dir / ".venv" / "Scripts" / "python.exe"
            venv_py.parent.mkdir(parents=True, exist_ok=True)
            venv_py.write_text("", encoding="utf-8")
            with mock.patch.object(self.mod.setup_dependencies, "_is_windows", return_value=True):
                rc_i, out_i, _ = self._run_cli(["--mcp-dir", str(partial_dir), "--local-config", missing_local])
            self.assertEqual(rc_i, 0)
            rep_i = json.loads(out_i)
            self.assertEqual(rep_i["status"], "installed_not_mounted")
            self.assertEqual(rep_i["next_action"], "register_or_restart_client")

            # 5. Non-Windows without host mount -> unsupported_platform
            with mock.patch.object(self.mod.setup_dependencies, "_is_windows", return_value=False):
                rc_u, out_u, _ = self._run_cli(["--mcp-dir", str(empty_dir), "--local-config", missing_local])
            self.assertEqual(rc_u, 0)
            self.assertEqual(json.loads(out_u)["status"], "unsupported_platform")

    def test_config_validation_broken_command_and_derived_mcp_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_local = str(Path(tmp) / "no_local.json")
            repo_dir = Path(tmp) / "bridge_dir"
            repo_dir.mkdir()
            server_py = repo_dir / "arcgis_mcp_server.py"
            server_py.write_text("# server\n", encoding="utf-8")
            venv_py = repo_dir / ".venv" / "Scripts" / "python.exe"
            venv_py.parent.mkdir(parents=True, exist_ok=True)
            venv_py.write_text("", encoding="utf-8")

            # Valid JSON config pointing to real venv python + server script -> derives repo_dir automatically
            good_cfg = Path(tmp) / "good_mcp.json"
            good_cfg.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "arcgis-pro-bridge": {
                                "command": str(venv_py),
                                "args": [str(server_py)],
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.object(self.mod.setup_dependencies, "_is_windows", return_value=True):
                rc_ok, out_ok, err_ok = self._run_cli(["--config", str(good_cfg), "--local-config", missing_local])
            self.assertEqual(rc_ok, 0, err_ok)
            rep_ok = json.loads(out_ok)
            self.assertEqual(rep_ok["status"], "installed_not_mounted")
            self.assertEqual(rep_ok["mcp_dir"]["source"], "mcp_config")
            self.assertEqual(Path(rep_ok["mcp_dir"]["path"]).resolve(), repo_dir.resolve())
            self.assertTrue(rep_ok["mcp_config"]["command_ready"])

            # Broken config: missing command file or missing script arg -> configured_broken
            bad_cmd_cfg = Path(tmp) / "bad_cmd.json"
            bad_cmd_cfg.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "arcgis-pro-bridge": {
                                "command": str(Path(tmp) / "nonexistent_python.exe"),
                                "args": [str(server_py)],
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            bad_arg_cfg = Path(tmp) / "bad_arg.json"
            bad_arg_cfg.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "arcgis-pro-bridge": {
                                "command": str(venv_py),
                                "args": [str(repo_dir / "missing_server.py")],
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            malformed_cfg = Path(tmp) / "malformed.toml"
            malformed_cfg.write_text("[mcp_servers.other]\ncommand = 'x'\n", encoding="utf-8")

            for cfg in (bad_cmd_cfg, bad_arg_cfg, malformed_cfg, Path(tmp) / "missing_file.json"):
                with mock.patch.object(self.mod.setup_dependencies, "_is_windows", return_value=True):
                    rc_b, out_b, _ = self._run_cli(["--config", str(cfg), "--local-config", missing_local])
                self.assertEqual(rc_b, 0)
                rep_b = json.loads(out_b)
                self.assertEqual(rep_b["status"], "configured_broken", f"Unexpected status for {cfg.name}: {rep_b}")
                self.assertIsNotNone(rep_b["mcp_config"]["error"])

    def test_skill_startup_mcp_check_contract(self):
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        check_idx = skill_text.find("## 启用时 MCP 检测")
        route_idx = skill_text.find("## 模式路由")
        self.assertGreater(check_idx, 0, "SKILL.md missing startup MCP check heading")
        self.assertGreater(route_idx, check_idx, "Startup MCP check must precede 模式路由")
        self.assertIn("scripts/core/check_mcp.py", skill_text)
        self.assertIn("health_check", skill_text)


class TestCartographyScaffoldsProperties(unittest.TestCase):
    """Property 10: setup_scalebar, clean_legend, classify_raster, build_editorial_layout, and strict-carto preflight."""

    def test_setup_scalebar_nice_units_and_ratio_fuzz(self):
        rng = random.Random(SEED + 1001)
        mod = _load_module("prop_setup_scalebar", SCRIPTS_DIR / "core" / "setup_scalebar.py")

        # Verify concrete realistic cases first
        r450k = mod.compute_nice_scalebar(179.0, 450000.0, divisions=4, unit="auto", label_lang="en")
        self.assertEqual(r450k["unit"], "km")
        self.assertEqual(r450k["uwkid"], 9036)
        self.assertEqual(r450k["unit_label"], "km")
        self.assertEqual(r450k["division"], 5.0)
        self.assertAlmostEqual(r450k["expected_bar_mm"], 44.44, places=1)

        r10k_zh = mod.compute_nice_scalebar(180.0, 10000.0, divisions=4, unit="auto", label_lang="zh")
        self.assertEqual(r10k_zh["unit"], "m")
        self.assertEqual(r10k_zh["uwkid"], 9001)
        self.assertEqual(r10k_zh["unit_label"], "米")
        self.assertTrue(mod.is_nice_division(r10k_zh["division"]))

        # Fuzz 80 scales across 1:500 .. 1:50,000,000
        for _ in range(80):
            fw = rng.uniform(80.0, 320.0)
            sc = 10.0 ** rng.uniform(2.7, 7.7)
            divs = rng.choice([2, 3, 4, 5])
            lang = rng.choice(["en", "zh"])
            spec = mod.compute_nice_scalebar(fw, sc, divisions=divs, unit="auto", label_lang=lang)
            self.assertTrue(mod.is_nice_division(spec["division"]), f"Non-nice division: {spec}")
            self.assertIn(spec["uwkid"], (9001, 9036))
            self.assertGreater(spec["frame_ratio"], 0.08)
            self.assertLess(spec["frame_ratio"], 0.48)

        # Bad divisions rejected by is_nice_division
        for bad in (0.0, -5.0, 1.37, 3.18, 7.42, math.nan, math.inf):
            self.assertFalse(mod.is_nice_division(bad))

    def test_clean_legend_noise_filter_and_decimal_cleanup(self):
        mod = _load_module("prop_clean_legend", SCRIPTS_DIR / "core" / "clean_legend.py")

        for noise in ("山体阴影", "Hillshade_30m", "区外淡化蒙版", "outer_mask", "Esri World Imagery", "天地图底图"):
            self.assertTrue(mod.is_noise_layer_name(noise), f"Missed noise layer: {noise}")
        for keep in ("城乡建设用地", "高速公路", "高程（m）", "主要水系", "村庄聚落"):
            self.assertFalse(mod.is_noise_layer_name(keep), f"False positive noise: {keep}")

        self.assertEqual(mod.sanitize_display_name("乡镇界限.shp"), "乡镇界限")
        self.assertEqual(mod.sanitize_display_name("DLTB_clip.shp", {"DLTB_clip.shp": "土地利用现状"}), "土地利用现状")

        self.assertEqual(mod.clean_raw_range_label("0.000000 - 123.456789"), "0–123")
        self.assertEqual(mod.clean_raw_range_label("63.000000 - 200.000000"), "63–200")
        self.assertEqual(mod.clean_raw_range_label("0.120000 - 0.850000"), "0.12–0.85")
        self.assertEqual(mod.clean_raw_range_label("非数值标签"), "非数值标签")

        # Verify polish_legend_on_layout disables autoAdd & syncNewLayer so removed noise items never resurrect on reopen
        class CIMSimpleRenderer:
            def __init__(self):
                self.label = ""

        class _FakeLyr:
            def __init__(self, name, visible=True):
                self.name = name
                self.visible = visible
                self.isGroupLayer = False
                self._def = types.SimpleNamespace(renderer=CIMSimpleRenderer(), colorizer=None)

            def getDefinition(self, _v):
                return self._def

            def setDefinition(self, d):
                self._def = d

        class _FakeLegend:
            def __init__(self):
                self.name = "MapLegend"
                self.syncNewLayer = True
                self.elementPositionX = 207.0
                self.elementPositionY = 159.0
                self.elementWidth = 45.0
                self.elementHeight = 80.0
                self.items = [
                    types.SimpleNamespace(name="高速公路"),
                    types.SimpleNamespace(name="山体阴影"),
                    types.SimpleNamespace(name="区外淡化蒙版"),
                ]
                self.removed: list[str] = []
                self._cim = types.SimpleNamespace(
                    autoAdd=True,
                    showTitle=True,
                    title="Legend",
                    graphicFrame=types.SimpleNamespace(backgroundSymbol=None, borderSymbol=None),
                    items=[
                        types.SimpleNamespace(name="高速公路", showLayerName=True, showHeading=True, showLabels=False),
                        types.SimpleNamespace(name="山体阴影", showLayerName=True, showHeading=True, showLabels=False),
                        types.SimpleNamespace(name="区外淡化蒙版", showLayerName=True, showHeading=True, showLabels=False),
                    ],
                )

            def removeItem(self, it):
                self.removed.append(it.name)
                self.items = [x for x in self.items if x.name != it.name]

            def getDefinition(self, _v):
                return self._cim

            def setDefinition(self, c):
                self._cim = c

        fake_leg = _FakeLegend()
        fake_map = types.SimpleNamespace(
            listLayers=lambda: [_FakeLyr("高速公路"), _FakeLyr("山体阴影"), _FakeLyr("区外淡化蒙版")]
        )
        fake_mf = types.SimpleNamespace(name="MainMapFrame", map=fake_map)
        fake_lyt = types.SimpleNamespace(
            listElements=lambda kind: [fake_leg] if kind == "LEGEND_ELEMENT" else []
        )

        with mock.patch.object(mod, "arcpy", object()), \
             mock.patch.object(mod, "cim", object()), \
             mock.patch.object(mod, "_text_sym", return_value="T"), \
             mock.patch.object(mod, "_poly_ref", return_value="P"), \
             mock.patch.object(mod, "_line_ref", return_value="L"):
            res = mod.polish_legend_on_layout(None, fake_lyt, fake_mf)

        self.assertFalse(fake_leg.syncNewLayer)
        self.assertFalse(fake_leg._cim.autoAdd)
        self.assertFalse(res["sync_new_layer"])
        self.assertFalse(res["auto_add"])
        self.assertEqual([it["name"] for it in res["kept_items"]], ["高速公路"])
        self.assertFalse(res["kept_items"][0]["showLayerName"])
        self.assertTrue(res["kept_items"][0]["showLabels"])
        self.assertEqual(set(fake_leg.removed), {"山体阴影", "区外淡化蒙版"})

    def test_classify_raster_palettes_resampling_and_nice_breaks(self):
        rng = random.Random(SEED + 1002)
        mod = _load_module("prop_classify_raster", SCRIPTS_DIR / "symbology" / "classify_raster.py")

        for pname in mod.PALETTES:
            for k in (2, 5, 7, 10, 15):
                cols = mod.sample_palette(pname, k)
                self.assertEqual(len(cols), k)
                for rgb in cols:
                    self.assertEqual(len(rgb), 3)
                    self.assertTrue(all(0 <= c <= 255 for c in rgb))

        # Custom hex interpolation & invalid hex rejection
        custom = mod.sample_palette("imhof_topo", 5, custom_hexes=["#112233", "#aabbcc"])
        self.assertEqual(custom[0], (0x11, 0x22, 0x33))
        self.assertEqual(custom[-1], (0xAA, 0xBB, 0xCC))
        with self.assertRaises(ValueError):
            mod.parse_hex_color("not-hex")

        # Fuzz 40 elevation/value ranges -> strictly ascending uppers ending at zmax & clean labels
        for _ in range(40):
            zmin = rng.uniform(-150.0, 500.0)
            zmax = zmin + rng.uniform(1.5, 4500.0)
            k = rng.randint(3, 9)
            uppers = mod.compute_nice_breaks(zmin, zmax, k)
            self.assertEqual(len(uppers), k)
            self.assertAlmostEqual(uppers[-1], zmax, places=5)
            for i in range(len(uppers) - 1):
                self.assertLess(uppers[i], uppers[i + 1])
            specs = mod.build_break_specs(zmin, zmax, uppers, mod.sample_palette("imhof_topo", k))
            for sp in specs:
                self.assertNotRegex(sp["label"], r"\d+\.\d{4,}")

    def test_build_editorial_layout_nice_scale_and_title_wrap(self):
        rng = random.Random(SEED + 1003)
        mod = _load_module("prop_editorial_layout", SCRIPTS_DIR / "core" / "build_editorial_layout.py")

        # 69km x 76.58km in 179mm x 188mm with 8% margin -> clean integer scale >= raw
        sc = mod.compute_nice_map_scale(69000.0, 76580.0, 179.0, 188.0, margin_ratio=0.08)
        self.assertIn(sc, (450000, 500000))

        for _ in range(40):
            ew = rng.uniform(500.0, 800000.0)
            eh = rng.uniform(500.0, 800000.0)
            fw = rng.uniform(120.0, 260.0)
            fh = rng.uniform(120.0, 260.0)
            val = mod.compute_nice_map_scale(ew, eh, fw, fh, margin_ratio=0.08)
            self.assertGreater(val, 0)
            # Fits inside map frame with small tolerance
            self.assertLessEqual((ew / val) * 1000.0, fw)
            self.assertLessEqual((eh / val) * 1000.0, fh)

        wrapped = mod.wrap_title("研究区地形、交通与聚落综合分布图", max_chars_per_line=10)
        self.assertIn("\n", wrapped)
        self.assertEqual(mod.wrap_title("短标题", max_chars_per_line=10), "短标题")

    def test_export_layout_scaleline_and_strict_carto_checks(self):
        mod = _load_module("prop_export_layout_carto", SCRIPTS_DIR / "core" / "export_layout.py")

        class _CIMScaleLine:
            def __init__(self, unit_label, division, units):
                self.unitLabel = unit_label
                self.division = division
                self.units = units
                self.anchor = "BottomLeftCorner"

        class CIMSimpleRenderer:
            pass

        class _FakeLayer:
            def __init__(self, name):
                self.name = name
                self.isBroken = False

            def getDefinition(self, _v):
                return types.SimpleNamespace(renderer=CIMSimpleRenderer(), colorizer=None)

        def _make_layout(bad_mode: bool):
            lyr = _FakeLayer("DLTB_clip.shp" if bad_mode else "城乡建设用地")
            fmap = types.SimpleNamespace(name="Map1", listLayers=lambda: [lyr], listTables=lambda: [])
            frame = types.SimpleNamespace(
                name="MF1",
                map=fmap,
                camera=types.SimpleNamespace(scale=450000.0),
                getDefinition=lambda _v: types.SimpleNamespace(grids=[]),
            )
            title_txt = types.SimpleNamespace(name="Title", text="研究区综合图", isOverflowing=False)
            sb_cim = _CIMScaleLine("Kilometers" if bad_mode else "km", 1.37 if bad_mode else 5.0, "" if bad_mode else {"uwkid": 9036})
            sb_el = types.SimpleNamespace(
                name="SB_Generic",  # Does NOT contain 'scale' -> tests CIMScaleLine class detection!
                elementPositionX=207.0,
                elementPositionY=32.0,
                elementWidth=48.0,
                elementHeight=6.0,
                getDefinition=lambda _v: sb_cim,
            )
            leg_item = types.SimpleNamespace(
                name=lyr.name,
                showLayerName=bad_mode,
                showLabels=not bad_mode,
            )
            leg_cim = types.SimpleNamespace(
                title="Legend" if bad_mode else "图例",
                showTitle=True,
                anchor="TopLeftCorner",
                items=[leg_item] + ([types.SimpleNamespace(name="山体阴影", showLayerName=True, showLabels=True)] if bad_mode else []),
            )
            leg_el = types.SimpleNamespace(
                name="MapLegend",
                elementPositionX=207.0,
                # In clean mode TopLeftCorner y=159, h=92 -> box y in [67..159] (NOT out of 210mm page!)
                # In bad mode y=35, h=10 -> box y in [25..35] overlaps scalebar [32..38]
                elementPositionY=35.0 if bad_mode else 159.0,
                elementWidth=44.0,
                elementHeight=10.0 if bad_mode else 92.0,
                getDefinition=lambda _v: leg_cim,
            )
            return types.SimpleNamespace(
                name="L1",
                pageWidth=297.0,
                pageHeight=210.0,
                pageUnits="MILLIMETER",
                listElements=lambda k: (
                    [frame] if k == "MAPFRAME_ELEMENT"
                    else [title_txt] if k == "TEXT_ELEMENT"
                    else [leg_el] if k == "LEGEND_ELEMENT"
                    else [sb_el] if k == "MAPSURROUND_ELEMENT"
                    else []
                ),
            )

        # Clean layout: CIMScaleLine detected as scale_bar, TopLeftCorner legend NOT flagged as out-of-bounds, 0 issues
        clean_pf = mod._collect_layout_preflight(_make_layout(bad_mode=False))
        self.assertEqual(len(clean_pf["scale_bars"]), 1)
        self.assertEqual(clean_pf["scale_bars"][0]["type"], "_CIMScaleLine")
        self.assertEqual(clean_pf["carto_issues"], [])

        # Bad layout: catches verbose unit, non-nice division, empty units, 'Legend', noise layer, tech name, stacked item, overlap
        bad_pf = mod._collect_layout_preflight(_make_layout(bad_mode=True))
        joined = "\n".join(bad_pf["carto_issues"])
        for needle in ("Kilometers", "非整齐数", "units 为空", "'Legend'", "山体阴影", "DLTB_clip.shp", "文字在上", "发生重叠"):
            self.assertIn(needle, joined, f"Missing expected carto issue {needle!r} in:\n{joined}")

    def test_vector_symbols_normalization_safe_gdb_and_fc_names(self):
        mod = _load_module("prop_vector_symbols", SCRIPTS_DIR / "symbology" / "vector_symbols.py")

        # Unsafe Pro install-dir / Blank.gdb paths are blocked
        for unsafe in (
            None,
            "",
            r"E:\arcgispro 3.7\Resources\ArcToolBox\Services\routingservices\data\Blank.gdb",
            r"C:\Program Files\ArcGIS\Pro\Resources\foo.gdb",
        ):
            self.assertTrue(mod.is_unsafe_default_gdb(unsafe), f"Failed to block unsafe gdb: {unsafe!r}")

        safe_gdb = Path(tempfile.gettempdir()) / "my_map_proj" / "work.gdb"
        self.assertFalse(mod.is_unsafe_default_gdb(safe_gdb))

        with tempfile.TemporaryDirectory() as tmp:
            aprx_p = Path(tmp) / "study.aprx"
            # Unsafe defaultGeodatabase falls back to project-local work.gdb
            resolved = mod.resolve_safe_work_gdb_path(
                aprx_p,
                aprx_default_gdb=r"E:\arcgispro 3.7\Resources\ArcToolBox\Services\routingservices\data\Blank.gdb",
            )
            self.assertEqual(resolved, aprx_p.parent.resolve() / "work.gdb")
            with self.assertRaises(ValueError):
                mod.resolve_safe_work_gdb_path(
                    aprx_p,
                    explicit_gdb=r"E:\arcgispro 3.7\Resources\ArcToolBox\Services\routingservices\data\Blank.gdb",
                )

        # Normalization of polygon / cased line / railway / point specs + invalid rejection
        poly = mod.normalize_layer_spec(
            {"name": "地质灾害", "kind": "polygon", "fill": "#C44536", "fill_alpha": 14, "stroke": "#8B2620", "stroke_width": 0.75}
        )
        self.assertEqual(poly["fill_rgb"], (0xC4, 0x45, 0x36))
        self.assertEqual(poly["fill_alpha"], 14.0)
        self.assertEqual(poly["label"], "地质灾害")

        road = mod.normalize_layer_spec(
            {"name": "高速公路", "kind": "line", "stroke": "#B84A39", "stroke_width": 1.6, "casing": "#FFFFFF", "casing_width": 1.2}
        )
        self.assertGreater(road["casing_width"], road["stroke_width"])

        pt = mod.normalize_layer_spec(
            {"name": "地面沉降中心", "kind": "point", "shape": "diamond", "fill": "#223344", "size": 6.0}
        )
        self.assertEqual(pt["shape"], "diamond")

        for bad_spec in (
            {"name": ""},
            {"name": "x", "kind": "raster"},
            {"name": "x", "fill": "badhex"},
            {"name": "x", "fill_alpha": 120},
            {"name": "x", "shape": "hexagon"},
            {"name": "x", "dash": "0,-2"},
        ):
            with self.assertRaises(ValueError):
                mod.normalize_layer_spec(bad_spec)

        # Chinese/special layer names produce distinct legal FileGDB names
        fc_a = mod.safe_gdb_fc_name("南水北调&引黄")
        fc_b = mod.safe_gdb_fc_name("推测大断裂")
        self.assertRegex(fc_a, r"^[A-Za-z_][A-Za-z0-9_]*$")
        self.assertNotEqual(fc_a, fc_b)

    def test_journal_presets_graticule_interval_and_scalebar_ratio_gate(self):
        rng = random.Random(SEED + 1004)
        bmod = _load_module("prop_editorial_layout_v2", SCRIPTS_DIR / "core" / "build_editorial_layout.py")
        emod = _load_module("prop_export_layout_ratio", SCRIPTS_DIR / "core" / "export_layout.py")

        # All 4 presets exist with valid in-page bounds covering both editorial & journal families
        self.assertEqual(
            set(bmod.LAYOUT_PRESETS.keys()),
            {"sidebar_a4_landscape", "a4_portrait", "journal_a4_landscape", "journal_bottom_legend"},
        )
        for pname, p in bmod.LAYOUT_PRESETS.items():
            pw, ph = float(p["page_w"]), float(p["page_h"])
            for key in ("map_box", "legend_box", "north_box"):
                x1, y1, x2, y2 = p[key]
                self.assertTrue(0 <= x1 < x2 <= pw and 0 <= y1 < y2 <= ph, f"Out-of-page {key} in {pname}")

        # Graticule interval fuzz across county to continental spans
        for _ in range(50):
            span = 10.0 ** rng.uniform(-1.5, 1.8)
            iv, mode = bmod.compute_nice_graticule_interval(span)
            self.assertGreater(iv, 0)
            self.assertIn(mode, ("dd", "dms"))
            self.assertEqual(mode, "dd" if iv >= 1.0 else "dms")
        for bad_span in (0.0, -1.0, math.nan, math.inf):
            with self.assertRaises(ValueError):
                bmod.compute_nice_graticule_interval(bad_span)

        # export_layout --strict-carto flags scalebars too short (<10%) or too long (>45%) vs map frame width
        class _CIMDoubleFillScaleBar:
            def __init__(self, bar_w):
                self.unitLabel = "km"
                self.division = 5.0
                self.units = {"uwkid": 9036}
                self.barWidth = bar_w
                self.anchor = "BottomLeftCorner"

        def _make_ratio_layout(bar_w):
            fmap = types.SimpleNamespace(name="M", listLayers=lambda: [], listTables=lambda: [])
            frame = types.SimpleNamespace(
                name="MF",
                map=fmap,
                elementWidth=200.0,
                camera=types.SimpleNamespace(scale=500000.0),
                getDefinition=lambda _v: types.SimpleNamespace(grids=[]),
            )
            sb = types.SimpleNamespace(
                name="SB",
                elementPositionX=24.0,
                elementPositionY=22.0,
                elementWidth=bar_w,
                elementHeight=6.0,
                getDefinition=lambda _v: _CIMDoubleFillScaleBar(bar_w),
            )
            return types.SimpleNamespace(
                name="L",
                pageWidth=297.0,
                pageHeight=205.0,
                pageUnits="MILLIMETER",
                listElements=lambda k: [frame] if k == "MAPFRAME_ELEMENT" else ([sb] if k == "MAPSURROUND_ELEMENT" else []),
            )

        ok_pf = emod._collect_layout_preflight(_make_ratio_layout(44.0))
        self.assertEqual(ok_pf["carto_issues"], [])
        self.assertAlmostEqual(ok_pf["scale_bars"][0]["frame_ratio"], 0.22, places=2)

        for bad_w in (12.0, 108.0):
            bad_pf = emod._collect_layout_preflight(_make_ratio_layout(bad_w))
            self.assertTrue(
                any("条长占主图框宽度" in msg for msg in bad_pf["carto_issues"]),
                f"Expected ratio issue for bar_w={bad_w}, got: {bad_pf['carto_issues']}",
            )

    def test_classify_raster_stretch_ticks_and_scientific_palettes(self):
        rng = random.Random(SEED + 1005)
        mod = _load_module("prop_classify_raster_v2", SCRIPTS_DIR / "symbology" / "classify_raster.py")

        for expected_pal in ("diverging_rdbu", "rdylbu_r", "risk_5class", "imhof_topo"):
            self.assertIn(expected_pal, mod.PALETTES)
            self.assertEqual(len(mod.sample_palette(expected_pal, 6)), 6)

        # Real-world ranges: DEM, LST, TVDI, and negative anomaly (must stay evenly spaced without lopsided top gap)
        for vmin, vmax, n_t in ((508.48, 1634.0, 6), (63.0, 1809.0, 6), (18.0, 36.0, 7), (0.0, 1.0, 5), (-4.5, 4.5, 5)):
            ticks = mod.compute_nice_stretch_ticks(vmin, vmax, n_ticks=n_t)
            self.assertGreaterEqual(len(ticks), 3)
            self.assertAlmostEqual(ticks[0][0], vmin, places=4)
            self.assertAlmostEqual(ticks[-1][0], vmax, places=4)
            gaps = [ticks[idx + 1][0] - ticks[idx][0] for idx in range(len(ticks) - 1)]
            self.assertTrue(all(g > 0 for g in gaps))
            # Top gap must never balloon to 3x the inner step
            if len(gaps) >= 3:
                inner_step = gaps[1]
                self.assertLessEqual(gaps[-1], inner_step * 1.6, f"Lopsided top gap for {(vmin, vmax)}: {ticks}")
            for _, lbl in ticks:
                self.assertNotRegex(lbl, r"\d+\.\d{4,}")

        self.assertEqual([lbl for _, lbl in mod.compute_nice_stretch_ticks(508.48, 1634.0, 6)], ["508", "750", "1000", "1250", "1500", "1634"])
        self.assertEqual([lbl for _, lbl in mod.compute_nice_stretch_ticks(63.0, 1809.0, 6)], ["63", "400", "800", "1200", "1600", "1809"])
        self.assertEqual([lbl for _, lbl in mod.compute_nice_stretch_ticks(0.0, 1.0, 5)], ["0", "0.25", "0.5", "0.75", "1"])

        # Manual ticks & error paths
        mticks = mod.compute_nice_stretch_ticks(18.0, 36.0, manual_ticks=[18, 24, 30, 36])
        self.assertEqual([lbl for _, lbl in mticks], ["18", "24", "30", "36"])
        with self.assertRaises(ValueError):
            mod.compute_nice_stretch_ticks(10.0, 10.0)
        with self.assertRaises(ValueError):
            mod.compute_nice_stretch_ticks(0.0, 10.0, manual_ticks=[0.0, 10.0])

        for _ in range(25):
            lo = rng.uniform(-50.0, 200.0)
            hi = lo + rng.uniform(0.5, 2500.0)
            ticks = mod.compute_nice_stretch_ticks(lo, hi, n_ticks=rng.randint(3, 8))
            self.assertGreaterEqual(len(ticks), 3)
            self.assertLess(ticks[0][0], ticks[-1][0])

    def test_clean_legend_preserves_renderer_label_and_protects_stretch_colorbar(self):
        mod = _load_module("prop_clean_legend_v2", SCRIPTS_DIR / "core" / "clean_legend.py")

        # Noise detection catches Blank.aprx 'Topographic' without false-positiving on Chinese DEM layers
        self.assertTrue(mod.is_noise_layer_name("Topographic"))
        self.assertTrue(mod.is_noise_layer_name("World Topographic Map"))
        self.assertFalse(mod.is_noise_layer_name("地形高程"))

        # resolve_simple_renderer_label respects vector_symbols.py custom labels unless rename_map overrides
        self.assertEqual(mod.resolve_simple_renderer_label("鼓楼区", "街道边界", None), "街道边界")
        self.assertEqual(mod.resolve_simple_renderer_label("鼓楼区", "街道边界", {"鼓楼区": "行政界线"}), "行政界线")
        self.assertEqual(mod.resolve_simple_renderer_label("road.shp", "road.shp", None), "road")
        self.assertEqual(mod.resolve_simple_renderer_label("water", "", None), "water")

        class CIMSimpleRenderer:
            def __init__(self, label):
                self.label = label

        class CIMRasterStretchColorizer:
            stretchType = "MinimumMaximum"

        class _FakeLyr:
            def __init__(self, name, *, renderer=None, colorizer=None):
                self.name = name
                self.visible = True
                self.isGroupLayer = False
                self._def = types.SimpleNamespace(renderer=renderer, colorizer=colorizer)

            def getDefinition(self, _v):
                return self._def

            def setDefinition(self, d):
                self._def = d

        lyr_vec = _FakeLyr("鼓楼区", renderer=CIMSimpleRenderer("街道边界"))
        lyr_rst = _FakeLyr("地表温度", colorizer=CIMRasterStretchColorizer())
        lyr_topo = _FakeLyr("Topographic", renderer=CIMSimpleRenderer("Topographic"))

        it_vec = types.SimpleNamespace(name="鼓楼区", showLayerName=True, showHeading=True, showLabels=False, patchWidth=12.0, patchHeight=6.0, scaleToPatch=True)
        it_rst = types.SimpleNamespace(name="地表温度", showLayerName=False, showHeading=True, showLabels=True, patchWidth=15.0, patchHeight=70.0, scaleToPatch=True)
        it_topo = types.SimpleNamespace(name="Topographic", showLayerName=True, showHeading=True, showLabels=False, patchWidth=12.0, patchHeight=6.0, scaleToPatch=True)

        class _FakeLeg:
            def __init__(self):
                self.name = "MapLegend"
                self.syncNewLayer = True
                self.syncLayerOrder = True
                self.syncLayerVisibility = True
                self.elementPositionX = 224.0
                self.elementPositionY = 174.0
                self.elementWidth = 58.0
                self.elementHeight = 90.0
                self.items = [types.SimpleNamespace(name="鼓楼区"), types.SimpleNamespace(name="地表温度"), types.SimpleNamespace(name="Topographic")]
                self._cim = types.SimpleNamespace(
                    autoAdd=True,
                    showTitle=True,
                    title="Legend",
                    graphicFrame=types.SimpleNamespace(backgroundSymbol=None, borderSymbol=None),
                    items=[it_vec, it_rst, it_topo],
                )

            def removeItem(self, it):
                self.items = [x for x in self.items if x.name != it.name]

            def moveItem(self, ref, tgt, pos):
                self.items = [x for x in self.items if x.name != tgt.name]
                idx = next(i for i, x in enumerate(self.items) if x.name == ref.name)
                self.items.insert(idx if pos == "BEFORE" else idx + 1, tgt)

            def getDefinition(self, _v):
                return self._cim

            def setDefinition(self, c):
                self._cim = c

        fleg = _FakeLeg()
        fmap = types.SimpleNamespace(listLayers=lambda: [lyr_vec, lyr_rst, lyr_topo])
        fmf = types.SimpleNamespace(name="MainMapFrame", map=fmap)
        flyt = types.SimpleNamespace(listElements=lambda k: [fleg] if k == "LEGEND_ELEMENT" else [])

        with mock.patch.object(mod, "arcpy", object()), \
             mock.patch.object(mod, "cim", object()), \
             mock.patch.object(mod, "_text_sym", return_value="T"), \
             mock.patch.object(mod, "_poly_ref", return_value="P"), \
             mock.patch.object(mod, "_line_ref", return_value="L"):
            res = mod.polish_legend_on_layout(None, flyt, fmf, order_layers=["地表温度", "鼓楼区"])

        # Custom renderer.label preserved without rename_map!
        self.assertEqual(lyr_vec._def.renderer.label, "街道边界")
        # Continuous raster patch forced to 0 so colorbar never vanishes!
        self.assertEqual(it_rst.patchWidth, 0.0)
        self.assertEqual(it_rst.patchHeight, 0.0)
        self.assertFalse(it_rst.scaleToPatch)
        self.assertTrue(it_rst.showLayerName)
        # All three sync flags disabled & Topographic removed & order enforced
        self.assertFalse(fleg.syncNewLayer)
        self.assertFalse(fleg.syncLayerOrder)
        self.assertFalse(fleg.syncLayerVisibility)
        self.assertEqual([x.name for x in fleg.items], ["地表温度", "鼓楼区"])
        self.assertEqual([x["mode"] for x in res["kept_items"]], ["stretch", "simple"])

    def test_vector_polygon_casing_scale_margin_and_north_arrow_guard(self):
        vmod = _load_module("prop_vector_symbols_v2", SCRIPTS_DIR / "symbology" / "vector_symbols.py")
        bmod = _load_module("prop_editorial_layout_v3", SCRIPTS_DIR / "core" / "build_editorial_layout.py")

        # Polygon dual-stroke casing (e.g. inset zoom box or boundary over imagery)
        poly_box = vmod.normalize_layer_spec(
            {
                "name": "局部放大框",
                "kind": "polygon",
                "stroke": "#FFE600",
                "stroke_width": 1.4,
                "casing": "#181A1C",
                "casing_width": 2.8,
                "casing_alpha": 90,
                "transparency": 15,
            }
        )
        self.assertEqual(poly_box["casing_rgb"], (0x18, 0x1A, 0x1C))
        self.assertEqual(poly_box["casing_width"], 2.8)
        self.assertEqual(poly_box["casing_alpha"], 90.0)
        self.assertEqual(poly_box["transparency"], 15.0)

        # Default margin_ratio=0.04 picks 1:80,000 for 11,513 m vertical Gulou extent in 157 mm frame (not 1:100,000)
        self.assertEqual(bmod.compute_nice_map_scale(7200.0, 11513.0, 196.0, 157.0), 80000)

        # North Arrow overlapping CIMCharacterMarker layers auto-separated
        class CIMCharacterMarker:
            def __init__(self, ox=0.0, oy=0.0):
                self.offsetX = ox
                self.offsetY = oy
                self.symbol = None

        cm1, cm2 = CIMCharacterMarker(0.0, 0.0), CIMCharacterMarker(0.0, 0.0)
        na_overlap = types.SimpleNamespace(
            pointSymbol=types.SimpleNamespace(symbol=types.SimpleNamespace(symbolLayers=[cm1, cm2]))
        )
        with mock.patch.object(bmod, "_recolor_black_cim", lambda *a, **k: None):
            self.assertTrue(bmod._fix_north_arrow_cim(na_overlap, (50, 58, 68)))
        self.assertEqual(cm1.offsetY, 14.0)
        self.assertEqual(cm2.offsetY, -8.0)

        # Single-layer north arrow untouched
        cm_single = CIMCharacterMarker(0.0, 0.0)
        na_ok = types.SimpleNamespace(
            pointSymbol=types.SimpleNamespace(symbol=types.SimpleNamespace(symbolLayers=[cm_single]))
        )
        with mock.patch.object(bmod, "_recolor_black_cim", lambda *a, **k: None):
            self.assertFalse(bmod._fix_north_arrow_cim(na_ok, (50, 58, 68)))
        self.assertEqual(cm_single.offsetY, 0.0)

    def test_export_layout_title_frame_overlap_and_stretch_preflight_gates(self):
        emod = _load_module("prop_export_layout_v3", SCRIPTS_DIR / "core" / "export_layout.py")

        class CIMRasterStretchColorizer:
            def __init__(self, stretch_type):
                self.stretchType = stretch_type

        class _FakeRasterLyr:
            def __init__(self, name, st):
                self.name = name
                self.isBroken = False
                self._def = types.SimpleNamespace(renderer=None, colorizer=CIMRasterStretchColorizer(st))

            def getDefinition(self, _v):
                return self._def

        def _build_scene(bad: bool):
            lyr = _FakeRasterLyr("地表温度", "MinMax" if bad else "MinimumMaximum")
            fmap = types.SimpleNamespace(name="M", listLayers=lambda: [lyr], listTables=lambda: [])
            frame = types.SimpleNamespace(
                name="MainMapFrame",
                map=fmap,
                elementPositionX=16.0,
                elementPositionY=17.0,
                elementWidth=196.0,
                elementHeight=157.0,
                camera=types.SimpleNamespace(scale=100000.0),
                getDefinition=lambda _v: types.SimpleNamespace(grids=[]),
            )
            title = types.SimpleNamespace(
                name="TitleText",
                text="地表温度分布图",
                isOverflowing=False,
                elementPositionX=114.0,
                # Bad: y=165 overlaps frame [17..174]; Good: y=193 above frame
                elementPositionY=165.0 if bad else 193.0,
                elementWidth=90.0,
                elementHeight=10.0,
                getDefinition=lambda _v: types.SimpleNamespace(anchor="TopMidPoint"),
            )
            leg_it = types.SimpleNamespace(
                name="地表温度",
                showLayerName=True,
                showLabels=True,
                patchWidth=15.0 if bad else 0.0,
                patchHeight=70.0 if bad else 0.0,
            )
            leg = types.SimpleNamespace(
                name="MapLegend",
                elementPositionX=224.0,
                elementPositionY=174.0,
                elementWidth=55.0,
                elementHeight=70.0,
                getDefinition=lambda _v: types.SimpleNamespace(
                    title="图例",
                    showTitle=True,
                    anchor="TopLeftCorner",
                    items=[leg_it],
                ),
            )
            return types.SimpleNamespace(
                name="L",
                pageWidth=297.0,
                pageHeight=205.0,
                pageUnits="MILLIMETER",
                listElements=lambda k: (
                    [frame] if k == "MAPFRAME_ELEMENT"
                    else [title] if k == "TEXT_ELEMENT"
                    else [leg] if k == "LEGEND_ELEMENT"
                    else []
                ),
            )

        ok_pf = emod._collect_layout_preflight(_build_scene(bad=False))
        self.assertEqual(ok_pf["carto_issues"], [])

        bad_pf = emod._collect_layout_preflight(_build_scene(bad=True))
        joined = "\n".join(bad_pf["carto_issues"])
        self.assertIn("拉伸类型无效", joined)
        self.assertIn("固定色块尺寸", joined)
        self.assertIn("标题元素压盖地图框", joined)

    def test_title_wrap_semantics_int_scalebar_preference_and_350k_scale(self):
        bmod = _load_module("prop_editorial_layout_v4", SCRIPTS_DIR / "core" / "build_editorial_layout.py")
        smod = _load_module("prop_setup_scalebar_v4", SCRIPTS_DIR / "core" / "setup_scalebar.py")

        # Never chop Chinese phrases like '居民点' in half
        self.assertEqual(
            bmod.wrap_title("研究区地形起伏与居民点—学校分布图", max_chars_per_line=10),
            "研究区地形起伏与\n居民点—学校分布图",
        )
        # 3.5 mantissa fills 300k..400k gap cleanly
        self.assertEqual(bmod.compute_nice_map_scale(59300.0, 42100.0, 196.0, 157.0), 350000)
        self.assertEqual(bmod.compute_nice_map_scale(59300.0, 42100.0, 179.0, 188.0, margin_ratio=0.025), 350000)

        # Clean integer division (2 km or 5 km) wins over decimal 2.5 km at 1:350,000 on 179 mm sidebar frame
        sb = smod.compute_nice_scalebar(179.0, 350000.0, divisions=4, unit="auto", label_lang="en")
        self.assertEqual(sb["division"], round(sb["division"]))
        self.assertIn(sb["division"], (2.0, 5.0))
        self.assertEqual(sb["unit"], "km")

    def test_prep_layers_xy_detection_extract_rules_and_unsafe_gdb_block(self):
        pmod = _load_module("prop_prep_layers", SCRIPTS_DIR / "core" / "prep_layers.py")

        self.assertEqual(pmod.detect_xy_fields(["OID", "Lon", "Lat", "Pop_all"]), ("Lon", "Lat"))
        self.assertEqual(pmod.detect_xy_fields(["id", "经度", "纬度"]), ("经度", "纬度"))
        self.assertEqual(pmod.detect_xy_fields(["a", "cx", "cy"], "cx", "cy"), ("cx", "cy"))
        with self.assertRaises(ValueError):
            pmod.detect_xy_fields(["id", "name"])
        with self.assertRaises(ValueError):
            pmod.detect_xy_fields(["x", "y"], "x", "x")

        rules = pmod.parse_extract_rules(
            ["roads_motorway:fclass IN ('motorway','trunk')", "roads_primary:fclass = 'primary'"]
        )
        self.assertEqual(len(rules), 2)
        self.assertEqual(rules[0][0], "roads_motorway")
        for bad_rules in (
            [],
            ["missing_colon"],
            ["123bad:a=1"],
            ["中文名:a=1"],
            ["ok:"],
            ["dup:a=1", "dup:b=2"],
        ):
            with self.assertRaises(ValueError):
                pmod.parse_extract_rules(bad_rules)

        with self.assertRaises(ValueError):
            pmod._ensure_gdb(Path(r"E:\arcgispro 3.7\Resources\ArcToolBox\Services\routingservices\data\Blank.gdb"))

    def test_clean_legend_balanced_columns_and_label_preservation(self):
        mod = _load_module("prop_clean_legend_v4", SCRIPTS_DIR / "core" / "clean_legend.py")

        # Clean integer ranges must NOT be rewritten; messy Pro multi-decimals must be rewritten
        for keep_lbl in ("≤ 5", "6–28", "29–109", "110–188", "> 188", "0–100", "0.1–0.5"):
            self.assertFalse(mod.needs_range_cleanup(keep_lbl), f"Should preserve clean label: {keep_lbl!r}")
        for bad_lbl in ("", "   ", "0.000000 - 123.456789", "1.0 - 5.0", "12.345"):
            self.assertTrue(mod.needs_range_cleanup(bad_lbl), f"Should clean messy label: {bad_lbl!r}")

        # Height-weighted 3-column partition: 1 choropleth (weight 6) + 5 simple items -> exact balanced [6, 2, 3] or [6, 3, 2]
        breaks, cols = mod.compute_balanced_column_breaks([6, 1, 1, 1, 1, 1], 3)
        self.assertIn(breaks, ({1, 3}, {1, 4}))
        self.assertEqual(set(cols), {1, 2, 3})
        self.assertEqual(cols[0], 1)
        # Verify real Pro 3.7 newColumn + manualColumn (1-based) are set & '6–28' preserved
        class CIMClassBreaksRenderer:
            def __init__(self):
                self.minimumBreak = 2.0
                self.breaks = [
                    types.SimpleNamespace(upperBound=5.0, label="≤ 5"),
                    types.SimpleNamespace(upperBound=28.0, label="6–28"),
                    types.SimpleNamespace(upperBound=109.0, label="29–109"),
                    types.SimpleNamespace(upperBound=188.0, label="110–188"),
                    types.SimpleNamespace(upperBound=560.0, label="> 188"),
                ]

        class CIMPointSymbol:
            def __init__(self, sz):
                self.symbolLayers = [types.SimpleNamespace(size=sz)]

        class CIMSimpleRenderer:
            def __init__(self, lbl, pt_size=None):
                self.label = lbl
                self.symbol = types.SimpleNamespace(symbol=CIMPointSymbol(pt_size)) if pt_size else None

        class _Lyr:
            def __init__(self, name, rend):
                self.name = name
                self.visible = True
                self.isGroupLayer = False
                self._d = types.SimpleNamespace(renderer=rend, colorizer=None)

            def getDefinition(self, _v):
                return self._d

            def setDefinition(self, d):
                self._d = d

        cb_lyr = _Lyr("地级市客运班次", CIMClassBreaksRenderer())
        lyrs = [cb_lyr, _Lyr("POI_Micro", CIMSimpleRenderer("微点设施", pt_size=2.4))] + [
            _Lyr(f"S{i}", CIMSimpleRenderer(f"要素{i}")) for i in range(4)
        ]
        cim_items = [
            types.SimpleNamespace(
                name=l.name, showLayerName=True, showHeading=True, showLabels=False,
                newColumn=False, manualColumn=1, scaleToPatch=False, keepTogetherOption="None",
            )
            for l in lyrs
        ]

        class _Leg:
            def __init__(self):
                self.name = "MapLegend"
                self.syncNewLayer = True
                self.syncLayerOrder = True
                self.syncLayerVisibility = True
                self.isOverflowing = False
                self.elementPositionX = 18.0
                self.elementPositionY = 53.0
                self.elementWidth = 261.0
                self.elementHeight = 45.0
                self.items = [types.SimpleNamespace(name=l.name) for l in lyrs]
                self._cim = types.SimpleNamespace(
                    autoAdd=True,
                    balanceColumns=True,
                    makeColumnsSameWidth=True,
                    horizontalItemGap=6.0,
                    showTitle=True,
                    title="图例",
                    graphicFrame=types.SimpleNamespace(backgroundSymbol=None, borderSymbol=None),
                    items=cim_items,
                )

            def removeItem(self, it):
                self.items = [x for x in self.items if x.name != it.name]

            def getDefinition(self, _v):
                return self._cim

            def setDefinition(self, c):
                self._cim = c

        leg = _Leg()
        fmf = types.SimpleNamespace(name="MF", map=types.SimpleNamespace(listLayers=lambda: lyrs))
        flyt = types.SimpleNamespace(listElements=lambda k: [leg] if k == "LEGEND_ELEMENT" else [])
        with mock.patch.object(mod, "arcpy", object()), \
             mock.patch.object(mod, "cim", object()), \
             mock.patch.object(mod, "_text_sym", return_value="T"), \
             mock.patch.object(mod, "_poly_ref", return_value="P"), \
             mock.patch.object(mod, "_line_ref", return_value="L"):
            res = mod.polish_legend_on_layout(None, flyt, fmf, columns=3, box_mm=(18.0, 8.0, 279.0, 53.0))

        self.assertEqual([b.label for b in cb_lyr._d.renderer.breaks], ["≤ 5", "6–28", "29–109", "110–188", "> 188"])
        self.assertEqual(leg._cim.fittingStrategy, "AdjustFrame")
        self.assertEqual(leg._cim.horizontalItemGap, 14.0)
        self.assertEqual(set(it["manualColumn"] for it in res["kept_items"]), {-1})
        self.assertEqual(sum(1 for it in res["kept_items"] if it["newColumn"]), 2)
        self.assertEqual(cim_items[0].patchWidth, 14.0)
        self.assertEqual(cim_items[0].patchHeight, 7.2)
        self.assertEqual(cim_items[0].keepTogetherOption, "All")
        self.assertTrue(cim_items[1].scaleToPatch)
        self.assertEqual(cim_items[1].patchWidth, 6.5)

    def test_export_layout_legend_overflow_and_broken_classbreaks_gates(self):
        emod = _load_module("prop_export_layout_v4", SCRIPTS_DIR / "core" / "export_layout.py")

        class CIMClassBreaksRenderer:
            def __init__(self, ntype, nfield="", empty_vei=False):
                self.normalizationType = ntype
                self.normalizationField = nfield
                self.valueExpressionInfo = types.SimpleNamespace(expression="") if empty_vei else None
                self.breaks = [types.SimpleNamespace(label="≤ 5")]

        class _Lyr:
            def __init__(self, ntype, nfield="", empty_vei=False):
                self.name = "地级市班次"
                self.isBroken = False
                self._d = types.SimpleNamespace(renderer=CIMClassBreaksRenderer(ntype, nfield, empty_vei), colorizer=None)

            def getDefinition(self, _v):
                return self._d

        def _scene(bad: bool):
            lyr = _Lyr("Field" if bad else "Nothing", "", empty_vei=bad)
            fmap = types.SimpleNamespace(name="M", listLayers=lambda: [lyr], listTables=lambda: [])
            frame = types.SimpleNamespace(
                name="MF", map=fmap, elementPositionX=18.0, elementPositionY=62.0, elementWidth=261.0, elementHeight=120.0,
                camera=types.SimpleNamespace(scale=3000000.0), getDefinition=lambda _v: types.SimpleNamespace(grids=[]),
            )
            leg = types.SimpleNamespace(
                name="MapLegend", isOverflowing=bad,
                elementPositionX=18.0, elementPositionY=53.0, elementWidth=261.0, elementHeight=45.0,
                getDefinition=lambda _v: types.SimpleNamespace(
                    title="图例", showTitle=True, anchor="TopLeftCorner",
                    items=[types.SimpleNamespace(name="地级市班次", showLayerName=True, showLabels=True)],
                ),
            )
            return types.SimpleNamespace(
                name="L", pageWidth=297.0, pageHeight=210.0, pageUnits="MILLIMETER",
                listElements=lambda k: [frame] if k == "MAPFRAME_ELEMENT" else ([leg] if k == "LEGEND_ELEMENT" else []),
            )

        ok = emod._collect_layout_preflight(_scene(bad=False))
        self.assertEqual(ok["carto_issues"], [])
        self.assertEqual(ok["overflow_legends"], [])

        bad = emod._collect_layout_preflight(_scene(bad=True))
        joined = "\n".join(bad["carto_issues"])
        self.assertEqual(bad["overflow_legends"], ["MapLegend"])
        self.assertIn("内容溢出边界框", joined)
        self.assertIn("归一化失效", joined)
        self.assertIn("valueExpressionInfo", joined)

    def test_parametric_layout_legend_pos_and_page_sizes(self):
        bmod = _load_module("prop_editorial_layout_v5", SCRIPTS_DIR / "core" / "build_editorial_layout.py")

        self.assertEqual(bmod.parse_page_size("16x9"), (338.67, 190.5))
        self.assertEqual(bmod.parse_page_size("a3_portrait"), (297.0, 420.0))
        self.assertEqual(bmod.parse_page_size("180x128"), (180.0, 128.0))
        for bad_sz in ("", "invalid", "50x50", "9999x100"):
            with self.assertRaises(ValueError):
                bmod.parse_page_size(bad_sz)

        for preset in ("journal_a4_landscape", "journal_bottom_legend", "sidebar_a4_landscape", "a4_portrait"):
            for psz in ("a4", "a3", "a3_portrait", "16x9", "180x128"):
                for lpos in ("right", "bottom"):
                    spec = bmod.build_layout_spec(preset, page_size=psz, legend_pos=lpos)
                    pw, ph = float(spec["page_w"]), float(spec["page_h"])
                    mb = spec["map_box"]
                    lb = spec["legend_box"]
                    nb = spec["north_box"]
                    for bx in (mb, lb, nb):
                        self.assertTrue(0 <= bx[0] < bx[2] <= pw + 0.5 and 0 <= bx[1] < bx[3] <= ph + 0.5, f"OOB {preset}/{psz}/{lpos}: {bx} vs {pw}x{ph}")
                    # Map frame and legend box must NEVER overlap
                    ox = min(mb[2], lb[2]) - max(mb[0], lb[0])
                    oy = min(mb[3], lb[3]) - max(mb[1], lb[1])
                    self.assertFalse(ox > 0.5 and oy > 0.5, f"Overlap map vs legend in {preset}/{psz}/{lpos}: {mb} vs {lb}")
                    if lpos == "right":
                        self.assertGreater(lb[0], mb[2], f"Expected legend strictly right of map in {preset}/{psz}")
                    else:
                        self.assertLess(lb[3], mb[1], f"Expected legend strictly below map in {preset}/{psz}")

    def test_classify_vector_and_prep_od_matrix_parsing(self):
        cmod = _load_module("prop_classify_vector", SCRIPTS_DIR / "symbology" / "classify_vector.py")
        pmod = _load_module("prop_prep_layers_v2", SCRIPTS_DIR / "core" / "prep_layers.py")

        cols = cmod.sample_vector_palette("blue_green_soft", 5)
        self.assertEqual(len(cols), 5)
        # Lowest tier visibly tinted (not near-white 255,255,255)
        self.assertLess(sum(cols[0]) / 3.0, 232.0)

        uppers = cmod.compute_vector_breaks([2, 3, 5, 10, 20, 28, 55, 80, 109, 130, 150, 188, 221, 560], 5, method="quantile")
        self.assertEqual(uppers[-1], 560.0)
        specs = cmod.build_vector_break_specs(2.0, [5.0, 28.0, 109.0, 188.0, 560.0], cols, integer_data=True)
        self.assertEqual([s["label"] for s in specs], ["≤ 5", "6–28", "29–109", "110–188", "> 188"])

        # OD matrix parsing skips trailing extra summary rows & deduplicates symmetric pairs
        matrix = [
            ["绝对量", "济南市", "青岛市", "淄博市"],
            ["济南市", "", "16200", "6100"],
            ["青岛市", "16200", "", "3480"],
            ["淄博市", "6100", "3480", ""],
            ["单独新闻数目", "999", "888", "777"],
            ["附表2", "1", "2", "3"],
        ]
        res = pmod.extract_od_matrix_edges(matrix, undirected=True)
        self.assertEqual(res["matched_matrix_rows"], 3)
        self.assertEqual(res["total_nonzero_edges"], 3)
        self.assertGreaterEqual(res["ignored_extra_rows"], 2)
        self.assertEqual(res["edges"][0], ("济南市", "青岛市", 16200.0))

        tiers = pmod.parse_od_tiers(["OD_core:4000", "OD_trunk:2000:4000", "OD_general:1500:2000"])
        self.assertEqual(tiers, [("OD_core", 4000.0, None), ("OD_trunk", 2000.0, 4000.0), ("OD_general", 1500.0, 2000.0)])
        with self.assertRaises(ValueError):
            pmod.parse_od_tiers(["bad:4000:2000"])

    def test_export_layout_opaque_raster_above_vector_and_text_infocard_overflow(self):
        emod = _load_module("prop_export_layout_v5", SCRIPTS_DIR / "core" / "export_layout.py")

        class _RasterLyr:
            def __init__(self, name, trans):
                self.name = name
                self.isBroken = False
                self.isGroupLayer = False
                self.visible = True
                self.isRasterLayer = True
                self.isFeatureLayer = False
                self.transparency = trans

        class _VecLyr:
            def __init__(self, name, shape_type):
                self.name = name
                self.isBroken = False
                self.isGroupLayer = False
                self.visible = True
                self.isRasterLayer = False
                self.isFeatureLayer = True
                self.shapeType = shape_type

            def getDefinition(self, _v):
                return types.SimpleNamespace(renderer=None, colorizer=None)

        def _make_layout(layers, meta_w, page_w=210.0):
            fmap = types.SimpleNamespace(name="M", listLayers=lambda: layers, listTables=lambda: [])
            frame = types.SimpleNamespace(
                name="MF", map=fmap, elementPositionX=12.0, elementPositionY=74.0, elementWidth=186.0, elementHeight=192.0,
                camera=types.SimpleNamespace(scale=300000.0), getDefinition=lambda _v: types.SimpleNamespace(grids=[]),
            )
            card = types.SimpleNamespace(
                name="InfoCard", elementPositionX=12.0, elementPositionY=11.0, elementWidth=186.0, elementHeight=57.0,
                getDefinition=lambda _v: types.SimpleNamespace(anchor="BottomLeftCorner"),
            )
            meta = types.SimpleNamespace(
                name="MetaText", text="比例尺 1:300,000 ｜ 地铁 401", isOverflowing=False,
                elementPositionX=136.0, elementPositionY=34.0, elementWidth=meta_w, elementHeight=8.0,
                getDefinition=lambda _v: types.SimpleNamespace(anchor="TopLeftCorner"),
            )

            def _list(kind):
                if kind == "MAPFRAME_ELEMENT":
                    return [frame]
                if kind == "TEXT_ELEMENT":
                    return [meta]
                if kind == "GRAPHIC_ELEMENT":
                    return [card]
                return []

            return types.SimpleNamespace(name="L", pageWidth=page_w, pageHeight=297.0, pageUnits="MILLIMETER", listElements=_list)

        # Bad: opaque KDE raster above point layer + MetaText sticks out past InfoCard (136+78=214 > 198 & > 210)
        bad_res = emod._collect_layout_preflight(
            _make_layout([_RasterLyr("餐饮核密度", 0.0), _VecLyr("轨道交通站点", "Point")], meta_w=78.0)
        )
        bad_txt = "\n".join(bad_res["carto_issues"])
        self.assertIn("不透明栅格层", bad_txt)
        self.assertIn("轨道交通站点", bad_txt)
        self.assertIn("文本越出信息卡片边界", bad_txt)
        self.assertIn("文本越出页面边界", bad_txt)

        # Good: vector above opaque raster (or semi-transparent raster) + wrapped MetaText inside InfoCard (136+54=190 < 198)
        good_res = emod._collect_layout_preflight(
            _make_layout([_VecLyr("轨道交通站点", "Point"), _RasterLyr("餐饮核密度", 0.0)], meta_w=54.0)
        )
        self.assertEqual(good_res["carto_issues"], [])

        semi_res = emod._collect_layout_preflight(
            _make_layout([_RasterLyr("半透明DEM", 25.0), _VecLyr("轨道交通站点", "Point")], meta_w=54.0)
        )
        self.assertEqual(semi_res["carto_issues"], [])

    def test_north_arrow_candidates_and_meta_text_wrapping(self):
        bmod = _load_module("prop_editorial_layout_v6", SCRIPTS_DIR / "core" / "build_editorial_layout.py")

        mb = (16.0, 17.0, 212.0, 174.0)
        cands_all = bmod.compute_north_arrow_candidates(mb)
        self.assertEqual([n for n, _ in cands_all], ["top_right", "top_left", "bottom_right", "bottom_left"])
        for _, bx in cands_all:
            self.assertTrue(mb[0] < bx[0] < bx[2] < mb[2] and mb[1] < bx[1] < bx[3] < mb[3])

        cands_sb = bmod.compute_north_arrow_candidates(mb, skip_corners=("bottom_left",))
        self.assertEqual([n for n, _ in cands_sb], ["top_right", "top_left", "bottom_right"])

        wrapped = bmod.wrap_meta_text(
            "比例尺 1:350,000 ｜ 坐标系 EPSG:4549 ｜ 学校 1305 ｜ 医疗 2457 ｜ 公园 509 ｜ 地铁 401",
            max_width_mm=58.0,
            font_size_pt=6.8,
        )
        lines = wrapped.splitlines()
        self.assertGreaterEqual(len(lines), 2)
        for ln in lines:
            vis = sum(1.0 if ord(ch) > 127 else 0.55 for ch in ln)
            self.assertLessEqual(vis, 24.5, f"Line still too wide for 58 mm InfoCard: {ln!r}")

        self.assertEqual(bmod.wrap_meta_text("比例尺 1:500,000", max_width_mm=60.0), "比例尺 1:500,000")

    def test_vector_palettes_lowest_tier_visible_contrast(self):
        cmod = _load_module("prop_classify_vector_v2", SCRIPTS_DIR / "symbology" / "classify_vector.py")
        for pal in ("blue_green_soft", "amber_soft", "terracotta", "blues", "viridis_soft"):
            cols = cmod.sample_vector_palette(pal, 5)
            self.assertEqual(len(cols), 5)
            lum = sum(cols[0]) / 3.0
            self.assertLess(lum, 232.0, f"Palette {pal} lowest tier too close to white paper: {cols[0]} (mean={lum:.1f})")

    def test_classify_raster_negative_ticks_and_unique_classes_spec(self):
        rmod = _load_module("prop_classify_raster_v3", SCRIPTS_DIR / "symbology" / "classify_raster.py")

        norm = rmod.normalize_cli_argv(["--ticks", "-8,-4,-2,0,2,4,8", "--vmin", "-10.5", "--breaks", "-5,0,5", "--palette", "rdylbu_r"])
        self.assertEqual(norm, ["--ticks=-8,-4,-2,0,2,4,8", "--vmin=-10.5", "--breaks=-5,0,5", "--palette", "rdylbu_r"])
        # Ensure normal flags aren't collapsed
        self.assertEqual(rmod.normalize_cli_argv(["--ticks", "--palette", "blues"]), ["--ticks", "--palette", "blues"])

        specs = rmod.parse_unique_classes_spec("10:林地:#2F7D4F,30:草地:#A6C96A,80:水体:#3B82C4")
        self.assertEqual([s["value"] for s in specs], ["10", "30", "80"])
        self.assertEqual([s["label"] for s in specs], ["林地", "草地", "水体"])
        self.assertEqual(specs[0]["rgb"], [47, 125, 79])

        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "wc.json"
            jp.write_text(json.dumps({"10": ["林地", "#2F7D4F"], "50": {"label": "建设用地", "color": "#D98B8B"}}, ensure_ascii=False), encoding="utf-8")
            j_specs = rmod.parse_unique_classes_spec("", jp)
            self.assertEqual(len(j_specs), 2)
            self.assertEqual(j_specs[1]["label"], "建设用地")

        with self.assertRaises(ValueError):
            rmod.parse_unique_classes_spec("10:林地:BADHEX")

    def test_journal_a4_iso_height_sidebar_meta_clearance_and_safe_title_wrap(self):
        bmod = _load_module("prop_editorial_layout_v7", SCRIPTS_DIR / "core" / "build_editorial_layout.py")

        # ISO A4 landscape is strictly 297 x 210 mm
        ja4 = bmod.LAYOUT_PRESETS["journal_a4_landscape"]
        self.assertEqual((ja4["page_w"], ja4["page_h"]), (297.0, 210.0))

        # Sidebar MetaText has >= 17 mm clearance above InfoCard bottom for 3-4 wrapped lines
        sb = bmod.LAYOUT_PRESETS["sidebar_a4_landscape"]
        self.assertGreaterEqual(sb["meta_xy"][1] - sb["card_box"][1], 17.0)

        # wrap_title must NEVER break inside parentheses or between number and unit
        w1 = bmod.wrap_title("地表覆盖格局（10 m）与洪涝受淹暴露分布", max_chars_per_line=10)
        self.assertIn("（10 m）", w1)
        self.assertNotIn("（10\n", w1)
        w2 = bmod.wrap_title("轨道交通站点 500 m 与 1000 m 服务覆盖格局", max_chars_per_line=10)
        self.assertNotIn("500\nm", w2)
        self.assertNotIn("1000\nm", w2)

    def test_strip_default_pro_basemaps_preserves_user_basemaps(self):
        bmod = _load_module("prop_editorial_layout_v8", SCRIPTS_DIR / "core" / "build_editorial_layout.py")

        class _FakeMap:
            def __init__(self, layers):
                self._layers = list(layers)

            def listLayers(self):
                return list(self._layers)

            def removeLayer(self, lyr):
                self._layers.remove(lyr)

        def _lyr(name, basemap=False):
            return types.SimpleNamespace(name=name, isBasemapLayer=basemap, isGroupLayer=False)

        m = _FakeMap([_lyr("研究区边界"), _lyr("Topographic", True), _lyr("World Imagery (Wayback)", True)])
        removed = bmod._strip_default_pro_basemaps(m)
        self.assertEqual(removed, ["Topographic"])
        self.assertEqual([l.name for l in m.listLayers()], ["研究区边界", "World Imagery (Wayback)"])


if __name__ == "__main__":
    unittest.main()
