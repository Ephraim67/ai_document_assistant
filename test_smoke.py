"""End-to-end smoke test for DocAssist.

Run it against a LIVE server (docker compose up + uvicorn running):

    python test_smoke.py

It exercises the entire user journey:
    health -> register -> login -> upload -> poll -> ask -> security checks

Requires OPENAI_API_KEY in your .env (upload/ask hit the real APIs).
Uses httpx, which you already have (it ships with the openai package).
"""

import io
import sys
import time
import uuid

import httpx

BASE = "http://127.0.0.1:8000"

SAMPLE_TEXT = """DocAssist Test Document.

Refund Policy: Customers may request a full refund within 14 days of purchase.
After 14 days, refunds are issued as store credit only.

Shipping: All orders ship from Port Harcourt within 2 business days.
International shipping takes 7 to 14 days.

Support: Contact support at help@example.com. Support hours are
9am to 5pm West Africa Time, Monday through Friday.
"""

QUESTION = "What is the refund policy?"

passed, failed = 0, 0


def check(name: str, condition: bool, detail: str = ""):
    global passed, failed
    mark = "PASS" if condition else "FAIL"
    if condition:
        passed += 1
    else:
        failed += 1
    print(f"  [{mark}] {name}" + (f"  ({detail})" if detail else ""))


def main():
    client = httpx.Client(base_url=BASE, timeout=120)

    # --- 1. Health ---------------------------------------------------------
    print("\n1. Health checks")
    r = client.get("/health")
    check("GET /health returns 200", r.status_code == 200)

    r = client.get("/health/full")
    body = r.json()
    check("Database reachable", body.get("database", {}).get("status") == "ok",
          str(body.get("database")))
    check("pgvector installed",
          body.get("database", {}).get("pgvector") not in (None, "not installed"),
          f"version {body.get('database', {}).get('pgvector')}")
    check("MinIO bucket exists",
          body.get("storage", {}).get("bucket_exists") is True)
    if body.get("overall") != "healthy":
        print("\nServer is not healthy — fix the above before continuing.")
        sys.exit(1)

    # --- 2. Auth ------------------------------------------------------------
    print("\n2. Auth")
    email = f"smoke-{uuid.uuid4().hex[:8]}@example.com"
    password = "smoke-test-pass-123"

    r = client.post("/auth/register",
                    json={"email": email, "password": password, "full_name": "Smoke Test"})
    check("Register returns 201", r.status_code == 201, email)

    r = client.post("/auth/register", json={"email": email, "password": password})
    check("Duplicate email rejected (409)", r.status_code == 409)

    r = client.post("/auth/login", data={"username": email, "password": password})
    check("Login returns token", r.status_code == 200 and "access_token" in r.json())
    token = r.json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}

    r = client.post("/auth/login", data={"username": email, "password": "wrong-pass"})
    check("Wrong password rejected (401)", r.status_code == 401)

    r = client.get("/auth/me", headers=auth)
    check("GET /auth/me returns the user",
          r.status_code == 200 and r.json()["email"] == email)

    # --- 3. Upload + ingestion ----------------------------------------------
    print("\n3. Upload and ingestion")
    r = client.post("/documents", headers=auth,
                    files={"file": ("policy.txt", io.BytesIO(SAMPLE_TEXT.encode()), "text/plain")})
    check("Upload returns 201", r.status_code == 201, str(r.json())[:80])
    doc = r.json()
    doc_id = doc["id"]
    check("Initial status is processing", doc["status"] == "processing")

    r = client.post("/documents", headers=auth,
                    files={"file": ("virus.exe", io.BytesIO(b"nope"), "application/octet-stream")})
    check("Bad extension rejected (400)", r.status_code == 400)

    r = client.post("/documents",
                    files={"file": ("policy.txt", io.BytesIO(b"x"), "text/plain")})
    check("Upload without token rejected (401)", r.status_code == 401)

    # Poll until the background task finishes
    status = "processing"
    for _ in range(30):
        time.sleep(2)
        r = client.get(f"/documents/{doc_id}", headers=auth)
        status = r.json()["status"]
        if status != "processing":
            break
    check("Ingestion completed (status=ready)", status == "ready",
          f"status={status}, error={r.json().get('error')}")
    if status != "ready":
        print("\nIngestion failed — check the uvicorn logs. Common causes:")
        print("  - OPENAI_API_KEY missing or invalid in .env")
        print("  - No network access to api.openai.com")
        sys.exit(1)

    # --- 4. Ask (the whole point) -------------------------------------------
    print("\n4. Ask — end-to-end RAG")
    r = client.post("/ask", headers=auth, json={"question": QUESTION})
    check("POST /ask returns 200", r.status_code == 200)
    body = r.json()
    answer, sources = body["answer"], body["sources"]
    check("Answer is non-empty", bool(answer.strip()))
    check("Answer mentions 14 days (from the doc)", "14" in answer, answer[:100])
    check("Sources returned with citations", len(sources) > 0,
          f"{len(sources)} sources, top similarity {sources[0]['similarity'] if sources else '-'}")
    check("Source points at our file",
          bool(sources) and sources[0]["filename"] == "policy.txt")

    print(f"\n  Answer: {answer}\n")

    r = client.post("/ask", headers=auth,
                    json={"question": "What is the capital of Mars?"})
    a = r.json()["answer"].lower()
    check("Unanswerable question is declined, not invented",
          any(k in a for k in ["don't", "not", "no information", "cannot", "couldn't"]),
          r.json()["answer"][:80])

    # --- 5. Isolation + cleanup ---------------------------------------------
    print("\n5. Multi-user isolation and cleanup")
    email2 = f"smoke2-{uuid.uuid4().hex[:8]}@example.com"
    client.post("/auth/register", json={"email": email2, "password": password})
    r = client.post("/auth/login", data={"username": email2, "password": password})
    auth2 = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = client.get(f"/documents/{doc_id}", headers=auth2)
    check("User B cannot see User A's document (404)", r.status_code == 404)

    r = client.post("/ask", headers=auth2, json={"question": QUESTION})
    check("User B's /ask finds nothing (no leakage)",
          len(r.json()["sources"]) == 0)

    r = client.delete(f"/documents/{doc_id}", headers=auth)
    check("Owner can delete (204)", r.status_code == 204)
    r = client.get(f"/documents/{doc_id}", headers=auth)
    check("Deleted document is gone (404)", r.status_code == 404)

    # --- Summary --------------------------------------------------------------
    print(f"\n{'=' * 50}\n  {passed} passed, {failed} failed\n{'=' * 50}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()