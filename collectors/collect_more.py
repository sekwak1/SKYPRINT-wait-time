"""데이터 보강 수집 — collect_all.py와 같은 폴더에 둡니다(common.py를 함께 씀).

  kma_warn      기상청 기상특보 통보문 (공공데이터포털 15000415)   — 수도권(서울·인천·경기) 특보 발효현황   매 실행(30분에 1번까지)
  exim_fx       한국수출입은행 현재환율 (공공데이터포털 3068846)   — 매매기준율, 오늘과 1년 전           하루 1번(11시 이후)
  mofa_alarm    외교부 국가·지역별 여행경보 (공공데이터포털 15076237, TravelAlarmService2) — 나라별 여행경보 단계              하루 1번

키
  DATA_GO_KR_KEY  기존 키 그대로 (kma_warn, mofa_alarm) — 단, 두 API 각각 data.go.kr에서 '활용신청'(개발계정 자동승인)
  EXIM_KEY        한국수출입은행 누리집에서 따로 받는 인증키 (없으면 exim_fx만 건너뜀)
요청 주소가 바뀌면 같은 이름의 환경변수(URL_KMA_WARN, URL_EXIM_FX, URL_MOFA_ALARM)로 덮어씁니다.

실행:  python collectors/collect_more.py            (필요한 것만)
       python collectors/collect_more.py warn       (특보만 — 저녁 워크플로가 씀)
       python collectors/collect_more.py --force    (하루 1번 작업도 지금 다시)
"""
import os, sys, json, time, datetime as dt
import requests
from common import get_json, fetch_all, items_of, save_raw, spend, now_utc, KST, RAW

U = lambda name, default: os.environ.get(name) or default
KMA = U("URL_KMA_WARN", "https://apis.data.go.kr/1360000/WthrWrnInfoService/getWthrWrnMsg")
EXIM = U("URL_EXIM_FX", "https://oapi.koreaexim.go.kr/site/program/financial/exchangeJSON")
MOFA = U("URL_MOFA_ALARM", "https://apis.data.go.kr/1262000/TravelAlarmService2/getTravelAlarmList2")
STN = os.environ.get("KMA_STN", "109")          # 109 = 수도권기상청(서울·인천·경기 특보를 발표하는 관서)


def today_files(api):
    """오늘 받은 원본 중 행이 하나라도 있는 것 — 0행으로 저장된 날은 '아직 안 받음'으로 보고 다시 시도"""
    d = RAW / api / now_utc().astimezone(KST).strftime("%Y%m%d")
    return [f for f in sorted(d.glob("*.json")) if json.loads(f.read_text()).get("rows")] if d.exists() else []


def minutes_since_last(api):
    f = today_files(api)
    if not f:
        return 1e9
    t = json.loads(f[-1].read_text())["collected_at_utc"]
    return (now_utc() - dt.datetime.fromisoformat(t)).total_seconds() / 60


def warn():
    """최근 7일 특보 통보문 — 가장 최근 통보문의 '특보 발효현황'이 지금 상태입니다."""
    if minutes_since_last("kma_warn") < 25:
        print("[kma_warn] 30분 안에 받음 — 건너뜀"); return
    now = now_utc().astimezone(KST)
    p = {"dataType": "JSON", "stnId": STN, "fromTmFc": (now - dt.timedelta(days=6)).strftime("%Y%m%d"), "toTmFc": now.strftime("%Y%m%d")}
    try:
        rows, j = fetch_all("kma_warn", KMA, p, 9000)
        code = ((j.get("response") or {}).get("header") or {}).get("resultCode")
        save_raw("kma_warn", rows, {"url": KMA, "params": p, "resultCode": code})   # 0행이어도 저장: '7일 동안 통보문 없음'도 관측
    except (RuntimeError, SystemExit) as e:
        print(e)


def exim_day(key, day):
    spend("exim_fx", 1000)
    r = requests.get(EXIM, params={"authkey": key, "searchdate": day.strftime("%Y%m%d"), "data": "AP01"}, timeout=30)
    r.raise_for_status()
    j = r.json()
    return [x for x in j if str(x.get("result")) == "1" and x.get("deal_bas_r")] if isinstance(j, list) else []


def fx(force):
    key = os.environ.get("EXIM_KEY")
    if not key:
        print("[exim_fx] EXIM_KEY 없음 — 환율 건너뜀(앱은 공개 환율로 계속 동작)"); return
    now = now_utc().astimezone(KST)
    if not force and (today_files("exim_fx") or now.hour < 11):   # 영업일 11시 무렵 고시 → 그 뒤 하루 1번
        return
    out = {}
    for label, base in (("today", now.date()), ("year_ago", now.date() - dt.timedelta(days=365))):
        for back in range(6):                      # 주말·공휴일이면 하루씩 앞으로(최대 5일)
            d = base - dt.timedelta(days=back)
            try:
                rows = exim_day(key, d)
            except Exception as e:
                print(f"[exim_fx] {d} 실패: {str(e)[:160]}"); rows = []
            if rows:
                out[label] = {"date": d.isoformat(), "rows": rows}; break
            time.sleep(1)
    if out:
        save_raw("exim_fx", [out], {"url": EXIM, "note": "today·year_ago 각각 가장 가까운 고시일"})


def alarm(force):
    if not force and today_files("mofa_alarm"):
        return
    try:
        rows, _ = fetch_all("mofa_alarm", MOFA, {"returnType": "JSON"}, 900, rows=300)
        save_raw("mofa_alarm", rows, {"url": MOFA})
    except (RuntimeError, SystemExit) as e:
        print(e)


if __name__ == "__main__":
    args = sys.argv[1:]
    only = [a for a in args if not a.startswith("--")]
    force = "--force" in args
    if not only or "warn" in only:
        warn()
    if not only or "fx" in only:
        fx(force)
    if not only or "alarm" in only:
        alarm(force)
