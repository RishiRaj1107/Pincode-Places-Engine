class RequestCounter:
    """Count attempted provider requests without imposing a maximum."""

    def __init__(self):
        self.used = 0

    def record(self) -> None:
        self.used += 1
