github 업데이트시 중요파일 제외하기
```
1. 프로젝트 최상위 폴더에 `.gitignore` 파일 생성
2. 해당 파일에 제외할 폴더/파일 이름 작성
```


환경 구성 GUIDE
```shell
uv init . --python 3.12
uv venv
uv add selenium pandas mysql-connector-python python-dotenv
```


연결된 주소 확인
```shell
git remote -v
```


기존 연결 삭제
```shell
git remote remove origin
```

새로운 저장소 연결
```shell
git remote add origin https://github.com/503-6th/luckyseven.git
```

data commit
```shell
git add .
git commit -m "first commit"
```


신규 저장소 코드 올리기
```
git push -u origin main
```

커밋 후 반드시 푸시

최초 구동 시 github 파일 pull을 통해 최신상태 반영

```shell
git pull origin main --rebase
```

pull 실행시 error 발생할 경우

```shell
git pull origin main --allow-unrelated-histories
```

수정 반영을 원하지 않는 파일
```shell
git reset HEAD "파일명.확장자"
```

git 이 이미 추적중인 파일을 추적 목록에서 제거하기
```shell
git rm --cached <파일명>
```

폴더 전체일 경우
```shell
git rm -r --cached "<폴더명>/"
```

- 제거 후 반드시 순서를 지켜서 수행할 것
    ```memo
    .gitignore 파일에 해당 리스트 추가
    ```

    git 캐시에서 삭제
    ```shell
    git rm -r --cached .
    ```

    변경사항 커밋
    ```shell
    git add .
    git commit -m "추적하던 파일을 .gitignore에 추가하고 인덱스에서 제거함"
    ```

project.toml 이메일 수정법

```
작업 환경에 `.gitattributes` 파일을 생성합니다
```


```bash
# 커밋할 때는 이메일을 제거(또는 공통값으로 변경)하는 스크립트 실행
git config filter.hide-email.clean "sed 's/email = \".*\"/email = \"common@example.com\"/'"
# 체크아웃할 때는 내 이메일로 다시 되돌리는 스크립트 실행
git config filter.hide-email.smudge "sed 's/email = \"common@example.com\"/email = \"my.email@domain.com\"/'"
```

db 서버 접속 구문
```bash
mysql -u {user} -p -h {host}
```