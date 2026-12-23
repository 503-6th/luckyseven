from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
import pandas as pd
from datetime import date
import time
import os

def get_keyword() :
    keyword = input('검색 키워드를 입력하세요')
    if not keyword :
        print('잘못된 입력입니다')
        exit()
    keyword = keyword.strip()
    if keyword == '':
        print('잘못된 키워드입니다')
        exit()
    return keyword

def create_driver() :
    # Selenium WebDriver를 생성하고 초기 설정
    # 반환 : driver 객체
    try :
        driver = webdriver.Chrome()
        print('크롬 브라우저가 시작되었습니다')
        return driver
    except Exception as e :
        print('크롬 브라우저를 실행할 수 없습니다')
        print(f'상세 내용 : {e}')
        exit()

def get_names(driver,keyword) :
    pageNum = 1
    namelist = []
    url = f'https://pcmap.place.naver.com/place/list?query={keyword}&x=127.133088&y=35.837424'
    driver.get(url)
    time.sleep(2)
    while True :
        try :
            selector = "span.TYaxT"
            nameobjs = WebDriverWait(driver,10).until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, selector)))
            if nameobjs :
                for item in nameobjs :
                    print(item.text)
                    namelist.append(item.text)
            # 다음페이지 넘어가기
            next_btn = WebDriverWait(driver,10).until(EC.presence_of_element_located((By.XPATH, '//a[.//span[text()="다음페이지"]]')))
            if next_btn.get_attribute("aria-disabled") == "true":
                break
            next_btn.click()
            time.sleep(2)
        except Exception as e :
            print(e)
            break
    return namelist

def save_names_to_csv(name_list,keyword) :
    df = pd.DataFrame(name_list, columns=['name'])
    path = './DATA'
    file_name = f'{keyword}_names.csv'
    full_path = os.path.join(path, file_name)
    os.makedirs(path, exist_ok=True)
    # 이전 작업 이후 남아있는 URL 목록 파일이 있으면
    if os.path.exists(full_path) :
        # 이어쓰기
        df.to_csv(
            full_path, encoding='utf-8',
            mode='a', index=False, header=False)
        print('기존 파일에 링크를 추가했습니다')
        print(f'파일명 : {full_path}')
    else :
        df.to_csv(
            full_path, encoding='utf-8',
            index=False, header=False)
        print('새 파일을 생성했습니다')
        print(f'파일명 : {full_path}')

def main() :
    driver = None
    try :
        # 작업 흐름에 맞게 함수들을 호출
        # 1. 키워드 입력 받기
        keyword = get_keyword()
        # 2. 브라우저 시작
        driver = create_driver()
        
        # 4. 키워드로 검색 결과 페이지 요청 하고 페이지 순회하며 링크 수집
        name_list = get_names(driver,keyword)
        # 5. 파일로 저장 : 파일명에 키워드와 일자 넣기
        save_names_to_csv(name_list,keyword)

    except KeyboardInterrupt :
        # 콘솔에서 사용자가 ctrl+c로 프로그램 중단
        print('사용자가 프로그램을 중단했습니다')
    except Exception as e :
        print('오류가 발생했습니다')
        print(f'상세 내역 : {e}')
    finally :   # 오류가 발생하든, 하지 않았든, 마지막에 실행
        if driver :
            # driver 객체가 연결한 브라우저를 종료 : driver.close()
            # driver 객체는 여러개 생성할 수 있습니다
            # 모든 브라우저를 종료하고, 메모리 정리
            driver.quit()
            print('브라우저를 종료했습니다')

if __name__ == '__main__' :
    main()