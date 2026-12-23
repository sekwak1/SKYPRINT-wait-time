"""data/raw(icn_t1_queue · icn_parking · kac_parking · icn_flights · icn_arr_flights · icn_arr_hall) → data/mart/ 다섯 파일

  t1_wait.json   T1 출국장별 최신 대기(L·W)와 30분 단위 시간대 중앙값        [관측]
  parking.json   인천 주차장(층)별 점유율 최신값·시간대 중앙값, 김포 최신값     [관측]
  flights.json   인천 출발편 D0~D+6: 편명·마스터 편명·예정/변경 시각·터미널·
                 체크인 카운터·게이트·상태 (편명으로 찾기용 색인 포함)          [관측(공항 발표)]
  arrivals.json  인천 도착편 D0~D+6 — flights.json과 같은 모양(귀국 여정)          [관측(공항 발표)]
  arrival_hall.json  도착편별 입국장·내외국인 수(현재 ±2시간)와 입국장별 시간대 인원  [관측(공항 발표)]

API마다 응답 키 이름이 가이드와 조금씩 다를 수 있어, 후보 이름을 여러 개 두고 대소문자 없이 찾습니다.
필요한 키를 하나도 못 찾으면 실제 키 목록을 출력하고 그 파일만 건너뜁니다 → 아래 CAND에 실제 이름을 추가하세요.
저장소 루트에서:  python analysis/build_extra_json.py
"""
import json, glob, pathlib, statistics as st
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW, MART = ROOT / "data" / "raw", ROOT / "data" / "mart"
MART.mkdir(parents=True, exist_ok=True)
KST = timezone(timedelta(hours=9))

CAND = {   # 우리 이름 → 응답에서 찾을 후보 키(대소문자 무시)
    "gate": ["gateId", "gateid", "gate_id"],
    "L": ["waitLength", "waitlength", "waitCount", "waitingCount"],
    "W": ["waitTime", "waittime"],
    "t": ["occurtime", "occurTime", "occurdatetime"],
    "term": ["terminalId", "terminalid", "terminal", "terno"],
    # 주차(인천)
    "floor": ["floor", "parkingName", "parkingArea"],
    "used": ["parking", "parkingCount", "parkCnt"],
    "cap": ["parkingarea", "parkingArea", "totalCount", "totCnt"],
    "pt": ["datetm", "dateTm", "updateTime"],
    # 운항
    "fid": ["fid", "flightUniqId"],
    "fn": ["flightId", "flightid", "flight_id", "flightNo"],
    "master": ["masterFlightId", "masterflightid", "masterFlight", "masterFlightNo"],
    "codeshare": ["codeshare", "codeShare", "codeshareType"],
    "airline": ["airline", "airlineName", "airlineKor"],
    "dest": ["airportCode", "airportcode", "arrAirportCode", "destinationCode"],
    "destName": ["airport", "airportName", "arrAirportName", "destinationName"],
    "std": ["scheduleDatetime", "scheduleDateTime", "scheduledatetime", "scheduleTime", "std"],
    "etd": ["estimatedDatetime", "estimatedDateTime", "changeDatetime", "changeDateTime", "estimatedTime", "etd"],
    "fterm": ["terminalId", "terminalid", "terminal"],
    "counter": ["chkinRange", "chkinrange", "checkinCounter", "checkInCounter"],
    "fgate": ["gateNumber", "gatenumber", "gate"],
    "status": ["remark", "flightStatus", "status", "statusKor"],
}


def pick(r, name):
    low = {k.lower(): k for k in r}
    for c in CAND[name]:
        if c.lower() in low:
            v = r[low[c.lower()]]
            if v not in (None, ""):
                return v
    return None


def files(api):
    for f in sorted(glob.glob(str(RAW / api / "*" / "*.json"))):
        try:
            yield json.loads(pathlib.Path(f).read_text())
        except Exception:
            continue


def num(v):
    try:
        return float(str(v).replace(chr(44), str()).rstrip(chr(43)))
    except (TypeError, ValueError):
        return None


def kst_of(collected_utc):
    return datetime.fromisoformat(collected_utc).astimezone(KST)


def slot(t):   # 30분 칸 'HH:MM'
    return f"{t.hour:02d}:{30 if t.minute >= 30 else 0:02d}"


TERM = {"P01": "T1", "P02": "T1", "P03": "T2"}      # 운항 API 터미널 코드: P01 제1터미널 · P02 탑승동(T1 항공사) · P03 제2터미널


def need(rows, names, label):
    if not rows:
        return False
    if all(pick(rows[0], n) is None for n in names):
        print(f"[{label}] 필요한 키를 찾지 못했습니다. 실제 키: {sorted(rows[0].keys())} → CAND에 추가하세요")
        return False
    return True


