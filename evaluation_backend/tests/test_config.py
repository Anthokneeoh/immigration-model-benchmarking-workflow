from pathlib import Path
import pytest
from pydantic import ValidationError
from app.core.config import BACKEND_ENV_FILE, Settings


def test_backend_env_path_is_absolute_and_independent_of_cwd():
    assert Path(BACKEND_ENV_FILE).is_absolute()
    assert Path(BACKEND_ENV_FILE).name == ".env"
    assert Path(BACKEND_ENV_FILE).parent.name == "evaluation_backend"
    assert Settings.model_config["env_file"] == BACKEND_ENV_FILE


def test_process_environment_overrides_backend_env_file(tmp_path, monkeypatch):
    local_env = tmp_path / ".env"
    local_env.write_text("API_TOKEN=dotenv-token\n")
    monkeypatch.setenv("API_TOKEN", "process-token")
    settings = Settings(_env_file=local_env)
    assert settings.api_token == "process-token"


def test_supabase_api_url_is_not_used_as_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    settings = Settings(_env_file=None)
    assert settings.supabase_url == "https://example.supabase.co"
    assert settings.database_url is None


def test_invalid_connection_string_is_not_echoed_in_validation_error():
    private_url = "https://user:private-password@example.invalid/database"
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, database_url=private_url)
    assert private_url not in str(error.value)
