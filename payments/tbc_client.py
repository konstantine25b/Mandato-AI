"""What the TBC clients share: errors read from either documented body shape."""

from __future__ import annotations

from typing import Any

import httpx


class TbcError(Exception):
    """TBC answered with an error. ``title`` is the documented wording."""

    def __init__(self, status: int, body: Any):
        body = body if isinstance(body, dict) else {}
        self.status, self.body = status, body
        self.title = str(body.get("title") or body.get("systemMessage") or body.get("userMessage") or f"HTTP {status}")
        self.detail = str(body.get("detail") or body.get("userMessage") or "")
        self.system_code = str(body.get("systemCode") or body.get("code") or "")
        super().__init__(f"{status}: {self.title}")


class TbcUnavailable(Exception):
    """No answer, or an answer that cannot be read: the outcome is unknown."""


async def call(client: httpx.AsyncClient, method: str, path: str, error=TbcError, **kwargs: Any) -> httpx.Response:
    try:
        response = await client.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        raise TbcUnavailable(type(exc).__name__) from exc
    if response.status_code < 400:
        return response
    try:
        body = response.json()
    except ValueError:
        raise TbcUnavailable(f"HTTP {response.status_code}") from None
    # A documented 500 ("Invalid currency code") is an answer; any other server error is not.
    if response.status_code >= 500 and "systemCode" not in body:
        raise TbcUnavailable(f"HTTP {response.status_code}")
    raise error(response.status_code, body)
