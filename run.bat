@echo off
chcp 65001 >nul
cd /d "%~dp0"
REM 현재 폴더를 출력
cd

REM 파이썬 프로그램을 실행합니다
uv run run.py

REM pause는 사용자가 아무 키나 누를때까지 콘솔창을 닫지 않고 기다립니다
pause