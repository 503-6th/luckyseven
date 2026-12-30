# DB ERD 및 크롤링 데이터 흐름

## 범위와 기준

이 문서는 `data/database_writer.py`, `data/review_database.py`,
`data/summary_statistics.py`, `data/scraper.py`의 현재 SQL 사용 방식을 기준으로
작성했습니다. 업체 기본 테이블은 확정된 `working_time` 컬럼을 사용하며,
`category`는 별도 컬럼으로 저장됩니다.
`restaurant_collection_state`와 `collection_migrations`는 실행 시 자동 생성됩니다.
DB 저장·통계 진입 시 고정 허용 목록의 `restaurants.category`와
`restaurants.working_time` 컬럼을 확인하고, 누락된 컬럼만 추가합니다.

관계선은 코드에서 사용하는 논리적 조인을 나타냅니다. 수집 상태 테이블의
`place_id` 관계는 애플리케이션 조회 기준이며, 현재 코드에서 외래 키를 생성하지
않습니다. 실제 운영 DB의 물리 제약 조건은 이 파일만으로 검증하지 않았습니다.

## 논리 ERD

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

    RESTAURANTS ||--o{ MENUS : contains
    RESTAURANTS ||--o{ REVIEWS : receives
    RESTAURANTS ||--o{ RESTAURANT_INFORMATION : describes
    RESTAURANTS ||--o{ REACTION_SUMMARY : aggregates
    REVIEWS ||--o{ REVIEW_REACTIONS : has
    REACTION_TYPES ||--o{ REVIEW_REACTIONS : categorizes
    REACTION_TYPES ||--o{ REACTION_SUMMARY : summarizes
    RESTAURANTS ||--o| RESTAURANT_COLLECTION_STATE : tracks_by_place_id
```

### 수집 상태

`RESTAURANT_COLLECTION_STATE.status` 값은 `pending`, `in_progress`, `completed`,
`failed`입니다. 수집 완료 시 업체 데이터와 `completed` 상태를 같은 DB
트랜잭션으로 저장합니다. 선점된 작업은 24시간이 지나면 다시 수집 대상으로
조회되고, 재선점 시 `updated_at`을 갱신합니다.

## DB 조회·크롤링 입출력 흐름

```mermaid
flowchart TD
    USER["사용자: 메뉴 선택 및 검색어 입력"]

    subgraph ID_COLLECTION["업체 ID 수집"]
        ID_SEARCH["Selenium: 검색 결과에서 place_id와 category 수집"]
        REGISTER["register_place_ids: ID와 category 등록"]
        RESTAURANTS["restaurants: 업체 placeholder와 category"]
        PENDING["restaurant_collection_state: pending"]
        ALL_IDS["get_all_place_ids: DB 전체 ID 조회"]
        ID_BACKUP[("scraper/place_id_list2.json 백업")]

        USER --> ID_SEARCH --> REGISTER
        REGISTER --> RESTAURANTS
        REGISTER --> PENDING
        REGISTER --> ALL_IDS --> ID_BACKUP
    end

    subgraph COLLECTION["업체 상세 데이터 수집"]
        START["scraper.main"]
        MARKER{"legacy_json_import_v1 완료?"}
        LEGACY[("기존 place_id_list2.json / store_info.json")]
        IMPORT["기존 ID·업체 데이터를 DB로 이관"]
        MARK["collection_migrations에 완료 기록"]
        QUEUE["get_pending_place_ids: DB에서 대기 업체 조회"]
        CLAIM["claim_place_id: 상태를 원자적으로 선점"]
        SCRAPE["Selenium: 홈·메뉴·상세정보·반응·리뷰 수집"]
        DUP_QUERY["get_existing_review_keys: DB 기존 리뷰 조회"]
        DUP_CHECK{"리뷰 중복 여부"}
        SAVE_DB["save_restaurant_to_db: 업체별 DB 트랜잭션"]
        SUCCESS["수집 상태 completed"]
        FAILURE["수집 실패 시 상태 failed"]
        TEMP_JSON[("store_info_temp.json 중간 백업")]
        REVIEW_JSON[("reviews/{place_id}_reviews.json 리뷰 백업")]
        STORE_JSON[("store_info.json 최종 업체 백업")]

        START --> MARKER
        MARKER -- 미완료 --> LEGACY --> IMPORT --> MARK
        MARKER -- 완료 --> QUEUE
        MARK --> QUEUE
        PENDING --> QUEUE
        QUEUE --> CLAIM --> SCRAPE
        SCRAPE --> TEMP_JSON
        SCRAPE --> DUP_QUERY --> DUP_CHECK
        DUP_CHECK -- 기존 리뷰 전까지 수집 --> SAVE_DB
        DUP_CHECK -- 중복 리뷰 발견 시 해당 업체 리뷰 종료 --> SAVE_DB
        SCRAPE --> REVIEW_JSON
        SCRAPE -- 수집 오류 --> FAILURE
        SAVE_DB -- 커밋 성공 --> SUCCESS --> STORE_JSON
        SAVE_DB -- DB 저장 오류 --> FAILURE
    end

    subgraph READS["조회 전용 흐름"]
        STATS["summary_statistics: 리뷰·업체·반응 수 및 업체별 리뷰 통계"]
        DB_TABLES["restaurants / reviews / reaction_types"]
        USER --> STATS
        DB_TABLES --> STATS
        DUP_QUERY --> DB_TABLES
    end

    USER --> DB_TABLES_BACKUP["메인 메뉴: 전체 DB JSON 백업"]
    DB_TABLES_BACKUP --> TABLE_BACKUP[("scraper/database_backup/{table}.json")]
    DB_TABLES_BACKUP --> REVIEW_BACKUP[("scraper/reviews/{place_id}_reviews.json")]
```

## 입출력 요약

| 구간 | 입력/조회 | 출력/저장 |
|---|---|---|
| 업체 ID 수집 | 검색어, Naver Place 결과의 ID·category | DB `restaurants` 및 수집 상태, ID JSON 백업 |
| 기존 데이터 이관 | 최초 1회 기존 ID·업체 JSON | DB 업체·리뷰 데이터, 이관 완료 표시 |
| 수집 대상 선정 | DB `restaurants`와 상태 테이블 조인 | 미완료 업체 `place_id` 목록 |
| 중복 리뷰 판별 | DB `restaurants`와 `reviews` 조회 | 기존 리뷰 키 집합 |
| 업체 데이터 수집 | Naver Place 홈·메뉴·정보·반응·리뷰 | 업체, 메뉴, 리뷰, 반응 집계, 상세정보 테이블 |
| 백업 | 수집 중간값·리뷰·DB 저장 완료 데이터 | `store_info_temp.json`, `reviews/`, `store_info.json` |
| 통계 | DB `restaurants`, `reviews`, `reaction_types` | 콘솔 통계 출력 |

JSON 파일은 백업 및 최초 이관 입력입니다. 최초 이관이 완료된 뒤 수집 대상을
판별하는 기준은 JSON이 아니라 MySQL DB입니다.
