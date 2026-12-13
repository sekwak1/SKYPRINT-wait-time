"""data/raw(kma_warn·exim_fx·mofa_alarm) → data/mart/wx_alert.json · fx.json · travel_alert.json  (앱이 바로 읽는 작은 파일 3개)

  wx_alert.json      수도권 기상특보 지금 상태 — 가장 최근 통보문의 '특보 발효현황'을 줄 단위로 나눔          [공식 발표]
  fx.json            한국수출입은행 매매기준율, 통화 1단위당 원 — 오늘(가장 가까운 고시일)과 1년 전            [공식 고시]
  travel_alert.json  외교부 여행경보 — 나라별 가장 높은 단계(1 여행유의 · 2 여행자제 · 3 출국권고 · 4 여행금지) [공식 발표]

응답의 항목 이름은 API 판마다 조금씩 달라서, 여러 후보 이름 중 있는 것을 씁니다(pick).
처음 돌린 뒤 tools/probe_more.py 출력과 비교해 맞지 않으면 아래 *_KEYS만 고치면 됩니다.
"""
import json, glob, re, pathlib
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW, MART = ROOT / "data" / "raw", ROOT / "data" / "mart"
MART.mkdir(parents=True, exist_ok=True)
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST).strftime("%Y-%m-%dT%H:%M")


def latest(api):
    f = sorted(glob.glob(str(RAW / api / "*" / "*.json")))
    return json.loads(pathlib.Path(f[-1]).read_text()) if f else None


def pick(row, *keys):
    low = {k.lower(): v for k, v in row.items()}
    for k in keys:
        if k.lower() in low and low[k.lower()] not in (None, ""):
            return low[k.lower()]
    return None


def write(name, obj):
    (MART / name).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
    print(f"{name}: {str(obj)[:160]}")


# ---- 1. 기상특보: 가장 최근 통보문 하나의 '특보 발효현황' -------------------------------------------
LINE = re.compile(r"^\s*(?:o|○|ㅇ|-|\(\d+\))\s*([가-힣·\s]*?(?:주의보|경보))\s*:\s*(.+?)\s*$")
CAPITAL = re.compile(r"서울|인천|경기")
j = latest("kma_warn")
if j:
    rows = j["rows"]
    msg = max(rows, key=lambda r: (str(pick(r, "tmFc") or ""), int(pick(r, "tmSeq") or 0))) if rows else None
    active = []
    if msg:
        # 발효현황 칸(가이드: t6)이 있으면 그것만, 없으면 모든 글 칸에서 '특보이름 : 구역' 줄을 찾는다
        texts = [pick(msg, "t6")] if pick(msg, "t6") else [v for v in msg.values() if isinstance(v, str)]
        for t in texts:
            for line in str(t).replace("\r", "").split("\n"):
                m = LINE.match(line)
                if m and not any(a["name"] == m.group(1).strip() and a["areas"] == m.group(2) for a in active):
                    active.append({"name": m.group(1).strip(), "areas": m.group(2), "capital": bool(CAPITAL.search(m.group(2)))})
    write("wx_alert.json", {
        "schema": "skyprint.wx-alert/v1", "generated_at_kst": NOW, "collected_at_utc": j["collected_at_utc"],
        "source": "기상청 기상특보 통보문(공공데이터포털 15000415) · 수도권기상청(stnId 109)",
        "state": "공식 발표", "issued": str(pick(msg, "tmFc") or "") if msg else None, "title": pick(msg, "t1", "title") if msg else None,
        "messages_7d": len(rows), "active": active, "capital": [a for a in active if a["capital"]],
        "note": "통보문이 7일 동안 없으면 messages_7d=0, active=[] — '특보 없음'으로 읽지 말고 '최근 통보 없음'으로 읽습니다."})

# ---- 2. 환율: 통화 1단위당 원 ---------------------------------------------------------------
j = latest("exim_fx")
if j and j["rows"]:
    blk = j["rows"][0]

    def rates(b):
        out = {}
        for r in (b or {}).get("rows", []):
            m = re.match(r"([A-Z]{3})(?:\((\d+)\))?", str(r.get("cur_unit", "")))
            if not m:
                continue
            try:
                out[m.group(1).lower()] = round(float(str(r["deal_bas_r"]).replace(",", "")) / int(m.group(2) or 1), 6)
            except ValueError:
                pass
        return out
    write("fx.json", {"schema": "skyprint.fx/v1", "generated_at_kst": NOW, "source": "한국수출입은행 현재환율 · 매매기준율", "state": "공식 고시",
                      "unit": "통화 1단위당 원(JPY도 1엔당)", "today": {"date": (blk.get("today") or {}).get("date"), "krw_per": rates(blk.get("today"))},
                      "year_ago": {"date": (blk.get("year_ago") or {}).get("date"), "krw_per": rates(blk.get("year_ago"))}})

# ---- 3. 여행경보: 나라별 가장 높은 단계 ----------------------------------------------------------
NAME_KEYS = ("country_nm", "countryName", "cntry_nm")
ISO_KEYS = ("country_iso_alp2", "iso_code", "countryIsoAlp2", "country_iso_code")
LVL_KEYS = ("alarm_lvl", "alarmLvl", "alarm_level", "travel_warning_lvl")
REGION_KEYS = ("region_ty", "regionTy", "region_type")
j = latest("mofa_alarm")
if j:
    by = {}
    for r in j["rows"]:
        name, lvl = pick(r, *NAME_KEYS), pick(r, *LVL_KEYS)
        try:
            lvl = int(float(lvl))
        except (TypeError, ValueError):
            continue
        cur = by.get(name)
        if not cur or lvl > cur["level"]:
            by[name] = {"name": name, "iso2": pick(r, *ISO_KEYS), "level": lvl, "region": pick(r, *REGION_KEYS),
                        "remark": (pick(r, "remark", "rmrk") or "")[:200], "written": pick(r, "written_dt", "wrt_dt")}
    write("travel_alert.json", {"schema": "skyprint.travel-alert/v1", "generated_at_kst": NOW, "collected_at_utc": j["collected_at_utc"],
                                "source": "외교부 국가·지역별 여행경보(공공데이터포털 15076237)", "state": "공식 발표",
                                "levels": {"1": "여행유의", "2": "여행자제", "3": "출국권고", "4": "여행금지"},
                                "countries": len(by), "by_name": by})
