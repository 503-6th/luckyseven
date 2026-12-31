# Luckyseven 프로그램 위키

프로젝트의 사용 방법과 핵심 구현을 한 문서로 정리한 안내서입니다. 개별 원본 문서는 [docs/source/](docs/source/)에 보관합니다.

## 1. 프로젝트 개요

Luckyseven은 Selenium으로 네이버 플레이스 업체 정보를 수집하고 MySQL에 저장합니다. 업체·리뷰 통계를 확인하고, Flask 기반 리포트 보드를 내부 네트워크에서 열람할 수 있습니다.

| 영역 | 주요 구현 |
|---|---|
| 실행 메뉴 | `main.py` |
| 크롤링 및 DB 저장 | `data/scraper.py`, `data/database_writer.py` |
| 공통 경로·JSON·로그 | `data/common_utils.py` |
| 선택자·대기 설정 | `data/html_selectors.json`, `data/selector_manager.py` |
| DB 연결 및 리뷰 중복 확인 | `data/database_connection.py`, `data/review_database.py` |
| DB 백업·통계 | `data/database_backup.py`, `data/summary_statistics.py`, `data/reaction_statistics.py` |
| 리포트 보드 | `jeonju_mat_ai_web/`, `data/report_api.py`(이전 단일 화면) |
| 리뷰 분석 및 샘플링 | `aiservice/` |

## 2. 환경 설정과 실행

### 요구 사항

- Python 3.12 이상
- MySQL 서버와 프로젝트 데이터베이스
- Selenium 크롤링 시 Google Chrome
- Windows에서 제공하는 명령 예시는 PowerShell 기준

현재 저장소는 `pyproject.toml`을 Git에서 제외합니다. 로컬에 프로젝트 설정 파일이 있는 환경은 `uv sync`를 사용할 수 있으며, 새 환경은 루트 [README](README.md)의 `venv`·`pip` 설치 명령을 사용할 수 있습니다.

### DB 설정

프로젝트 루트의 `.env`에 다음 키를 설정합니다.

```dotenv
host=localhost
user=your_user
password=your_password
dbname=your_database
```

DB 접속 모듈은 네 항목 모두 필요하며, 누락되거나 연결에 실패하면 오류를 반환합니다. 실제 비밀번호가 포함된 `.env` 파일은 Git에 추가하지 마세요.

### 실행 명령

```powershell
# 수집·백업·통계 메뉴
.\.venv\Scripts\python.exe main.py

# 리뷰 분류별 마스킹 샘플링
.\.venv\Scripts\python.exe -m aiservice.sample_masked_reviews

# 최신 리포트 보드
.\.venv\Scripts\python.exe -m pip install -r .\jeonju_mat_ai_web\requirements.txt
.\.venv\Scripts\python.exe .\jeonju_mat_ai_web\app.py
```

### 메인 메뉴

1. **데이터 수집**
   - 업체 ID와 카테고리 수집
   - DB에서 미완료 업체의 업체 정보·메뉴·상세정보·리뷰 수집
   - ID 수집과 상세 수집을 이어서 실행
   - 확인 입력 없이 대기 업체를 연속 수집
   - 업체 수집 상태를 초기화하고 재수집
2. **백업 파일 만들기**: 전체 테이블 JSON, 업체별 리뷰 JSON, 업체 ID·카테고리 백업을 갱신합니다.
3. **통계 및 샘플링**
   - DB 종합 통계
   - 반응별 통계 및 리뷰 상세 JSON 생성
   - 카테고리별 마스킹 리뷰 균등 샘플링
4. **나가기**

샘플링은 `workspace/masking_review_data.json`을 입력으로 사용하고 결과를 `workspace/masked_review_samples.json`에 기록합니다. 프로젝트 루트의 `blacklist.json`에 지정한 리뷰 ID는 표본에서 제외됩니다.

### 데이터 및 로그 경로

실행 작업 폴더가 프로젝트 루트일 때 주요 결과는 다음 위치에 저장됩니다.

