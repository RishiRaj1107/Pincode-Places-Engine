import pytest

from app.adapters.boundaries.mock_boundary import MockBoundaryProvider
from app.adapters.places.mock_provider import MockPlaceProvider
from app.core.categories import CategoryMapper
from app.core.config import Settings
from app.services.search_service import SearchService

try:
    import pytest_asyncio  # noqa: F401
except ImportError:
    import asyncio
    import inspect

    @pytest.hookimpl(tryfirst=True)
    def pytest_pyfunc_call(pyfuncitem):
        if inspect.iscoroutinefunction(pyfuncitem.obj):
            args = {a: pyfuncitem.funcargs[a] for a in pyfuncitem._fixtureinfo.argnames}
            asyncio.run(pyfuncitem.obj(**args))
            return True


@pytest.fixture
def cats():
    return CategoryMapper.from_file(Settings.from_env().categories_path)


@pytest.fixture
def settings():
    return Settings(place_provider="mock", boundary_provider="mock", max_api_calls=1000,
                    default_max_calls=500, coarse_cell_m=2000, min_cell_m=100)


@pytest.fixture
def service(cats, settings):
    return SearchService(MockPlaceProvider(), MockBoundaryProvider(), cats, settings)
