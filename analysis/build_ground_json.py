"""data/raw(kakao_car·kakao_future·tmap_transit) → data/mart/ground.json   (시연 페이지가 읽는 지상 구간 분포)

  car.<persona>.by_slot   출발 시각 15분 칸별 실측 소요(분): 표본 수, 중앙값, p90, 최소, 최대   [관측]
  car.<persona>.future    카카오 미래 운행 예측 vs 같은 칸 실측 중앙값                      [예측 vs 관측]
  transit.<persona>       출발 시각별 가장 빠른 경로 3개(총 소요, 도보, 환승, 수단 요약)     [시간표 경로]
"""
import json, glob, pathlib, statistics as st
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW, MART = ROOT / "data" / "raw", ROOT / "data" / "mart"
MART.mkdir(parents=True, exist_ok=True)


def files(api):
    for f in sorted(glob.glob(str(RAW / api / "*" / "*.json"))):
        yield json.loads(pathlib.Path(f).read_text())


def slot15(hhmm):
    h, m = map(int, hhmm.split(":")); m = (h * 60 + m) // 15 * 15
    return f"{m // 60:02d}:{m % 60:02d}"


def q(a, p):
    a = sorted(a); return a[min(len(a) - 1, int(p * len(a)))]


car, car_tmap, days = {}, {}, set()
for j in files("kakao_car"):
    for r in j["rows"]:
        if r.get("result_code") != 0 or not r.get("duration_s"):
            continue
        d = datetime.fromisoformat(r["depart_kst"])
        if d.weekday() >= 5:                       # 시연은 평일 아침 기준 — 주말은 따로 보고 싶으면 이 줄 제거
            continue
        days.add(r["depart_kst"][:10])
        if r.get("provider") == "tmap":            # 카카오가 막힌 날의 TMAP 대체값 — 계산이 달라 따로 집계
            car_tmap.setdefault(r["persona"], {}).setdefault(slot15(r["depart_kst"][11:16]), []).append(r["duration_s"] / 60)
            continue
        car.setdefault(r["persona"], {}).setdefault(slot15(r["depart_kst"][11:16]), []).append(r["duration_s"] / 60)

out_car = {}
for pid, sl in car.items():
    out_car[pid] = {"by_slot": [{"hhmm": k, "n": len(v), "p50": round(st.median(v), 1), "p90": round(q(v, .9), 1),
                                 "min": round(min(v), 1), "max": round(max(v), 1)} for k, v in sorted(sl.items())], "future": []}

out_car_tmap = {pid: {"by_slot": [{"hhmm": k, "n": len(v), "p50": round(st.median(v), 1), "p90": round(q(v, .9), 1),
                                   "min": round(min(v), 1), "max": round(max(v), 1)} for k, v in sorted(sl.items())]}
                for pid, sl in car_tmap.items()}

for j in files("kakao_future"):
    for r in j["rows"]:
        if r.get("result_code") != 0:
            continue
        pid, k = r["persona"], slot15(r["depart_kst"][11:16])
        obs = [x for x in out_car.get(pid, {}).get("by_slot", []) if x["hhmm"] == k]
        out_car.setdefault(pid, {"by_slot": [], "future": []})["future"].append(
            {"depart": r["depart_kst"], "pred": round(r["duration_s"] / 60, 1), "obs_p50": obs[0]["p50"] if obs else None})

out_tr = {}
for j in files("tmap_transit"):
    for r in j["rows"]:
        opts = sorted([o for o in r.get("options", []) if o.get("total_s")], key=lambda o: o["total_s"])[:3]
        if not opts:
            continue
        out_tr.setdefault(r["persona"], []).append({"depart": r["depart_kst"], "options": [{
            "min": round(o["total_s"] / 60), "walk": round((o.get("walk_s") or 0) / 60), "transfers": o.get("transfers"),
            "fare": o.get("fare"),
            "modes": " > ".join(f"{l['mode']}{'(' + l['route'] + ')' if l.get('route') else ''}" for l in o["legs"] if l.get("mode") != "WALK")}
            for o in opts]})

res = {"schema": "skyprint.ground/v1",
       "generated_at_kst": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%dT%H:%M"),
       "dest": "인천공항 제2여객터미널", "weekday_days": sorted(days),
       "states": {"car": "관측(카카오 실시간 경로 반복 조회)", "car_tmap": "관측(카카오 접속 실패 시 TMAP 자동차 길찾기 대체)", "future": "예측", "transit": "시간표 경로"},
       "car": out_car, "car_tmap": out_car_tmap, "transit": out_tr}
(MART / "ground.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")))
print(f"ground.json: 평일 {len(days)}일, 자동차 {sum(len(v['by_slot']) for v in out_car.values())}칸, 대중교통 {sum(len(v) for v in out_tr.values())}건")
