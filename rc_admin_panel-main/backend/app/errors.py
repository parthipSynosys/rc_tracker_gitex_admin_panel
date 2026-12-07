from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

MESSAGES = {
    "INVALID_NAME": "Please enter your name (max 40 characters).",
    "INVALID_PHONE": "Please enter a valid phone number.",
    "CONSENT_REQUIRED": "Please accept the terms to continue.",
    "NO_ATTEMPTS_LEFT": "No chances left for this phone number.",
    "TRACK_BUSY": "The track is in use. Please wait for the current driver to finish.",
    "KIOSK_CLOSED": "Registration is closed right now.",
    "DEVICE_OFFLINE": "The track is offline. Please ask a staff member.",
    "DEVICE_REJECTED": "The track could not start a game. Please try again in a moment.",
    "RATE_LIMITED": "Too many requests. Please wait a moment.",
    "VALIDATION_ERROR": "Invalid request.",
    "UNAUTHORIZED": "Login required.",
    "FORBIDDEN": "You don't have permission for this action.",
    "NOT_FOUND": "Not found.",
    "NOT_IN_OVERTIME": "Play again is only possible in overtime.",
}

STATUS = {
    "INVALID_NAME": 422,
    "INVALID_PHONE": 422,
    "CONSENT_REQUIRED": 422,
    "NO_ATTEMPTS_LEFT": 403,
    "TRACK_BUSY": 409,
    "KIOSK_CLOSED": 423,
    "DEVICE_OFFLINE": 503,
    "DEVICE_REJECTED": 503,
    "RATE_LIMITED": 429,
    "VALIDATION_ERROR": 422,
    "UNAUTHORIZED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "NOT_IN_OVERTIME": 409,
}


class ApiError(Exception):
    def __init__(self, code: str, message: str | None = None, status: int | None = None, **extra):
        self.code = code
        self.message = message or MESSAGES.get(code, code)
        self.status = status or STATUS.get(code, 400)
        self.extra = extra
        super().__init__(self.message)


async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse({"code": exc.code, "message": exc.message, **exc.extra}, status_code=exc.status)


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    # Map field errors on the kiosk payload to the documented codes.
    code = "VALIDATION_ERROR"
    for err in exc.errors():
        loc = [str(x) for x in err.get("loc", ())]
        if "phone" in loc:
            code = "INVALID_PHONE"
            break
        if "name" in loc:
            code = "INVALID_NAME"
            break
        if "consent" in loc:
            code = "CONSENT_REQUIRED"
            break
    body = {"code": code, "message": MESSAGES[code]}
    if code == "VALIDATION_ERROR":
        body["detail"] = [{"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]
    return JSONResponse(body, status_code=422)
