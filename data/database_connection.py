"""Shared MySQL connection setup for the collection application.
데이터 수집 프로그램에서 공통으로 사용하는 MySQL 연결을 설정합니다.
"""

import os

import mysql.connector
from dotenv import load_dotenv
from mysql.connector.connection import MySQLConnection


def connect_database() -> MySQLConnection:
    """환경 변수에서 MySQL 접속 정보를 읽고 연결을 생성합니다."""
    load_dotenv()
    settings = {
        "host": os.getenv("host"),
        "user": os.getenv("user"),
        "password": os.getenv("password"),
        "database": os.getenv("dbname"),
    }
    missing_settings = [
        name for name, value in settings.items() if not value
    ]
    if missing_settings:
        raise ValueError(
            "DB 접속 설정이 누락되었습니다: " + ", ".join(missing_settings)
        )

    connection_settings = {
        name: value for name, value in settings.items() if value is not None
    }
    return mysql.connector.connect(**connection_settings)
