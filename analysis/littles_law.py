"""김포공항 방식(구간별 평균 체류시간)을 인천 데이터로 재현하는 계산.

핵심식 — 리틀의 법칙:  W = L / μ
  L  : 그 시각 줄에 서 있는 사람 수 (명)
  μ  : 시간당 처리 인원 (명/시간)
  W  : 평균 대기시간 (시간 → ×60 하면 분)

세 가지 모드
  demo   V12 가정값(구역 A 예고 유입, 검색대 8대 × 400명/시)으로 대기열을 계산 — [예고·가정]
  gimpo  김포에서 혼잡도(L)와 소요시간(W)이 함께 공개되므로 μ̂ = L / W 를 구해 방법을 검증 — [관측]
  icn    인천 T2 실제 대기인원(L)과 추정 처리율 μ̂ 로 대기시간 계산 — [관측 + 추정]

원본 필드 이름은 첫 응답을 보고 FIELD 에 적습니다 (활용가이드와 응답이 다를 수 있음)."""
import sys, json, glob, pathlib, statistics as st
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
MART = ROOT / "data" / "mart"; MART.mkdir(parents=True, exist_ok=True)

FIELD = {   # ← 첫 수집 후 실제 키 이름으로 고치세요
    "icn_t2_queue":   {"time": "occurtime", "zone": "gateId", "people": "waitLength"},
    "kac_time":       {"time": "statsTime", "airport": "airportCode", "segment": "section", "minutes": "waitTime"},
    "kac_congestion": {"time": "statsTime", "airport": "airportCode", "segment": "section", "people": "waitCount"},
}

# ---------- 1. 예고 + 가정 처리능력 → 대기열 (유체 근사) ----------
def fluid_queue(arrivals_per_hour, mu_per_hour, start="06:00", end="12:00", step_min=1, L0=0.0):
    """시간대별 유입(명/시)이 처리능력을 넘는 만큼 줄이 쌓이고, 남는 처리능력만큼 줄어든다.
    무작위 도착에 의한 작은 줄은 잡지 못하므로 '넘친 인원 때문에 생기는 대기'의 최소값이다."""
    t0 = pd.Timestamp(f"2000-01-01 {start}"); t1 = pd.Timestamp(f"2000-01-01 {end}")
    rows, L, t = [], L0, t0
    while t < t1:
        lam = arrivals_per_hour.get(t.hour, 0) / 60 * step_min
        mu = mu_per_hour / 60 * step_min
        rows.append({"time": t.strftime("%H:%M"), "arrivals_per_hour": arrivals_per_hour.get(t.hour, 0),
                     "queue_people": round(L), "wait_min": round(L / mu_per_hour * 60, 1)})
        L = max(0.0, L + lam - mu); t += pd.Timedelta(minutes=step_min)
    return pd.DataFrame(rows)

# ---------- 2. 원본 파일 읽기 ----------
def load(api):
    recs = []
    for f in sorted(glob.glob(str(ROOT / "data" / "raw" / api / "*" / "*.json"))):
        j = json.loads(pathlib.Path(f).read_text())
        for r in j["rows"]:
            recs.append({**r, "_collected_at_utc": j["collected_at_utc"]})
    if not recs:
        raise SystemExit(f"{api}: 원본이 없습니다. 먼저 수집하세요.")
    df = pd.DataFrame(recs); fm = FIELD[api]
    missing = [v for v in fm.values() if v not in df.columns]
    if missing:
        raise SystemExit(f"{api}: 응답에 {missing} 키가 없습니다. 실제 키 목록 → {sorted(df.columns)}\n"
                         f"analysis/littles_law.py 의 FIELD['{api}'] 를 고치세요.")
    df = df.rename(columns={v: k for k, v in fm.items()})
    for c in ("people", "minutes"):
        if c in df: df[c] = pd.to_numeric(df[c], errors="coerce")
    return df