| 경로 | 용도 |
|---|---|
| `scraper/place_id_list2.json` | 업체 ID·카테고리 백업 |
| `scraper/store_info_temp.json` | 수집 중간 업체 데이터 |
| `scraper/store_info.json` | 수집 완료 업체 데이터 |
| `scraper/reviews/{place_id}_reviews.json` | 업체별 리뷰 백업 |
| `scraper/database_backup/` | DB 테이블별 JSON 및 백업 명세 |
| `scraper/reaction_statistics.json` | 반응별 통계 |
| `scraper/reaction_reviews_by_keyword.json` | 반응 키워드별 리뷰 상세 |
| `workspace/masked_review_samples.json` | 마스킹 리뷰 샘플 |
| `logs/YYYYMMDD/` | 날짜별 실행 로그 |

## 3. 수집 흐름과 데이터 처리

1. 검색 결과에서 `place_id`와 카테고리를 얻고, `restaurants`에 업체를 등록합니다.
2. 상세 수집 대상은 `restaurant_collection_state`에서 가져옵니다. 대상을 원자적으로 선점해 여러 실행이 같은 업체를 동시에 처리하지 않도록 합니다.
3. Selenium이 업체 홈, 메뉴, 상세정보, 리뷰와 전체 반응 수를 수집합니다.
4. 기존 리뷰와 작성자명·본문 기준으로 중복을 판별합니다. 저장 시 업체와 메뉴·리뷰·반응·상세정보를 하나의 DB 트랜잭션으로 처리합니다.
5. 성공·실패 상태를 DB에 기록하고 JSON 백업을 갱신합니다.

기존 `place_id_list2.json`과 `store_info.json`은 최초 이관 입력입니다. `collection_migrations`에 이관 완료가 기록된 후에는 DB가 수집 대상 판정의 기준이며 JSON은 백업으로 사용됩니다.

수집 상태 값은 `pending`, `in_progress`, `completed`, `failed`입니다. 진행 중 선점이 24시간 이상 갱신되지 않으면 재시도 대상으로 조회합니다. `restaurant_collection_state.place_id`는 애플리케이션이 사용하는 관계이며, 코드에서 이 테이블과 `restaurants` 사이의 외래 키를 생성하지 않습니다.

업체 ID JSON은 `store`(place ID)와 `category`를 가진 객체 배열로 저장합니다. 기존 문자열 배열은 최초 이관 시 읽을 수 있습니다. 새 ID가 등록될 때 카테고리가 없으면 기존의 유효한 카테고리를 덮어쓰지 않습니다.

## 4. DB 구조

아래는 크롤러와 보드가 사용하는 논리 구조입니다. 관계는 코드가 사용하는 조인과 기본 스키마를 요약합니다. 운영 DB의 실제 제약 조건은 DB에서 별도로 확인해야 합니다.

```mermaid
erDiagram
    RESTAURANTS {
        int restaurant_id PK
        varchar place_id UK
        varchar name
        text category
        text working_time
        varchar address
        varchar phone
        varchar price_range
    }
    MENUS {
        int menu_id PK
        int restaurant_id FK
        varchar menu_name
        int price
        varchar category
        text menu_content
    }
    REVIEWS {
        int review_id PK
        int restaurant_id FK
        varchar reviewer_name
        text review_text
        float rating
        date review_date
    }
    REACTION_TYPES {
        int reaction_id PK
        varchar reaction_name UK
    }
    REVIEW_REACTIONS {
        int review_id PK, FK
        int reaction_id PK, FK
    }
    REACTION_SUMMARY {
        int restaurant_id PK, FK
        int reaction_id PK, FK
        int review_reaction_count
        int naver_reaction_count
    }
    RESTAURANT_INFORMATION {
        int info_id PK
        int restaurant_id FK
        text information_text
    }
    RESTAURANT_COLLECTION_STATE {
        varchar place_id PK
        varchar status
        timestamp updated_at
    }
    COLLECTION_MIGRATIONS {
        varchar migration_key PK
        timestamp applied_at
    }
    ANALYSIS_RESULTS {
        int restaurant_id PK, FK
        float solo_score
        float two_person_score
        float multi_person_score
        float price_score
        float service_score
    }
    REVIEW_PREDICTIONS {
        int review_id PK, FK
        varchar taste_label
        varchar value_label
        varchar hygiene_label
        varchar service_label
        varchar party_size_label
        varchar atmosphere_label
    }
    RESTAURANTS_PREDICTIONS {
        varchar place_id PK
        varchar tag PK
        varchar tier
        int valid_cnt
        int total_reviews
        float pos_ratio
        float wilson_n
        float wilson_total
    }
    RESTAURANTS ||--o{ MENUS : contains
    RESTAURANTS ||--o{ REVIEWS : receives
    RESTAURANTS ||--o{ RESTAURANT_INFORMATION : describes
    RESTAURANTS ||--o{ REACTION_SUMMARY : aggregates
    RESTAURANTS ||--o| ANALYSIS_RESULTS : analyzed
    REVIEWS ||--o| REVIEW_PREDICTIONS : classified
    RESTAURANTS ||--o{ RESTAURANTS_PREDICTIONS : tagged_by_place_id
    REVIEWS ||--o{ REVIEW_REACTIONS : has
    REACTION_TYPES ||--o{ REVIEW_REACTIONS : categorizes
    REACTION_TYPES ||--o{ REACTION_SUMMARY : summarizes
    RESTAURANTS ||--o| RESTAURANT_COLLECTION_STATE : tracks_by_place_id
```

