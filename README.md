# Luckyseven

네이버 플레이스의 업체·메뉴·리뷰 데이터를 수집하고 MySQL에 저장해 통계와 맛집 리포트를 제공하는 Python 프로젝트입니다.

## 주요 기능

- 검색어로 업체 ID와 카테고리를 수집하고 DB에 등록
- 업체 정보, 메뉴, 상세 정보, 리뷰 및 리뷰 반응 수집
- 수집 상태와 리뷰 중복을 DB에서 관리하고 JSON 백업 생성
- 업체·리뷰 통계, 반응별 분석 및 마스킹 리뷰 샘플 생성
- Flask 기반 추천 리포트·태그 랭킹·DB 현황 보드 제공

## 빠른 시작

### 요구 사항

- Python 3.12 이상
- MySQL 데이터베이스
- 크롤링 기능 사용 시 Google Chrome
- Windows 실행 예시는 PowerShell 기준

### 설치

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install flask selenium pandas mysql-connector-python python-dotenv
```

### DB 연결 설정

프로젝트 루트에 `.env` 파일을 만들고 실제 MySQL 접속 정보를 입력합니다. 이 파일은 저장소에 올리지 마세요.

```dotenv
host=localhost
user=your_user
password=your_password
dbname=your_database
```

MySQL 서버와 프로젝트에 필요한 테이블이 준비되어 있어야 합니다.

### 실행

대화형 메뉴:

```powershell
.\.venv\Scripts\python.exe main.py
```

리포트 서버:

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\jeonju_mat_ai_web\requirements.txt
.\.venv\Scripts\python.exe .\jeonju_mat_ai_web\app.py
```

웹 보드는 `jeonju_mat_ai_web/app.py`가 제공하며, 이전 단일 리포트 서버인 `data.report_api` 대신 사용합니다. 기본 접속 주소는 `http://127.0.0.1:8000/`입니다. 다른 PC에서 접속하려면 `.env`에 `APP_HOST=0.0.0.0`을 설정하고 신뢰할 수 있는 내부 네트워크에서만 실행하세요.

## 문서

- [통합 프로그램 위키](program_wiki.md): 아키텍처, 실행·수집 흐름, DB, 선택자 설정, 보드 및 유지보수 안내
- [원본 문서 모음](docs/source/): 통합 전 Markdown 문서
- [HTML 선택자 설정](data/html_selectors.json): 크롤러의 페이지 선택자와 대기 시간

## 데이터 및 보안

`.env`에는 DB 자격 증명이 들어가므로 공유하거나 커밋하지 마세요. 수집 JSON과 로그는 로컬 데이터이며 Git 추적 대상이 아닙니다. 리포트 서버는 읽기 전용 화면/API를 제공하며, 인터넷에 공개하지 말고 신뢰할 수 있는 내부 네트워크에서만 사용하세요.
