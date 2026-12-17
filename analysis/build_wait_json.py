"""data/raw → data/mart/wait.json  (SKYPRINT 시연 페이지·공항 화면이 함께 읽는 파일)

저장소 루트에서:  python analysis/build_wait_json.py
수집(collect_all.py) 다음 단계로 워크플로에 한 줄 추가하면 10분마다 갱신됩니다.

담는 것
  latest           가장 최근 T2 출국장 8곳의 대기인원 L·대기시간 W              [관측]
  observed         스냅샷마다 출국장(DG1/DG2) 합계 L, 평균 W, 처리율 μ̂ = L ÷ W  [관측 + 추정]
  profile          30분 단위 시간대별 중앙값·p90 (기본: 평일 기준, 하위 호환용)   [관측]
  profile_weekday  평일(월~금) 30분 단위 시간대별 중앙값·p90                    [관측]
  profile_weekend  주말(토·일) 30분 단위 시간대별 중앙값·p90                    [관측]
  forecast         인천공항 승객예고 시간대별 출국장 유입 λ (t2dg1, t2dg2)      [예고]
리틀의 법칙: L = λW  →  관측된 L, W로 그 시각의 실효 처리율 μ̂ = L / W 를 얻는다.
레인을 k개 더 열면 같은 줄(L)을 더 큰 μ로 처리 → W' = 바닥값 + (W − 바닥값) × n / (n + k).
"""
import json, glob, pathlib, statistics as st
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW, MART = ROOT / "data" / "raw", ROOT / "data" / "mart"
MART.mkdir(parents=True, exist_ok=True)
KST = timezone(timedelta(hours=9))
PER_LANE = 400      # 레인 1개 시간당 처리 인원 — V12 가정
FLOOR = 6           # 인천 T2 응답의 최소 대기시간(분). 줄이 없어도 6분으로 나옴(관측)


def rows(api):
    for f in sorted(glob.glob(str(RAW / api / "*" / "*.json"))):
        j = json.loads(pathlib.Path(f).read_text())
        for r in j.get("rows") or []:
            yield j["collected_at_utc"], r


def q(a, p):
    a = sorted(a)
    return a[min(len(a) - 1, int(p * len(a)))]


# ---- T2 출국장 대기 (gateId, waitLength=L, waitTime=W, occurtime) ----
snap = {}
for _, r in rows("icn_t2_queue"):
    try:
        t = datetime.strptime(r["occurtime"], "%Y%m%d%H%M%S")
        L, W = float(r["waitLength"]), float(r["waitTime"])
    except (KeyError, ValueError, TypeError):   # 값이 null인 응답(예: '3D센서 점검 및 업데이트')은 관측이 아니므로 건너뜀
        continue
    if W <= 0:                       # 운영 종료 시간대(0분) 제외
        continue
    snap.setdefault(t, {})[r["gateId"]] = (L, W)

observed = []
for t, gates in sorted(snap.items()):
    for zone in ("DG1", "DG2"):
        g = [v for k, v in gates.items() if k.startswith(zone)]
        if not g:
            continue
        L = sum(x[0] for x in g); W = st.mean(x[1] for x in g)
        observed.append({"t": t.strftime("%Y-%m-%dT%H:%M"), "zone": zone, "L": round(L),
                         "W": round(W, 1), "mu": round(L / (W / 60)), "gates": len(g)})


def slot(hhmm):                      # 30분 단위로 반올림
    h, m = map(int, hhmm.split(":")); m = h * 60 + m; m = int(round(m / 30) * 30)
    return f"{m // 60:02d}:{m % 60:02d}"


def build_profile(obs_list):
    prof = {}
    for zone in ("DG1", "DG2"):
        by = {}
        for o in obs_list:
            if o["zone"] == zone:
                by.setdefault(slot(o["t"][11:]), []).append(o)
        items = []
        for k, v in sorted(by.items()):
            ws = [x["W"] for x in v]
            n_days = len({x["t"][:10] for x in v})
            w_p90 = round(q(ws, 0.9), 1) if len(ws) >= 3 else None
            items.append({
                "hhmm": k,
                "W": round(st.median(ws), 1),
                "W_p90": w_p90,
                "n": n_days,
                "L": round(st.median(x["L"] for x in v)),
                "mu": round(st.median(x["mu"] for x in v)),
                "days": n_days,
            })
        prof[zone] = items
    return prof


obs_weekday = [o for o in observed if datetime.fromisoformat(o["t"]).weekday() < 5]
obs_weekend = [o for o in observed if datetime.fromisoformat(o["t"]).weekday() >= 5]

profile_weekday = build_profile(obs_weekday)
profile_weekend = build_profile(obs_weekend)
profile = profile_weekday            # 기존 화면 호환을 위해 기본 profile은 평일 기준 유지

latest = {}
if snap:
    t = max(snap)
    latest = {"t": t.strftime("%Y-%m-%dT%H:%M"),
              "gates": [{"gate": k, "zone": k[:3], "L": round(v[0]), "W": v[1]} for k, v in sorted(snap[t].items())]}

# ---- 승객예고 (adate, atime 'HH_HH', t2dg1, t2dg2) — 가장 최근 수집본의 가장 이른 날짜 ----
fc = {}
for c, r in rows("icn_forecast"):
    if not str(r.get("adate", "")).isdigit():
        continue
    key = (c, r["adate"])
    fc.setdefault(key, {})[int(r["atime"][:2])] = (float(r.get("t2dg1") or 0), float(r.get("t2dg2") or 0))
forecast = {}
if fc:
    c, d = max(fc, key=lambda k: (k[0], -int(k[1])))
    h = fc[(c, d)]
    forecast = {"date": d, "collected_at_utc": c,
                "DG1": [h.get(i, (0, 0))[0] for i in range(24)], "DG2": [h.get(i, (0, 0))[1] for i in range(24)]}

out = {
    "schema": "skyprint.wait/v1",
    "generated_at_kst": datetime.now(KST).strftime("%Y-%m-%dT%H:%M"),
    "per_lane_per_hour": PER_LANE, "floor_min": FLOOR,
    "states": {"L": "관측", "W": "관측", "W_p90": "관측 90분위(표본 3개 미만 null)", "n": "표본 일수",
               "mu": "추정 (L ÷ W)", "profile": "관측 중앙값·p90(평일)",
               "profile_weekday": "관측 중앙값·p90(평일)", "profile_weekend": "관측 중앙값·p90(주말)",
               "forecast": "예고", "lanes": "추정 (μ̂ ÷ 레인당 400명 가정)"},
    "days": sorted({o["t"][:10] for o in observed}),
    "weekday_days": sorted({o["t"][:10] for o in obs_weekday}),
    "weekend_days": sorted({o["t"][:10] for o in obs_weekend}),
    "snapshots": len(snap),
    "latest": latest,
    "profile": profile,
    "profile_weekday": profile_weekday,
    "profile_weekend": profile_weekend,
    "forecast": forecast,
    "observed": observed,
}
(MART / "wait.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
print(f"wait.json: 스냅샷 {len(snap)}개, 평일 {len(out['weekday_days'])}일 / 주말 {len(out['weekend_days'])}일, 최신 {latest.get('t')}")
for label, prof in [("평일", profile_weekday), ("주말", profile_weekend)]:
    for z, p in prof.items():
        print(f"[{label}] {z}", " ".join(f"{x['hhmm']} {x['W']}분(p90:{x['W_p90']},n:{x['n']})" for x in p))