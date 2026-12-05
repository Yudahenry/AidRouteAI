class AppError(Exception):
    """Error with a stable machine-readable code. Rendered as {"error": {...}}."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def session_required() -> AppError:
    return AppError(400, "SESSION_REQUIRED", "X-Session-ID header must be a UUID v4.")


def not_found(what: str) -> AppError:
    return AppError(404, "NOT_FOUND", f"{what} not found in this session.")
