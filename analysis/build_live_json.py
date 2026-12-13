"""data/raw의 현장 수집 → 사이트가 바로 읽는 mart.

  data/mart/weather.json     공항별 최신 METAR(기온·바람·시정·비행 등급) + 최신 TAF 원문 + 인천 최근 48시간
  data/mart/positions.json   지역별 최신 항공기 위치(사이트 world-snap.json과 같은 배열 형식) + 인천 하루 흐름(매시 대수)
  data/mart/ops_day.json     인천 하루 운항 실적(최근 7일): 편별 예정·변경 시각·상태·주기장·게이트·기체·벨트,
                             같은 기체의 도착→다음 출발(지상 체류·지연 이어짐), 시간대별 지연(15분+)·결항
  data/mart/kr_flights.json  김포·제주·김해 오늘 운항(URL_KAC_FLIGHTS가 있을 때)
자료가 아직 없으면 그 파일만 건너뜁니다.
"""
import json, glob, pathlib, datetime as dt, collections

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW, MART = ROOT / "data" / "raw", ROOT / "data" / "mart"
KST = dt.timezone(dt.timedelta(hours=9))
now = lambda: dt.datetime.now(KST).strftime("%Y-%m-%dT%H:%M")
def files(api): return sorted(glob.glob(str(RAW / api / "*" / "*.json")))
def load(f): return json.loads(pathlib.Path(f).read_text())
def write(name, obj):
    MART.mkdir(parents=True, exist_ok=True); (MART / name).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
    print(f"[{name}] 저장")


def weather():
    fs = files("wx_metar")
    if not fs: return print("[weather] 관측 없음 — 건너뜀")
    latest, icn = {}, []
    for f in fs[-200:]:                               # 25분 간격 × 약 3일
        for m in load(f)["rows"]:
            st = m.get("icaoId"); t = m.get("reportTime") or m.get("obsTime")
            if not st: continue
            vis = m.get("visib")
            rec = {"station": st, "observedAt": t, "temp": m.get("temp"), "wind": m.get("wdir"), "windKt": m.get("wspd"), "gustKt": m.get("wgst"),
                   "visib": vis, "wx": m.get("wxString"), "cover": (m.get("clouds") or [{}])[0].get("cover") if m.get("clouds") else None,
                   "category": m.get("fltCat") or m.get("fltcat"), "raw": m.get("rawOb")}
            if st not in latest or str(t) > str(latest[st]["observedAt"]): latest[st] = rec
            if st == "RKSI": icn.append(rec)
    taf = {}
    for f in files("wx_taf")[-20:]:
        for m in load(f)["rows"]:
            st = m.get("icaoId")
            if st: taf[st] = {"issued": m.get("issueTime"), "raw": m.get("rawTAF")}
    seen, hist = set(), []
    for r in sorted(icn, key=lambda r: str(r["observedAt"])):
        if r["observedAt"] in seen: continue
        seen.add(r["observedAt"]); hist.append(r)
    write("weather.json", {"schema": "skyprint.weather/v1", "state": "관측(AWC METAR) · 예보(TAF)", "generated_at_kst": now(),
                           "source": "미국 항공기상센터 aviationweather.gov", "latest": latest, "taf": taf, "icnHistory": hist[-120:]})


def positions():
    fs = files("adsb")
    if not fs: return print("[positions] 위치 없음 — 건너뜀")
    by_region, saved, hourly = {}, {}, collections.OrderedDict()
    for f in fs[-60:]:
        j = load(f); t = j["collected_at_utc"]
        regs = collections.defaultdict(list)
        for a in j["rows"]: regs[a[10]].append(a[:10])
        for r, acs in regs.items():
            by_region[r] = acs; saved[r] = t
        if "icn" in regs:
            k = dt.datetime.fromisoformat(t).astimezone(KST).strftime("%Y-%m-%dT%H:00")
            hourly[k] = {"air": sum(1 for a in regs["icn"] if not a[6]), "ground": sum(1 for a in regs["icn"] if a[6])}
    write("positions.json", {"schema": "skyprint.positions/v1", "state": "관측(ADSB.lol, ODbL 1.0)", "generated_at_kst": now(),
                             "note": "수신망이 닿는 항공기만 잡힙니다. 지상 신고 위치 포함. 승객·목적지는 없습니다.",
                             "fields": ["hex", "callsign", "lat", "lon", "track", "alt_ft", "ground", "gs_kt", "vr_fpm", "type"],
                             "savedAt": saved, "regions": by_region, "icnHourly": list(hourly.items())[-72:]})


def hm(s):  # '202612131035' → '2026-12-13T10:35'
    s = str(s or ""); return f"{s[:4]}-{s[4:6]}-{s[6:8]}T{s[8:10]}:{s[10:12]}" if len(s) >= 12 else None


