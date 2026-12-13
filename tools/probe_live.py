"""현장 수집 연결 확인 — 각 1회만 부릅니다. Actions에서 probe=1로 실행하면 probe_apis.py 다음에 돕니다."""
import os, sys, json, requests
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "collectors"))
from collect_live import AWC, ADSB, UA, KAC_URL, KAC_PARAMS
from common import key, items_of

def show(name, ok, msg): print(f"{'✓' if ok else '✗'} {name}: {msg}")

try:
    r = requests.get(f"{AWC}/metar", params={"ids": "RKSI,RKSS", "format": "json"}, headers=UA, timeout=30)
    j = r.json() if r.text.lstrip().startswith("[") else []
    show("wx_metar", bool(j), f"HTTP {r.status_code} · {len(j)}곳 · {(j[0].get('rawOb') if j else r.text[:120])}")
    if j: print("   키:", sorted(j[0].keys()))
except Exception as e: show("wx_metar", False, e)
try:
    r = requests.get(f"{AWC}/taf", params={"ids": "RKSI", "format": "json"}, headers=UA, timeout=30)
    j = r.json() if r.text.lstrip().startswith("[") else []
    show("wx_taf", bool(j), f"HTTP {r.status_code} · {(j[0].get('rawTAF', '')[:80] if j else r.text[:120])}")
except Exception as e: show("wx_taf", False, e)
try:
    r = requests.get(ADSB.format(lat=37.45, lon=126.45, nm=250), headers=UA, timeout=30)
    ac = r.json().get("ac") or [] if r.ok else []
    show("adsb", bool(ac), f"HTTP {r.status_code} · 인천 250해리 안 {len(ac)}대")
    if ac: print("   키:", sorted(ac[0].keys())[:20])
except Exception as e: show("adsb", False, e)
if not KAC_URL:
    print("- kac_flights: URL_KAC_FLIGHTS Secret 없음 → 건너뜀 (따라하기 STEP 3)")
else:
    try:
        from datetime import datetime, timezone, timedelta
        day = datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d")
        p = json.loads(KAC_PARAMS.replace("{ap}", "GMP").replace("{day}", day))
        r = requests.get(KAC_URL, params={"serviceKey": key(), "type": "json", "pageNo": 1, "numOfRows": 3, **p}, timeout=30)
        it = items_of(r.json())[0] if r.text.lstrip().startswith("{") else []
        show("kac_flights", bool(it), f"HTTP {r.status_code} · {r.text[:160] if not it else json.dumps(it[0], ensure_ascii=False)[:300]}")
    except Exception as e: show("kac_flights", False, e)
