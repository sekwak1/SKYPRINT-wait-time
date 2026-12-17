"""팀 전체용 '현장' 수집 — 사이트가 지금 12월 6일 보관본으로 버티는 실시간 자료를 매일 받습니다.

  wx_metar    공항 날씨 관측 METAR (미국 항공기상센터 AWC, 키 없음)   사이트가 쓰는 공항 ~100곳을 한 번에   25분마다
  wx_taf      공항 예보 TAF   (같은 곳)                                                                  3시간마다
  adsb        항공기 위치 (ADSB.lol, ODbL, 키 없이 IP당 하루 500회)   인천 주변 250해리 매시 + 허브 17곳 오전·오후 한 번씩
  kac_flights 한국공항공사 실시간 운항정보 (15158625, 활용신청 필요)    김포·제주·김해 오늘 출·도착     30분마다
              → 요청 주소가 활용가이드(docx)에만 있어서 GitHub Secret URL_KAC_FLIGHTS 를 넣어야 켜집니다
  icn 하루 확정본  인천 운항 현황(15140153) 오늘 출·도착 전체                     밤 23시대 1번(--icn-final)
              → 주기장·기체 등록번호·게이트·수하물 벨트·최종 상태(출발·도착·지연·결항)가 하루 끝 값으로 남음

AWC·ADSB.lol은 브라우저에서 바로 부를 수 없어서(교차 출처 차단·IP 한도) 여기서 받아 mart로 올립니다.
"""
import os, sys, json, time, datetime as dt
import requests
from common import fetch_all, save_raw, now_utc, KST, RAW, spend

UA = {"User-Agent": "SKYPRINT-student-project/1.0 (github.com/sekwak1/SKYPRINT-wait-time)"}   # AWC 권고: 자동 요청은 이름을 밝힘
# 사이트(data/engine-plan.json stations)가 3D·날씨 칸에 쓰는 공항 ICAO 코드
STATIONS = ("RKSI RKSS RKPC RKPK RKTU RKTN RKJJ RKJB RKPU RKNY RKJY RKPS HAAB NZAA UAAA EHAM PANC KATL OMAA LEBL VTBS YBBN KBOS ZGGG LFPG RPVM WIII "
            "EKCH RJCC VVCR VVDN VIDP KDEN KDFW VTBD OTHH WADD KDTW OMDB KEWR LIRF EDDF RJFF PGUM VVNB EFHK VHHH VTSP RJTT PHNL KIAD KIAH LTFM KJFK "
            "FAOR RJBB WMKK KLAS KLAX EGLL LEMD YMML KMEM VMMC KMIA RPLL KMSP EDDM LIMC RJGG RJAA ROAH KORD ZBAA ZBAD VVPQ LKPR ZSPD KSDF KSEA KSFO "
            "VVTS ZSSS WSSS KSLC PGSN YSSY ZGSZ ZSQD UZTT RCTP LOWW EPWA CYVR CYYZ LSZH KCLT").split()
# 사이트 world-snap.json과 같은 지역 이름·중심
REGIONS = {"icn": (37.45, 126.45), "atl": (33.64, -84.43), "lhr": (51.47, -0.45), "jfk": (40.64, -73.78), "lax": (33.94, -118.41), "fra": (50.03, 8.57),
           "dxb": (25.25, 55.36), "sin": (1.36, 103.99), "hnd": (35.55, 139.78), "syd": (-33.95, 151.18), "gru": (-23.44, -46.47), "jnb": (-26.13, 28.24),
           "ord": (41.9786, -87.9048), "dfw": (32.8968, -97.038), "cdg": (49.009, 2.5541), "yyz": (43.6759, -79.6294), "add": (8.9779, 38.7993)}
AWC = os.environ.get("URL_AWC", "https://aviationweather.gov/api/data")
ADSB = os.environ.get("URL_ADSB", "https://api.adsb.lol/v2/point/{lat}/{lon}/{nm}")
KAC_URL = os.environ.get("URL_KAC_FLIGHTS")
# 요청 항목 이름도 활용가이드 기준으로 바꿀 수 있게: {ap}=공항(GMP), {day}=YYYYMMDD
KAC_PARAMS = os.environ.get("KAC_PARAMS") or '{"schAirportCode": "{ap}", "schDate": "{day}"}'


