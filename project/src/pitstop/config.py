"""환경 변수(.env)에서 설정을 읽는다."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class MissingSettingError(RuntimeError):
    """필요한 설정이 비어 있을 때 발생한다."""


def load_env(path: Path = PROJECT_ROOT / ".env") -> None:
    """이미 설정된 환경 변수는 덮어쓰지 않는다."""
    load_dotenv(path)


def require(name: str) -> str:
    """설정값을 돌려주고, 비어 있으면 이름만 담은 오류를 낸다."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise MissingSettingError(f"{name} 값이 없습니다. .env 파일에 입력하세요.")
    return value
