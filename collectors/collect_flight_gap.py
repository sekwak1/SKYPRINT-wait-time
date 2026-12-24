"""인천 운항 기록의 빈 곳을 메우는 수집 (딥러닝 과제: 출발 지연 예측용)

  backfill  어제~3일 전 출·도착편을 다시 받아 최종 결과로 저장. 날짜마다 한 번, 실패하면 다음 실행에 재시도
            → data/raw/icn_flights, icn_arr_flights  (meta.slot = "backfill")
            API가 D-3까지만 주므로 3일이 지나면 되살릴 수 없습니다.
  eta       아직 오는 중인 도착편의 예상 도착시각을 약 30분마다 저장
            → data/raw/icn_arr_eta  (필요한 항목만 추려 작게)

사용: python collectors/collect_flight_gap.py            # 둘 다
      python collectors/collect_flight_gap.py backfill   # 하나만
"""
import sys, json, datetime as dt
from common import fetch_all, save_raw, now_utc, KST, RAW, BUDGET
from collect_extra import FLIGHTS, ARR_URL, save_day

ETA_EVERY_MIN = 25      # 직전 저장 후 이만큼 지나야 다시 받음(10분 간격 반복문에서 불러도 약 30분 간격)
ETA_STOP_AT = 400       # 오늘 운항 API를 이만큼 썼으면 eta는 쉼 — 밤 23시대 확정본·백필 몫을 남겨 둠(자체 한도 450)
BACKFILL_STOP_AT = 300  # 백필이 계속 실패해도 재시도로 한도를 다 쓰지 않게
ETA_FIELDS = ["fid", "flightId", "aircraftRegNo", "scheduleDatetime", "estimatedDatetime", "remark", "airportCode", "terminalId"]
SOURCES = (("icn_flights", FLIGHTS["url"], "출발"), ("icn_arr_flights", ARR_URL, "도착"))


def fetch_day(url, day):
    p = {"searchdtCode": FLIGHTS["dtcode"], "searchDate": day, "searchFrom": "0000", "searchTo": "2400", "passengerOrCargo": "P"}
    rows, _ = fetch_all("icn_flights", url, p, FLIGHTS["limit"], rows=500)   # 출·도착이 하루 500회 한도를 함께 씀
    return rows, p


def has_backfill(api, day):
    for f in (RAW / api).glob(f"*/*_{day}.json"):
        try:
            if json.loads(f.read_text())["meta"].get("slot") == "backfill":
                return True
        except (ValueError, KeyError):
            pass
    return False


def backfill():
    now = now_utc().astimezone(KST)
    if now.hour < 5:          # 자정을 넘겨 뜨고 내리는 편이 끝난 뒤에 어제 것을 받음
        return
    if minutes_since_last("icn_arr_eta") < ETA_EVERY_MIN or used_today() >= BACKFILL_STOP_AT:   # 시도도 약 30분에 한 번만
        return
    for back in (3, 2, 1):    # 기한이 가장 임박한 날부터
        day = (now - dt.timedelta(days=back)).strftime("%Y%m%d")
        for api, url, done in SOURCES:
            if has_backfill(api, day):
                continue
            try:
                rows, p = fetch_day(url, day)
            except (RuntimeError, SystemExit) as e:
                print(f"[backfill] {api} {day} 실패(다음 실행에 재시도): {e}"); continue
            own = [r for r in rows if r.get("codeshare") != "Slave"]
            ok = sum(r.get("remark") == done for r in own)
            if not own or ok < len(own) * 0.5:      # 빈 응답·결과 없는 응답은 저장하지 않음
                print(f"[backfill] {api} {day} 결과 확정 {ok}/{len(own)}편 — 저장하지 않음"); continue
            save_day(rows, {"url": url, "params": p, "date": day, "slot": "backfill"}, api)
            print(f"[backfill] {api} {day} 결과 확정 {ok}/{len(own)}편")


def minutes_since_last(api):
    names = [f.name for f in (RAW / api).glob("*/*.json")]
    if not names:
        return 1e9
    t = dt.datetime.strptime(max(names)[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
    return (now_utc() - t).total_seconds() / 60


def used_today():
    b = json.loads(BUDGET.read_text()) if BUDGET.exists() else {}
    return b.get(now_utc().astimezone(KST).date().isoformat(), {}).get("icn_flights", 0)


def eta():
    if minutes_since_last("icn_arr_eta") < ETA_EVERY_MIN:
        return
    if used_today() >= ETA_STOP_AT:
        print(f"[eta] 오늘 운항 API {used_today()}회 사용 — 쉼"); return
    now = now_utc().astimezone(KST)
    days = [now] + ([now + dt.timedelta(days=1)] if now.hour >= 20 else [])   # 밤에는 내일 새벽 도착편도
    lo, hi = ((now + dt.timedelta(hours=h)).strftime("%Y%m%d%H%M") for h in (-6, 10))
    out = {}
    for d in days:
        rows, _ = fetch_day(ARR_URL, d.strftime("%Y%m%d"))
        for r in rows:
            if r.get("codeshare") != "Slave" and lo <= str(r.get("scheduleDatetime") or "") <= hi:
                out[r.get("fid")] = [r.get(k) for k in ETA_FIELDS]
    if out:
        save_raw("icn_arr_eta", list(out.values()), {"url": ARR_URL, "fields": ETA_FIELDS})


if __name__ == "__main__":
    jobs = {"backfill": backfill, "eta": eta}
    for name in [a for a in sys.argv[1:] if a in jobs] or list(jobs):
        try:
            jobs[name]()
        except (RuntimeError, SystemExit) as e:   # 하나가 실패해도 나머지는 계속
            print(f"[{name}] {e}")
