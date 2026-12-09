class TackdownError(Exception):
    exit_code = 1


class BadRequest(TackdownError):
    """The caller sent something invalid."""

    exit_code = 2


class NotFound(BadRequest):
    """A card, milestone or draft id does not exist."""


class BoardError(TackdownError):
    """A board file or board state is invalid."""

    exit_code = 1

    def __init__(self, message: str, path: str | None = None, line: int | None = None):
        super().__init__(message)
        self.message = message
        self.path = path
        self.line = line

    def __str__(self) -> str:
        if self.path is not None and self.line is not None:
            return f"{self.path}:{self.line}: {self.message}"
        if self.path is not None:
            return f"{self.path}: {self.message}"
        return self.message
