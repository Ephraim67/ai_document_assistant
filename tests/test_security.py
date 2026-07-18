"""Unit tests for security.py"""

import uuid

import jwt as pyjwt
import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.security import (
    create_access_token,
    decode_token,
    hash_password,
    verify_password,
)

settings = get_settings()


class TestPasswords:
    def test_roundtrip(self):
        h = hash_password("correct horse battery staple")
        assert verify_password("correct horse battery staple", h)

    def test_wrong_password_fails(self):
        h = hash_password("right")
        assert not verify_password("wrong", h)

    def test_hash_is_salted_and_never_plaintext(self):
        h1, h2 = hash_password("same"), hash_password("same")
        assert h1 != h2         
        assert "same" not in h1

    def test_corrupted_stored_hash_returns_false_not_crash(self):
        assert verify_password("anything", "not-a-bcrypt-hash") is False


class TestTokens:
    def test_roundtrip(self):
        uid = uuid.uuid4()
        assert decode_token(create_access_token(uid)) == uid

    def test_payload_contains_all_claims(self):
        tok = create_access_token(uuid.uuid4())
        payload = pyjwt.decode(
            tok, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
        assert {"sub", "type", "iat", "nbf", "exp"} <= set(payload)
        assert payload["type"] == "access"

    def test_garbage_token_rejected_with_401(self):
        with pytest.raises(HTTPException) as e:
            decode_token("not.a.token")
        assert e.value.status_code == 401

    def test_wrong_token_type_rejected(self):
        uid = uuid.uuid4()
        refresh_like = pyjwt.encode(
            {"sub": str(uid), "type": "refresh"},
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        )
        with pytest.raises(HTTPException):
            decode_token(refresh_like)

    def test_token_signed_with_wrong_secret_rejected(self):
        uid = uuid.uuid4()
        forged = pyjwt.encode(
            {"sub": str(uid), "type": "access"},
            "attacker-secret",
            algorithm=settings.jwt_algorithm,
        )
        with pytest.raises(HTTPException):
            decode_token(forged)