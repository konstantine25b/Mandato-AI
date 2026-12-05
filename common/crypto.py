"""ES256 signing, canonical JSON and hashing used by mandates, checkouts and receipts."""

from __future__ import annotations

import hashlib
import json
from base64 import urlsafe_b64encode
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm

ALG = "ES256"


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_b64url(text: str) -> str:
    return urlsafe_b64encode(hashlib.sha256(text.encode("utf-8")).digest()).rstrip(b"=").decode()


class SigningKey:
    """A P-256 key pair stored as PEM. ``kid`` is derived from the public key."""

    def __init__(self, private: ec.EllipticCurvePrivateKey):
        self._private = private
        public = json.loads(ECAlgorithm.to_jwk(private.public_key()))
        self.kid = sha256_b64url(canonical_json(public))[:16]
        self.public_jwk: dict[str, str] = {**public, "kid": self.kid, "alg": ALG}

    @classmethod
    def generate(cls) -> "SigningKey":
        return cls(ec.generate_private_key(ec.SECP256R1()))

    @classmethod
    def load_or_create(cls, path: Path) -> "SigningKey":
        if not path.exists():
            pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with path.open("xb") as fh:
                    fh.write(pem)
                path.chmod(0o600)
            except FileExistsError:
                pass
        return cls(serialization.load_pem_private_key(path.read_bytes(), password=None))

    def sign(self, payload: dict[str, Any], typ: str = "JWT") -> str:
        return jwt.encode(payload, self._private, algorithm=ALG, headers={"kid": self.kid, "typ": typ})


def verify_jws(token: str, public_jwk: dict[str, str], typ: str | None = None) -> dict[str, Any]:
    """Return the payload or raise ``jwt.InvalidTokenError``. Only ES256 is accepted."""
    if typ is not None and jwt.get_unverified_header(token).get("typ") != typ:
        raise jwt.InvalidTokenError(f"expected token type {typ}")
    key = ECAlgorithm.from_jwk(json.dumps(public_jwk))
    return jwt.decode(token, key, algorithms=[ALG], options={"verify_aud": False})
