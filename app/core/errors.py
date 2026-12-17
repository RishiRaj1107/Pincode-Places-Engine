class AppError(Exception):
    pass


class UnknownCategory(AppError):
    pass


class BoundaryNotFound(AppError):
    pass


class ProviderError(AppError):
    pass


class InvalidPincode(AppError):
    pass


class InvalidQuery(AppError):
    pass


class ConfigError(AppError):
    pass


class RateLimitError(ProviderError):
    """Provider quota or rate limit exceeded."""


class ProviderAuthError(ProviderError):
    """Provider denied the submitted API key or access."""


class TemporaryProviderError(ProviderError):
    """Provider unavailable after bounded retries."""


class SearchTimeout(AppError):
    """Search deadline elapsed before usable scan results."""


class ScanStopped(AppError):
    """Internal signal: another grid cell has already stopped the scan."""
