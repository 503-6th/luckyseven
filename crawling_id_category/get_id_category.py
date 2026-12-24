from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
import time
import random
import json
import os


# [수정 이력 / 변경 사항]
#   - save_id_to_json() : 중복 체크 방식을 existing_map(dict)에서 existing_ids(set)으로 변경하여 최적화
#   - save_id_to_json() : '미분류' 자동 갱신 로직 제거 (신규 place_id만 추가하도록 변경)
#   - 주석 정리 : 실행 방법 섹션 및 '미분류' 갱신 관련 설명 제거

# ==============================================================================
# [프로그램 설명]
#   네이버 플레이스(pcmap.place.naver.com)에서 전주시 전체 법정동(완산구 46개 + 덕진구 37개)을
#   자동으로 순회하며 음식점의 고유 ID(place_id)와 카테고리(category)를 수집해 JSON 파일로 저장합니다.
#
# [저장 파일 위치]
#   ./DATA/place_id_category.json  (폴더가 없으면 자동 생성됩니다)
#   형식: [ {"place_id": "12345678", "category": "한식"}, ... ]
#
# [사용된 라이브러리 및 설치 방법]
#   1. 외부 라이브러리 (최초 1회 설치 필요)
#      - selenium : 크롬 브라우저 자동 제어 및 동적 웹페이지 크롤링
#      * 설치 명령어 : pip install selenium
#      * pip 인식이 안 될 때 : python -m pip install selenium
#      (※ 최신 Selenium은 ChromeDriver를 자동으로 관리하므로 별도 드라이버 다운로드 불필요)
#
#   2. 파이썬 기본 내장 라이브러리 (별도 설치 불필요)
#      - time   : 페이지 로딩 대기 및 차단 방지용 딜레이
#      - random : 일정한 패턴을 피하기 위한 랜덤 대기 시간 생성
#      - json   : 데이터 파싱(data-nlog-params) 및 JSON 파일 읽기/쓰기
#      - os     : 저장 폴더 생성 및 파일 경로/존재 여부 확인
#
# [중단 및 이어하기 안내]
#   - 실행 중 Ctrl + C로 중단해도 직전 법정동까지 수집된 데이터는 파일에 저장되어 있습니다.
#   - 다시 처음부터 실행해도 기존 place_id는 중복 저장되지 않습니다.
#   - 시간을 아끼려면 main() 함수의 START_DONG 변수에 이어서 시작할 동 이름을 입력하세요.
# ==============================================================================

# 전주시 전체 법정동 리스트 (완산구 46개 + 덕진구 37개)
JEONJU_DONGS = [
    # 완산구 (46개)
    "중앙동1가", "중앙동2가", "중앙동3가", "중앙동4가",
    "다가동1가", "다가동2가", "다가동3가", "다가동4가",
    "고사동", "태평동",
    "경원동1가", "경원동2가", "경원동3가",
    "풍남동1가", "풍남동2가", "풍남동3가",
    "전동1가", "전동3가", "교동",
    "중노송동", "남노송동", "서노송동",
    "동완산동", "서완산동1가", "서완산동2가",
    "동서학동", "대성동", "색장동", "서서학동",
    "중화산동1가", "중화산동2가", "서신동",
    "평화동1가", "평화동2가", "평화동3가", "석구동", "원당동",
    "삼천동1가", "삼천동2가", "삼천동3가", "중인동", "용복동",
    "효자동1가", "효자동2가", "효자동3가", "상림동", 

    # 덕진구 (37개)
    "진북동", "인후동1가", "인후동2가",
    "덕진동1가", "덕진동2가", "금암동",
    "팔복동1가", "팔복동2가", "팔복동3가", "팔복동4가",
    "우아동1가", "우아동2가", "우아동3가", "산정동", "금상동",
    "호성동1가", "호성동2가", "호성동3가",
    "송천동1가", "송천동2가", "전미동1가", "전미동2가",
    "반월동", "화전동", "용정동", "성덕동", "원동",
    "도도동", "강흥동", "도덕동", "남정동",
    "고랑동", "여의동", "여의동2가", "만성동", "장동", "중동",

    # 다른 키워드
    #"신시가지", "전북대", "전주역", "객사", "혁신도시", "에코시티", "한옥마을", "완산구 일식", "덕진구 일식", 
    #"완산구 중식", "덕진구 중식", "완산구 양식", "덕진구 양식", "완산구 비빔밥", "덕진구 비빔밥",
    #"완산구 떡볶이", "덕진구 떡볶이", "완산구 김밥", "덕진구 김밥", "완산구 곱창", "덕진구 곱창",
    #"완산구 콩나물국밥", "덕진구 콩나물 국밥", "완산구 치킨", "덕진구 치킨", "완산구 횟집", "덕진구 횟집",
    #"완산구 맥주", "덕진구 맥주", "완산구 술집", "덕진구 술집", "완산구 초밥", "덕진구 초밥", "완산구 돈까스",
    #"덕진구 돈까스", "완산구 샐러드", "덕진구 샐러드", "완산구 브런치", "덕진구 브런치", "완산구 샌드위치", "덕진구 샌드위치",
    #"완산구 피자", "덕진구 피자", "완산구 빵", "덕진구 빵", "완산구 버거", "덕진구 버거", "완산구 팥죽", "덕진구 팥죽",
    #"완산구 남미음식", "덕진구 남미음식", "완산구 베트남음식", "덕진구 베트남음식", "완산구 인도음식", "덕진구 인도음식",
    #"완산구 닭강정", "덕진구 닭강정", "완산구 냉면", "덕진구 냉면", "완산구 양꼬치", "덕진구 양꼬치", "완산구 훠궈", "덕진구 훠궈",
    #"완산구 비빔국수", "덕진구 비빔국수",
    #"완산구 부대찌개", "덕진구 부대찌개", "완산구 해물탕", "덕진구 해물탕", "완산구 생선구이", "덕진구 생선구이",
    #"완산구 한식뷔페", "덕진구 한식뷔페", "완산구 뷔페", "덕진구 뷔페", "완산구 죽", "덕진구 죽", "완산구 삼겹살", "덕진구 삼겹살",
    #"완산구 삼계탕", "덕진구 삼계탕", "완산구 닭볶음탕", "덕진구 닭볶음탕", "완산구 백숙", "덕진구 백숙", "완산구 소고기", "덕진구 소고기",
    #"완산구 무한리필", "덕진구 무한리필", "완산구 김치찌개", "덕진구 김치찌개",
    
]

