"""Regression checks for the date and provenance boundaries of the demo bundle."""

import csv
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from build_bundle import (Capture, TARGET_DATE, build, forecast_rows, forecast_section,
                          wait_section, write_bundle)
from fetch_forecast import day_selector, unpack_response


def save(root, path, value):
    path = root / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def capture(rows, when="2026-12-22T21:32:00+00:00"):
    return {"collected_at_utc": when, "rows": rows}


class TestPresentation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_freeze_target_and_do_not_convert_missing_to_zero(self):
        yesterday = {"adate": "20261222", "atime": "05_06", "t2dg1": "22"}
        today = {"adate": "20261223", "atime": "05_06", "t2dg1": "0", "t2dg2": ""}
        subtotal = {"adate": "20261223", "atime": "SUM", "t2dg1": "999", "t2dg2": "999"}
        save(self.root, "data/raw/icn_forecast/20261222/old.json", capture([yesterday]))
        self.assertEqual(forecast_section(self.root, TARGET_DATE, None)["state"], "missing")
        explicit = save(self.root, "manual.json", capture([today, subtotal]))
        result = forecast_section(self.root, TARGET_DATE, explicit)
        self.assertEqual(result["state"], "partial")
        self.assertEqual(result["hours"][5], {"hour_kst": "05:00", "DG1": 0, "DG2": None})
        with self.assertRaises(ValueError):
            forecast_section(self.root, date(2026, 12, 25), explicit)

    def test_full_forecast_and_conflicting_duplicate(self):
        rows = [{"adate": 20261223, "atime": f"{h:02d}_{h+1:02d}",
                 "t2dg1": h, "t2dg2": h * 2} for h in range(24)]
        explicit = save(self.root, "forecast.json", capture(rows))
        self.assertEqual(forecast_section(self.root, TARGET_DATE, explicit)["state"], "ready")
        with self.assertRaisesRegex(ValueError, "중복 충돌"):
            forecast_rows(Capture("fixture", datetime.now(timezone.utc),
                                  rows + [{**rows[0], "t2dg1": 2}]), TARGET_DATE)

    def test_wait_preserves_fractional_minutes_and_deduplicates_updates(self):
        a = {"gateId": "DG1_A", "occurtime": "20261223053000", "waitTime": "9", "waitLength": "12"}
        b = {"gateId": "DG2_B", "occurtime": "20261223053000", "waitTime": "21", "waitLength": "44"}
        save(self.root, "data/raw/icn_t2_queue/20261223/one.json", capture([a, b], "2026-12-22T20:31:00Z"))
        save(self.root, "data/raw/icn_t2_queue/20261223/two.json", capture([
            {**a, "waitTime": "10.5"}, {**b, "waitTime": "0"},
            {**a, "gateId": "DG1_B", "waitTime": None}, {**a, "occurtime": "20261222053000"},
        ], "2026-12-22T20:32:00Z"))
        result = wait_section(self.root, TARGET_DATE)
        self.assertEqual(result["state"], "observed")
        self.assertEqual([r["wait_min"] for r in result["snapshot"]["gates"]], [10.5, 21])
        self.assertEqual(result["coverage"][5]["DG1"], 1)
        self.assertEqual(result["coverage"][5]["DG2"], 1)

    def test_fallback_aged_wait_and_flight_fields(self):
        save(self.root, "data/mart/wait.json", {"latest": {"t": "2026-12-21T10:50",
             "gates": [{"gate": "DG2_B", "W": 34, "L": 468}]}})
        a = {"flightId": "KE701", "airline": "대한항공", "airportCode": "NRT", "terminalId": "P03",
             "codeshare": "Master", "scheduleDatetime": "202612230900", "estimatedDatetime": "202612230900"}
        b = {**a, "flightId": "KE703", "scheduleDatetime": "202612230955", "estimatedDatetime": "202612231020"}
        save(self.root, "data/raw/icn_flights/20261221/day_20261223.json",
             capture([{**a, "codeshare": "Slave", "terminalId": "P01"}, a, b]))
        result = build(self.root, TARGET_DATE, None)
        self.assertEqual(result["wait"]["state"], "archived")
        self.assertEqual(result["wait"]["snapshot"]["observed_at_kst"], "2026-12-21T10:50:00+09:00")
        first, second = result["flights"]["candidates"]
        self.assertIsNone(first["changed_kst"])
        self.assertIsNone(first["gate"])
        self.assertEqual(second["changed_kst"], "2026-12-23T10:20:00+09:00")
        write_bundle(self.root / "out", result)
        with (self.root / "out/wait.csv").open(encoding="utf-8-sig", newline="") as handle:
            self.assertEqual(next(csv.DictReader(handle))["state"], "archived")

    def test_forecast_request_window_and_response_checks(self):
        self.assertEqual(day_selector(date(2026, 12, 22), TARGET_DATE), "1")
        self.assertEqual(day_selector(TARGET_DATE, TARGET_DATE), "0")
        with self.assertRaises(ValueError):
            day_selector(date(2026, 12, 21), TARGET_DATE)
        with self.assertRaises(ValueError):
            unpack_response({"response": {"header": {"resultCode": "20"}}})
        row = {"adate": "20261223", "atime": "06_07", "t2dg1": 0, "t2dg2": 3, "extra": "not exported"}
        response = {"response": {"header": {"resultCode": "00"},
                    "body": {"totalCount": 1, "items": {"item": row}}}}
        self.assertEqual(unpack_response(response), [{k: row[k] for k in ("adate", "atime", "t2dg1", "t2dg2")}])


if __name__ == "__main__":
    unittest.main()
