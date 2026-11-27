"""Smoke script: drives a running uvicorn instance over real HTTP with the
Python stdlib only (no test client, no test fixtures).

Start the server first (example, Git Bash):

    export APP_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/kb_docs
    export KB_MAX_FILE_MB=1
    export KB_STORAGE_DIR=/tmp/kb_smoke_storage
    export KB_ENABLE_HEADER_IDENTITY_STUB=true  # local smoke only; never use in deployment
    .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8321

    .venv/Scripts/python.exe scripts/smoke.py http://127.0.0.1:8321

The script prints one PASS/FAIL line per step and exits non-zero on the first
failure.  All data is fictional (org-demo / site-east / user-km-001 ...).
"""
import json
import sys
import urllib.error
import urllib.request
import uuid

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"

KM = {"X-Org-Id": "org-demo", "X-Site-Id": "site-east", "X-User-Id": "user-km-001"}
FD = {"X-Org-Id": "org-demo", "X-Site-Id": "site-east", "X-User-Id": "user-fd-001"}

_form_boundary = "----kb1895smoke" + uuid.uuid4().hex[:12]


def multipart(fields: dict, filename: str, content: bytes) -> bytes:
    out = []
    for name, value in fields.items():
        out.append(f"--{_form_boundary}\r\n".encode())
        out.append(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    out.append(f"--{_form_boundary}\r\n".encode())
    out.append(
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n".encode()
    )
    out.append(content + b"\r\n")
    out.append(f"--{_form_boundary}--\r\n".encode())
    return b"".join(out)


DOC_FORM = {
    "space_id": "space-1001",
    "category_id": "cat-2001",
    "title": "Fictional onboarding handbook (smoke)",
    "owner_staff_id": "staff-7001",
    "audience": "all",
}


def call(
    method: str,
    path: str,
    body: bytes | None = None,
    headers: dict | None = None,
    content_type: str | None = None,
):
    final_headers = dict(headers or {})
    if body is not None and content_type:
        final_headers["Content-Type"] = content_type
    req = urllib.request.Request(BASE + path, data=body, headers=final_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def step(no: int, ok: bool, label: str, detail: str = "") -> None:
    mark = "PASS" if ok else "FAIL"
    print(f"{no:2d}. [{mark}] {label}" + (f" — {detail}" if detail else ""))
    if not ok:
        sys.exit(1)


pdf = b"%PDF-1.4 smoke\n%\xe2\xe3\xcf\xd3\n" + b"0" * 512
exe = b"MZ\x90\x00\x03" + b"\x00" * 200
big_pdf = b"%PDF-1.4 smoke big\n" + b"0" * (1200 * 1024)

MULTIPART_CT = f"multipart/form-data; boundary={_form_boundary}"


def post_multipart(path: str, fields: dict, filename: str, content: bytes, headers: dict):
    return call(
        "POST", path, multipart(fields, filename, content), headers,
        content_type=MULTIPART_CT,
    )


status, body = call("GET", "/healthz")
step(1, status == 200 and body.get("ok") is True, "GET /healthz -> 200 {ok:true}")

status, body = post_multipart("/api/kb/documents", DOC_FORM, "handbook.pdf", pdf, KM)
data = body.get("data") or {}
step(
    2,
    status == 201 and data.get("version_no") == 1 and data.get("task_status") == "queued",
    "POST /api/kb/documents (km, handbook.pdf) -> 201, version 1, task queued",
    f"document_id={data.get('document_id')}",
)
document_id = data["document_id"]
first_key = data["storage_key"]

status, body = call("GET", f"/api/kb/documents/{document_id}", None, KM)
versions = (body.get("data") or {}).get("versions") or []
step(
    3,
    status == 200 and len(versions) == 1 and versions[0]["storage_key"] == first_key,
    "GET /api/kb/documents/{id} -> 200, one version at kb/{org}/{doc}/1/handbook.pdf",
    f"storage_key={first_key}",
)

status, body = post_multipart("/api/kb/documents", DOC_FORM, "looks-like.pdf", exe, KM)
step(
    4,
    status == 415 and body.get("code") == 41500,
    "POST /api/kb/documents (exe renamed to .pdf) -> 415 / 41500",
)

status, body = post_multipart("/api/kb/documents", DOC_FORM, "big.pdf", big_pdf, KM)
step(
    5,
    status == 413 and (body.get("data") or {}).get("limit_mb") == 1,
    "POST /api/kb/documents (1.2 MB, KB_MAX_FILE_MB=1) -> 413 / 41300",
)

status, body = post_multipart(
    f"/api/kb/documents/{document_id}/versions", {}, "handbook.pdf", pdf, KM
)
step(
    6,
    status == 409 and (body.get("data") or {}).get("existing_version_no") == 1,
    "POST /api/kb/documents/{id}/versions (same file again) -> 409 / existing_version_no=1",
)

status, body = post_multipart("/api/kb/documents", DOC_FORM, "handbook.pdf", pdf, FD)
step(7, status == 403 and body.get("code") == 40300, "POST /api/kb/documents (front desk) -> 403 / 40300")

status, body = post_multipart("/api/kb/documents", DOC_FORM, "../evil.pdf", pdf, KM)
data = body.get("data") or {}
step(
    8,
    status == 201 and data.get("file_name") == "evil.pdf" and "../" not in data.get("storage_key", ""),
    "POST /api/kb/documents (filename ../evil.pdf) -> 201, storage key cleaned",
    f"storage_key={data.get('storage_key')}",
)

status, body = post_multipart("/api/kb/documents", DOC_FORM, "handbook.pdf", pdf, {})
step(9, status == 422 and body.get("code") == 42200, "POST without identity headers -> 422 / 42200")

print("SMOKE OK: 9/9 steps passed")
