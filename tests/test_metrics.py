import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sa_totals_bridge.api import build_points_response, build_totals_response
from sa_totals_bridge.metrics import counters
from sa_totals_bridge.store import StateStore


class CounterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "bridge.sqlite3"
        self.store = StateStore(self.db)
        self.start = datetime(2026, 12, 10, 12, tzinfo=ZoneInfo("America/Argentina/Cordoba"))

    def sample(self, when, value, reset="monthly"):
        self.store.record_counters(when, dict.fromkeys(("grid", "load", "solar_pv"), value), reset, 60)

    def points(self, period="daily"):
        return build_points_response(self.store.snapshot(), period, {})[0]["points"]

    def test_cutover_and_restart_preserve_snapshot(self):
        self.store.update_service(gateway_timezone=self.start.tzinfo.key)
        day = int(self.start.replace(hour=0).timestamp())
        self.store.update_period("daily", raw_data=[[day-86400, day], [9500, 1000], [0, 250], [4500, 1500]])
        with sqlite3.connect(self.db) as conn:
            original = conn.execute("select json from snapshots").fetchone()
        previous = self.points()[0]
        self.sample(self.start, 154.19)
        self.assertEqual(self.points()[1]["grid_kwh"], 0.25)
        self.sample(self.start + timedelta(seconds=10), 154.42)
        self.store = StateStore(self.db)
        self.sample(self.start + timedelta(seconds=20), 154.42)
        self.assertEqual(self.points()[0], previous)
        self.assertEqual(self.points()[1]["grid_kwh"], 0.48)
        self.assertEqual(self.points()[1]["grid_wh"], 480)
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(original, conn.execute("select json from snapshots").fetchone())

    def test_monthly_reset_includes_new_value_even_if_larger(self):
        midnight = self.start.replace(day=1, hour=0)
        self.sample(midnight - timedelta(seconds=5), 0.01)
        self.sample(midnight + timedelta(seconds=5), 0.02)
        self.assertEqual(self.points()[-1]["grid_kwh"], 0.02)
        self.assertFalse(self.points()[-1]["partial"])
        self.assertTrue(self.points()[0]["partial"])

    def test_missing_days_are_absent_and_gap_is_not_billed_to_today(self):
        self.sample(self.start, 10)
        self.sample(self.start + timedelta(days=2), 100)
        self.sample(self.start + timedelta(days=2, seconds=10), 101)
        points = self.points()
        self.assertEqual([p["grid_kwh"] for p in points], [0, 1])
        self.assertTrue(all(p["partial"] for p in points))
        self.assertEqual(self.points("monthly")[0]["grid_kwh"], 1)

    def test_adjacent_samples_spanning_midnight_conserve_energy(self):
        midnight = self.start.replace(hour=0)
        self.sample(midnight - timedelta(seconds=5), 7)
        self.sample(midnight + timedelta(seconds=5), 7.02)
        self.assertEqual([p["load_kwh"] for p in self.points()], [0.01, 0.01])
        self.assertEqual(self.points("monthly")[0]["load_kwh"], 0.02)
        rows = build_totals_response(self.store.snapshot(), "monthly")["rows"]
        self.assertEqual(rows[0]["grid_used_kwh"], 0.02)
        self.assertIsNone(rows[0]["battery_charged_kwh"])

    def test_reject_invalid_counters(self):
        metrics = [{"topic": "total/" + topic, "value": 0, "unit": "kWh"}
                   for topic in ("grid_energy_in", "load_energy", "pv_energy")]
        self.assertEqual(counters(metrics)["grid"], 0)
        for bad in (metrics[:2], metrics + [metrics[0]], [None],
                    [dict(m, unit="W") for m in metrics], [dict(m, value=float("nan")) for m in metrics]):
            with self.subTest(bad=json.dumps(bad)), self.assertRaises(ValueError):
                counters(bad)
