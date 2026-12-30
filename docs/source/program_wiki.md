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
| 선택자·대기시간 관리 | 구현 완료 | `selector_manager.py`가 스크립트 위치의 `html_selectors.json`을 읽습니다. 페이지 선택자와 고정/랜덤 `sleep` 시간을 설정 파일에서 관리합니다. 각 선택자의 용도와 HTML 예시는 `docs/source/html_selectors.md`를 참고합니다. |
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



## `data/` 모듈별 기능

> 아래 호출은 사용 예시입니다. 함수는 해당 모듈에서 import된 상태이며, `cursor`·`driver` 예시는 이미 준비되었다고 가정합니다. DB·웹페이지·파일에 접근하는 함수는 실제 데이터에 따라 결과가 달라지고, 쓰기 함수는 DB나 JSON 파일을 변경할 수 있습니다.

### `common_utils.py` — 경로, 로그 및 JSON 공통 처리

- `setup_logging()`: 현재 실행 경로를 기준으로 데이터·로그 경로를 설정하고 날짜별 로그 파일과 콘솔 로깅을 초기화합니다.

  ```python
  common_utils.setup_logging()
  ```
  예상 결과 예시: `logs/YYYYMMDD/YYYYMMDD_log.txt`에 로그가 기록되고 콘솔에도 로그가 출력됩니다.

- `get_place_records()`, `get_place_id()`: 업체 ID 백업을 읽습니다. `store`·`category` 객체 형식과 기존 문자열 배열 형식을 모두 처리합니다.

  ```python
  common_utils.get_place_records()
  ```
  예상 결과 예시: `{"100123": "한식", "100456": None}`

  ```python
  common_utils.get_place_id()
  ```
  예상 결과 예시: `["100123", "100456"]`

- `get_store_info()`: 저장된 업체 정보 JSON을 읽고 각 항목이 객체인지 확인합니다.

  ```python
  common_utils.get_store_info()
  ```
  예상 결과 예시: `[{"home": {"place_id": "100123", "name": "예시 식당"}, "menu": {}}]`

- `save_json()`: JSON 리스트 파일에 데이터를 추가하거나 기존 내용을 덮어씁니다.

  ```python
  common_utils.save_json({"name": "예시 식당"}, "scraper", "example.json", append=False)
  ```
  예상 결과 예시: `scraper/example.json`에 `[{"name": "예시 식당"}]`이 저장되고 파일 경로를 반환합니다.

- `save_review_json()`, `save_info_to_json()`, `save_keyword_to_json()`: 리뷰, 업체 중간 데이터, 수집 완료 업체 데이터를 각각 JSON으로 저장합니다.

  ```python
  common_utils.save_review_json("예시 식당", [{"review_text": "맛있어요"}])
  ```
  예상 결과 예시: `scraper/reviews/예시 식당_reviews.json`에 리뷰가 추가됩니다.

  ```python
  common_utils.save_info_to_json([{"home": {"place_id": "100123"}}])
  ```
  예상 결과 예시: `scraper/store_info_temp.json`에 중간 데이터가 추가됩니다.

  ```python
  common_utils.save_keyword_to_json([{"home": {"place_id": "100123"}}])
  ```
  예상 결과 예시: `scraper/store_info.json`에 완료 업체 데이터가 추가됩니다.

- 내부 함수 `_load_json_list()`는 JSON 파일이 리스트 구조인지 확인하고 파일이 없을 때 빈 리스트를 반환합니다.

기본 데이터 경로는 실행 디렉터리 아래 `scraper/`이며, 로그는 `logs/YYYYMMDD/`에 저장됩니다.

### `database_connection.py` — MySQL 연결

- `connect_database()`: `.env`에서 `host`, `user`, `password`, `dbname` 설정을 읽어 MySQL 연결을 생성합니다. 필수 설정이 없으면 오류를 발생시킵니다.

  ```python
  connection = connect_database()
  ```
  예상 결과 예시: MySQL 연결 객체가 반환됩니다. 설정이 누락되거나 연결할 수 없으면 오류가 발생합니다.

