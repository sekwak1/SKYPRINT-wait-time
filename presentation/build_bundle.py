"""Build a standalone presentation bundle from SKYPRINT's local collector files."""

import argparse
import csv
import json
import math
import re
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))
TARGET_DATE = date(2026, 12, 23)
FLIGHTS = ("KE701", "KE703")
ZONES = ("DG1", "DG2")
GATE = re.compile(r"DG[12]_[A-D]")
FORECAST_SOURCE = "https://www.data.go.kr/data/15095066/openapi.do"
FLIGHT_SOURCE = "https://www.data.go.kr/data/15140153/openapi.do"


@dataclass(frozen=True)
class Capture:
    path: str
    collected: datetime
    rows: list

    def source(self):
        return {"path": self.path, "collected_at_utc": self.collected.isoformat()}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_capture(path, label):
    data = read_json(path)
    timestamp = datetime.fromisoformat(data["collected_at_utc"])
    if timestamp.utcoffset() is None or not isinstance(data["rows"], list):
        raise ValueError(f"잘못된 수집 파일: {label}")
    return Capture(label, timestamp.astimezone(timezone.utc), data["rows"])


def captures(root, pattern):
    found = [load_capture(path, path.relative_to(root).as_posix())
             for path in sorted(root.glob(pattern))]
    return sorted(found, key=lambda capture: (capture.collected, capture.path))


def count(value):
    """Keep true zero and treat blank, invalid and fractional counts as missing."""
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return int(value) if value >= 0 and value.is_integer() else None


def minutes(value):
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def forecast_rows(capture, target):
    slots = {}
    target_key = target.strftime("%Y%m%d")
    for row in capture.rows:
        if str(row.get("adate")) != target_key:
            continue
        slot = re.fullmatch(r"([01][0-9]|2[0-3])_([01][0-9]|2[0-4])", str(row.get("atime")))
        if not slot:
            continue  # The API can include a daily total in addition to the hourly rows.
        start, end = map(int, slot.groups())
        if end not in (start + 1, (start + 1) % 24):
            continue
        values = tuple(count(row.get(f"t2dg{n}")) for n in (1, 2))
        if start in slots and slots[start] != values:
            raise ValueError(f"예고 시간대 중복 충돌: {target} {start:02d}:00 ({capture.path})")
        slots[start] = values
    return slots


def forecast_section(source, target, explicit):
    if explicit:
        inputs = [load_capture(explicit, explicit.name)]
    else:
        inputs = captures(source, "data/raw/icn_forecast/*/*.json")
    for capture in reversed(inputs):
        slots = forecast_rows(capture, target)
        if slots:
            rows = [{"hour_kst": f"{hour:02d}:00", **dict(zip(ZONES, slots.get(hour, (None, None))))}
                    for hour in range(24)]
            complete = sum(all(row[zone] is not None for zone in ZONES) for row in rows)
            return {
                "state": "ready" if complete == 24 else "partial",
                "kind": "official_forecast", "target_date_kst": target.isoformat(),
                "unit": "people_per_hour", "complete_hours": complete,
                "source_url": FORECAST_SOURCE, "source": capture.source(), "hours": rows,
            }
    if explicit:
        raise ValueError(f"{explicit.name}에 {target} 대상 시간별 예고가 없습니다.")
    return {"state": "missing", "kind": "official_forecast", "target_date_kst": target.isoformat(),
            "unit": "people_per_hour", "source_url": FORECAST_SOURCE, "source": None,
            "complete_hours": 0, "hours": []}


def parse_kst(raw, fmt):
    try:
        return datetime.strptime(str(raw), fmt).replace(tzinfo=KST)
    except ValueError:
        return None


def window_rows(source, days):
    by_key = {}
    for day in days:
        pattern = f"data/raw/icn_t2_queue/{day:%Y%m%d}/*.json"
        for capture in captures(source, pattern):
            for row in capture.rows:
                gate = str(row.get("gateId") or "")
                moment = parse_kst(row.get("occurtime"), "%Y%m%d%H%M%S")
                wait = minutes(row.get("waitTime"))
                people = count(row.get("waitLength"))
                if (not GATE.fullmatch(gate) or moment is None or moment.date() != day
                        or not time(5) <= moment.time() < time(7)
                        or wait is None or people is None):
                    continue
                by_key[moment, gate] = {
                    "observed_at_kst": moment.isoformat(), "gate_id": gate,
                    "zone": gate[:3], "wait_min": wait, "people": people,
                    "source": capture.source(),
                }
    return [by_key[key] for key in sorted(by_key)]


