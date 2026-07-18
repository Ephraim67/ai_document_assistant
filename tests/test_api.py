from fastapi import HTTPException
import pytest

from app.routers.documents import ALLOWED_EXTENSIONS, MAX_FILE_SIZE, _validate


class TestGuards:
    """Every protected route must reject requests without a token."""

    def test_liveness_is_public(self, client):
        assert client.get("/health").status_code == 200

    @pytest.mark.parametrize(
        "method,path,kwargs",
        [
            ("get", "/auth/me", {}),
            ("get", "/documents", {}),
            ("post", "/documents", {}),
            ("post", "/ask", {"json": {"question": "hi there"}}),
        ],
    )
    def test_protected_routes_require_token(self, client, method, path, kwargs):
        assert getattr(client, method)(path, **kwargs).status_code == 401

    def test_garbage_bearer_token_rejected(self, client):
        r = client.get("/auth/me", headers={"Authorization": "Bearer garbage"})
        assert r.status_code == 401


class TestRequestValidation:
    def test_register_rejects_invalid_email(self, client):
        r = client.post(
            "/auth/register",
            json={"email": "not-an-email", "password": "long-enough-pass"},
        )
        assert r.status_code == 422

    def test_register_rejects_short_password(self, client):
        r = client.post(
            "/auth/register",
            json={"email": "a@example.com", "password": "short"},
        )
        assert r.status_code == 422

    def test_ask_rejects_tiny_question(self, client):
        
        from pydantic import ValidationError
        from app.schemas import AskRequest

        with pytest.raises(ValidationError):
            AskRequest(question="hi")
        with pytest.raises(ValidationError):
            AskRequest(question="valid question", top_k=0)
        assert AskRequest(question="valid question").top_k == 5


class TestUploadValidation:
    """_validate is a pure function — test it directly."""

    class FakeUpload:
        def __init__(self, name, size=100):
            self.filename, self.size = name, size

    @pytest.mark.parametrize("ext", sorted(ALLOWED_EXTENSIONS))
    def test_every_allowed_extension_accepted(self, ext):
        assert _validate(self.FakeUpload(f"file{ext}")) == ext

    def test_uppercase_extension_accepted(self):
        assert _validate(self.FakeUpload("REPORT.PDF")) == ".pdf"

    @pytest.mark.parametrize("name", ["run.exe", "archive.zip", "noextension"])
    def test_bad_files_rejected_400(self, name):
        with pytest.raises(HTTPException) as e:
            _validate(self.FakeUpload(name))
        assert e.value.status_code == 400

    def test_oversized_file_rejected_413(self):
        with pytest.raises(HTTPException) as e:
            _validate(self.FakeUpload("big.txt", size=MAX_FILE_SIZE + 1))
        assert e.value.status_code == 413