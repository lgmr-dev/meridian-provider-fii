SOURCE_INVALID = "urn:meridian:market-data:source_invalid"


class Problem(Exception):
    def __init__(self, status: int, code: str, problem_type: str = "about:blank") -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.problem_type = problem_type

    def body(self) -> dict:
        return {"type": self.problem_type, "title": self.code, "status": self.status, "code": self.code}


def source_invalid() -> Problem:
    return Problem(502, "source_invalid", SOURCE_INVALID)
