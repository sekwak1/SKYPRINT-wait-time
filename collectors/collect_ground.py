"""공항까지 가는 길(지상 구간) 수집 — collect_all.py와 같은 폴더에 둡니다.

  kakao_car     카카오모빌리티 자동차 길찾기 (실시간)     매 실행마다  · 출발지 3곳 → 인천공항 T2
  kakao_future  카카오모빌리티 미래 운행 정보 길찾기      하루 1번     · 내일 05:00~09:30 30분 간격 예측
  tmap_transit  TMAP 대중교통 경로                      하루 1번     · 내일 05:30~09:00 30분 간격 시간표 경로

12/22 보강: GitHub 서버에서 카카오 접속이 하루 통째로 막히는 날이 있어(12/14·18·20·22),
  - 카카오 호출을 3번까지 다시 시도하고(2·4초 쉬고), 실패 원인을 끝까지 남깁니다.
  - 그래도 안 되면 같은 출발지를 TMAP 자동차 길찾기로 받아 provider="tmap"으로 표시해 둡니다.
    (카카오와 TMAP은 계산이 달라 섞지 않습니다 — ground.json에서 car_tmap으로 따로 집계)
  - 하루 1번 작업은 '성공한 행이 있는 파일'만 끝난 것으로 봅니다(전부 실패한 날은 다음 실행에서 다시 받음).

필요한 GitHub Secrets:  KAKAO_REST_KEY, TMAP_APP_KEY   (없으면 그 부분만 건너뜀)
실행:  python collectors/collect_ground.py            (자동차 실시간 + 필요하면 하루 1번 작업)
       python collectors/collect_ground.py --daily    (하루 1번 작업을 지금 강제로)
"""
import os, sys, json, time, datetime as dt
import requests
from common import spend, save_raw, now_utc, KST, RAW

# 출발지는 개인 주소 대신 역 좌표를 씁니다(경도 x, 위도 y). 바꾸고 싶으면 여기만 고치세요.
ORIGINS = {
    "east":    {"name": "청량리역", "x": 127.0469, "y": 37.5804},    # 시연 페르소나 '서울 동부'
    "south":   {"name": "수원역",   "x": 127.0001, "y": 37.2664},    # '경기 남부'
    "incheon": {"name": "인천대입구역", "x": 126.6392, "y": 37.3863}, # '인천 송도'
}
DEST = {"name": "인천공항 제2여객터미널", "x": 126.4334, "y": 37.4682}   # 대기 데이터(T2)와 같은 터미널

KAKAO = "https://apis-navi.kakaomobility.com/v1"
TMAP = "https://apis.openapi.sk.com/transit/routes"
TMAP_CAR = "https://apis.openapi.sk.com/tmap/routes?version=1&format=json"
LIMIT = {"kakao_car": 10000, "kakao_future": 5000, "tmap_transit": 60, "tmap_car": 1000}   # 하루 한도(카카오 공식 무료 쿼터 / TMAP은 보수적으로)


def kakao(path, params, tries=3):
    """카카오 호출 — 접속 오류·5xx면 2·4초 쉬고 다시. 마지막 오류는 원인까지 담아 올림."""
    k = os.environ.get("KAKAO_REST_KEY"); last = None
    for i in range(tries):
        try:
            r = requests.get(f"{KAKAO}/{path}", headers={"Authorization": f"KakaoAK {k}"}, params=params, timeout=15)
            if r.status_code < 500:
                r.raise_for_status()
                return r.json()
            last = f"HTTP {r.status_code} {r.text[:200]}"
        except requests.HTTPError:
            raise                                   # 4xx(키·쿼터 문제)는 다시 해도 같음
        except requests.RequestException as e:
            last = f"{type(e).__name__}: {e}"
        if i < tries - 1:
            time.sleep(2 * (i + 1))
    raise RuntimeError(last)


def tmap_car(o):
    """TMAP 자동차 길찾기(실시간 교통 반영) — 카카오가 막힌 날의 대체. 소요(초)·거리(m)만 받음."""
    k = os.environ.get("TMAP_APP_KEY")
    if not k:
        raise RuntimeError("TMAP_APP_KEY 없음")
    spend("tmap_car", LIMIT["tmap_car"])
    r = requests.post(TMAP_CAR, timeout=20, headers={"appKey": k, "accept": "application/json", "content-type": "application/json"},
                      json={"startX": str(o["x"]), "startY": str(o["y"]), "endX": str(DEST["x"]), "endY": str(DEST["y"]),
                            "reqCoordType": "WGS84GEO", "resCoordType": "WGS84GEO", "searchOption": "0", "totalValue": 2})
    r.raise_for_status()
    pr = r.json()["features"][0]["properties"]
    return pr.get("totalTime"), pr.get("totalDistance")


