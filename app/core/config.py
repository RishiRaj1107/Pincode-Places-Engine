from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        frozen=True,
        extra="ignore",
        validate_default=True,
    )

    place_provider: str = "google"
    boundary_provider: str = "sqlite"
    google_api_key: str = Field(default="", repr=False)

    sqlite_path: str = "data/pincode_boundaries.db"
    geojson_path: str = "data/pincode_boundaries.geojson"
    categories_path: str = "config/categories.yaml"

    coarse_cell_m: float = 2000.0
    min_cell_m: float = 150.0

    max_concurrency: int = Field(default=5, ge=1, le=20)

    request_timeout_s: float = Field(default=15.0, gt=0, allow_inf_nan=False)
    search_timeout_s: float = Field(default=90.0, gt=0, le=600)
    default_country_code: str = "91"
    email_lookup_enabled: bool = False
    email_lookup_timeout_s: float = Field(default=15.0, gt=0, le=60)

    @field_validator("sqlite_path", "geojson_path", "categories_path")
    @classmethod
    def absolute_path(cls, value: str) -> str:
        path = Path(value)

        if not path.is_absolute():
            path = BASE_DIR / path

        return str(path)

    @field_validator("place_provider", "boundary_provider")
    @classmethod
    def normalize_provider(cls, value: str) -> str:
        return value.lower()

    @field_validator("google_api_key")
    @classmethod
    def normalize_api_key(cls, value: str) -> str:
        return value.strip()

    @field_validator("default_country_code")
    @classmethod
    def normalize_country_code(cls, value: str) -> str:
        return value.strip().lstrip("+")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls()