def create_driver():
    """
    크롬 브라우저(WebDriver)를 실행하고 안정화 옵션을 적용하여 반환합니다.
    """
    try:
        options = webdriver.ChromeOptions()
        options.add_argument('--disable-gpu')             # GPU 가속 비활성화 (오류 방지)
        options.add_argument('--no-sandbox')              # 샌드박스 모드 해제 (권한 오류 방지)
        options.add_argument('--disable-dev-shm-usage')   # 공유 메모리 부족 오류 방지
        driver = webdriver.Chrome(options=options)
        print('크롬 브라우저가 시작되었습니다')
        return driver
    except Exception as e:
        print('크롬 브라우저를 실행할 수 없습니다')
        print(f'상세 내용 : {e}')
        exit()

def get_id(driver, keyword):
    """
    특정 검색 키워드로 네이버 플레이스 목록 페이지를 열고,
    스크롤 및 다음 페이지 이동을 반복하며 {place_id: category} 딕셔너리를 수집합니다.
    """
    place_dict = {}  # 현재 키워드 내에서 중복 수집 방지용 {place_id: category}

    # x, y 좌표는 전주시 중심 부근 고정값 (검색 결과의 지역 기준점)
    url = f'https://pcmap.place.naver.com/restaurant/list?query={keyword}&x=127.133088&y=35.837424'
    driver.get(url)
    page_num = 1

    while True:
        time.sleep(random.uniform(2.0, 3.0))  # 페이지 로딩 대기 (차단 방지)
        try:
            # 1. 목록 영역의 스크롤 컨테이너가 나타날 때까지 최대 10초 대기
            scroll_container = WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "#_pcmap_list_scroll_container"))
            )

            # 2. 리스트 맨 아래까지 반복 스크롤하여 지연 로딩(Lazy Loading)된 항목 전체 표시
            last_height = driver.execute_script("return arguments[0].scrollHeight", scroll_container)
            while True:
                driver.execute_script("arguments[0].scrollTop = arguments[0].scrollHeight", scroll_container)
                time.sleep(random.uniform(1.5, 2.3))

                new_height = driver.execute_script("return arguments[0].scrollHeight", scroll_container)
                if new_height == last_height:  # 더 이상 늘어나지 않으면 스크롤 완료
                    break
                last_height = new_height

            # 3. 목록의 모든 li 항목을 순회하며 place_id와 category 추출
            items = driver.find_elements(By.CSS_SELECTOR, ".XUrfU li")
            print(f"  [{keyword} - {page_num}페이지] {len(items)}개 li 확인 중...")

            for li in items:
                try:                   
                    a_tags = li.find_elements(By.CSS_SELECTOR, "a[data-nlog-params]")
                    if not a_tags:
                        continue

                    raw_text = a_tags[0].get_attribute("data-nlog-params")
                    if not raw_text:
                        continue

                    # JSON 문자열에서 place_id 추출
                    parsed = json.loads(raw_text)
                    place_id = parsed.get("place_id")
                    if not place_id:
                        continue

                    place_id_str = str(place_id).strip()
                    if place_id_str in place_dict:  # 같은 키워드 내 중복 제외
                        continue

                    # 네이버 플레이스 UI 템플릿에 따라 카테고리 클래스명이 다르게 내려오므로 3종 모두 탐색
                    # (NOJeK의 경우 첫 번째 요소가 카테고리, 두 번째 요소가 주소임)
                    cat_elems = li.find_elements(By.CSS_SELECTOR, "span.KCMnt, span.YzBgS, span.NOJeK")
                    if cat_elems:
                        category = cat_elems[0].get_attribute("textContent").strip()
                    else:
                        category = "미분류"

                    print(f"    {place_id_str} : {category}")
                    place_dict[place_id_str] = category

                except Exception:
                    # 개별 항목 파싱 실패 시 멈추지 않고 다음 항목으로 진행
                    continue

            # 4. '다음페이지' 버튼 확인 및 클릭 (비활성화 상태면 마지막 페이지로 판단 후 종료)
            next_btn = WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.XPATH, '//a[.//span[text()="다음페이지"]]'))
            )
            if next_btn.get_attribute("aria-disabled") == "true":
                break

            next_btn.click()
            page_num += 1
            time.sleep(random.uniform(2.0, 3.2))

        except Exception as e:
            print(f"  [{keyword}] 페이지 수집 종료: {e}")
            break

    return place_dict


