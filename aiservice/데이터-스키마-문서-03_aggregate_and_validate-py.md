# 데이터 스키마 문서 (`03_aggregate_and_validate.py`)

이 문서는 `03_aggregate_and_validate.py` 실행 시 생성·저장되는 **MySQL 테이블**의 스키마와 집계/판정 규칙을 정리한 명세서입니다.

---

## 1. MySQL 테이블: `restaurants_predictions`

* **대상 데이터:** 전체 리뷰(`total_reviews`)가 `30건` 이상인 매장 × 9개 태그
* **문자셋:** `utf8mb4`
* **기본키(PK):** `(place_id, tag)` — 동일 매장·태그 재실행 시 `UPSERT (ON DUPLICATE KEY UPDATE)`

| 컬럼명 | 데이터 타입 | Nullable | 키/기본값 | 설명 |
| :--- | :--- | :---: | :--- | :--- |
| `place_id` | `VARCHAR(64)` | NOT NULL | **PK** | 매장 고유 식별자 (`restaurants.place_id`, 비어 있으면 `restaurant_id` 문자열 대체) |
| `tag` | `VARCHAR(50)` | NOT NULL | **PK** | 평가 태그명 (9종: `맛`, `서비스`, `위생`, `가성비`, `분위기-조용`, `인원-혼밥`, `인원-2인`, `인원-가족`, `인원-단체`) |
| `rank_in_tag` | `INT` | NULL | \- | 해당 태그 `일반` 통과(`pass_general = 1`) 매장 내 순위 (`wilson_total` → `wilson_n` → `valid_cnt` 내림차순). 미통과·기본은 `NULL` |
| `tier` | `VARCHAR(20)` | NOT NULL | \- | 최종 등급 (`대표`, `일반`, `기본`, `미통과`) |
| `pass_general` | `TINYINT(1)` | NOT NULL | \- | 1단계(일반/호평) 통과 여부 (`1`: 통과, `0`: 미통과). 조건: `wilson_n >= w_min` |
| `pass_strong` | `TINYINT(1)` | NOT NULL | \- | 2단계(대표/강점) 통과 여부 (`1`: 통과, `0`: 미통과). 조건: `pass_general = 1` AND `valid_ratio >= vr_min` |
| `restaurant_name` | `VARCHAR(255)` | NOT NULL | \- | 식당 이름 (비어 있으면 `이름없음_{restaurant_id}`) |
| `category` | `VARCHAR(100)` | NULL | \- | 식당 카테고리 최빈값 (없으면 `'미상'`) |
| `pos_cnt` | `INT` | NOT NULL | \- | 유효 리뷰 중 `pos_label`로 판정된 리뷰 건수 ($k$) |
| `neg_or_other_cnt` | `INT` | NOT NULL | \- | 유효 리뷰 중 긍정(또는 해당 유형)이 아닌 건수 ($n - k$) |
| `valid_cnt` | `INT` | NOT NULL | \- | 유효 리뷰 건수 ($n$). `'알 수 없음'` 제외 및 `conf >= conf_min` 충족 |
| `total_reviews` | `INT` | NOT NULL | \- | 해당 매장의 전체 리뷰 수 ($N$, 최소 `30`) |
| `valid_ratio` | `DOUBLE` | NOT NULL | \- | 유효 비중 / 현저성 ($n / N$, 범위 `0.0 ~ 1.0`) |
| `pos_ratio` | `DOUBLE` | NOT NULL | \- | 유효 리뷰 내 긍정 비율 ($k / n$, `valid_cnt = 0`이면 `0.0`) |
| `pos_share_all` | `DOUBLE` | NOT NULL | \- | 전체 리뷰 대비 긍정 비율 ($k / N = (n / N) \times (k / n)$) |
| `wilson_n` | `DOUBLE` | NOT NULL | \- | **1축(품질 점수):** 유효 리뷰($n$) 대비 긍정($k$)의 윌슨 95% 신뢰구간 하한 |
| `wilson_total` | `DOUBLE` | NOT NULL | \- | **정렬(랭킹 점수):** 전체 리뷰($N$) 대비 긍정($k$)의 윌슨 95% 신뢰구간 하한 |
| `conf_min` | `DOUBLE` | NOT NULL | \- | 적용된 최소 확신도 임계값 |
| `w_min` | `DOUBLE` | NOT NULL | \- | 적용된 1단계(`일반`) 통과 기준 (`wilson_n` 하한) |
| `vr_min` | `DOUBLE` | NOT NULL | \- | 적용된 2단계(`대표`) 통과 기준 (`valid_ratio` 하한) |
| `updated_at` | `TIMESTAMP` | NULL | `CURRENT_TIMESTAMP` | 레코드 생성/수정 시각 (`ON UPDATE CURRENT_TIMESTAMP`) |

---

## 2. 태그별 판정 기준 (`TAG_RULES`)

| `tag` (태그명) | `attr` (원본 속성) | `pos_label` (긍정/유형 라벨) | `conf_min` | `w_min` (일반) | `vr_min` (대표) |
| :--- | :--- | :--- | :---: | :---: | :---: |
| `맛` | `맛` | `긍정` | `0.7` | `0.96` | `0.85` (85%) |
| `서비스` | `서비스` | `긍정` | `0.7` | `0.88` | `0.15` (15%) |
| `위생` | `위생` | `긍정` | `0.7` | `0.85` | `0.10` (10%) |
| `가성비` | `가성비` | `긍정` | `0.7` | `0.85` | `0.10` (10%) |
| `분위기-조용` | `분위기` | `조용` | `0.0` | `0.75` | `0.02` (2%) |
| `인원-혼밥` | `인원` | `1인(혼밥)` | `0.0` | `0.05` | `0.15` (15%) |
| `인원-2인` | `인원` | `2인(연인)` | `0.0` | `0.30` | `0.15` (15%) |
| `인원-가족` | `인원` | `3~4인(가족)` | `0.0` | `0.60` | `0.20` (20%) |
| `인원-단체` | `인원` | `5인 이상(동호회)` | `0.0` | `0.25` | `0.15` (15%) |

### 등급(`tier`) 값 정의

* **`대표`**: `wilson_n >= w_min` AND `valid_ratio >= vr_min`
* **`일반`**: `wilson_n >= w_min` AND `valid_ratio < vr_min`
* **`기본`**: **인원 태그 한정** — 모든 인원 태그가 미통과이지만 유효 인원 언급이 1건 이상(`pos_cnt > 0`)인 매장에 보정 부여되는 1개 태그
  * 선정 우선순위: `pos_cnt >= 2` 여부 → `wilson_n / prior` (리프트) → `pos_cnt` → `wilson_n` → `prior`
* **`미통과`**: 위 조건에 해당하지 않는 경우 (`wilson_n < w_min`)