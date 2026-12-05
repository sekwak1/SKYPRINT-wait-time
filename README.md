# SKYPRINT 대기시간 키트 — 김포공항 방식으로 인천 보안·출국 대기시간 계산

김포공항(한국공항공사)은 탑승수속을 구간으로 나누어 **구간별 평균 체류시간**을 공개합니다.
이 키트는 같은 개념을 인천 데이터로 재현합니다. 현장 관측 없이 공공 API만 씁니다.

```
W = L / μ      (리틀의 법칙)
W 평균 대기시간 · L 줄에 선 인원 · μ 시간당 처리 인원
```

| 단계 | 데이터 | 상태 표기 |
|---|---|---|
| ① 김포에서 방법 검증 | 혼잡도 API의 인원(L) + 소요시간 API의 시간(W) → μ̂ = L ÷ W | 관측 |
| ② 인천 T2 계산 | T2 출국장 대기인원(L, 1분 주기) + 줄이 있는 동안의 처리율 μ̂ | 관측 + 추정 |
| ③ 인천 T1·시나리오 | 승객예고(유입) + 가정 처리능력(검색대 수 × 400명/시) | 예고 + 가정 |

## 1. 키와 주소 준비 (20분)

1. data.go.kr에서 아래 4개를 **활용신청**(개발계정 자동승인).
   - 15161098 인천국제공항공사_출국장 혼잡도_제2여객터미널 조회
   - 15095066 인천국제공항공사_승객예고-출·입국장별
   - 15158950 한국공항공사_공항 소요시간 정보_GW
   - 15159598 한국공항공사_공항 혼잡도 정보_GW
2. 각 페이지의 **참고문서(활용가이드 .docx)**를 내려받아 요청 주소, 파라미터, 응답 키 이름을 확인합니다.
   - 15161098의 요청 주소는 공개 페이지에서 `https://apis.data.go.kr/B551177/statusOfDepartureCongestionT2` 로 확인됨.
     세부 오퍼레이션 경로가 따로 있으면 가이드대로 덧붙입니다.
3. GitHub 저장소 → Settings → Secrets → Actions에 등록:
   `DATA_GO_KR_KEY`(Decoding 키), `URL_ICN_FORECAST`, `URL_KAC_TIME`, `URL_KAC_CONGESTION`

## 2. 첫 수집 (로컬에서 한 번)

```bash
pip install requests pandas
export DATA_GO_KR_KEY="Decoding 키"
export URL_KAC_TIME="가이드의 요청 주소"; export URL_KAC_CONGESTION="..."; export URL_ICN_FORECAST="..."
python collectors/collect_all.py            # data/raw/<api>/<날짜>/<시각>.json 생성
```

첫 응답을 열어 실제 키 이름을 확인하고 `analysis/littles_law.py`의 `FIELD`를 고칩니다.
키가 다르면 계산 스크립트가 실제 키 목록을 보여주며 멈춥니다.

## 3. 자동 수집

`.github/workflows/collect_wait.yml` — 05:00~10:50 KST 10분 간격 + 18:00 KST(승객예고 저녁판).
하루 약 36회 × 4 API. 각 API 한도의 90%에서 자동 중단(`data/budget.json`).

## 4. 계산

```bash
python analysis/littles_law.py demo    # V12 가정값 재현: 구역 A 최대 17.2분 @ 09:00
python analysis/littles_law.py gimpo   # 김포 검증: 구간별 μ̂ 와 변동계수(cv ≤ 0.3이면 방법 성립)
python analysis/littles_law.py icn     # 인천 T2: 관측 대기인원 → 대기시간 (data/mart/icn_t2_wait.json)
python analysis/littles_law.py icn 3200   # 처리율을 추정할 수 없을 때 가정 μ 사용
```

## 해석 주의

- 김포 값(국내선)을 인천(국제선)에 그대로 쓰지 않습니다. 가져오는 것은 **방법**입니다.
- 유체 근사(demo)는 '처리능력을 넘친 인원 때문에 생기는 대기'의 **최소값**입니다. 검색 통과 자체 시간은 따로 더합니다.
- μ̂ 추정은 줄이 50명 이상 남아 있는 시간대만 씁니다(그때 검색대가 쉬지 않는다고 봄).
- 김포 혼잡도 API가 인원(L)을 숫자로 주지 않고 등급만 준다면 ① 검증은 불가 → ② ③만 사용하고 '방법 검증 미완'으로 표기.
- 인천은 네이버 검색에서 출국장별 대기시간을 보여주므로, 같은 시각 몇 차례 화면 값과 계산값을 대조해 오차를 기록하면 좋은 검증이 됩니다.
- 승객예고를 대민 서비스에 쓸 때는 안내 문구를 관리부서와 협의해야 합니다. 과제 시연 범위임을 화면에 표기합니다.
