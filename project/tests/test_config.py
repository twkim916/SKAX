import pytest

from pitstop import config


def test_require_returns_value_from_env_file(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "placeholder")
    monkeypatch.delenv("DATABASE_URL")
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=postgresql://example\n", encoding="utf-8")
    config.load_env(env)
    assert config.require("DATABASE_URL") == "postgresql://example"


@pytest.mark.parametrize("value", [None, "", "  "])
def test_require_rejects_missing_value(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL", value)
    with pytest.raises(config.MissingSettingError, match="DATABASE_URL"):
        config.require("DATABASE_URL")
