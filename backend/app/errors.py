"""One shape for every refusal: a code a program can switch on, and a message a person can read."""
from fastapi import Request
from fastapi.responses import JSONResponse


class Refusal(Exception):
    def __init__(self, status: int, code: str, message: str, **context):
        self.status, self.code, self.message, self.context = status, code, message, context


async def refusal_handler(_: Request, exc: Refusal) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message, "context": exc.context})
