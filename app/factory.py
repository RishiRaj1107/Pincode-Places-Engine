from app.core.categories import CategoryMapper
from app.core.config import Settings
from app.core.errors import ConfigError
from app.services.search_service import SearchService


def build_place_provider(s: Settings, cats: CategoryMapper):
    match s.place_provider:
        case "mock":
            from app.adapters.places.mock_provider import MockPlaceProvider
            return MockPlaceProvider()

        case "google":
            from app.adapters.places.google_places import GooglePlacesProvider
            return GooglePlacesProvider(
                s.google_api_key, cats, s.request_timeout_s
            )

        case _:
            raise ConfigError(
                f"Unknown PLACE_PROVIDER '{s.place_provider}' "
                "(known: google, mock)"
            )


def build_boundary_provider(s: Settings):
    match s.boundary_provider:
        case "mock":
            from app.adapters.boundaries.mock_boundary import MockBoundaryProvider
            return MockBoundaryProvider()

        case "geojson":
            from app.adapters.boundaries.geojson_boundary import GeoJSONBoundaryProvider
            return GeoJSONBoundaryProvider(s.geojson_path)

        case "postgres":
            from app.adapters.boundaries.postgres_boundary import PostgresBoundaryProvider
            return PostgresBoundaryProvider(s.database_url)

        case "geocoding":
            from app.adapters.boundaries.geocoding_bbox import GeocodingBBoxBoundaryProvider
            return GeocodingBBoxBoundaryProvider(
                s.google_api_key, s.request_timeout_s
            )

        case _:
            raise ConfigError(
                f"Unknown BOUNDARY_PROVIDER '{s.boundary_provider}' "
                "(known: geojson, geocoding, mock, postgres)"
            )


def build_service(s: Settings | None = None) -> SearchService:
    if s is None:
        s = Settings.from_env()

    cats = CategoryMapper.from_file(s.categories_path)

    return SearchService(
        build_place_provider(s, cats),
        build_boundary_provider(s),
        cats,
        s
    )
