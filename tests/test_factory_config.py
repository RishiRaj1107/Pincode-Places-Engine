import pytest

from app.core.config import BASE_DIR, Settings
from app.core.errors import ConfigError
from app.factory import build_service


def test_defaults_are_google_plus_sqlite(monkeypatch):
    for k in ("PLACE_PROVIDER", "BOUNDARY_PROVIDER", "GOOGLE_API_KEY", "SQLITE_PATH"):
        monkeypatch.delenv(k, raising=False)
    s = Settings.from_env()
    assert (s.place_provider, s.boundary_provider) == ("google", "sqlite")
    assert s.sqlite_path == str(BASE_DIR / "data" / "pincode_boundaries.db")
    assert s.geojson_path == str(BASE_DIR / "data" / "pincode_boundaries.geojson")


def test_google_without_key_is_a_clear_config_error(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("PLACE_PROVIDER", "google")
    with pytest.raises(ConfigError):
        build_service(Settings.from_env())


def test_provider_is_switched_by_config_only(monkeypatch):
    monkeypatch.setenv("PLACE_PROVIDER", "mock")
    svc = build_service(Settings.from_env())
    assert svc.places.capabilities.name == "mock"


def test_unknown_provider_rejected(monkeypatch):
    monkeypatch.setenv("PLACE_PROVIDER", "nope")
    with pytest.raises(ConfigError):
        build_service(Settings.from_env())