def coverage(rows, days):
    buckets = {}
    for row in rows:
        t = datetime.fromisoformat(row["observed_at_kst"])
        half = t.replace(minute=t.minute // 30 * 30, second=0)
        buckets.setdefault((half, row["zone"]), set()).add(t)
    result = []
    for day in days:
        for offset in range(4):
            t = datetime.combine(day, time(5), tzinfo=KST) + timedelta(minutes=30 * offset)
            result.append({
                "start_kst": t.isoformat(),
                **{zone: len(buckets.get((t, zone), ())) for zone in ZONES},
            })
    return result


def archived_wait(source, target):
    path = source / "data/mart/wait.json"
    if not path.is_file():
        return []
    latest = read_json(path).get("latest", {})
    t = parse_kst(latest.get("t"), "%Y-%m-%dT%H:%M")
    if not t or t.date() > target:
        return []
    rows = []
    for row in latest.get("gates", []):
        gate = str(row.get("gate") or "")
        wait, people = minutes(row.get("W")), count(row.get("L"))
        if GATE.fullmatch(gate) and wait is not None and people is not None:
            rows.append({
                "observed_at_kst": t.isoformat(), "gate_id": gate,
                "zone": gate[:3], "wait_min": wait, "people": people,
                "source": {"path": "data/mart/wait.json", "collected_at_utc": None},
            })
    return sorted(rows, key=lambda row: row["gate_id"])


def wait_section(source, target):
    days = (target - timedelta(days=1), target)
    rows = window_rows(source, days)
    if rows:
        timestamp = rows[-1]["observed_at_kst"]
        latest = [row for row in rows if row["observed_at_kst"] == timestamp]
        state = "observed" if timestamp[:10] == target.isoformat() else "archived"
    else:
        latest = archived_wait(source, target)
        state = "archived" if latest else "missing"
    return {
        "state": state, "kind": "api_observation", "terminal": "T2",
        "window_kst": {"dates": [day.isoformat() for day in days], "from": "05:00", "until_exclusive": "07:00"},
        "coverage": coverage(rows, days),
        "snapshot": {"observed_at_kst": latest[0]["observed_at_kst"], "gates": latest} if latest else None,
        "rows": rows,
    }


def flight_section(source, target):
    inputs = captures(source, f"data/raw/icn_flights/*/*_{target:%Y%m%d}.json")
    latest = inputs[-1] if inputs else None
    candidates = {}
    for row in latest.rows if latest else ():
        flight = row.get("flightId")
        scheduled = parse_kst(row.get("scheduleDatetime"), "%Y%m%d%H%M")
        if flight not in FLIGHTS or row.get("codeshare") != "Master" or not scheduled or scheduled.date() != target:
            continue
        changed = parse_kst(row.get("estimatedDatetime"), "%Y%m%d%H%M")
        candidates[flight] = {
            "flight_id": flight, "carrier": row.get("airline"), "origin": "ICN",
            "destination": row.get("airportCode"), "scheduled_kst": scheduled.isoformat(),
            "changed_kst": changed.isoformat() if changed and changed != scheduled else None,
            "terminal_code": row.get("terminalId"),
            "terminal": {"P01": "T1", "P02": "탑승동", "P03": "T2"}.get(row.get("terminalId")),
            "gate": (row.get("gateNumber") or "").strip() or None,
            "operator_status": str(row.get("remark") or "").strip() or None,
        }
    matches = [candidates[flight] for flight in FLIGHTS if flight in candidates]
    issue = [row["flight_id"] for row in matches
             if row["terminal"] != "T2" or row["destination"] != "NRT" or not row["carrier"]]
    missing = [flight for flight in FLIGHTS if flight not in candidates]
    state = "missing" if not matches else "partial" if missing or issue else "reference"
    return {
        "state": state, "kind": "published_schedule", "target_date_kst": target.isoformat(),
        "source_url": FLIGHT_SOURCE, "source": latest.source() if latest else None,
        "missing_flights": missing, "flight_scope_mismatches": issue, "candidates": matches,
    }


def source_commit(source):
    try:
        result = subprocess.run(
            ["git", "-C", str(source), "rev-parse", "HEAD"], text=True, capture_output=True, check=True,
        )
        return result.stdout.strip()
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: row.get(key) for key in fields} for row in rows)


def build(source, target, explicit_forecast):
    return {
        "schema": "skyprint.presentation/v1", "target_date_kst": target.isoformat(),
        "generated_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "source_commit": source_commit(source),
        "forecast": forecast_section(source, target, explicit_forecast),
        "wait": wait_section(source, target),
        "flights": flight_section(source, target),
    }


def write_bundle(path, bundle):
    path.mkdir(parents=True, exist_ok=True)
    forecast, wait, flights = (bundle[key] for key in ("forecast", "wait", "flights"))
    write_csv(path / "forecast.csv", ("target_date_kst", "hour_kst", "DG1", "DG2", "state"),
              [{**row, "target_date_kst": forecast["target_date_kst"], "state": forecast["state"]}
               for row in forecast["hours"]])
    write_csv(path / "wait.csv", ("observed_at_kst", "gate_id", "zone", "wait_min", "people", "state"),
              [{**row, "state": wait["state"]} for row in (wait["snapshot"] or {}).get("gates", [])])
    write_csv(path / "flights.csv",
              ("flight_id", "carrier", "origin", "destination", "terminal", "scheduled_kst",
               "changed_kst", "gate", "operator_status"), flights["candidates"])
    (path / "presentation.json").write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
                                            encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT, help="Checkout to read (default: this repository).")
    parser.add_argument("--date", type=date.fromisoformat, default=TARGET_DATE)
    parser.add_argument("--forecast-file", type=Path, help="Captured JSON with collected_at_utc and rows.")
    parser.add_argument("--out", type=Path, required=True, help="Directory for the presentation files.")
    args = parser.parse_args()
    try:
        if not (args.source / "data").is_dir():
            raise ValueError("수집 저장소의 data 디렉터리가 있는 경로를 --source로 지정하세요.")
        bundle = build(args.source.resolve(), args.date, args.forecast_file)
        write_bundle(args.out, bundle)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"발표용 자료를 생성하지 못했습니다: {error}\n")
    for name in ("forecast", "wait", "flights"):
        print(f"{name}: {bundle[name]['state']}")


if __name__ == "__main__":
    main()
