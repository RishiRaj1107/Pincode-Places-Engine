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
