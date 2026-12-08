"""한 번 실행에 네 API를 수집합니다 (GitHub Actions가 10분마다 호출).
  icn_t2_queue    인천 T2 출국장 대기인원 (15161098)        — 관측 L
  icn_forecast    인천 승객예고 출·입국장별 (15095066)       — 예고 λ (하루 2회만)
  kac_time        한국공항공사 공항 소요시간 (15158950)      — 김포 구간별 평균 체류시간 W
  kac_congestion  한국공항공사 공항 혼잡도 (15159598)        — 김포 구간별 혼잡도·인원 L
"""
import os, sys
from common import fetch_all, save_raw, now_utc, KST

APIS = {
    "icn_t2_queue":   {"url": os.environ.get("URL_ICN_T2_QUEUE", "https://apis.data.go.kr/B551177/statusOfDepartureCongestionT2/getDepartureCongestionT2"),
                       "params": {}, "limit": int(os.environ.get("LIMIT_ICN_T2_QUEUE", 1000))},
    "icn_forecast":   {"url": os.environ.get("URL_ICN_FORECAST", "https://apis.data.go.kr/B551177/passgrAnncmt/getPassgrAnncmt"),
                       "params": {"selectdate": "0"}, "limit": 1000, "only_hours_kst": {6, 7, 18, 19, 20}},
    "kac_time":       {"url": os.environ.get("URL_KAC_TIME", "https://apis.data.go.kr/B551178/airport-process-time/v1"),
                       "params": {}, "limit": 5000},
    "kac_congestion": {"url": os.environ.get("URL_KAC_CONGESTION", "https://apis.data.go.kr/B551178/airport-congestion/v1"),
                       "params": {}, "limit": 5000},
}

def main(names):
    h = now_utc().astimezone(KST).hour
    for name in names:
        a = APIS[name]
        if not a["url"]:
            print(f"[{name}] 요청 주소 환경변수가 비어 있어 건너뜀"); continue
        if "only_hours_kst" in a and h not in a["only_hours_kst"]:
            continue
        try:
            rows, _ = fetch_all(name, a["url"], a["params"], a["limit"])
            save_raw(name, rows, {"url": a["url"], "params": a["params"]})
        except (RuntimeError, SystemExit) as e:
            print(e)                      # 한 API가 실패해도 나머지는 계속

if __name__ == "__main__":
    main(sys.argv[1:] or list(APIS))