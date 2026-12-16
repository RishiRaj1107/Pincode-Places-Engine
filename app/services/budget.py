class Budget:
    def __init__(self, max_calls: int):
        self.max_calls = max_calls
        self.used = 0

    def try_spend(self) -> bool:
        if self.used >= self.max_calls:
            return False
        self.used += 1
        return True