# ---------------------------------------------------------------- T1 출국장 대기
def build_t1():
    snaps, latest = {}, None
    for j in files("icn_t1_queue"):
        rows = j.get("rows") or []
        if not need(rows, ["gate", "W"], "icn_t1_queue"):
            continue
        at = kst_of(j["collected_at_utc"])
        gates = []
        for r in rows:
            g, L, W = pick(r, "gate"), num(pick(r, "L")), num(pick(r, "W"))
            if g is None or W is None or W <= 0:      # 운영 종료(0분) 제외
                continue
            gates.append({"gate": g, "zone": str(g).split("_")[0], "L": L, "W": W})
        if gates:
            snaps[at] = gates
            latest = (at, gates)
    if not latest:
        print("[t1_wait] 관측 없음 — 건너뜀"); return
    prof = {}
    for at, gates in snaps.items():
        for g in gates:
            prof.setdefault(g["zone"], {}).setdefault(slot(at), []).append(g["W"])
    out = {"schema": "skyprint.t1-wait/v1", "state": "관측",
           "generated_at_kst": datetime.now(KST).strftime("%Y-%m-%dT%H:%M"),
           "snapshots": len(snaps), "days": sorted({a.date().isoformat() for a in snaps}),
           "latest": {"t": latest[0].strftime("%Y-%m-%dT%H:%M"), "gates": latest[1]},
           "profile": {z: [{"hhmm": s, "W": round(st.median(v), 1), "n": len(v)} for s, v in sorted(d.items())] for z, d in sorted(prof.items())},
           "note": "T1 출국장 1·6은 우선 통로라 공항 혼잡 예측에서 빠질 수 있음. 0분 응답(운영 종료)은 제외."}
    (MART / "t1_wait.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"[t1_wait] 스냅샷 {len(snaps)} · 출국장 {len(prof)}구역 → data/mart/t1_wait.json")


# ---------------------------------------------------------------- 주차
def build_parking():
    icn, prof, latest = {}, {}, None
    for j in files("icn_parking"):
        rows = j.get("rows") or []
        if not need(rows, ["floor", "used"], "icn_parking"):
            continue
        at = kst_of(j["collected_at_utc"])
        lots = []
        for r in rows:
            f, u, c = pick(r, "floor"), num(pick(r, "used")), num(pick(r, "cap"))
            if f is None or u is None or not c:
                continue
            occ = round(min(1.5, u / c), 3)     # 주차 대수가 면 수보다 많을 때가 있음(통로·임시 주차) → 1 넘으면 '만차 초과'
            lots.append({"lot": f, "term": "T2" if "T2" in str(f) else "T1" if "T1" in str(f) else None, "used": int(u), "cap": int(c), "occ": occ,
                         "free": max(0, int(c - u)), "over": u > c, "t": pick(r, "pt")})
            prof.setdefault(f, {}).setdefault(slot(at), []).append(occ)
        if lots:
            latest = (at, lots)
    if latest:
        icn = {"latest": {"t": latest[0].strftime("%Y-%m-%dT%H:%M"), "lots": latest[1]},
               "profile": {f: [{"hhmm": s, "occ": round(st.median(v), 3), "n": len(v)} for s, v in sorted(d.items())] for f, d in sorted(prof.items())}}
    gmp, gprof = None, {}
    for j in files("kac_parking"):            # 김포: parkingAirportCodeName · parkingOccupiedSpace · parkingTotalSpace · parkingCongestion
        rows = j.get("rows") or []
        if not rows:
            continue
        at = kst_of(j["collected_at_utc"]); lots = []
        for r in rows:
            n, u, c = r.get("parkingAirportCodeName"), num(r.get("parkingOccupiedSpace")), num(r.get("parkingTotalSpace"))
            if not n or u is None or not c:
                continue
            occ = round(min(1.5, u / c), 3)
            lots.append({"lot": n, "used": int(u), "cap": int(c), "occ": occ, "free": max(0, int(c - u)), "level": r.get("parkingCongestion"),
                         "t": f"{r.get('sysGetdate', '')}T{str(r.get('sysGettime', ''))[:5]}"})
            gprof.setdefault(n, {}).setdefault(slot(at), []).append(occ)
        if lots:
            gmp = {"latest": {"t": at.strftime("%Y-%m-%dT%H:%M"), "lots": lots},
                   "profile": {f: [{"hhmm": s_, "occ": round(st.median(v), 3), "n": len(v)} for s_, v in sorted(d.items())] for f, d in sorted(gprof.items())}}
    if not icn and not gmp:
        print("[parking] 관측 없음 — 건너뜀"); return
    out = {"schema": "skyprint.parking/v1", "state": "관측", "generated_at_kst": datetime.now(KST).strftime("%Y-%m-%dT%H:%M"),
           "icn": icn or None, "gmp": gmp,
           "note": "occ = 주차 대수 ÷ 전체 면 수(1을 넘으면 면 수보다 많이 댄 것 — 통로·임시 주차). free = 남은 면(0 아래는 0)."}
    (MART / "parking.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"[parking] 인천 {len((icn or {}).get('profile', {}))}곳 · 김포 {len((gmp or {}).get('profile', {}))}곳 → data/mart/parking.json")


# ---------------------------------------------------------------- 운항(출발편)
def hm(v):
    """'202612141030' · '20261214103000' · '1030' → 'YYYY-MM-DDTHH:MM' 또는 'HH:MM'"""
    s = "".join(ch for ch in str(v or "") if ch.isdigit())
    if len(s) >= 12:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}T{s[8:10]}:{s[10:12]}"
    if len(s) == 4:
        return f"{s[:2]}:{s[2:]}"
    return None


def build_flights(api="icn_flights", out_name="flights.json", label="출발편"):
    by_date = {}
    for j in files(api):         # 같은 날짜는 가장 최근 수집이 이김(파일이 시간순)
        rows, day = j.get("rows") or [], (j.get("meta") or {}).get("date")
        if not day or not need(rows, ["fn", "std"], api):
            continue
        by_date[day] = (j["collected_at_utc"], rows)
    if not by_date:
        print(f"[{out_name}] 관측 없음 — 건너뜀"); return
    out_days, index = {}, {}
    for day, (at, rows) in sorted(by_date.items()):
        fl = []
        for r in rows:
            tc = pick(r, "fterm")
            f = {"fn": pick(r, "fn"), "master": pick(r, "master"), "codeshare": pick(r, "codeshare"), "airline": pick(r, "airline"),
                 "dest": pick(r, "dest"), "destName": pick(r, "destName"), "std": hm(pick(r, "std")), "etd": hm(pick(r, "etd")),
                 "term": TERM.get(tc, tc), "termCode": tc, "counter": pick(r, "counter"), "gate": pick(r, "fgate"), "status": pick(r, "status")}
            if not f["fn"] or not f["std"]:
                continue
            fl.append(f)
            iso = f"{day[:4]}-{day[4:6]}-{day[6:]}"
            index.setdefault(str(f["fn"]).upper().replace(" ", ""), []).append([iso, len(fl) - 1])
        out_days[f"{day[:4]}-{day[4:6]}-{day[6:]}"] = {"collected_at_kst": kst_of(at).strftime("%Y-%m-%dT%H:%M"), "flights": fl}
    out = {"schema": "skyprint.flights/v1", "kind": label, "state": "관측(공항 발표)", "generated_at_kst": datetime.now(KST).strftime("%Y-%m-%dT%H:%M"),
           "days": out_days, "index": index,
           "note": "코드셰어 편명은 master(실제 운항편)의 터미널·시각을 쓰세요. etd가 있으면 변경 시각."}
    (MART / out_name).write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(f"[{out_name}] {label} {len(out_days)}일 · {sum(len(d['flights']) for d in out_days.values())}편 → data/mart/{out_name}")


def build_arrivals():
    build_flights("icn_arr_flights", "arrivals.json", "도착편")


# ---------------------------------------------------------------- 입국장(귀국): 도착편별 입국장·내외국인 수
def build_arr_hall():
    latest, hours = None, {}
    for j in files("icn_arr_hall"):
        rows = j.get("rows") or []
        if not rows:
            continue
        at = kst_of(j["collected_at_utc"]); fl = []
        for r in rows:
            k, f = num(r.get("korean")) or 0, num(r.get("foreigner")) or 0
            fl.append({"fn": r.get("flightid"), "from": r.get("airport"), "term": r.get("terno") or (r.get("_q") or {}).get("terno"),
                       "hall": r.get("entrygate"), "gate": r.get("gatenumber"), "sta": hm(r.get("scheduletime")), "eta": hm(r.get("estimatedtime")), "pax": int(k + f), "korean": int(k), "foreigner": int(f)})
            h = hm(r.get("estimatedtime") or r.get("scheduletime"))
            if h and fl[-1]["hall"]:
                hh = h[-5:-3]; key = f"{fl[-1]['term']}|{fl[-1]['hall']}"
                hours.setdefault(key, {}).setdefault(hh, {})[fl[-1]["fn"]] = fl[-1]["pax"]   # 같은 편을 여러 번 받아도 한 번만 센다
        latest = (at, fl)
    if not latest:
        print("[arrival_hall] 관측 없음 — 건너뜀"); return
    out = {"schema": "skyprint.arrival-hall/v1", "state": "관측(공항 발표 · 현재 ±2시간)", "generated_at_kst": datetime.now(KST).strftime("%Y-%m-%dT%H:%M"),
           "latest": {"t": latest[0].strftime("%Y-%m-%dT%H:%M"), "flights": latest[1]},
           "byHour": {k: {h: sum(v.values()) for h, v in sorted(d.items())} for k, d in sorted(hours.items())},
           "note": "입국장(entrygate)별 도착 인원 = 내국인+외국인. byHour는 지금까지 받은 모든 회차를 편 단위로 합친 시간대(도착 예정·변경 시각 기준) 인원."}
    (MART / "arrival_hall.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"[arrival_hall] 도착편 {len(latest[1])} · 입국장 {len(hours)}곳 → data/mart/arrival_hall.json")


if __name__ == "__main__":
    for fn in (build_t1, build_parking, build_flights, build_arrivals, build_arr_hall):
        try:
            fn()
        except Exception as e:             # 한 파일이 실패해도 나머지는 만든다
            print(f"[{fn.__name__}] 실패: {e}")
