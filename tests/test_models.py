"""Unit tests for UTE Mueve data models and helpers."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODELS_PATH = ROOT / "custom_components" / "ute_mueve" / "models.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


models = _load_module("ute_mueve_models_test", MODELS_PATH)


class TestModels(unittest.TestCase):
    def test_ci_validation_normalization_and_hash(self) -> None:
        self.assertTrue(models.is_valid_uruguayan_ci("1.234.567-2"))
        self.assertTrue(models.is_valid_uruguayan_ci("12345672"))
        self.assertEqual(models.normalize_ci("1.234.567-2"), "12345672")
        self.assertFalse(models.is_valid_uruguayan_ci("12345678"))
        self.assertFalse(models.is_valid_uruguayan_ci("12345"))
        self.assertFalse(models.is_valid_uruguayan_ci("abc"))
        h1 = models.hash_ci("1.234.567-2")
        h2 = models.hash_ci("12345672")
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 24)
        self.assertNotIn("12345672", h1)

    def test_mask_ci(self) -> None:
        self.assertEqual(models.mask_ci("12345672"), "****5672")
        self.assertEqual(models.mask_ci("1234"), "****")

    def test_haversine_meters(self) -> None:
        self.assertAlmostEqual(
            models.haversine_meters(-34.885144, -56.195179, -34.885144, -56.195179),
            0.0,
            places=3,
        )
        d = models.haversine_meters(-34.885, -56.195, -34.886, -56.195)
        self.assertGreater(d, 100.0)
        self.assertLess(d, 120.0)

    def test_energy_summary_properties_and_clamping(self) -> None:
        summary = models.UteMueveEnergySummary(
            start_date="2026-01-01",
            end_date="2026-12-14",
            has_data=True,
            wh=20560.0,
            renewable_wh=15420.0,
            cost_uyu=373.66,
        )
        self.assertEqual(summary.kwh, 20.56)
        self.assertEqual(summary.renewable_kwh, 15.42)
        self.assertEqual(summary.renewable_pct, 75.0)

        neg = models.UteMueveEnergySummary(
            start_date="2026-01-01",
            end_date="2026-01-02",
            has_data=True,
            wh=1000.0,
            renewable_wh=-50.0,
            cost_uyu=-10.0,
        )
        self.assertEqual(neg.renewable_pct, 0.0)
        self.assertEqual(neg.renewable_kwh, 0.0)
        self.assertEqual(neg.to_service_dict(["AC00001"])["cost_uyu"], 0.0)

    def test_energy_summary_zero_returns_none_pct(self) -> None:
        empty = models.UteMueveEnergySummary(
            start_date="2026-12-01",
            end_date="2026-12-14",
            has_data=False,
        )
        self.assertEqual(empty.kwh, 0.0)
        self.assertIsNone(empty.renewable_pct)

    def test_remote_charge_allowlist_strips_pii(self) -> None:
        rc = models.UteMueveRemoteCharge.from_raw(
            {
                "transactionId": "TX-123",
                "stationId": 42,
                "connectorId": 1,
                "status": "Charging",
                "startTime": "2026-12-14T10:00:00",
                "energyKwh": 12.3456,
                "cost": 220.5,
                # Sensitive fields that must NEVER be exposed
                "docNumber": "12345672",
                "email": "user@example.com",
                "cardNumber": "AC99999",
                "firstName": "Test",
            }
        )
        attrs = rc.to_safe_attributes()
        self.assertEqual(attrs["transaction_id"], "TX-123")
        self.assertEqual(attrs["energy_kwh"], 12.346)
        self.assertEqual(attrs["cost"], 220.5)
        for forbidden in ("docNumber", "email", "cardNumber", "firstName"):
            self.assertNotIn(forbidden, attrs)

    def test_card_display_name(self) -> None:
        c1 = models.UteMueveCard(card_id="AC00001", alias="Auto Familiar")
        self.assertEqual(c1.display_name, "Auto Familiar (AC00001)")
        self.assertIsNone(c1.status)
        c2 = models.UteMueveCard(card_id="AC00002", alias="")
        self.assertEqual(c2.display_name, "AC00002")


if __name__ == "__main__":
    unittest.main()
