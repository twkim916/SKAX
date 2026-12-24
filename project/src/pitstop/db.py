"""Supabase PostgreSQL 연결."""

import os
from pathlib import Path

import psycopg

from pitstop import config

# Supabase가 공개 배포하는 루트 인증서(2031-04-26 만료). 비밀 정보가 아니다.
CA_CERTIFICATE = Path(__file__).parent / "certs" / "supabase-root-2021-ca.crt"


class DatabaseConnectionError(RuntimeError):
    """DB에 연결하지 못했을 때 발생한다."""


def connect() -> psycopg.Connection:
    """.env의 DATABASE_URL과 DATABASE_PASSWORD로 연결한다.

    비밀번호를 따로 받으므로 특수문자를 URL 인코딩하지 않아도 된다.
    DATABASE_PASSWORD가 비어 있으면 주소에 든 비밀번호를 쓴다.

    드라이버의 원래 오류에는 접속 주소 일부가 들어갈 수 있으므로
    원인만 추려서 알리고 원래 오류는 연결하지 않는다.
    """
    config.load_env()
    url = config.require("DATABASE_URL")
    if "[YOUR-PASSWORD]" in url:
        raise DatabaseConnectionError(
            "DATABASE_URL의 [YOUR-PASSWORD]를 실제 DB 비밀번호로 바꾸세요."
        )
    password = os.environ.get("DATABASE_PASSWORD")
    extra = {"password": password} if password else {}
    try:
        # 연결 풀러와 함께 쓸 수 있도록 서버 측 prepared statement를 끈다.
        return psycopg.connect(
            url,
            sslmode="verify-full",
            sslrootcert=str(CA_CERTIFICATE),
            connect_timeout=15,
            prepare_threshold=None,
            **extra,
        )
    except psycopg.Error as error:
        reason = _safe_reason(str(error))
    raise DatabaseConnectionError(f"DB에 연결하지 못했습니다: {reason}")


def describe_error(error: psycopg.Error) -> str:
    """조회나 저장 중 오류를 안전하게 설명한다.

    서버가 보낸 오류는 SQL에 관한 내용이라 보여준다. 연결 오류의 원문은 접속 주소가
    섞일 수 있어 숨긴다.
    """
    name = type(error).__name__
    if error.sqlstate and error.diag.message_primary:
        return f"{name}: {error.diag.message_primary}"
    if not isinstance(error, (psycopg.OperationalError, psycopg.InterfaceError)):
        return f"{name}: 보낸 값이나 SQL을 처리하지 못했습니다."
    return f"{name}: DB와 연결이 끊겼거나 응답이 없습니다. 잠시 뒤 다시 실행하세요."


def _safe_reason(message: str) -> str:
    message = message.lower()
    if 'missing "="' in message:
        return "postgresql://로 시작하는 접속 주소가 아닙니다. 주소 전체를 복사했는지 확인하세요."
    if "percent-encoded" in message:
        return "비밀번호의 % 문자를 %25로 바꾸세요."
    if "invalid port" in message or "invalid integer value" in message:
        return "포트를 읽을 수 없습니다. 비밀번호의 특수문자는 URL 인코딩이 필요합니다."
    if "no password supplied" in message:
        return "비밀번호가 없습니다. .env의 DATABASE_PASSWORD에 입력하세요."
    if "password authentication failed" in message:
        return "비밀번호가 맞지 않습니다."
    if "tenant or user not found" in message or "enotfound" in message:
        return "사용자 이름이나 지역이 맞지 않습니다. Session pooler 주소를 다시 복사하세요."
    if "timeout" in message or "timed out" in message:
        return "응답 시간이 초과되었습니다. 네트워크나 프로젝트 일시 정지 여부를 확인하세요."
    if "certificate" in message:
        return "서버 인증서를 확인하지 못했습니다. 네트워크가 안전한지 확인하세요."
    if "max client" in message or "too many" in message:
        return "동시 접속 수가 한도를 넘었습니다. 잠시 뒤 다시 시도하세요."
    if "refused" in message:
        return "서버가 연결을 거부했습니다. 주소의 포트와 프로젝트 상태를 확인하세요."
    if "resolve" in message or "getaddrinfo" in message:
        return (
            "호스트를 찾을 수 없습니다. Session pooler 주소인지, "
            "비밀번호에 @나 / 같은 문자가 있는지 확인하세요."
        )
    return (
        "원인을 특정하지 못했습니다. 접속 주소 형식과 Supabase 프로젝트 상태를 확인하세요. "
        "비밀번호에 특수문자가 있으면 URL 인코딩이 필요합니다."
    )
