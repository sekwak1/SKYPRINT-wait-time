"""새 API(출국 4종 + 귀국 2종)를 한 번씩만 불러 '활용신청이 됐는지, 주소가 맞는지, 응답 키가 무엇인지'를 확인합니다.
저장소 루트에서:  DATA_GO_KR_KEY="Decoding 키" python tools/probe_apis.py
(GitHub에서는 Actions → collect-wait → Run workflow 를 눌러 probe=1 로 실행해도 됩니다.)
호출 수: API당 1회(운항은 오늘 하루치 첫 페이지 1회). 원본은 저장하지 않습니다.
"""
import os, sys, json, pathlib, datetime as dt
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "collectors"))
import requests
from common import key, items_of, KST
from collect_extra import APIS, FLIGHTS, ARR_URL

today = dt.datetime.now(KST).strftime("%Y%m%d")
tests = [(n, a["url"], {**a["params"], **(a.get("multi") or [{}])[0]}) for n, a in APIS.items()] + [
    ("icn_flights", FLIGHTS["url"], {"searchdtCode": FLIGHTS["dtcode"], "searchDate": today, "searchFrom": "0000", "searchTo": "2400", "passengerOrCargo": "P"}),
    ("icn_arr_flights", ARR_URL, {"searchdtCode": FLIGHTS["dtcode"], "searchDate": today, "searchFrom": "0000", "searchTo": "2400", "passengerOrCargo": "P"})]
bad = 0
for name, url, p in tests:
    try:
        r = requests.get(url, params={"serviceKey": key(), "type": "json", "pageNo": 1, "numOfRows": 3, **p}, timeout=30)
        txt = r.text.strip()
        if not txt.startswith("{"):
            bad += 1; print(f"✗ {name}: HTTP {r.status_code} · JSON 아님 → {txt[:160]!r}"); continue
        j = r.json(); it, total = items_of(j)
        head = (j.get("response") or {}).get("header") or j.get("header") or {}
        print(f"{'✓' if it else '△'} {name}: HTTP {r.status_code} · 결과 {head.get('resultCode', '?')} {head.get('resultMsg', '')} · 전체 {total}행")
        if it:
            print("   키:", ", ".join(sorted(it[0].keys())))
            print("   예:", json.dumps(it[0], ensure_ascii=False)[:300])
        else:
            bad += 1; print("   행이 없습니다(밤·주말이면 정상일 수 있음). 응답:", json.dumps(j, ensure_ascii=False)[:300])
    except Exception as e:
        bad += 1; print(f"✗ {name}: {e}")
# 입국장현황(15095061)은 상세 페이지에 기본 주소(…/B551177/StatusOfArrivals)만 있고 기능 이름이 따로 적혀 있지 않습니다.
# 기본값이 안 맞으면 후보 이름을 차례로 불러 보고, 되는 주소를 알려 줍니다(후보 1개당 1회 호출).
BASE = "https://apis.data.go.kr/B551177/StatusOfArrivals"
if not os.environ.get("URL_ICN_ARR_HALL"):
    for op in ["getArrivalsCongestion", "getArrivalCongestion", "getStatusOfArrivals", "getArrivals", ""]:
        url = f"{BASE}/{op}" if op else BASE
        try:
            r = requests.get(url, params={"serviceKey": key(), "type": "json", "pageNo": 1, "numOfRows": 3, "terno": "T1"}, timeout=30)
            ok = r.text.strip().startswith("{") and items_of(r.json())[0]
        except Exception:
            ok = False
        print(f"   입국장 주소 후보 {'✓' if ok else '✗'} {url}")
        if ok:
            if op != "getArrivalsCongestion":
                print(f"   → GitHub Secret URL_ICN_ARR_HALL 에 이 주소를 넣으세요: {url}")
            break
print("\n모두 정상" if not bad else f"\n확인 필요 {bad}건 — 따라하기.md의 '문제가 생기면'을 보세요")
