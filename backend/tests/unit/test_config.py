import pytest

from app.core.config import Settings


@pytest.mark.usefixtures("clean_env")
def test_defaults_need_no_environment() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.demo_db_port == 5433
    assert settings.query_timeout_seconds == 10
    assert settings.query_row_limit == 500
    assert settings.llm_provider == "ollama"
    assert settings.ollama_model == "qwen2.5-coder:3b"


@pytest.mark.usefixtures("clean_env")
def test_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5-coder:7b")
    monkeypatch.setenv("QUERY_ROW_LIMIT", "50")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.ollama_model == "qwen2.5-coder:7b"
    assert settings.query_row_limit == 50


def test_cors_origins_are_split_and_trimmed() -> None:
    settings = Settings(_env_file=None, cors_origins=" http://a.test , ,http://b.test")  # type: ignore[call-arg]
    assert settings.cors_origin_list == ["http://a.test", "http://b.test"]


def test_reader_url_escapes_and_hides_password() -> None:
    settings = Settings(_env_file=None, demo_db_reader_password="p@ss:w/rd")  # type: ignore[call-arg]
    url = settings.demo_db_reader_url()
    assert url.password == "p@ss:w/rd"
    assert "p@ss" not in str(url)
    assert "p%40ss" in url.render_as_string(hide_password=False)  # "@" is escaped


def test_invalid_row_limit_is_rejected() -> None:
    with pytest.raises(ValueError, match="query_row_limit"):
        Settings(_env_file=None, query_row_limit=0)  # type: ignore[call-arg]


@pytest.mark.usefixtures("clean_env")
def test_relative_paths_resolve_from_repo_root(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import REPO_ROOT

    monkeypatch.setenv("DATA_DIR", "data")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.data_dir == REPO_ROOT / "data"
    assert settings.vector_store_dir == REPO_ROOT / "data" / "chroma"
    assert settings.examples_dir == REPO_ROOT / "examples"
