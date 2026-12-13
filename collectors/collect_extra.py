"""팀 전체용 추가 수집 — 한 번 실행에 아래 API를 받습니다 (collect_all.py와 같은 방식·같은 키).

  icn_t1_queue  인천 출국장 혼잡도 조회 (15148225) — T1 출국장 대기인원·대기시간   매 회차(10분)
  icn_parking   인천 주차 정보 (15095047)          — 주차장(층)별 주차 대수/전체 면수  매 회차
  kac_parking   한국공항공사 주차장 혼잡도_GW (15158689) — 김포 주차장 혼잡도      매 회차
  icn_flights   인천 항공기 운항 현황 상세 (15140153) — 출발편 D0~D+6               오전·오후 첫 실행에 7일치, 아침 매시 오늘치
  icn_arr_flights  같은 API의 도착편 D0~D+6 (귀국 여정)                            출발편과 같은 때
  icn_arr_hall  인천 입국장현황 (15095061) — 도착편별 입국장·내외국인 수, T1·T2      매 회차

요청 주소는 data.go.kr 상세 페이지의 '요청주소' 기준 기본값이 들어 있고, 다르면 같은 이름의 환경변수(URL_…)로 덮어씁니다.
키는 기존 DATA_GO_KR_KEY 하나. 단, 각 API마다 data.go.kr에서 '활용신청'을 따로 눌러야 합니다(개발계정 자동승인).
"""
import os, sys, json, datetime as dt
from common import fetch_all, save_raw, now_utc, KST, RAW

U = lambda name, default: os.environ.get(name) or default
APIS = {
    "icn_t1_queue": {"url": U("URL_ICN_T1_QUEUE", "https://apis.data.go.kr/B551177/statusOfDepartureCongestion/getDepartureCongestion"),
                     "params": {"terminalId": "P01"}, "limit": int(os.environ.get("LIMIT_ICN_T1_QUEUE", 1000))},
    "icn_parking":  {"url": U("URL_ICN_PARKING", "https://apis.data.go.kr/B551177/StatusOfParking/getTrackingParking"),
                     "params": {}, "limit": int(os.environ.get("LIMIT_ICN_PARKING", 1000))},
    "icn_arr_hall": {"url": U("URL_ICN_ARR_HALL", "https://apis.data.go.kr/B551177/StatusOfArrivals/getArrivalsCongestion"),
                     "multi": [{"terno": "T1"}, {"terno": "T2"}], "params": {}, "limit": int(os.environ.get("LIMIT_ICN_ARR_HALL", 450))},   # 개발계정 하루 500회
    "kac_parking":  {"url": U("URL_KAC_PARKING", "https://apis.data.go.kr/B551178/parking-congestion/info"),
                     "params": {"schAirportCode": "GMP"}, "limit": int(os.environ.get("LIMIT_KAC_PARKING", 1000))},
}
FLIGHTS = {"url": U("URL_ICN_FLIGHTS", "https://apis.data.go.kr/B551177/statusOfAllFltDeOdp/getFltDeparturesDeOdp"),
           "limit": int(os.environ.get("LIMIT_ICN_FLIGHTS", 500)),      # 개발계정 하루 500회
           "dtcode": os.environ.get("FLIGHT_DT_CODE", "E")}           # 조회시간 구분코드(가이드 샘플값 E)
ARR_URL = U("URL_ICN_ARR_FLIGHTS", "https://apis.data.go.kr/B551177/statusOfAllFltDeOdp/getFltArrivalsDeOdp")


def done(api, slot):
    """오늘(KST) 같은 slot을 이미 받았는지 — 하루 두 번 7일치 작업이 겹치지 않게."""
    d = RAW / api / now_utc().astimezone(KST).strftime("%Y%m%d")
    for f in d.glob("*.json") if d.exists() else []:
        try:
            if json.loads(f.read_text())["meta"].get("slot") == slot:
                return True
        except Exception:
            pass
    return False


def save_day(rows, meta, api="icn_flights"):
    """운항편은 날짜마다 따로 저장 — 같은 초에 7일치를 받아도 파일이 겹치지 않게 이름 끝에 대상 날짜를 붙인다."""
    t = now_utc(); d = RAW / api / t.astimezone(KST).strftime("%Y%m%d"); d.mkdir(parents=True, exist_ok=True)
    f = d / f"{t:%Y%m%dT%H%M%SZ}_{meta['date']}.json"
    f.write_text(json.dumps({"api": api, "collected_at_utc": t.isoformat(), "meta": meta, "rows": rows}, ensure_ascii=False))
    print(f"[{api}] {meta['date']} {len(rows)}행 → {f.relative_to(RAW.parent.parent)}")


def flights(days):
    """출발편·도착편: days = 오늘부터 며칠치. 날짜마다 파일 하나(meta.date). 한도는 둘이 함께 icn_flights 예산을 씁니다."""
    today = now_utc().astimezone(KST).date()
    for api, url in (("icn_flights", FLIGHTS["url"]), ("icn_arr_flights", ARR_URL)):
        for k in range(days):
            day = (today + dt.timedelta(days=k)).strftime("%Y%m%d")
            p = {"searchdtCode": FLIGHTS["dtcode"], "searchDate": day, "searchFrom": "0000", "searchTo": "2400", "passengerOrCargo": "P"}
            try:
                rows, _ = fetch_all("icn_flights", url, p, FLIGHTS["limit"], rows=500)
                save_day(rows, {"url": url, "params": p, "date": day, "slot": SLOT}, api)
            except (RuntimeError, SystemExit) as e:
                print(e); break


SLOT = None
def main(argv):
    global SLOT
    h = now_utc().astimezone(KST).hour
    only = [a for a in argv if not a.startswith("--")]
    for name in (only or list(APIS)):
        if name not in APIS:
            continue
        a = APIS[name]
        try:
            rows = []
            for extra in a.get("multi") or [{}]:   # 입국장은 T1·T2를 따로 불러 한 파일에 합칩니다(같은 초에 두 파일이 겹치지 않게)
                got, _ = fetch_all(name, a["url"], {**a["params"], **extra}, a["limit"])
                rows += [{**x, "_q": extra} for x in got] if extra else got
            save_raw(name, rows, {"url": a["url"], "params": a["params"], "multi": a.get("multi")})
        except (RuntimeError, SystemExit) as e:
            print(e)                                   # 하나가 실패해도 나머지는 계속
    if only and "icn_flights" not in only:
        return
    # 운항편: 아침 첫 실행과 오후(12시 이후) 첫 실행에 7일치, 아침(05~11시) 매시에는 오늘치(지연·게이트 변경 반영).
    #   GitHub 예약이 몇 시간씩 밀려도 '그 반나절의 첫 실행'이면 받도록 시각이 아니라 반나절로 판단합니다.
    half = "am" if h < 12 else "pm"
    if "--flights7" in argv or not done("icn_flights", f"7d-{half}"):
        SLOT = f"7d-{half}"; flights(7)
    elif 5 <= h <= 11 and not done("icn_flights", f"today-{h}"):
        SLOT = f"today-{h}"; flights(1)

if __name__ == "__main__":
    main(sys.argv[1:])
