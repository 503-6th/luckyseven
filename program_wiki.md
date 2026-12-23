# Codebase 진행 현황

> 코드 확인 기준: 2026-12-22

## 기존 수집 및 저장 흐름

- `placeId.py`: 검색어로 업체 ID를 수집합니다.
- `get_reviews.py`: 업체 ID를 읽어 업체 정보, 메뉴, 상세 정보, 리뷰, 반응을 JSON으로 수집합니다.
- `DB.py`: `store_info.json`을 읽어 MySQL에 저장하고 `restaurants.json`을 생성합니다.
- `restaurant_schema.sql`: MySQL 테이블 구조를 정의합니다.

## `data` 모듈 상태

| 영역 | 상태 | 구현 내용 |
|---|---|---|
| 공통 유틸리티 | 구현 완료 | `common_utils.py`가 실행 당시 현재 경로의 `scraper` 데이터 폴더와 `logs` 로그 폴더, JSON 백업과 기존 JSON 데이터 읽기를 제공합니다. 잘못된 JSON은 빈 데이터로 덮어쓰지 않고 오류로 드러냅니다. |
| 선택자·대기시간 관리 | 구현 완료 | `selector_manager.py`가 스크립트 위치의 `html_selectors.json`을 읽습니다. 페이지 선택자와 고정/랜덤 `sleep` 시간을 설정 파일에서 관리합니다. 각 선택자의 용도와 HTML 예시는 `data/html_selectors.md`를 참고합니다. |
| 수집 기능 | 구현 완료 | `scraper.py`에 업체 ID·카테고리, 업체 홈, 메뉴, 상세정보, 리뷰, 반응 수집 함수가 있습니다. ID 단계에서 수집한 카테고리는 `restaurants.category`에 저장합니다. |
| 실행·저장 흐름 | 구현 완료 | `main()`이 DB에서 대기 업체를 조회·선점하고, 업체별 수집 결과를 DB에 저장한 뒤 JSON 백업을 기록합니다. Chrome은 업체별로 종료합니다. |
| DB 입력 연결 | 구현 완료 | MySQL이 업체 수집 상태와 중복 검사의 기준 저장소입니다. JSON은 백업으로 유지하며, 기존 JSON 데이터는 DB에 한 번만 이관합니다. |

`data/scraper.py`는 DB의 `restaurant_collection_state`를 이용해 대기·진행·완료·실패 상태를 관리합니다. 진행 중인 업체는 DB에서 원자적으로 선점하며, 24시간 이상 갱신되지 않은 선점은 재시도 대상으로 조회합니다.

`place_id_list2.json` 백업은 `store`(place ID), `category` 객체 배열로 저장하며, 기존 문자열 배열도 최초 DB 이관 시 읽을 수 있습니다. 최초 실행 시 기존 `place_id_list2.json`과 `store_info.json`을 DB로 이관하고, 이후 수집 여부 판별은 JSON을 읽지 않습니다.

DB 저장·통계 전에 허용 목록의 `restaurants.category`와 `restaurants.working_time` 컬럼을 확인하고, 누락된 컬럼만 추가합니다. 상태·이관 테이블 자동 생성 및 컬럼 추가에는 각각 `CREATE TABLE`, `ALTER TABLE` 권한이 필요합니다.

## 실행 환경 및 설치 라이브러리

- Python: 프로젝트 설정 기준 **Python 3.12 이상** (`pyproject.toml`).
- `data/scraper.py`만 실행할 때 필요한 외부 패키지:
  - `selenium`: Chrome 브라우저 자동화.
  - `mysql-connector-python`, `python-dotenv`: DB에서 수집 대상을 조회하고 결과를 저장합니다.
- 기존 스크립트까지 실행할 때 추가되는 패키지:

| 스크립트 | 설치할 패키지 | 용도 |
|---|---|---|
| `placeId.py`, `get_reviews.py`, `reviews.py` | `selenium` | Chrome 자동화 및 동적 페이지 대기 |
| `placeId.py` | `pandas` | 코드에서 import 중입니다(현재 ID 수집 로직에서는 직접 사용하지 않음). |
| `getname.py` | `selenium`, `pandas` | Chrome 자동화 및 데이터 처리 |
| `DB.py` | `mysql-connector-python`, `python-dotenv` | MySQL 연결 및 `.env` 설정 로드 |
| `check_db.py` | `mysql-connector-python`, `pandas` | DB 확인 스크립트를 실행할 때 필요 |

`DB.py`는 Python 패키지 외에 접속 가능한 MySQL 서버, 스키마 생성, 프로그램 폴더의 `.env` 설정도 필요합니다. Selenium 크롤링에는 Chrome 브라우저도 설치되어 있어야 합니다.

필요한 크롤러/DB 패키지만 설치하려면 프로젝트 폴더에서 다음을 실행합니다.

```powershell
py -3.12 -m pip install selenium pandas mysql-connector-python python-dotenv
```

`data/scraper.py`의 DB 기반 수집 흐름에는 Selenium과 MySQL 연결 패키지가 필요합니다. 저장소의 `uv.lock`에 맞춰 프로젝트 전체 의존성을 설치하는 `uv sync`도 가능합니다.

