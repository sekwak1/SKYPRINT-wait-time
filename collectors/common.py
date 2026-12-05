"""공통 수집 도구: 인증키, 호출 예산, 재시도, 원본 저장.
요청 주소·파라미터 이름은 각 API의 활용가이드(.docx) 기준으로 .env 또는 GitHub Secrets에 넣습니다."""
import os, json, time, pathlib, datetime as dt
import requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
BUDGET = ROOT / "data" / "budget.json"
KST = dt.timezone(dt.timedelta(hours=9))

def now_utc():
    return dt.datetime.now(dt.timezone.utc)

def key():
    k = os.environ.get("DATA_GO_KR_KEY")
    if not k:
        raise SystemExit("DATA_GO_KR_KEY 환경변수가 없습니다 (Decoding 키를 넣으세요).")
    return k

def spend(api, limit):
    """API별 하루 호출 수를 기록하고, 한도의 90%를 넘으면 멈춘다."""
    b = json.loads(BUDGET.read_text()) if BUDGET.exists() else {}
    day = now_utc().astimezone(KST).date().isoformat()
    b.setdefault(day, {}).setdefault(api, 0)
    if b[day][api] + 1 > int(limit * 0.9):
        raise SystemExit(f"[{api}] 오늘 호출 예산 {int(limit*0.9)}회 도달 — 중단")
    b[day][api] += 1
    BUDGET.parent.mkdir(parents=True, exist_ok=True)
    BUDGET.write_text(json.dumps(b, ensure_ascii=False, indent=1))

def get_json(api, url, params, limit, tries=3):
    last = None
    for i in range(tries):
        spend(api, limit)
        try:
            r = requests.get(url, params={"serviceKey": key(), "type": "json", **params}, timeout=30)
            if r.ok and r.text.lstrip().startswith("{"):
                return r.json()
            last = f"{r.status_code} {r.text[:200]}"
        except requests.RequestException as e:
            last = str(e)
        time.sleep(2 ** i)
    raise RuntimeError(f"[{api}] 호출 실패: {last}")

def items_of(j):
    """공공데이터포털 표준 응답(response.body.items.item)과 한국공항공사 GW 변형 구조를 모두 리스트로 변환."""
    if isinstance(j.get("data"), list):
        return j["data"], int(j.get("totalCount") or j.get("matchCount") or len(j["data"]))
    if isinstance(j.get("items"), list):
        return j["items"], int(j.get("totalCount") or len(j["items"]))
    body = (j.get("response") or {}).get("body") or j.get("body") or {}
    it = body.get("items") or []
    if isinstance(it, dict):
        it = it.get("item", [])
    if isinstance(it, dict):
        it = [it]
    return it, int(body.get("totalCount") or len(it))

def fetch_all(api, url, params, limit, rows=1000):
    page, out = 1, []
    while True:
        j = get_json(api, url, {**params, "pageNo": page, "numOfRows": rows}, limit)
        it, total = items_of(j)
        out += it
        if page * rows >= total or not it:
            return out, j
        page += 1

def save_raw(api, rows, meta=None):
    t = now_utc()
    d = RAW / api / t.astimezone(KST).strftime("%Y%m%d")
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{t:%Y%m%dT%H%M%SZ}.json"
    f.write_text(json.dumps({"api": api, "collected_at_utc": t.isoformat(),
                             "meta": meta or {}, "rows": rows}, ensure_ascii=False))
    print(f"[{api}] {len(rows)}행 → {f.relative_to(ROOT)}")
    return f