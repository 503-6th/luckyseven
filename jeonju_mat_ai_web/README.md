# 전주맛AI · restaurant_db 12개 테이블 연동 웹 서비스

기존 Streamlit 점검용 화면이 아닌, **Flask + REST API + 반응형 HTML/CSS/JS(Chart.js)** 기반 실제 서비스용 웹 애플리케이션입니다.
기본 실행 주소는 기존 목업(`board_fin.html`)과 동일한 `http://127.0.0.1:8000` 입니다.

## 1. 파일 구성

```
jeonju_mat_ai_web/
├── app.py                   # Flask 서버 & REST API
├── config.py                # .env 설정, 상수, COLUMN_OVERRIDES
├── db.py                    # MySQL 연결 헬퍼 & JSON 직렬화
├── db_schema.py             # INFORMATION_SCHEMA 기반 12개 테이블 컬럼 자동 감지
├── repository.py            # 12개 테이블 통합 조회 · 집계 · 추천 로직
├── templates/
│   └── index.html           # 메인 UI (추천 리포트 / 태그별 랭킹 / 데이터 현황)
├── static/
│   ├── css/style.css        # 디자인 시스템 및 반응형 스타일
│   └── js/app.js            # 필터·검색·차트·리뷰·공유·저장·랭킹·현황 연동
├── requirements.txt
```

## 2. 설치 및 실행

```bash
.\.venv\Scripts\python.exe -m pip install -r .\jeonju_mat_ai_web\requirements.txt
.\.venv\Scripts\python.exe .\jeonju_mat_ai_web\app.py
```

명령은 프로젝트 루트에서 실행합니다. DB 설정은 프로젝트 루트의 `.env`를 사용합니다.

브라우저에서 아래 주소로 접속합니다.
- `http://127.0.0.1:8000/` (또는 `http://127.0.0.1:8000/board_fin.html`)

## 3. 12개 테이블 연동 구조

| 테이블 | 활용 위치 |
| --- | --- |
| `restaurants` | 매장 기본 정보, 카테고리 칩, 검색, 좌표 |
| `restaurant_information` | 스키마에 따라 상세 필드 또는 여러 `information_text` 항목 |
| `menus` | 등록 메뉴 칩 목록, 메뉴 기반 가격대(`MIN~MAX원`), 메뉴명 검색 |
| `reviews` | 리뷰 목록, 원문 키워드 검색, 별점 평균, 리뷰 건수 |
| `review_predictions` | 리뷰별 6개 속성(`맛/가성비/위생/서비스/인원/분위기`) 라벨 배지 및 도넛 차트 집계 |
| `restaurants_predictions` | 2축·2단계 태그(`대표/일반/기본/미통과`), 인원수 필터, 종합 점수, 태그별 랭킹 |
| `reaction_types` | 방문자 반응 키워드 마스터 라벨 매핑 |
| `reaction_summary` | 매장별 방문자 반응/키워드 막대 집계 및 핵심 키워드 KPI |
| `review_reactions` | 개별 리뷰에 달린 반응 태그 배지 |
| `analysis_results` | 업체별 분석 점수 및 데이터 현황 탭 미리보기 |
| `restaurant_collection_state` | 매장 상세 수집 상태 표시 및 데이터 현황 모니터링 |
| `collection_migrations` | 데이터 현황 탭 마이그레이션 이력 모니터링 |

현재 크롤러 스키마에서는 리뷰 작성자(`reviews.reviewer_name`), 메뉴 설명(`menus.menu_content`), 업체 상세 문구(`restaurant_information.information_text`), 두 종류의 반응 수(`reaction_summary.review_reaction_count`, `naver_reaction_count`)를 매핑합니다. 상세 문구는 여러 행을 모두 읽고 반응 합계는 네이버 수와 수집 리뷰 수를 함께 제공합니다. `restaurants_predictions`는 `aiservice/03_aggregate_and_validate.py`가 생성하며, 이 테이블이 없으면 해당 태그 추천·랭킹은 비어 있습니다.

## 4. 컬럼명이 다를 때 맞추는 방법

1. 웹 상단의 **[데이터 현황]** 탭을 열어 12개 테이블의 **감지된 논리 매핑**과 **전체 컬럼**을 확인합니다.
2. 자동 매핑되지 않은 컬럼이 있다면 `config.py`의 `COLUMN_OVERRIDES`에 직접 적어준 뒤 서버를 재시작하면 즉시 반영됩니다.

```python
COLUMN_OVERRIDES = {
    "menus": {"name": "menu_title", "price": "menu_cost"},
    ...
}
```