def last_age_min(api):
    """그 자료를 마지막으로 받은 지 몇 분 됐나(없으면 큰 값)"""
    t = now_utc(); best = None
    for d in sorted((RAW / api).glob("*"))[-2:] if (RAW / api).exists() else []:
        for f in d.glob("*.json"):
            try: s = dt.datetime.strptime(f.name[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
            except ValueError: continue
            best = s if best is None or s > best else best
    return 1e9 if best is None else (t - best).total_seconds() / 60


def awc(kind, every):
    if last_age_min(f"wx_{kind}") < every:
        return
    spend(f"wx_{kind}", 1440)
    r = requests.get(f"{AWC}/{kind}", params={"ids": ",".join(STATIONS), "format": "json"}, headers=UA, timeout=40)
    if not r.ok or not r.text.lstrip().startswith("["):
        raise RuntimeError(f"[wx_{kind}] {r.status_code} {r.text[:160]}")
    save_raw(f"wx_{kind}", r.json(), {"url": f"{AWC}/{kind}", "stations": len(STATIONS)})


def adsb():
    """인천은 매시, 허브 17곳 전체는 오전·오후 첫 실행에 한 번씩 (IP당 하루 500회 — GitHub 실행기는 IP를 나눠 쓰니 넉넉히 아낌)"""
    h = now_utc().astimezone(KST).hour; half = "am" if h < 12 else "pm"
    all_regions = not any(json.loads(f.read_text())["meta"].get("slot") == f"all-{half}" for f in day_files("adsb"))
    if not all_regions and last_age_min("adsb") < 55:
        return
    rows, got = [], {}
    for name, (lat, lon) in (REGIONS.items() if all_regions else [("icn", REGIONS["icn"])]):
        spend("adsb", 450)
        try:
            r = requests.get(ADSB.format(lat=lat, lon=lon, nm=250), headers=UA, timeout=30)
            if r.status_code == 429:
                print("[adsb] 한도 초과(429) — 다음 회차에"); break
            ac = r.json().get("ac") or []
        except Exception as e:
            print(f"[adsb] {name} 실패: {e}"); continue
        got[name] = len(ac)
        for a in ac:
            if a.get("lat") is None: continue
            alt = a.get("alt_baro")
            rows.append([a.get("hex"), (a.get("flight") or "").strip(), a["lat"], a["lon"], round(a.get("track") or 0), 0 if alt == "ground" else alt,
                         1 if alt == "ground" else 0, round(a.get("gs") or 0), a.get("baro_rate") or 0, a.get("t") or "", name])
        time.sleep(1.2)
    if rows:
        save_raw("adsb", rows, {"slot": f"all-{half}" if all_regions else "icn", "regions": got, "fields": "hex,callsign,lat,lon,track,alt_ft,ground,gs_kt,vr_fpm,type,region"})


def day_files(api):
    d = RAW / api / now_utc().astimezone(KST).strftime("%Y%m%d")
    return list(d.glob("*.json")) if d.exists() else []


def kac():
    if not KAC_URL:
        print("[kac_flights] URL_KAC_FLIGHTS 없음 — 건너뜀(따라하기 STEP 3)"); return
    if last_age_min("kac_flights") < 30:
        return
    day = now_utc().astimezone(KST).strftime("%Y%m%d"); rows = []
    for ap in ("GMP", "CJU", "PUS"):
        try:
            got, _ = fetch_all("kac_flights", KAC_URL, json.loads(KAC_PARAMS.replace("{ap}", ap).replace("{day}", day)), 4500)
            rows += [{**x, "_ap": ap} for x in got]
        except (RuntimeError, SystemExit) as e:
            print(e)
    save_raw("kac_flights", rows, {"url": KAC_URL, "date": day})


def icn_final():
    """오늘 인천 출·도착 전체를 하루 끝 값으로 (밤 23시대 1번). 다음 날 아침 '어제' 값과 함께 하루 운항 실적이 됩니다."""
    # 23시대 실행이 GitHub 지연으로 자정을 넘겨 깨어나도(예: 12/16 분이 12/17 03시에 실행) 05시 전이면 '어제' 확정본을 받는다
    now = now_utc().astimezone(KST)
    if now.hour >= 23: day = now.strftime("%Y%m%d")
    elif now.hour < 5: day = (now - dt.timedelta(days=1)).strftime("%Y%m%d")
    else: return
    if any(json.loads(f.read_text())["meta"].get("slot") == "final" for f in RAW.glob(f"icn_flights/*/*_{day}.json")):
        return
    from collect_extra import FLIGHTS, ARR_URL, save_day
    for api, url in (("icn_flights", FLIGHTS["url"]), ("icn_arr_flights", ARR_URL)):
        p = {"searchdtCode": FLIGHTS["dtcode"], "searchDate": day, "searchFrom": "0000", "searchTo": "2400", "passengerOrCargo": "P"}
        try:
            rows, _ = fetch_all("icn_flights", url, p, FLIGHTS["limit"])
            save_day(rows, {"url": url, "params": p, "date": day, "slot": "final"}, api)
        except (RuntimeError, SystemExit) as e:
            print(e)


def main(argv):
    jobs = {"metar": lambda: awc("metar", 25), "taf": lambda: awc("taf", 180), "adsb": adsb, "kac": kac}
    if "--icn-final" in argv:
        jobs["final"] = icn_final
    only = [a for a in argv if not a.startswith("--")]
    for name, fn in jobs.items():
        if only and name not in only: continue
        try: fn()
        except (RuntimeError, SystemExit, requests.RequestException, ValueError) as e:
            print(f"[{name}] {e}")                      # 하나가 실패해도 나머지는 계속


if __name__ == "__main__":
    main(sys.argv[1:])
