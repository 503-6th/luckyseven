# Luckyseven

네이버 플레이스의 업체 ID, 업체 정보, 메뉴, 리뷰와 반응 정보를 수집하고 JSON 및 MySQL에 저장하는 Python 프로젝트입니다. 저장된 리뷰와 업체 데이터를 바탕으로 통계를 확인할 수 있습니다.

## 주요 기능

- 검색어로 업체 ID와 카테고리를 수집해 DB에 중복 없이 등록하고 ID JSON 백업을 갱신합니다.
- 업체별 기본 정보, 메뉴, 상세 정보, 리뷰, 리뷰 반응을 수집합니다.
- 수집 데이터를 JSON 파일과 MySQL 데이터베이스에 저장합니다.
- MySQL에 저장된 업체·리뷰·반응 통계를 조회합니다.
- 페이지 선택자와 수집 대기 시간을 설정 파일에서 관리합니다.

## 실행 환경

- Python 3.12 이상
- Selenium을 실행할 수 있는 Google Chrome
- MySQL 서버 및 데이터베이스 접속 정보 (데이터 수집·저장 및 통계에 필요)

프로젝트 루트에서 의존성을 설치합니다.

```powershell
uv sync
```

`uv` 대신 `pip`을 사용하는 경우:

```powershell
py -3.12 -m pip install flask selenium pandas mysql-connector-python python-dotenv
```

`data/scraper.py`도 MySQL을 사용하므로 `selenium`, `mysql-connector-python`, `python-dotenv`가 필요합니다.

## 실행 방법

프로젝트 루트에서 실행합니다.

```powershell
.\.venv\Scripts\python.exe main.py
```

초기 메뉴:

1. **데이터 수집**: 수집 메뉴를 엽니다.
2. **백업 파일 만들기**: DB의 모든 테이블 데이터를 `scraper/database_backup/`에 저장하고, 업체별 전체 리뷰를 `scraper/reviews/`에 JSON으로 내보냅니다. 업체 ID·카테고리 백업도 갱신합니다.
3. **통계 및 샘플링**: 통계·샘플링 하위 메뉴를 엽니다.
4. **나가기**

통계 및 샘플링 메뉴:

1. **수집 데이터 종합 통계**: MySQL의 리뷰·업체·반응 통계와 카테고리별 업체 수를 조회합니다.
2. **반응별 리뷰 통계 JSON 생성**: `review_reactions` 기준으로 키워드별 리뷰 수·업체 수·평균 평점을 `scraper/reaction_statistics.json`에, `reaction_keyword`, `review_count`, `reviews` 구조의 상세 리뷰를 `scraper/reaction_reviews_by_keyword.json`에 저장합니다. 각 리뷰에는 `review_id`, `place_id`, `rating`, `review_date`, `review_text`만 포함합니다.
3. **마스킹 리뷰 균등 샘플링**: category별 동일 건수의 실제 DB 리뷰를 중복 없이 `workspace/masked_review_samples.json`에 저장합니다.
4. **메인 메뉴로 돌아가기**

마스킹 리뷰 샘플링은 메뉴에서 실행하거나 프로젝트 루트에서 아래 명령으로 직접 실행할 수 있습니다. 스크립트가 category별 고유 후보 수와 중복 ID 제약을 고려한 선택 가능 범위를 보여주고 추출량을 묻습니다. 기본값은 기존 GCD 기준입니다.

```powershell
.\.venv\Scripts\python.exe -m aiservice.sample_masked_reviews
```