### `database_writer.py` — DB 등록 및 수집 결과 저장

- `ensure_restaurant_columns()`: 허용 목록에 지정된 `restaurants` 컬럼이 있는지 확인하고 누락된 컬럼을 추가합니다.

  ```python
  ensure_restaurant_columns(cursor)
  ```
  예상 결과 예시: 정상 실행 시 `None`을 반환하고, 필요한 컬럼이 없으면 DB에 추가합니다.

- `register_place_ids()`: 업체 ID와 카테고리를 DB에 등록하거나 기존 카테고리를 갱신합니다.

  ```python
  register_place_ids({"100123": "한식"})
  ```
  예상 결과 예시: 처리한 업체 수 `1`을 반환합니다.

- `get_all_place_ids()`, `get_all_place_id_records()`: 등록된 업체 ID 또는 ID·카테고리 목록을 조회합니다.

  ```python
  get_all_place_ids()
  ```
  예상 결과 예시: `["100123", "100456"]`

  ```python
  get_all_place_id_records()
  ```
  예상 결과 예시: `[{"store": "100123", "category": "한식"}]`

- `get_pending_place_ids()`: 미수집·실패 상태이거나 제한 시간이 지나 다시 처리할 수 있는 업체를 조회합니다.

  ```python
  get_pending_place_ids()
  ```
  예상 결과 예시: `["100123", "100456"]` (현재 DB 수집 상태에 따라 달라집니다.)

- `claim_place_id()`, `set_collection_status()`: 업체 수집을 중복되지 않게 선점하고 `pending`, `in_progress`, `completed`, `failed` 상태를 기록합니다.

  ```python
  claim_place_id("100123")
  ```
  예상 결과 예시: 선점에 성공하면 `True`, 다른 작업에서 이미 처리 중이면 `False`입니다.

  ```python
  set_collection_status("100123", "completed")
  ```
  예상 결과 예시: `None`을 반환하고 DB 상태를 `completed`로 갱신합니다.

- `legacy_json_migration_complete()`, `mark_legacy_json_migration_complete()`: 기존 JSON의 DB 이관 여부를 확인하고 완료 표식을 기록합니다.

  ```python
  legacy_json_migration_complete()
  ```
  예상 결과 예시: 이관 완료 표식이 있으면 `True`, 없으면 `False`입니다.

  ```python
  mark_legacy_json_migration_complete()
  ```
  예상 결과 예시: `None`을 반환하고 DB에 완료 표식을 기록합니다.

- `save_restaurant_to_db()`: 업체 정보와 메뉴·리뷰·반응·상세 정보를 하나의 DB 트랜잭션으로 저장합니다.

  ```python
  save_restaurant_to_db({"home": {"place_id": "100123", "name": "예시 식당"}, "menu": {}, "review": []})
  ```
  예상 결과 예시: 정상 저장 시 `None`을 반환합니다. 오류가 발생하면 변경을 롤백하고 오류를 다시 발생시킵니다.

- 내부 함수들은 입력값을 DB 형식으로 정리하고, 업체 및 관련 테이블의 레코드를 생성·갱신합니다.

### `review_database.py` — 기존 리뷰 중복 확인

- `review_key()`: 작성자명과 리뷰 본문을 정규화해 비교용 키를 만듭니다.

  ```python
  review_key(" 홍길동 ", " 맛있어요 ")
  ```
  예상 결과 예시: `("홍길동", "맛있어요")`

- `get_existing_review_keys()`: 해당 업체의 기존 리뷰 키를 DB에서 조회해 반환합니다. 크롤러가 이미 저장된 리뷰를 건너뛸 때 사용합니다.

  ```python
  get_existing_review_keys("100123")
  ```
  예상 결과 예시: `{("홍길동", "맛있어요"), ("김철수", "재방문했어요")}` (DB 내용에 따라 달라집니다.)

