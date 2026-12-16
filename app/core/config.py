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
    boundary_provider: str = "geojson"
    google_api_key: str = ""
    database_url: str = Field(default="", repr=False)

    geojson_path: str = "data/pincode_boundaries.geojson"
    categories_path: str = "config/categories.yaml"

    coarse_cell_m: float = 2000.0
    min_cell_m: float = 150.0

    default_max_calls: int = 150
    max_api_calls: int = 300
    max_concurrency: int = 5

    request_timeout_s: float = 15.0
    default_country_code: str = "91"

    @field_validator("geojson_path", "categories_path")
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

    @field_validator("google_api_key", "database_url")
    @classmethod
    def normalize_credentials(cls, value: str) -> str:
        return value.strip()

    @field_validator("default_country_code")
    @classmethod
    def normalize_country_code(cls, value: str) -> str:
        return value.strip().lstrip("+")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls()
