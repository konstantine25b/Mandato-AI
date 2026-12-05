"""TBC's two documented error body shapes, written by the MOCK and read by the clients.

Problem JSON (API reference and guide pages) and the older ``userMessage`` shape that
the Online Installment testing page shows. Which one an endpoint uses is listed in
docs/tbc_api_mocks.md.
"""

from __future__ import annotations

from fastapi.responses import JSONResponse

DOCS = "https://developers.tbcbank.ge"
REFERENCE = f"{DOCS}/error-reference#type-"  # as the API reference writes it
GUIDE = f"{DOCS}/docs/error-type-"  # as the guide pages write it


class Fault(Exception):
    """Raised inside the mock; turned into exactly the documented body."""

    def __init__(self, status: int, body: dict):
        super().__init__(body.get("title") or body.get("systemMessage"))
        self.status, self.body = status, body


def problem(status: int, title: str, system: str, *, detail: str | None = None, code: str = "",
            base: str = REFERENCE, number: str = "001") -> Fault:
    return Fault(status, {
        "type": f"{base}{status}", "title": title, "status": status, "detail": title if detail is None else detail,
        "systemCode": f"System code for problem is {system}.{status}.{number}", "code": code,
    })


def message(status: int, text: str, code: str, *, user: str | None = None) -> Fault:
    return Fault(status, {"code": code, "userMessage": text if user is None else user, "systemMessage": text, "info": DOCS})


async def fault_handler(_, exc: Fault) -> JSONResponse:
    return JSONResponse(exc.body, status_code=exc.status, headers={"Content-Language": "en"})