### `scraper.py` — 업체 및 리뷰 수집

- `get_keyword()`, `create_driver()`: 검색어를 입력받고 Chrome WebDriver를 실행합니다.

  ```python
  keyword = get_keyword()
  ```
  예상 결과 예시: 사용자가 `전북대 맛집`을 입력하면 `"전북대 맛집"`을 반환합니다.

  ```python
  driver = create_driver()
  ```
  예상 결과 예시: 실행 중인 Chrome WebDriver 객체가 반환됩니다.

- `get_id()`, `save_id_to_json()`: 검색 결과에서 업체 ID·카테고리를 모으고 DB의 업체 목록을 JSON 백업으로 기록합니다.

  ```python
  get_id(driver, "전북대 맛집")
  ```
  예상 결과 예시: `{"100123": "한식", "100456": "카페"}` (검색 결과에 따라 달라집니다.)

  ```python
  save_id_to_json([{"store": "100123", "category": "한식"}])
  ```
  예상 결과 예시: 성공 시 `True`를 반환하고 `scraper/place_id_list2.json`을 갱신합니다.

- `get_homes()`, `get_menus()`, `get_informations()`: 업체 페이지에서 기본 정보, 메뉴, 상세 정보를 수집합니다.

  ```python
  get_homes(driver, "100123")
  ```
  예상 결과 예시: `{"name": "예시 식당", "place_id": "100123", "address": "전주시 ...", "category": "한식", "phone": "063-...", "working_time": "..."}` 형태를 반환합니다.

  ```python
  get_menus(driver, "100123")
  ```
  예상 결과 예시: `{"김치찌개": {"menu_content": "돼지고기 김치찌개", "price": "9000"}}` 형태를 반환합니다.

  ```python
  get_informations(driver, "100123")
  ```
  예상 결과 예시: `["단체 이용 가능", "포장 가능"]` 형태를 반환하며, 정보가 없으면 `["NoneData"]`입니다.

- `get_reviews()`, `get_reaction()`: 리뷰와 반응 정보를 수집합니다. 리뷰는 설정된 기간과 DB의 기존 리뷰를 확인해 중복 수집을 줄입니다.

  ```python
  get_reviews(driver, "100123")
  ```
  예상 결과 예시: `[{"user": "홍길동", "rating": "별점\n5\n점", "review_text": "맛있어요", "reaction": "친절해요", "review_date": "2026년 12월 01일 화요일"}]` 형태를 반환합니다.

  ```python
  get_reaction(driver, "100123")
  ```
  예상 결과 예시: `{"text": ["친절해요", "음식이 맛있어요"], "count": ["12", "8"]}` 형태를 반환합니다.

- `main(confirm_each_store=True)`: 기존 JSON의 1회 이관 여부를 확인하고 DB의 대기 업체를 순서대로 수집·저장합니다. 기본 설정에서는 다음 업체 수집 전에 사용자에게 확인하며, `False`이면 확인 없이 진행합니다.

  ```python
  main(confirm_each_store=False)
  ```
  예상 결과 예시: 대기 업체를 묻지 않고 수집해 DB와 JSON에 저장하며, 반환값은 `None`입니다.

- 내부 함수들은 페이지 이동 대기, 날짜·텍스트 처리, 기존 JSON 이관 및 다음 업체 진행 여부 확인을 담당합니다.

### `selector_manager.py` — 페이지 선택자 및 대기 시간 설정

- `SelectorManager`: `html_selectors.json`을 읽어 선택자와 대기 설정을 제공합니다.

  ```python
  selectors = SelectorManager()
  ```
  예상 결과 예시: 기본 `data/html_selectors.json` 설정을 읽은 객체가 생성됩니다.