입력은 `workspace/masking_review_data.json`, 출력은 `workspace/masked_review_samples.json`입니다. 기존 `.env` DB 접속 설정을 사용하며, 하나의 리뷰 ID가 여러 category에 중복 선택되지 않도록 합니다.
코드의 `SAMPLE_COUNT_PER_CATEGORY`를 정수로 지정하면 매 실행 시 해당 건수를 사용하고, `None`이면 실행 중 입력받습니다.
프로젝트 루트의 `blacklist.json`은 샘플 JSON과 같은 구조로 관리하며, `samples` 배열에 넣은 리뷰의 `review_id`는 category와 관계없이 제외됩니다. JSON에 넣기 어려운 ID는 `aiservice/sample_masked_reviews.py`의 `MANUAL_EXCLUDED_REVIEW_IDS`에 추가할 수 있습니다. 루트 파일이라 Git에서 추적할 수 있습니다.

수집 메뉴:

1. **매장 정보 수집**: 검색어로 업체 ID와 카테고리를 DB에 등록하고 ID JSON 백업을 갱신합니다.
2. **리뷰 데이터 수집**: DB에서 완료되지 않은 업체를 조회해 수집합니다.
3. **place ID 및 리뷰 데이터 모두 수집**: ID를 DB에 등록한 뒤 대기 업체를 수집합니다.
4. **모든 업장 데이터 수집**: 업체별 진행 확인 없이 계속 수집합니다.
5. **수집한 업장 데이터 갱신**: 업체별 수집 상태를 초기화하고 다시 수집합니다.
6. **상위 메뉴로 돌아가기**

## 데이터와 데이터베이스

프로그램은 실행 당시의 작업 폴더를 기준으로 파일을 저장하므로 프로젝트 루트에서 실행하는 것을 권장합니다.

- 업체 ID·카테고리 백업: `scraper/place_id_list2.json` (`store`, `category` 객체 배열)
- 업체 정보: `scraper/store_info.json`
- 리뷰 등 수집 JSON: `scraper/`
- 실행 로그: 날짜별 `logs/YYYYMMDD/`

MySQL은 수집 상태와 중복 검사의 기준 저장소이며, JSON은 백업으로 유지합니다. 최초 수집 실행 때 기존 업체 ID와 업체 정보를 DB로 한 번 이관하고, 이후 수집 여부는 DB에서 판별합니다. 수집 상태·이관 테이블은 자동 생성되고 지정된 업체 컬럼은 없을 때만 추가되므로 DB 계정에 `CREATE TABLE` 및 `ALTER TABLE` 권한이 필요합니다. 로그는 로컬에만 보관하며 Git 추적에서 제외합니다. 로컬 환경 파일, 가상환경, Python 캐시 파일도 Git 추적에서 제외합니다.

[DB ERD 및 크롤링 데이터 흐름](crawler-db-erd.md)

DB 기능을 사용하려면 프로젝트 루트에 `.env` 파일을 만들고 MySQL 접속 정보를 설정하세요. `.env`는 Git에서 제외됩니다.

```dotenv
host=localhost
user=your_user
password=your_password
dbname=your_database
```

`main.py`의 수집 메뉴는 업체 ID와 업체별 수집 데이터를 DB에 반영하며, 통계 메뉴는 DB 접속이 필요합니다. DB 서버와 대상 데이터베이스가 준비되어 있어야 합니다.

## 맛집 리포트 보드

프로젝트 루트에서 리포트 서버를 실행합니다.

```powershell
uv sync
.\.venv\Scripts\python.exe -m data.report_api
```

서버는 `0.0.0.0:8000`에서 대기하므로 이 컴퓨터에서는 `http://127.0.0.1:8000/`으로 접속할 수 있습니다. 내부망의 다른 사용자는 서버 컴퓨터에서 `ipconfig`를 실행해 현재 네트워크 어댑터의 IPv4 주소를 확인한 뒤 `http://<서버 IPv4 주소>:8000/`으로 접속합니다.

다른 컴퓨터에서 접속할 수 없다면 서버 컴퓨터의 Windows 방화벽에서 **개인 네트워크 프로필의 TCP 8000 인바운드**를 허용해야 합니다. 접속하는 컴퓨터와 서버는 같은 내부 네트워크에 있어야 합니다. 리포트 API는 기존 DB 연결 모듈과 프로젝트 루트의 `.env` 설정을 사용합니다. DB 접속 정보는 브라우저로 전달하지 않으며, 서버는 보드 파일과 `/api/report/restaurants` API만 제공합니다.

