"""새 API 4개를 한 번씩만 불러 '활용신청이 됐는지, 주소가 맞는지, 응답 키가 무엇인지'를 확인합니다.
저장소 루트에서:  DATA_GO_KR_KEY="Decoding 키" python tools/probe_apis.py
(GitHub에서는 Actions → collect-wait → Run workflow 를 눌러 probe=1 로 실행해도 됩니다.)
호출 수: API당 1회(운항은 오늘 하루치 첫 페이지 1회). 원본은 저장하지 않습니다.
"""
import os, sys, json, pathlib, datetime as dt
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "collectors"))
import requests
from common import key, items_of, KST
from collect_extra import APIS, FLIGHTS

today = dt.datetime.now(KST).strftime("%Y%m%d")
tests = [(n, a["url"], a["params"]) for n, a in APIS.items()] + [
    ("icn_flights", FLIGHTS["url"], {"searchdtCode": FLIGHTS["dtcode"], "searchDate": today, "searchFrom": "0000", "searchTo": "2400", "passengerOrCargo": "P"})]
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
print("\n모두 정상" if not bad else f"\n확인 필요 {bad}건 — 따라하기.md의 '문제가 생기면'을 보세요")