# ---------- 3. 김포 검증: μ̂ = L / W ----------
def gimpo_calibration(airport="GMP"):
    """같은 공항·구간·시각의 혼잡도 인원(L)과 소요시간(W)을 맞춰 처리율 μ̂ = L / (W/60) 을 구한다.
    μ̂ 가 시간대별로 크게 흔들리지 않으면(변동계수 작음) '인원 ÷ 처리율 = 시간' 방법이 김포에서 성립한다."""
    L = load("kac_congestion"); W = load("kac_time")
    key = ["time", "airport", "segment"]
    m = L.merge(W, on=key, suffixes=("_L", "_W"))
    m = m[(m.airport == airport) & (m.minutes > 0) & (m.people > 0)].copy()
    m["mu_hat_per_hour"] = m.people / (m.minutes / 60)
    s = m.groupby("segment").mu_hat_per_hour.agg(["count", "median", "mean", "std"])
    s["cv"] = s["std"] / s["mean"]                       # 0.3 이하이면 안정적이라고 판단(팀 기준)
    s["verdict"] = s.cv.map(lambda v: "방법 성립" if v <= 0.3 else "변동 큼 — 혼잡도 정의 확인")
    s.to_json(MART / "gimpo_calibration.json", orient="index", force_ascii=False, indent=1)
    return s

# ---------- 4. 인천 T2: 관측 L 과 추정 μ̂ 로 W ----------
def mu_from_queue(q, arrivals_per_hour, min_queue=50):
    """줄이 남아 있는 동안은 검색대가 쉬지 않으므로, 그때의 처리율이 곧 처리능력이다.
    처리율 = 유입(예고) − 대기인원 증가율.  q: time(분 단위 Timestamp), people 열."""
    q = q.sort_values("time").copy()
    q["dL_per_hour"] = q.people.diff() / (q.time.diff().dt.total_seconds() / 3600)
    q["lam"] = q.time.dt.hour.map(arrivals_per_hour)
    busy = q[(q.people >= min_queue) & q.lam.notna() & q.dL_per_hour.notna()]
    est = (busy.lam - busy.dL_per_hour).clip(lower=0)
    return float(est.median()) if len(est) else None

def icn_wait(arrivals_by_zone=None, mu_fallback=None):
    q = load("icn_t2_queue")
    q["time"] = pd.to_datetime(q["time"].astype(str), errors="coerce")
    out = []
    for zone, g in q.groupby("zone"):
        lam = (arrivals_by_zone or {}).get(zone, {})
        mu = mu_from_queue(g, lam) if lam else None
        state = "관측 L + 추정 μ̂"
        if not mu:
            mu, state = mu_fallback, "관측 L + 가정 μ"
        if not mu: continue
        g = g.assign(wait_min=(g.people / mu * 60).round(1), mu_per_hour=round(mu), data_state=state)
        out.append(g[["time", "zone", "people", "mu_per_hour", "wait_min", "data_state"]])
    df = pd.concat(out) if out else pd.DataFrame()
    if len(df):
        df.assign(time=df.time.astype(str)).to_json(MART / "icn_t2_wait.json", orient="records", force_ascii=False)
    return df

if __name__ == "__main__":
    mode = (sys.argv[1:] or ["demo"])[0]
    if mode == "demo":
        A = {6: 1700, 7: 3100, 8: 4120, 9: 2700, 10: 1950, 11: 1000}   # V12 p.7 구역 A 예고 (가상 구역)
        df = fluid_queue(A, mu_per_hour=8 * 400)                          # V12 가정: 8대 × 400명/시
        df["data_state"] = "예고 + 가정"
        df.to_json(MART / "demo_zoneA_wait.json", orient="records", force_ascii=False)
        print(df[df.time.str.endswith(("00", "15", "30", "45"))].query("'08:00' <= time <= '10:30'").to_string(index=False))
        print("최대 대기:", df.wait_min.max(), "분 @", df.loc[df.wait_min.idxmax(), "time"])
    elif mode == "gimpo":
        print(gimpo_calibration())
    elif mode == "icn":
        print(icn_wait(mu_fallback=float(sys.argv[2]) if len(sys.argv) > 2 else None).tail(20))
