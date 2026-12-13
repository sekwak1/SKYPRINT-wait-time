"""새 API 세 개가 열리는지, 응답 항목 이름이 무엇인지만 확인합니다(저장 안 함). 워크플로 수동 실행 probe=1에서 함께 돕니다."""
import os, sys, json, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
import requests
from common import key, items_of

KST = dt.timezone(dt.timedelta(hours=9)); now = dt.datetime.now(KST)
def show(name, f):
    try:
        rows, extra = f()
        print(f"== {name}: {len(rows)}행 {extra}")
        if rows: print("   항목:", sorted(rows[0].keys())); print("   예:", json.dumps(rows[0], ensure_ascii=False)[:400])
    except Exception as e:
        print(f"== {name}: 실패 {str(e)[:300]}")

def kma():
    r = requests.get(os.environ.get("URL_KMA_WARN") or "https://apis.data.go.kr/1360000/WthrWrnInfoService/getWthrWrnMsg",
                     params={"serviceKey": key(), "dataType": "JSON", "pageNo": 1, "numOfRows": 10, "stnId": "109",
                             "fromTmFc": (now - dt.timedelta(days=6)).strftime("%Y%m%d"), "toTmFc": now.strftime("%Y%m%d")}, timeout=30)
    j = r.json(); return items_of(j)[0], (j.get("response") or {}).get("header")
def mofa():
    r = requests.get(os.environ.get("URL_MOFA_ALARM") or "https://apis.data.go.kr/1262000/TravelAlarmService2/getTravelAlarmList2",
                     params={"serviceKey": key(), "returnType": "JSON", "pageNo": 1, "numOfRows": 5}, timeout=30)
    try: j = r.json()
    except ValueError: return [], f"HTTP {r.status_code} · JSON 아님: {r.text[:200]}"
    rows = items_of(j)[0]
    return rows, {k: j.get(k) for k in ("resultCode", "resultMsg", "totalCount") if k in j} if rows else f"HTTP {r.status_code} · {json.dumps(j, ensure_ascii=False)[:300]}"
def exim():
    k = os.environ.get("EXIM_KEY")
    if not k: return [], "EXIM_KEY 없음"
    for back in range(6):
        d = now.date() - dt.timedelta(days=back)
        r = requests.get(os.environ.get("URL_EXIM_FX") or "https://oapi.koreaexim.go.kr/site/program/financial/exchangeJSON",
                         params={"authkey": k, "searchdate": d.strftime("%Y%m%d"), "data": "AP01"}, timeout=30)
        j = r.json()
        if isinstance(j, list) and j: return j, f"고시일 {d}"
    return [], "최근 6일 고시 없음(또는 막힘)"

show("기상특보 kma_warn", kma); show("여행경보 mofa_alarm", mofa); show("환율 exim_fx", exim)