def ops_day():
    """같은 날짜(meta.date)의 마지막 '그날' 파일(23시대 final이 있으면 그것)을 출·도착 각각 하나씩"""
    pick = {}
    for api, d in (("icn_flights", "dep"), ("icn_arr_flights", "arr")):
        for f in files(api):
            j = load(f); m = j["meta"]; day = m.get("date")
            col = f.split("/")[-2]
            if not day or col != day: continue        # 그날 당일에 받은 파일만(미래 날짜 미리보기는 상태·주기장이 비어 있음)
            pick[(day, d)] = j["rows"]                # 시간순 정렬이라 마지막이 가장 늦은 값
    days = sorted({k[0] for k in pick})[-7:]
    if not days: return print("[ops_day] 운항 자료 없음 — 건너뜀")
    out = []
    for day in days:
        fl = []
        for d in ("dep", "arr"):
            for x in pick.get((day, d), []):
                if x.get("codeshare") == "Slave": continue
                sch, est = hm(x.get("scheduleDatetime")), hm(x.get("estimatedDatetime"))
                delay = None
                if sch and est:
                    delay = int((dt.datetime.fromisoformat(est) - dt.datetime.fromisoformat(sch)).total_seconds() // 60)
                fl.append({"fn": x.get("flightId"), "dir": d, "al": x.get("airline"), "ap": x.get("airportCode"), "term": {"P01": "T1", "P02": "T1", "P03": "T2"}.get(x.get("terminalId"), x.get("terminalId")),
                           "sch": sch, "est": est, "delay": delay, "status": x.get("remark"), "stand": x.get("fstandPosition") or None, "gate": x.get("gateNumber") or None,
                           "reg": x.get("aircraftRegNo") or None, "type": x.get("aircraftSubtype") or None, "belt": x.get("carousel") or None, "exit": x.get("exitNumber") or None})
        # 같은 기체(등록번호)의 도착 → 다음 출발: 지상 체류 시간과 지연이 이어지는지
        rot, byreg = [], collections.defaultdict(list)
        for f in fl:
            if f["reg"] and (f["est"] or f["sch"]): byreg[f["reg"]].append(f)
        for reg, ev in byreg.items():
            ev.sort(key=lambda f: f["est"] or f["sch"])
            for a, b in zip(ev, ev[1:]):
                if a["dir"] == "arr" and b["dir"] == "dep":
                    ground = int((dt.datetime.fromisoformat(b["est"] or b["sch"]) - dt.datetime.fromisoformat(a["est"] or a["sch"])).total_seconds() // 60)
                    if 0 < ground < 24 * 60:
                        rot.append({"reg": reg, "type": a["type"], "in": a["fn"], "from": a["ap"], "out": b["fn"], "to": b["ap"], "stand": b["stand"] or a["stand"],
                                    "arr": a["est"] or a["sch"], "dep": b["est"] or b["sch"], "ground": ground, "inDelay": a["delay"], "outDelay": b["delay"]})
        hours = collections.defaultdict(lambda: {"n": 0, "late15": 0, "cancel": 0})
        for f in fl:
            if not f["sch"]: continue
            h = hours[(f["dir"], f["sch"][11:13])]; h["n"] += 1
            if f["delay"] is not None and f["delay"] >= 15: h["late15"] += 1
            if (f["status"] or "").startswith("결항"): h["cancel"] += 1
        out.append({"date": f"{day[:4]}-{day[4:6]}-{day[6:]}", "flights": fl, "rotations": sorted(rot, key=lambda r: r["arr"]),
                    "byHour": [{"dir": k[0], "h": int(k[1]), **v} for k, v in sorted(hours.items())],
                    "final": any(load(f)["meta"].get("slot") == "final" for f in files("icn_flights") if f"_{day}" in f)})
    write("ops_day.json", {"schema": "skyprint.ops-day/v1", "state": "관측(공항 발표)", "generated_at_kst": now(),
                           "note": "delay = 변경 시각 − 예정 시각(분). final=false면 그날 23시대 확정본이 아직 없어 오전 값입니다. 코드셰어(Slave) 편은 뺐습니다.",
                           "days": out})


def kr_flights():
    fs = files("kac_flights")
    if not fs: return print("[kr_flights] 자료 없음 — 건너뜀")
    j = load(fs[-1])
    write("kr_flights.json", {"schema": "skyprint.kr-flights/v1", "state": "관측(한국공항공사)", "generated_at_kst": now(), "collected_at_utc": j["collected_at_utc"], "rows": j["rows"]})


if __name__ == "__main__":
    for fn in (weather, positions, ops_day, kr_flights):
        try: fn()
        except Exception as e: print(f"[{fn.__name__}] 실패: {e}")