### 테이블 역할

| 테이블 | 역할 |
|---|---|
| `restaurants` | 업체 기본 정보. `restaurant_id`가 PK이며 `place_id`는 고유 키입니다. |
| `menus` | 업체별 메뉴명, 가격, 메뉴 설명 및 선택적 메뉴 분류 |
| `reviews` | 업체별 작성자, 리뷰 본문, 평점, 날짜 |
| `reaction_types` | 반응 문구의 공통 목록 |
| `review_reactions` | 개별 리뷰와 반응 종류의 다대다 연결 |
| `reaction_summary` | 업체·반응별 리뷰 반응 수와 네이버 제공 반응 수 |
| `restaurant_information` | 업체 서비스·상세정보 텍스트 |
| `restaurant_collection_state` | 업체 상세 수집 상태와 마지막 상태 변경 시각 |
| `collection_migrations` | 기존 JSON 이관 완료 기록 |
| `analysis_results` | 업체 단위 혼밥·인원 구성·가격·서비스 점수. 리포트 보드가 조회합니다. |
| `review_predictions` | 리뷰 단위 맛·가성비·위생·서비스·인원·분위기 분류 결과. AI 분석 스크립트가 생성합니다. |
| `restaurants_predictions` | `aiservice/03_aggregate_and_validate.py`가 `review_predictions`를 집계해 저장하는 업체별 태그·등급·Wilson 점수. 최신 리포트 보드의 추천·랭킹에 사용합니다. |

`restaurants_predictions`는 `place_id`와 `tag`의 복합 키를 사용하며 `restaurants.place_id`와의 연결은 애플리케이션 조인입니다. DB 외래 키로 선언된 관계는 아닙니다.

`restaurants.category`와 `restaurants.working_time`은 고정 허용 목록에 따라 저장·통계 진입 시 누락 여부를 확인하고 필요한 경우 추가합니다. 자동으로 추가되는 테이블과 컬럼이 있으므로 DB 계정에 스키마 변경 권한이 필요할 수 있습니다.

리뷰 반응은 `reaction_types`와 `review_reactions`에 정규화해 저장하고, 사이트 제공 수와 리뷰 반응 수를 `reaction_summary`에 합산합니다. 업체 상세 서비스 목록은 각 서비스별 Boolean 컬럼이 아니라 `restaurant_information.information_text`로 보관합니다.

## 5. 선택자와 대기 시간 설정

페이지의 HTML 구조가 바뀌면 `data/html_selectors.json`을 점검합니다. 해당 JSON에는 주석을 넣을 수 없으며, 각 항목의 목적과 선택자 검사 방법은 [원본 선택자 안내](docs/source/html_selectors.md)에 있습니다.

| 그룹 | 주요 키 | 역할 |
|---|---|---|
| `home` | `name`, `category`, `address`, `phone`, `working_time`, `time_toggle` | 업체 기본 정보와 영업시간 |
| `menu` | `container`, `name`, `info`, `price` | 메뉴 반복 항목과 메뉴 필드 |
| `review` | `list_root`, `list_container`, `user`, `rating`, `text`, `reaction`, `date`, `more_button`, `count`, `date_limit_months` | 리뷰 목록과 리뷰 필드·수집 기간 |
| `information` | `service`, `details` | 서비스와 상세 설명 |
| `reaction` | `more_button`, `text`, `count`, `blind` | 업체 전체 리뷰의 반응 요약 |
| `place_id` | `scroll_container`, `items`, `id_link`, `category`, `next_button_xpath` | 검색 결과 업체 ID·카테고리·페이지 이동 |
| `waits` | 페이지별 대기 키 | 페이지 이동과 버튼 클릭 후 초 단위 대기 |

