"""Replay the reviewed SKYPRINT T2 observations from local Git history."""

import argparse
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = "e347f368a5ef24b23fa32c046229d12e4662c468"
BUILDER = "analysis/build_wait_json.py"
RAW = "data/raw/icn_t2_queue"
MART = "data/mart/wait.json"
KST = timezone(timedelta(hours=9))
AUDIT_DAY = "20261220"
OBSERVED_FIELDS = (
    "snapshots",
    "days",
    "weekday_days",
    "weekend_days",
    "latest",
    "profile",
    "profile_weekday",
    "profile_weekend",
    "observed",
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def replay(root):
    subprocess.run(
        [sys.executable, "-X", "utf8", str(root / BUILDER)],
        cwd=root,
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    return read_json(root / MART)


def check_sensor_and_duplicates(root, builder):
    """Run the frozen builder on synthetic data only."""
    source = root / BUILDER
    source.parent.mkdir(parents=True)
    source.write_bytes(builder)
    raw = root / RAW / "20261221"
    raw.mkdir(parents=True)
    observation = {
        "occurtime": "20261221053000",
        "gateId": "DG1_A",
        "waitLength": "40",
        "waitTime": "12",
    }
    rows = [
        observation,
        {**observation, "gateId": "DG1_B", "waitTime": None},
        {**observation, "gateId": "DG1_C", "waitTime": "0"},
    ]
    for filename, collected_at, sample in (
        ("20261220T203100Z.json", "2026-12-20T20:31:00Z", rows),
        ("20261220T204100Z.json", "2026-12-20T20:41:00Z", [observation]),
    ):
        (raw / filename).write_text(
            json.dumps({"collected_at_utc": collected_at, "rows": sample}),
            encoding="utf-8",
        )
    result = replay(root)
    expected = [{"t": "2026-12-21T05:30", "zone": "DG1", "L": 40, "W": 12.0,
                 "mu": 200, "gates": 1}]
    if result["snapshots"] != 1 or result["observed"] != expected:
        raise ValueError("센서 결측·운영 종료·동일 시점 중복 검사 실패")


def early_profile(result):
    # Match the frozen builder's nearest-30-minute rounding, including tie handling.
    counts = {}
    for row in result["observed"]:
        if row["zone"] != "DG1":
            continue
        t = datetime.fromisoformat(row["t"])
        group = "weekday" if t.weekday() < 5 else "weekend"
        minute = round((t.hour * 60 + t.minute) / 30) * 30
        time_label = f"{minute // 60:02d}:{minute % 60:02d}"
        key = (group, time_label)
        counts[key] = counts.get(key, 0) + 1

    result_rows = []
    for group in ("weekday", "weekend"):
        for row in result[f"profile_{group}"]["DG1"]:
            time_label = row["hhmm"]
            if "05:00" <= time_label <= "06:30":
                result_rows.append({
                    "day_type": group,
                    "time_kst": time_label,
                    "median_min": row["W"],
                    "sample_days": row["days"],
                    "sample_snapshots": counts[(group, time_label)],
                })
    return result_rows


def report():
    archive = subprocess.run(
        ["git", "archive", SNAPSHOT, BUILDER, RAW, MART],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout
    with TemporaryDirectory(prefix="skyprint-replay-") as temp:
        root = Path(temp) / "snapshot"
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as source:
            source.extractall(root, filter="data")
        baseline = read_json(root / MART)
        result = replay(root)
        changed = [key for key in OBSERVED_FIELDS if baseline[key] != result[key]]
        if changed:
            raise ValueError("저장된 집계와 재계산값이 다른 항목: " + ", ".join(changed))

        raw = root / RAW
        counts = {
            day: len(list((raw / day).glob("*.json")))
            for day in (f"202612{day:02d}" for day in range(14, 21))
        }
        captures = sorted(
            datetime.fromisoformat(read_json(file)["collected_at_utc"]).astimezone(KST)
            for file in (raw / AUDIT_DAY).glob("*.json")
        )
        start, end = max(zip(captures, captures[1:]), key=lambda pair: pair[1] - pair[0])
        check_sensor_and_duplicates(Path(temp) / "synthetic", (root / BUILDER).read_bytes())
        return {
            "commit": SNAPSHOT,
            "verified_fields": list(OBSERVED_FIELDS),
            "valid_snapshots": result["snapshots"],
            "latest_kst": result["latest"]["t"],
            "dg1_early_profile": early_profile(result),
            "raw_files_by_day_kst": counts,
            "dec20_largest_gap_kst": [start.isoformat(), end.isoformat()],
            "synthetic_sensor_and_duplicate_check": "pass",
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print a machine-readable report.")
    args = parser.parse_args()
    try:
        result = report()
    except FileNotFoundError as exc:
        print(f"파일 또는 프로그램을 찾을 수 없습니다. Git 설치 여부를 확인하세요. {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        if exc.cmd[0] == "git":
            detail = exc.stderr.decode("utf-8", errors="replace").strip()
            print("고정 커밋을 읽지 못했습니다. Git으로 복제하고 얕은 복제라면 이력을 받아주세요.", file=sys.stderr)
        else:
            detail = exc.stderr.strip()
            print("고정된 집계 코드 실행에 실패했습니다.", file=sys.stderr)
        print(detail, file=sys.stderr)
        return 1
    except (ValueError, KeyError) as exc:
        print(f"재현 검사 실패: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    print(f"PASS: {result['commit'][:8]} T2 재집계가 저장본과 일치")
    print(f"유효 관측 {result['valid_snapshots']}시점 · 최신 {result['latest_kst']} KST")
    print("구분  집계 시각  중앙값   관측일  관측 시점")
    for row in result["dg1_early_profile"]:
        day = "평일" if row["day_type"] == "weekday" else "주말"
        print(f"{day}  {row['time_kst']}      {row['median_min']:4.1f}분"
              f"   {row['sample_days']:2d}일     {row['sample_snapshots']:2d}시점")
    print("T2 원천 파일 수 (KST):", " / ".join(
        f"{day[4:6]}.{day[6:]} {count}개"
        for day, count in result["raw_files_by_day_kst"].items()
    ))
    start, end = result["dec20_largest_gap_kst"]
    print(f"12.20 최장 원천 파일 간격: {start[11:19]} → {end[11:19]} KST")
    print("PASS: 합성 데이터의 센서 결측·운영 종료·동일 관측 중복 처리")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