- `get()`, `get_nonnegative_int()`, `get_wait_seconds()`, `get_wait_range()`: 설정값을 조회하고 값의 형식과 범위를 검증합니다. 필수 설정이 없거나 유효하지 않으면 오류를 발생시킵니다.

  ```python
  selectors.get("home", "name")
  ```
  예상 결과 예시: 현재 설정 기준 `"span.PbnXW"`를 반환합니다.

  ```python
  selectors.get_nonnegative_int("review", "date_limit_months")
  ```
  예상 결과 예시: 현재 설정 기준 `3`을 반환합니다.

  ```python
  selectors.get_wait_seconds("home_page")
  ```
  예상 결과 예시: 현재 설정 기준 `2.0`을 반환합니다.

  ```python
  selectors.get_wait_range("reaction_more")
  ```
  예상 결과 예시: 현재 설정 기준 `(2.0, 4.0)`을 반환합니다.

### `database_backup.py` — DB 및 리뷰 백업

- `create_database_backup(data_dir)`: 현재 DB의 모든 기본 테이블을 테이블별 JSON으로 내보내고, 백업 현황을 `manifest.json`에 기록합니다. 업체 ID·카테고리 백업과 업체별 리뷰 JSON도 함께 생성하며 처리 건수를 반환합니다.

  ```python
  create_database_backup(common_utils.DATA_DIR)
  ```
  예상 결과 예시: `{"table_count": 8, "row_count": 120, "place_id_count": 20, "review_count": 450, "review_file_count": 20}` 형태의 처리 건수 딕셔너리를 반환합니다. 숫자는 DB 내용에 따라 달라집니다.

- 내부 함수들은 DB 값의 JSON 변환, 테이블별 행 내보내기, 업체 ID 및 리뷰별 파일 기록을 수행합니다. JSON 파일은 임시 파일에 쓴 뒤 교체합니다.
- 프로그램에서는 `common_utils.DATA_DIR`을 전달하므로 기본 결과는 `scraper/database_backup/`, `scraper/place_id_list2.json`, `scraper/reviews/` 아래에 저장됩니다.

### `summary_statistics.py` — 수집 통계

- `get_summary_statistics()`: DB에서 전체 리뷰·업체·반응 종류 수, 카테고리별 업체 수, 업체별 평균 리뷰 수와 모집단 분산을 조회합니다.

  ```python
  get_summary_statistics()
  ```
  예상 결과 예시: `{"total_reviews": 450, "total_restaurants": 20, "total_reaction_types": 8, "average_reviews_per_restaurant": 22.5, "review_count_variance": 12.4, "category_counts": [{"category": "한식", "restaurant_count": 8}]}` 형태를 반환합니다. 값은 DB 내용에 따라 달라집니다.

- `show_summary_statistics()`: 통계를 콘솔에 표시하고 조회 오류를 로그에 남긴 뒤 사용자에게 안내합니다.

  ```python
  show_summary_statistics()
  ```
  예상 결과 예시: 콘솔에 전체 리뷰·업체 수, 카테고리별 업체 수, 반응 종류 수, 업체별 평균 리뷰 수와 분산이 출력됩니다.

### 설정 및 참고 문서

- `html_selectors.json`: 크롤러가 페이지에서 업체·메뉴·리뷰 정보를 찾는 선택자와 대기 시간을 보관합니다.

  ```python
  selectors.get("menu", "price")
  ```
  예상 결과 예시: 현재 설정 기준 `"span.N4UFh, span.p2H02"`를 반환합니다.

- `html_selectors.md`: 선택자 설정 항목과 브라우저 개발자 도구를 이용한 확인 방법을 설명합니다.

  ```powershell
  Get-Content docs\source\html_selectors.md -TotalCount 1
  ```
  예상 결과 예시: `# HTML 선택자 설정 안내`

- `crawler-db-erd.md`: 크롤러가 사용하는 DB 테이블 관계와 저장 흐름을 설명합니다.

  ```powershell
  Get-Content docs\source\crawler-db-erd.md -TotalCount 1
  ```
  예상 결과 예시: `# DB ERD 및 크롤링 데이터 흐름`