def save_id_to_json(place_dict, keyword):
    """
    기존 JSON 파일을 불러와 중복되는 place_id는 제외하고 신규 데이터만 누적 저장합니다.
    """
    path = './DATA'
    file_name = 'place_id_category.json'
    full_path = os.path.join(path, file_name)
    os.makedirs(path, exist_ok=True)

    # 1. 기존 JSON 파일 로드 (없으면 빈 리스트로 시작)
    existing_data = []
    if os.path.exists(full_path):
        with open(full_path, 'r', encoding='utf-8') as f:
            try:
                loaded = json.load(f)
                if isinstance(loaded, list):
                    existing_data = loaded
                elif isinstance(loaded, dict):
                    # 구버전 dict 형식 파일일 경우 리스트 형식으로 자동 변환
                    existing_data = [
                        {"place_id": str(k).strip(), "category": str(v).strip()}
                        for k, v in loaded.items()
                    ]
            except json.JSONDecodeError:
                existing_data = []

    # 2. 빠른 중복 조회를 위해 기존 place_id를 set으로 추출
    existing_ids = {item["place_id"] for item in existing_data}

    # 3. 신규 데이터만 추가
    new_count = 0
    for pid, cat in place_dict.items():
        if pid not in existing_ids:
            existing_data.append({
                "place_id": pid,
                "category": cat
            })
            existing_ids.add(pid)
            new_count += 1

    # 4. UTF-8 인코딩 및 보기 좋은 들여쓰기(indent=4)로 저장
    with open(full_path, 'w', encoding='utf-8') as f:
        json.dump(existing_data, f, ensure_ascii=False, indent=4)

    print(f'[{keyword} 저장 완료] 수집: {len(place_dict)}개 / 신규 추가: {new_count}개 / 총 누적: {len(existing_data)}개\n')


def main():
    driver = " "
    try:
        driver = create_driver()

        # [이어하기 설정]
        # 처음부터 돌릴 때는 None 유지
        # 중간에 중단했다가 특정 동부터 다시 시작하려면 아래처럼 동 이름을 입력하세요.
        # 예: START_DONG = "남노송동"
        START_DONG = None

        if START_DONG and START_DONG in JEONJU_DONGS:
            start_idx = JEONJU_DONGS.index(START_DONG)
        else:
            start_idx = 0

        # 지정된 시작 위치부터 전주 전체 동 자동 순회
        for idx, dong in enumerate(JEONJU_DONGS[start_idx:], start=start_idx + 1):
<<<<<<< HEAD
            keyword = f"전주{dong} 국수집" # 예: 전주{dong} 한식 음식점
=======
            keyword = f"전주{dong} 맛집" # 예: 전주{dong} 한식 음식점
>>>>>>> 0230b58685b65e65709f65489e4eeee27984ab62
            print(f"\n========== ({idx}/{len(JEONJU_DONGS)}) '{keyword}' 수집 시작 ==========")

            place_dict = get_id(driver, keyword)
            save_id_to_json(place_dict, keyword)  # 한 동이 끝날 때마다 즉시 중간 저장

            # 다음 동 검색 전 네이버 봇 차단 방지를 위한 랜덤 휴식
            if idx < len(JEONJU_DONGS):
                sleep_sec = random.uniform(3.0, 5.0)
                print(f"다음 동 이동 전 {sleep_sec:.1f}초 대기...")
                time.sleep(sleep_sec)

        print("전체 수집이 완료되었습니다!")

    except KeyboardInterrupt:
        print('\n사용자가 프로그램을 중단했습니다. 직전 동까지 수집된 데이터는 안전하게 저장되어 있습니다.')
    except Exception as e:
        print(f'오류가 발생했습니다: {e}')
    finally:
        if driver:
            driver.quit()
            print('브라우저를 종료했습니다')


if __name__ == '__main__':
    main()
