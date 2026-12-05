"""Demo logins: the customer, their bank app (PIN step-up), the bank's risk team and merchants.

Roles never overlap: a customer session cannot approve a payment or change bank policy,
an operator cannot approve a customer's purchase, and no session is ever given to the agent.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict

from fastapi import Header, HTTPException

SESSION_SECONDS = 7 * 24 * 3600  # a remembered device; payments that matter still ask for the PIN
SHORT_SESSION_SECONDS = 600
MAX_FAILURES, FAILURE_WINDOW = 5, 60


class Auth:
    def __init__(self, session_secret: str, passcodes: dict[str, str]) -> None:
        self._secret, self._passcodes = session_secret.encode(), passcodes
        self._failures: dict[str, list[float]] = defaultdict(list)

    on_wrong = None  # told which role's code was typed wrong

    def check_secret(self, role: str, secret: str, signing_in: bool = False) -> None:
        """Verify a passcode or PIN, locking the role briefly after repeated failures."""
        recent = [t for t in self._failures[role] if t > time.time() - FAILURE_WINDOW]
        self._failures[role] = recent
        if len(recent) >= MAX_FAILURES:
            raise HTTPException(429, "too many wrong attempts; wait a minute")
        expected = self._passcodes.get(role)
        if expected is None or not secrets.compare_digest(secret.encode(), expected.encode()):
            recent.append(time.time())
            if self.on_wrong and not signing_in:  # anyone can try to sign in; that says nothing about the customer
                self.on_wrong(role)
            raise HTTPException(401, "wrong code")

    def _sign(self, body: str) -> str:
        return hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()

    def login(self, role: str, secret: str, seconds: int | None = None) -> str:
        self.check_secret(role, secret, signing_in=True)
        body = f"{role}.{int(time.time()) + (seconds or SESSION_SECONDS)}"
        return f"{body}.{self._sign(body)}"

    def require(self, *roles: str, refusal: int = 401):
        """``refusal``: what a valid session of the wrong role gets."""
        def dependency(authorization: str | None = Header(None)) -> str:
            token = (authorization or "").removeprefix("Bearer ")
            body, _, signature = token.rpartition(".")
            if not body or not secrets.compare_digest(signature.encode(), self._sign(body).encode()):
                raise HTTPException(401, "login required")
            token_role, _, expires = body.partition(".")
            if int(expires) < time.time():
                raise HTTPException(401, "login required")
            if token_role not in roles:
                raise HTTPException(refusal, f"a {' or '.join(roles)} session is required")
            return token_role

        return dependency
