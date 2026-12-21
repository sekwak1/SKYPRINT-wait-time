"""Capture only the requested day's public Incheon T2 forecast."""

import argparse
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from build_bundle import Capture, KST, TARGET_DATE, forecast_rows

ENDPOINT = "https://apis.data.go.kr/B551177/passgrAnncmt/getPassgrAnncmt"
FIELDS = ("adate", "atime", "t2dg1", "t2dg2")


def day_selector(today, target):
    offset = (target - today).days
    if offset not in (0, 1):
        raise ValueError(f"{target} 예고는 KST 기준 해당 날짜 또는 전날에만 요청할 수 있습니다.")
    return str(offset)


def unpack_response(payload):
    response = payload.get("response") or {}
    header = response.get("header") or {}
    if str(header.get("resultCode")) not in ("0", "00", "0000", "NORMAL_CODE"):
        raise ValueError("공공데이터 포털이 성공 응답을 반환하지 않았습니다.")
    body = response.get("body") or {}
    items = body.get("items") or []
    if isinstance(items, dict):
        items = items.get("item") or []
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list) or not all(isinstance(row, dict) for row in items):
        raise ValueError("승객예고 응답 형식이 예상과 다릅니다.")
    if int(body.get("totalCount") or len(items)) > len(items):
        raise ValueError("한 페이지에 대상 예고가 모두 포함되지 않았습니다.")
    return [{key: row.get(key) for key in FIELDS} for row in items]


def fetch(target):
    selector = day_selector(datetime.now(KST).date(), target)
    key = os.environ.get("DATA_GO_KR_KEY")
    if not key:
        raise ValueError("GitHub Actions에 연결된 DATA_GO_KR_KEY가 필요합니다.")
    endpoint = os.environ.get("URL_ICN_FORECAST") or ENDPOINT
    url = urlsplit(endpoint)
    if url.scheme != "https" or url.netloc != "apis.data.go.kr" or url.query or url.fragment:
        raise ValueError("URL_ICN_FORECAST는 인증 정보가 없는 apis.data.go.kr HTTPS 주소여야 합니다.")
    params = urlencode({"serviceKey": key, "type": "json", "selectdate": selector,
                        "pageNo": 1, "numOfRows": 100})
    try:
        with urlopen(f"{endpoint}?{params}", timeout=30) as response:
            payload = json.load(response)
    except HTTPError as error:
        raise ValueError(f"승객예고 응답 HTTP {error.code}") from None
    except (URLError, TimeoutError, UnicodeError, json.JSONDecodeError):
        # Never put the request URL or response body in a GitHub Actions log.
        raise ValueError("승객예고 요청이 실패했거나 JSON 응답을 받지 못했습니다.") from None
    rows = [row for row in unpack_response(payload) if str(row["adate"]) == target.strftime("%Y%m%d")]
    now = datetime.now(timezone.utc)
    if not forecast_rows(Capture("공공데이터포털 응답", now, rows), target):
        raise ValueError(f"응답에 {target}의 T2 시간대별 예고가 없습니다.")
    return {"api": "icn_forecast", "collected_at_utc": now.isoformat(), "target_date_kst": target.isoformat(),
            "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, default=TARGET_DATE)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        forecast = fetch(args.date)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(forecast, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, AttributeError, TypeError) as error:
        parser.exit(1, f"승객예고 확보 실패: {error}\n")
    print(f"{args.date} T2 예고 {len(forecast['rows'])}행 저장")


if __name__ == "__main__":
    main()
