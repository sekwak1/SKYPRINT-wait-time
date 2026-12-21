# SKYPRINT 12월 23일 발표용 데이터

**연결할 파일은 `presentation.json`입니다.** 같은 자료를 표에서 열기 위한 CSV와, 필요한 경우 1회 수집한 승객예고 출처 파일도 제공합니다. 이 브랜치에는 시각화 화면 변경이 없습니다.

## 바로 확인할 예시

[`sample/presentation.json`](sample/presentation.json)은 수집 저장소 커밋 [1128357](https://github.com/sekwak1/SKYPRINT-wait-time/commit/11283570d0d2312605879144757cb1b844f8ac0d)에서 생성한 초기 자료입니다. 발표 대상일은 12월 23일입니다.

| 항목 | 초기 파일의 상태 |
|---|---|
| 승객예고 | `missing` · 23일 예고 미확보 |
| 대기 관측 | `archived` · 12.21 10:50 KST의 T2 보관 관측 |
| 항공편 | `reference` · KE701 09:00, KE703 09:55, 인천 T2→나리타 예정표 |

위 항공편은 예매나 실시간 운항이 확인된 결과가 아닙니다. 변경 시각·게이트·마감은 항공사와 [공항 공식 출발표](https://www.airport.kr/ap_ko/868/subview.do)에서 다시 확인합니다.

## 가장 최근 수집본으로 다시 만들기

Python 3.12와 Git만 있으면 됩니다. 아래 명령은 새 브랜치를 복제한 위치에서 실행합니다. 수집 데이터는 `main`의 별도 읽기용 작업 폴더에서 읽습니다.

```sh
git clone --branch presentation/dec23-data https://github.com/sekwak1/SKYPRINT-wait-time.git
cd SKYPRINT-wait-time
git worktree add --detach ../skyprint-collected origin/main
python3 presentation/build_bundle.py --source ../skyprint-collected --date 2026-12-23 --out ../skyprint-presentation-20261223
```

업데이트된 수집 자료를 사용하려면 브랜치 작업 폴더에서 아래 명령으로 읽기용 체크아웃만 갱신합니다.

```sh
git fetch origin main
git -C ../skyprint-collected switch --detach "$(git rev-parse FETCH_HEAD)"
python3 presentation/build_bundle.py --source ../skyprint-collected --date 2026-12-23 --out ../skyprint-presentation-20261223
```

빌더는 API를 호출하지 않습니다. 수집 파일에서 **대상 날짜가 맞는 최신 예고**, **12.22~23의 05:00 이상 07:00 미만 T2 원천**, **대상일의 최신 출발편 목록**을 읽습니다. 새벽 자료가 비어 있으면 마지막 T2 관측을 보관 관측으로 담고, 예정한 시간대별 공백을 `wait.coverage`에 남깁니다. 다른 날짜의 승객예고를 23일 예고로 대체하지 않습니다.

## 23일 승객예고만 한 번 요청하기

12월 22일 KST에 로컬 수집기를 실행하면 익일(`selectdate=1`), 23일 KST에는 당일(`selectdate=0`) 예고를 요청합니다. 그 밖의 날짜에는 호출 전에 멈춥니다. 이미 `DATA_GO_KR_KEY`가 실행 환경에 설정된 경우 다음을 실행합니다.

```sh
python3 presentation/fetch_forecast.py --date 2026-12-23 --out ../t2-forecast-20261223.json
python3 presentation/build_bundle.py --source ../skyprint-collected --date 2026-12-23 --forecast-file ../t2-forecast-20261223.json --out ../skyprint-presentation-20261223
```

키가 없으면 [인천공항 공식 예고표](https://www.airport.kr/ap_ko/883/subview.do)에서 대상일과 T2를 확인해 아래 형식으로 옮긴 후 빌더만 실행할 수 있습니다. 공식 자료를 직접 확인한 시각을 함께 기록합니다.

### 선택 사항 — GitHub Actions의 등록된 키 사용

현재 브랜치의 Actions 설정은 기본 브랜치와 같습니다. [수동 실행 변경안](collect-wait.patch)은 워크플로 수정 권한이 있는 팀원이 **이 기능 브랜치**에서 적용할 수 있도록 제공합니다. 적용 전에는 Actions에서 아래 입력이 나타나지 않습니다.

```sh
git apply --check presentation/collect-wait.patch
git apply presentation/collect-wait.patch
```

권한 있는 팀원이 이 브랜치에만 변경을 반영하면, **Actions → collect-wait → Run workflow**에서 브랜치를 고른 뒤 `presentation_mode=fetch-forecast`, `presentation_date=2026-12-23`을 선택하는 형태입니다. `package`는 기존 수집 원본을 읽어 묶기만 합니다. 발표 모드는 `skyprint-presentation` 산출물을 올리고, Git 푸시나 일반 반복 수집·민간 길찾기 호출을 하지 않습니다. [수동 실행 권한과 브랜치 조건](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)을 적용 전 확인하세요.

별도 파일을 사용하는 경우, 수집 시각과 원천과 같은 키를 유지합니다. 아래 구조는 형식 설명용입니다. 숫자 예시를 실제 예고로 게시하지 마세요.

```json
{
  "collected_at_utc": "2026-12-22T09:10:00+00:00",
  "rows": [{"adate": "20261223", "atime": "05_06", "t2dg1": null, "t2dg2": null}]
}
```

```sh
python3 presentation/build_bundle.py --source ../skyprint-collected --date 2026-12-23 --forecast-file /path/to/forecast.json --out ../skyprint-presentation-20261223
```

## 시각화에서 읽는 규칙

스키마는 `skyprint.presentation/v1`, 시간대는 KST입니다. `source_commit`은 묶음에 사용한 수집 저장소 커밋입니다.

| JSON | 단위·의미 | 상태 해석 |
|---|---|---|
| `forecast.hours` | 시간당 예상 인원. 각 시간의 DG1·DG2 숫자 | `ready`: 24시간 두 구역이 채워짐. `partial`: 일부 미제공. `missing`: 대상일 예고 없음 |
| `wait.snapshot.gates` | 한 관측 시점의 게이트별 대기 분과 인원 | `observed`: 23일 아침 관측. `archived`: 이전 날짜 또는 보관본. `missing`: 관측 없음 |
| `wait.rows`, `wait.coverage` | 22~23일 새벽 원천 관측과 30분 구간별 고유 관측 시점 수 | 0시점은 관측 공백입니다. 대기시간 0분으로 표시하지 않습니다. 구간은 시작 시각 포함·종료 시각 제외입니다. |
| `flights.candidates` | 운항사 기준 예정표. 예정·변경 시각 분리 | `reference`: 후보 2개 확인. `partial`: 후보 누락 또는 터미널·목적지 불일치. `missing`: 후보 없음. |

`null`은 미확인입니다. 관측 시각은 `wait.snapshot.observed_at_kst`, 예고 대상일은 `forecast.target_date_kst`, 운항 목록 수집 시각은 `flights.source.collected_at_utc`를 사용합니다. 결과 파일의 생성 시각을 관측 시각으로 표시하지 않습니다. 게이트 대기 관측은 탑승수속 전체 소요시간과 별개입니다.

로컬 테스트는 `python3 -m unittest discover -s presentation -v`로 실행합니다.