def car_now():
    rows = []
    for pid, o in ORIGINS.items():
        spend("kakao_car", LIMIT["kakao_car"])
        try:
            j = kakao("directions", {"origin": f"{o['x']},{o['y']}", "destination": f"{DEST['x']},{DEST['y']}",
                                     "priority": "RECOMMEND", "summary": "true"})
            rt = j["routes"][0]
            rows.append({"persona": pid, "origin": o["name"], "result_code": rt["result_code"],
                         "duration_s": rt.get("summary", {}).get("duration"), "distance_m": rt.get("summary", {}).get("distance"),
                         "depart_kst": now_utc().astimezone(KST).strftime("%Y-%m-%dT%H:%M")})
        except Exception as e:
            err = str(e)[-400:]                     # 원인(…Caused by …)은 뒤쪽에 있어서 끝부분을 남김
            row = {"persona": pid, "error": err}
            try:
                dur, dist = tmap_car(o)
                row = {"persona": pid, "origin": o["name"], "provider": "tmap", "result_code": 0, "duration_s": dur, "distance_m": dist,
                       "depart_kst": now_utc().astimezone(KST).strftime("%Y-%m-%dT%H:%M"), "kakao_error": err}
            except Exception as e2:
                row["tmap_error"] = str(e2)[-200:]
            rows.append(row)
    save_raw("kakao_car", rows, {"dest": DEST})


def slots(day, start, end, step=90):
    t = dt.datetime.combine(day, dt.time(*start), KST)
    while t.time() <= dt.time(*end):
        yield t
        t += dt.timedelta(minutes=step)


def car_future(day):
    rows = []
    for t in slots(day, (5, 0), (9, 30)):
        for pid, o in ORIGINS.items():
            spend("kakao_future", LIMIT["kakao_future"])
            try:
                j = kakao("future/directions", {"origin": f"{o['x']},{o['y']}", "destination": f"{DEST['x']},{DEST['y']}",
                                                "departure_time": t.strftime("%Y%m%d%H%M"), "priority": "RECOMMEND", "summary": "true"})
                rt = j["routes"][0]
                rows.append({"persona": pid, "depart_kst": t.strftime("%Y-%m-%dT%H:%M"), "result_code": rt["result_code"],
                             "duration_s": rt.get("summary", {}).get("duration"), "distance_m": rt.get("summary", {}).get("distance")})
            except Exception as e:
                rows.append({"persona": pid, "depart_kst": t.strftime("%Y-%m-%dT%H:%M"), "error": str(e)[-400:]})
    save_raw("kakao_future", rows, {"target_day": day.isoformat(), "dest": DEST})


def transit(day):
    k = os.environ.get("TMAP_APP_KEY")
    rows = []
    for t in slots(day, (5, 30), (9, 0)):
        for pid, o in ORIGINS.items():
            spend("tmap_transit", LIMIT["tmap_transit"])
            try:
                r = requests.post(TMAP, timeout=30, headers={"appKey": k, "accept": "application/json", "content-type": "application/json"},
                                  json={"startX": str(o["x"]), "startY": str(o["y"]), "endX": str(DEST["x"]), "endY": str(DEST["y"]),
                                        "count": 5, "lang": 0, "format": "json", "searchDttm": t.strftime("%Y%m%d%H%M")})
                r.raise_for_status()
                its = r.json().get("metaData", {}).get("plan", {}).get("itineraries", [])
                rows.append({"persona": pid, "depart_kst": t.strftime("%Y-%m-%dT%H:%M"), "options": [{
                    "total_s": it.get("totalTime"), "walk_s": it.get("totalWalkTime"), "transfers": it.get("transferCount"),
                    "fare": (it.get("fare", {}).get("regular", {}) or {}).get("totalFare"),
                    "legs": [{"mode": lg.get("mode"), "route": lg.get("route"), "s": lg.get("sectionTime"),
                              "from": (lg.get("start") or {}).get("name"), "to": (lg.get("end") or {}).get("name")} for lg in it.get("legs", [])],
                } for it in its]})
            except Exception as e:
                rows.append({"persona": pid, "depart_kst": t.strftime("%Y-%m-%dT%H:%M"), "error": str(e)[:200]})
    save_raw("tmap_transit", rows, {"target_day": day.isoformat(), "dest": DEST})


def done_for(api, day):
    """그 날짜(target_day)를 이미 받아 뒀는지 — 하루 1번 작업이 중복되지 않게."""
    for f in (RAW / api).glob("*/*.json"):
        try:
            j = json.loads(f.read_text())
            if j["meta"].get("target_day") == day.isoformat() and any("error" not in r for r in j.get("rows", [])):
                return True                         # 전부 실패한 파일은 '받은 것'으로 치지 않음 → 다음 실행에서 다시
        except Exception:
            pass
    return False


def main():
    now = now_utc().astimezone(KST)
    force = "--daily" in sys.argv
    # 오후 실행이면 '내일 아침'을, 새벽 실행(10시 전)이면 '오늘 아침'의 남은 칸을 받는다
    day = now.date() + dt.timedelta(days=1) if now.hour >= 12 else now.date()
    weekday = day.weekday() < 5                    # 주말 아침은 받지 않음(시연은 평일 기준)
    if os.environ.get("KAKAO_REST_KEY"):
        if 5 <= now.hour < 11 or force:
            car_now()
        if force or (weekday and now.hour >= 12 and not done_for("kakao_future", day)):
            car_future(day)
    else:
        print("[kakao] KAKAO_REST_KEY 없음 — 자동차 수집 건너뜀")
    if os.environ.get("TMAP_APP_KEY"):
        if force or (weekday and now.hour >= 12 and not done_for("tmap_transit", day)):
            transit(day)
    else:
        print("[tmap] TMAP_APP_KEY 없음 — 대중교통 수집 건너뜀")


if __name__ == "__main__":
    main()
