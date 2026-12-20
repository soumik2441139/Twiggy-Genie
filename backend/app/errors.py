from app.schemas import Problem


class DomainError(Exception):
    def __init__(
        self, code: str, message: str, status: int = 409, *, retryable: bool = False
    ):
        super().__init__(code)
        self.status = status
        self.problem = Problem(code=code, message=message, retryable=retryable)


def unauthorized() -> DomainError:
    return DomainError("UNAUTHORIZED", "A valid bearer credential is required.", 401)


def missing(resource: str) -> DomainError:
    return DomainError("NOT_FOUND", f"{resource} was not found.", 404)