`place_id.next_button_xpath`만 XPath이며 나머지 선택자는 CSS입니다. `review.count`는 설정 항목이지만 현재 수집 코드에서 사용하지 않습니다. `review.date_limit_months`의 기본값은 3개월입니다. 최신순 리뷰 중 기준일보다 오래된 항목을 만나면 수집을 멈추며, 날짜를 판독하지 못하면 날짜 제한을 보장할 수 없으므로 경고를 남기고 중단합니다.

`waits`의 숫자 값은 고정 초 단위, `[최소, 최대]`는 무작위 대기 범위입니다. `review_more_long`은 더보기 버튼을 30회 누를 때 적용됩니다. 대기 시간은 페이지 요소가 나타났는지 확인하는 조건을 대체하지 않습니다.

선택자를 수정할 때는 브라우저 개발자 도구의 Elements에서 실제 요소와 부모 구조를 확인하고, Console에서 `document.querySelectorAll("CSS 선택자")`로 결과를 검증합니다. XPath는 `$x("XPath")`로 검사합니다. 안정적인 `id`, `aria-label`, `data-*` 속성을 변동이 잦은 클래스보다 우선하고, 한 업체뿐 아니라 여러 검색 결과에서도 수집을 확인합니다.

## 6. 통계·백업·리뷰 분석

### 통계 및 반응 JSON

- DB 종합 통계는 전체 리뷰·업체·반응 종류, 카테고리별 업체 수, 업체별 평균 리뷰 수와 분산을 조회합니다.
- 반응별 통계는 `review_reactions` 연결 기준으로 집계합니다.
- 결과 파일은 `scraper/reaction_statistics.json` 및 `scraper/reaction_reviews_by_keyword.json`입니다.

### DB 백업

`create_database_backup()`은 DB 기본 테이블을 테이블별 JSON으로 내보내고 `manifest.json`에 백업 현황을 기록합니다. 업체 ID·카테고리 백업과 업체별 리뷰 파일도 생성합니다. 테이블 행과 리뷰는 배치로 읽고 JSON은 임시 파일에 기록한 뒤 교체합니다. 백업 대상 폴더는 `scraper/database_backup/`, 업체별 리뷰는 `scraper/reviews/`입니다.

### 마스킹 리뷰 샘플링

`aiservice/sample_masked_reviews.py`는 `workspace/masking_review_data.json`을 읽어 category별 표본을 만들고 `workspace/masked_review_samples.json`에 기록합니다. `SAMPLE_COUNT_PER_CATEGORY`가 `None`이면 실행 중 표본 수를 묻고, 정수이면 그 수를 사용합니다. 같은 `review_id`가 서로 다른 category에 중복 선택되지 않으며, `blacklist.json`과 코드의 수동 제외 목록을 적용할 수 있습니다.

### 리뷰 예측

`aiservice/03_analyze_reviews_db.py`는 DB 리뷰를 분석해 `review_predictions` 테이블에 6개 aspect label을 저장합니다. 이 선택적 AI 분석 실행에는 기본 프로젝트 패키지 외에 스크립트에서 사용하는 모델·DB 라이브러리가 필요하므로 해당 스크립트의 import 및 실행 옵션을 따로 확인합니다.

## 7. Flask 리포트 보드

최종 웹페이지는 `jeonju_mat_ai_web/`의 Flask 앱입니다. `app.py`가 화면과 `/api/*` 엔드포인트를 제공하고, `repository.py`가 DB 조회·집계를 수행하며, `db_schema.py`가 `INFORMATION_SCHEMA`에서 컬럼을 매핑합니다. `static/js/app.js`는 목록·상세·리뷰·랭킹·현황 API를 연결하고 `static/css/style.css`는 페이지 스타일을 담당합니다. 화면의 추천·랭킹을 채우려면 `review_predictions` 분석 후 `aiservice/03_aggregate_and_validate.py`를 실행해 `restaurants_predictions`를 생성·갱신해야 합니다.

