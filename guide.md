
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

