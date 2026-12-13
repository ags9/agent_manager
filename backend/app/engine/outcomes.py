"""How a step ends other than by finishing: it fails, or it waits."""


class StepFailed(Exception):
    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(f"{code}: {message}")


class Waiting(Exception):
    def __init__(self, event: str | None = None):
        self.event = event