## 선택자 및 대기 시간 설정

사이트의 HTML 구조가 바뀌면 [data/html_selectors.json](../../data/html_selectors.json)의 선택자와 대기 시간을 확인·수정합니다. 각 항목의 상세 설명과 HTML 예시는 [html_selectors.md](html_selectors.md)에 있습니다.

| 설정 그룹 | 용도 |
|---|---|
| `home` | 업체명, 카테고리, 주소, 전화번호, 영업시간 |
| `menu` | 메뉴 목록, 메뉴명, 설명, 가격 |
| `review` | 리뷰 목록과 작성자, 평점, 본문, 날짜, 더보기 버튼 및 수집 기간 |
| `information` | 업체 서비스 및 상세 정보 |
| `reaction` | 업체 리뷰의 전체 반응 요약 |
| `place_id` | 검색 결과 목록, 업체 ID 링크·카테고리, 다음 페이지 |
| `waits` | 페이지 이동·버튼 클릭 후의 고정 또는 무작위 대기 시간 |

`waits`의 숫자 값은 초 단위 고정 대기 시간이며, `[최소, 최대]` 형식은 해당 범위에서 무작위로 대기합니다. 리뷰 수집 기간은 `review.date_limit_months`로 설정하며 기본값은 3개월입니다.

선택자를 점검하거나 수정할 때:

1. 대상 페이지를 열고 Chrome 개발자 도구(F12)의 **Elements** 탭에서 원하는 요소와 부모 요소를 확인합니다.
2. 값이 자주 바뀌는 클래스보다 `id`, `aria-label`, `data-*`처럼 의미가 있고 안정적인 속성을 우선합니다.
3. Console에서 CSS 선택자를 검사합니다. 예: `document.querySelectorAll("article.restaurant h2.name")`. XPath는 `$x("//button[@aria-label='다음 페이지']")`로 검사할 수 있습니다.
4. JSON의 해당 설정을 수정한 뒤 여러 업체 결과에서 값이 올바르게 추출되는지 확인합니다.

`html_selectors.json`은 JSON 형식이므로 `//`나 `#` 주석을 직접 작성할 수 없습니다. `place_id.next_button_xpath`만 XPath로 조회하고, 나머지 선택자는 CSS 선택자를 사용합니다. 검색 결과에서 업체 ID를 읽는 로직은 `data-nlog-params` 속성 안의 `place_id`를, 카테고리는 결과 항목 내 별도 텍스트 요소를 사용합니다.

## GitHub에서 업데이트하기

기존 저장소를 최신 상태로 갱신하고 작업을 공유할 때는 프로젝트 루트에서 실행합니다.

```powershell
git status
git pull --rebase origin main
git status
git add <변경한 파일>
git commit -m "변경 내용"
git push origin main
```

push 전에 `git status`로 공유할 파일을 확인하세요. 특히 `.env` 같은 접속 정보 파일은 저장소에 올리지 마세요.


.gitignore 파일의 구성 리스트를 확인해주세요
26.12.23 16:21 기준 상태 입니다.

```shell
*.env
.venv/
__pycache__/
*.py[cod]
logs/
*.log
*_log.txt
scraper/
```

github pull & commit 과정에서 해당 파일이나 로그가 포함될경우 폴더가 너무 난잡해지니 해당부분 동기화 목록에서 제거해주세요

제거 방법은 guide.md 에 작성해 두었습니다.

따라하기 어려우실경우 llm에게 시키세요

현재 동기화 제외목록은 다음과 같습니다.

|폴더 목록 | 파일 목록 |
|venv      | .env      |
|log       |           |
|scraper   |           |
|--pycache |           |

pyproject.toml 동기화 오류 시 guide.md의 project.toml 이메일 수정법 확인해주세요
