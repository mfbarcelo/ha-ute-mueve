"""Static HACS, Hassfest, translation, brand, and privacy checks for ha-ute-mueve."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMP_DIR = ROOT / "custom_components" / "ute_mueve"


def _flatten_keys(obj: dict, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for k, v in obj.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            keys.update(_flatten_keys(v, path))
        else:
            keys.add(path)
    return keys


class TestPackageValidation(unittest.TestCase):
    def test_all_python_files_parse_and_no_prod_asserts(self) -> None:
        comp_files = list(COMP_DIR.rglob("*.py"))
        test_files = list((ROOT / "tests").rglob("*.py"))
        script_files = list((ROOT / "scripts").rglob("*.py"))
        self.assertGreaterEqual(len(comp_files), 10)

        for path in comp_files + test_files + script_files:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            if path in comp_files:
                for node in ast.walk(tree):
                    self.assertNotIsInstance(
                        node,
                        ast.Assert,
                        f"Production file {path.name} must not contain 'assert'",
                    )

    def test_manifest_hassfest_order_and_hacs_json(self) -> None:
        manifest_text = (COMP_DIR / "manifest.json").read_text(encoding="utf-8")
        manifest = json.loads(manifest_text)
        keys = list(manifest.keys())
        self.assertEqual(keys[:2], ["domain", "name"])
        self.assertEqual(keys[2:], sorted(keys[2:]), "manifest.json keys after name must be alphabetical")
        self.assertEqual(manifest["domain"], "ute_mueve")
        self.assertTrue(manifest["config_flow"])
        self.assertEqual(manifest["iot_class"], "cloud_polling")
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+$")

        hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
        self.assertEqual(hacs["name"], "UTE Mueve")
        self.assertEqual(hacs["country"], "UY")
        self.assertNotIn("render_readme", hacs)

    def test_translations_and_icons_complete_and_matching(self) -> None:
        strings = json.loads((COMP_DIR / "strings.json").read_text(encoding="utf-8"))
        en = json.loads((COMP_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
        es = json.loads((COMP_DIR / "translations" / "es.json").read_text(encoding="utf-8"))
        icons = json.loads((COMP_DIR / "icons.json").read_text(encoding="utf-8"))

        keys_strings = _flatten_keys(strings)
        self.assertEqual(keys_strings, _flatten_keys(en))
        self.assertEqual(keys_strings, _flatten_keys(es))

        # Hassfest rejects placeholders wrapped in single quotes like '{entry_id}'
        for name, raw in (
            ("strings.json", (COMP_DIR / "strings.json").read_text(encoding="utf-8")),
            ("en.json", (COMP_DIR / "translations" / "en.json").read_text(encoding="utf-8")),
            ("es.json", (COMP_DIR / "translations" / "es.json").read_text(encoding="utf-8")),
        ):
            self.assertIsNone(
                re.search(r"'\{\w+\}'", raw),
                f"Single-quoted placeholder found in {name}",
            )

        sensor_src = (COMP_DIR / "sensor.py").read_text(encoding="utf-8")
        bs_src = (COMP_DIR / "binary_sensor.py").read_text(encoding="utf-8")
        svc_src = (COMP_DIR / "services.py").read_text(encoding="utf-8")
        coord_src = (COMP_DIR / "coordinator.py").read_text(encoding="utf-8")

        for key in re.findall(r'translation_key\s*=\s*"([^"]+)"', sensor_src):
            self.assertIn(key, strings["entity"]["sensor"], f"Missing sensor translation: {key}")
            self.assertIn(key, icons["entity"]["sensor"], f"Missing sensor icon: {key}")
        for key in re.findall(r'translation_key\s*=\s*"([^"]+)"', bs_src):
            self.assertIn(key, strings["entity"]["binary_sensor"], f"Missing binary_sensor translation: {key}")
            self.assertIn(key, icons["entity"]["binary_sensor"], f"Missing binary_sensor icon: {key}")
        for src in (svc_src, coord_src):
            for key in re.findall(r'translation_key\s*=\s*"([^"]+)"', src):
                self.assertIn(key, strings["exceptions"], f"Missing exception translation: {key}")

    def test_services_yaml_uses_translations_only(self) -> None:
        svc = yaml.safe_load((COMP_DIR / "services.yaml").read_text(encoding="utf-8"))
        self.assertEqual(set(svc.keys()), {"get_energy_summary", "find_nearest_station"})
        for svc_name, svc_cfg in svc.items():
            self.assertNotIn("name", svc_cfg, f"Move name of {svc_name} to strings.json")
            self.assertNotIn("description", svc_cfg, f"Move description of {svc_name} to strings.json")
            for field_name, field_cfg in (svc_cfg.get("fields") or {}).items():
                self.assertNotIn("name", field_cfg, f"Move name of {svc_name}.{field_name} to strings.json")
                self.assertNotIn("description", field_cfg, f"Move description of {svc_name}.{field_name} to strings.json")

    def test_brand_assets_present_without_square_logo_duplicates(self) -> None:
        brand = COMP_DIR / "brand"
        self.assertTrue((brand / "icon.png").is_file())
        self.assertTrue((brand / "icon@2x.png").is_file())
        self.assertFalse((brand / "logo.png").exists())
        self.assertFalse((brand / "logo@2x.png").exists())

    def test_no_private_ips_or_local_urls_in_repository(self) -> None:
        forbidden_patterns = [
            r"192\.168\.\d+\.\d+",
            r"nabu\.casa",
            r"YOUR_GITHUB_USER",
        ]
        for path in ROOT.rglob("*"):
            if path.is_dir() or "__pycache__" in path.parts or ".git" in path.parts:
                continue
            if path.name == "test_package_validation.py":
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for pat in forbidden_patterns:
                self.assertIsNone(
                    re.search(pat, content, flags=re.IGNORECASE),
                    f"Forbidden pattern {pat!r} found in {path}",
                )


if __name__ == "__main__":
    unittest.main()