## 프로그램 메뉴 (`main.py`)

```powershell
py -3.12 main.py
```

초기 메뉴에서 원하는 기능을 선택합니다.

1. **데이터 수집**: 기존 크롤링 메뉴로 이동합니다.
   1. **매장 정보 수집**: 검색어를 입력해 업체 ID를 DB에 중복 없이 등록하고 JSON 백업을 갱신합니다.
   2. **리뷰 데이터 수집**: DB에서 완료되지 않은 업체를 조회해 기본 정보, 메뉴, 상세 정보, 리뷰, 반응을 수집합니다. 리뷰 수집 중 DB에 이미 있는 리뷰를 만나면 해당 업체의 리뷰 수집을 멈춥니다. 업체 수집이 끝나면 다음 업체를 계속 수집할지 확인하며, `y`/`yes` 외의 입력이나 입력 종료는 남은 수집을 끝냅니다.
   3. **place ID 및 리뷰 데이터 모두 수집**: 검색어로 place ID를 등록한 뒤 DB의 대기 업체를 수집합니다.
   4. **모든 업장 데이터 수집**: ID 수집 후 DB에서 수집 대기 업체를 조회해 업체별 확인 없이 계속 수집합니다.
   5. **상위 메뉴로 돌아가기**
2. **백업 파일 만들기**: 현재 DB의 모든 기본 테이블 행을 `scraper/database_backup/`의 테이블별 JSON과 `manifest.json`으로 내보냅니다. 업체별 DB 리뷰도 `scraper/reviews/{place_id}_reviews.json` 형식으로 전체 내보내고, 업체 ID·카테고리 백업을 함께 갱신합니다. 테이블 행과 리뷰는 배치로 읽고 JSON 파일은 임시 파일 기록 후 교체합니다.
3. **통계**: MySQL DB에 저장된 전체 리뷰 수, 업체 수, 카테고리별 업체 수, reaction 종류 수, 업체별 평균 리뷰 수와 모집단 분산을 조회합니다. 카테고리가 비어 있는 업체는 `미분류`로 집계하며, 평균과 분산은 리뷰가 없는 업체도 0건으로 포함해 계산합니다. 수집 결과는 각 업체 수집이 끝날 때 DB에 저장됩니다.
4. **나가기**

수집 JSON은 실행 경로의 `scraper` 폴더에 백업되고 로그는 `logs` 폴더에 날짜별로 기록됩니다. 신규 ID는 DB에 먼저 등록되고, 수집 결과는 DB 트랜잭션 성공 후 JSON 백업에 기록됩니다. 업체 수집 상태와 완료 여부는 `restaurant_collection_state` 테이블에 저장됩니다. 기존 JSON 이관은 `collection_migrations` 테이블의 완료 표식을 이용해 한 번만 실행됩니다.

## 수정 내용과 확인 방식

- `SelectorManager`의 기본 설정 경로를 `.data/html_selectors.json`에서 실제 `data/html_selectors.json` 위치로 고쳤습니다.
- 스크립트의 하드코딩 선택자를 설정 파일 조회로 바꾸고, 누락된 페이지네이션 선택자를 추가했습니다.
- 크롤링의 고정 대기 및 랜덤 대기 시간을 `html_selectors.json`의 `waits` 항목으로 이동했습니다. 범위형 대기는 `[최소, 최대]` 초 단위로 설정합니다.
- 크롤링 JSON과 DB 결과 경로를 실행 당시 현재 경로의 `scraper` 폴더로 통일하고, 로그는 별도 `logs` 폴더에 날짜별로 기록합니다.
- 리뷰 저장 호출을 `common_utils.save_review_json()`으로 연결하고, ID부터 최종 저장까지 실행하는 `main()`을 추가했습니다.
- 기존 코드가 정의하지 않은 `save_review_json(...)` 호출, 중복 함수 정의, 손상된 JSON을 빈 목록으로 무시하던 동작을 수정했습니다.
- 각 주요 변경 지점에는 수정 이유와 변경 전 원문을 코드 주석으로 남겼습니다.

Python 구문 및 선택자 JSON 검사, 선택자 로드, JSON 저장/중복 필터 테스트는 통과했습니다. 다만 현재 선택된 Python 환경에 Selenium이 설치되어 있지 않아 실제 Chrome으로 네이버 페이지를 수집하는 통합 검증은 아직 하지 못했습니다.

## 남은 작업

1. 프로젝트 의존성을 설치한 환경에서 `python data\scraper.py`를 실행해 Chrome/WebDriver와 페이지 선택자를 확인합니다.
2. 테스트용 업체 1개로 ID 로드부터 JSON 생성까지 검증하고 `store_info.json` 구조가 `DB.py` 입력과 일치하는지 확인합니다.
3. 실제 MySQL 환경에서 `DB.py` 실행 및 저장 결과를 확인합니다.
4. 페이지 구조가 바뀌면 `data/html_selectors.json`을 먼저 갱신하고 수집 결과를 재검증합니다.