운영 DB의 실제 컬럼에 맞춰 웹 레이어는 매핑 후보를 유지합니다. 현재 수집 스키마의 `reviews.reviewer_name`, `menus.menu_content`, `restaurant_information.information_text`, `reaction_summary.review_reaction_count`/`naver_reaction_count`, 그리고 업체 기본 정보의 전화번호·영업시간·가격대를 화면용 데이터로 정규화합니다.

`data/report_api.py`는 이전 `data/boards/board_fin/` 화면을 제공하는 레거시 서버입니다. 최종 화면을 실행할 때는 아래의 `jeonju_mat_ai_web/app.py`를 사용하세요. DB 접속 정보와 쿼리는 서버에만 두고 브라우저에는 전달하지 않습니다.

```powershell
.\.venv\Scripts\python.exe .\jeonju_mat_ai_web\app.py
```

기본 서버 주소는 `127.0.0.1:8000`입니다. 내부망에서 공유할 경우 `.env`에 `APP_HOST=0.0.0.0`을 지정하고 Windows 방화벽을 설정합니다.

이 서버는 인증 기능이 없는 내부망용 개발 서버입니다. 인터넷에 공개하거나 신뢰할 수 없는 네트워크에서 실행하지 마세요.

## 8. 코드 모듈 요약

| 모듈 | 주요 책임 |
|---|---|
| `data/common_utils.py` | 경로, 로그, JSON 읽기·쓰기 |
| `data/database_connection.py` | `.env` 설정을 사용한 MySQL 연결 |
| `data/selector_manager.py` | 선택자·대기 설정 로드 및 입력 검증 |
| `data/scraper.py` | 업체 ID, 업체 정보, 메뉴, 리뷰, 반응 수집 및 수집 순서 제어 |
| `data/database_writer.py` | ID 등록, 수집 상태, 트랜잭션 저장, JSON 이관 표식 |
| `data/review_database.py` | 업체별 기존 리뷰 키 조회 |
| `data/database_backup.py` | 전체 테이블과 업체별 리뷰 내보내기 |
| `data/summary_statistics.py` | DB 수집 통계 조회 |
| `data/reaction_statistics.py` | 반응별 리뷰 통계 JSON 생성 |
| `jeonju_mat_ai_web/app.py` | 최종 Flask 리포트 UI와 REST API |
| `jeonju_mat_ai_web/repository.py` | 웹 보드 DB 조회·집계·추천 로직 |
| `jeonju_mat_ai_web/static/js/app.js` | API 연동, 화면 상태·렌더링 |
| `jeonju_mat_ai_web/static/css/style.css` | 반응형 웹 보드 스타일 |
| `data/report_api.py` | 이전 단일 화면용 레거시 리포트 API |
| `aiservice/sample_masked_reviews.py` | category별 마스킹 표본 생성 |
| `aiservice/03_analyze_reviews_db.py` | 리뷰 aspect 분류 결과 저장 |

## 9. Git 및 문서 유지보수

작업을 공유하기 전에는 변경 파일을 확인하고 필요한 파일만 스테이징합니다.

```powershell
git status
git pull --rebase origin main
git add <변경한 파일>
git commit -m "변경 내용"
git push origin main
```

`.env`, 실행 로그, 가상환경, 수집 결과 JSON은 공유하지 마세요. 이미 Git에서 추적 중인 파일을 제외하려면 대상 경로를 확인하고 해당 파일만 `git rm --cached -- <path>`로 인덱스에서 제거한 뒤 `.gitignore` 변경과 함께 커밋합니다. 저장소 전체를 대상으로 하는 캐시 제거 명령은 목록과 영향을 확인하지 않고 실행하지 마세요.

통합 전 원본 문서:

- [기존 README](docs/source/README.original.md)
- [기존 프로그램 위키](docs/source/program_wiki.md)
- [HTML 선택자 안내](docs/source/html_selectors.md)
- [DB ERD 및 크롤링 흐름](docs/source/crawler-db-erd.md)
- [환경·Git 안내](docs/source/guide.md)
