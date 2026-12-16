from pathlib import Path

import yaml

from app.core.errors import ConfigError, UnknownCategory


class CategoryMapper:

    def __init__(self, data: dict):
        self._cats = data.get("categories", {})
        self._alias = {}

        for key, config in self._cats.items():
            self._alias[key.lower().strip()] = key

            for alias in config.get("aliases", []):
                self._alias[alias.lower().strip()] = key

    @classmethod
    def from_file(cls, path: str) -> "CategoryMapper":
        data = yaml.safe_load(
            Path(path).read_text(encoding="utf-8")
        )

        if not isinstance(data, dict):
            raise ConfigError("Invalid category configuration")

        return cls(data)

    def lookup(self, user_text: str) -> str | None:
        """Canonical key for known keywords, else None."""
        return self._alias.get(user_text.lower().strip())

    def resolve(self, user_text: str) -> str:
        key = self.lookup(user_text)

        if key is None:
            raise UnknownCategory(
                f"Unknown category '{user_text}'. "
                f"Known: {sorted(self._cats)}"
            )

        return key

    def types_or_none(
        self, key: str | None, provider: str
    ) -> list[str] | None:

        if not key:
            return None

        types = self._cats.get(key, {}).get(provider)

        return list(types) if types else None

    def provider_types(
        self, key: str, provider: str
    ) -> list[str]:

        types = self.types_or_none(key, provider)

        if not types:
            raise UnknownCategory(
                f"Category '{key}' has no mapping "
                f"for provider '{provider}'"
            )

        return types

    def keys(self) -> list[str]:
        return sorted(self._cats)

    def suggestions(self) -> list[str]:
        return sorted(self._alias)