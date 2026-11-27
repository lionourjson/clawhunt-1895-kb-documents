# Knowledge document upload & new-version interface — order #1895 (S3-KB-003)

Member Space Platform · Knowledgebase module. Implements exactly the two
work-order endpoints — `POST /api/kb/documents` and
`POST /api/kb/documents/{id}/versions` (multipart uploads) — with real
content-type detection by file header, the `KB_MAX_FILE_MB` size limit,
per-document sha256 duplicate detection, path-traversal-clean storage keys,
upload-permission roles, a queued ingestion task per upload, and an audit-log
pile.

Stack: **Python 3.14.3 / FastAPI 0.118.0 / SQLAlchemy 2.0.44 / Alembic 1.16.5 /
PostgreSQL 16.10** (tests run against real PostgreSQL, never SQLite).
This order has **no money fields** (the unified agreement's "amounts in integer
cents" rule therefore has nothing to apply to; see §9).

All data in this deliverable is **fictional** (org-demo, site-east,
space-1001, user-km-001, and other invented identifiers). No real person,
company, or customer information appears anywhere.

---

## 1. Acceptance criteria — item-by-item mapping

The platform's `acceptance_criteria` field is machine-translated English; the
Chinese original (source of truth) is given next to it. Every criterion has a
passing test with its real output shown in §8.

| # | Criterion (verbatim, platform EN) | Chinese original (order source) | Implementation | Evidence (words) | Test |
|---|---|---|---|---|---|
| 1 | Rename the exe file to .pdf upload and return to 415 (test) | exe 文件改名为 .pdf 上传返回 415（测试） | `app/kb/content_types.py` sniffs the header: `MZ` is not a known magic → 415; envelope code 41500 | `POST /api/kb/documents` with `looks-like.pdf` carrying an `MZ` header returns HTTP 415, body `{"code":41500,"message":"content type could not be identified from the file header ..."}` | `tests/test_content_type.py::test_exe_renamed_to_pdf_is_rejected_with_415` |
| 2 | Exceeding KB_MAX_FILE_MB returned 413; a second upload of the same file returned 409 (test) | 超过 KB_MAX_FILE_MB 返回 413；同一文件第二次上传返回 409（测试） | limit read per call from env (`app/config.py:kb_max_file_mb`), the original multipart stream is read once into a bounded spool and bails out at limit+1 byte (`app/kb/service.py:_stage_upload`); duplicate check queries `kb_document_versions` inside the same document and returns `existing_version_no` (`app/kb/service.py:_store_version`) | with `KB_MAX_FILE_MB=1`, a 1.2 MB PDF returns HTTP 413 `{"code":41300,"data":{"limit_mb":1}}`; re-uploading the identical file to `/api/kb/documents/{id}/versions` returns HTTP 409 `{"code":40900,"data":{"existing_version_no":1,"sha256":"..."}}` | `tests/test_upload_limits.py::test_oversize_returns_413_when_limit_is_1mb`, `::test_second_upload_of_same_file_returns_409_with_existing_version` (+5 more in the file) |
| 3 | The front desk account call returns 403; the knowledge manager call returns 201 and generates a queued task (test) | 前台账号调用返回 403；知识管理员调用返回 201 并生成 queued 任务（测试） | roles come from the IAM pile (`app/iam/stub.py`); only `knowledge_manager`, `operation_specialist`, `operation_manager` pass (`app/kb/service.py:uploader_roles`, `UPLOAD_ROLES`); every successful upload inserts a `kb_inventory_tasks` row with `status='queued'` | front-desk user (`user-fd-001`) gets HTTP 403 `{"code":40300}`; knowledge manager gets HTTP 201 with `data.task_status=="queued"`, and the DB row queried by `task_id` has `status=queued`, `task_kind=kb_ingest` | `tests/test_permissions.py::test_front_desk_is_403`, `::test_knowledge_manager_gets_201_and_queued_task` (+6 more) |
| 4 | Write an audit record for every successful upload (assertion) | 每次成功上传写审计记录（断言）（操作人、文档、版本、文件摘要） | `AuditClient` interface + `AuditStub` (`app/audit/`) records `operator / document_id / version_no / file_summary{file_name, size_bytes, sha256, content_kind, storage_key}`; called only in `_store_version` after a successful store | after one create + one version upload the stub holds exactly 2 entries with the right operator, document, version numbers and the sha256 of the uploaded bytes; failed attempts (403/415/404) add none | `tests/test_audit.py::test_create_writes_one_audit_record`, `::test_version_upload_writes_a_second_audit_record`, `::test_failed_attempts_do_not_audit` |
| 5 | The storage key is cleaned when the file name contains../ (unit test) | 文件名包含 ../ 时存储键做清洗（单元测试） | pure functions in `app/kb/filename.py` (`sanitize_filename`, `storage_key`); separators `/` and `\` are split off, `:` removed, `.`/`..`/empty fall back to `file` | `sanitize_filename("../../evil.pdf") == "evil.pdf"`; key layout `kb/{org_id}/{document_id}/{version_no}/{name}`; the API test uploads `../../evil.pdf` and gets `kb/org-demo/{document_id}/1/evil.pdf` | `tests/test_filename.py` (11 unit tests), `tests/test_documents_flow.py::test_upload_with_traversal_filename_cleans_key_and_name` |

## 2. Work-order scope — item-by-item mapping

Scope lines quoted from the order's 【本单范围】 (Chinese original):

| # | Scope item | Where | Test(s) |
|---|---|---|---|
| 1 | `POST /api/kb/documents`（multipart：file + space_id、category_id、title、owner_staff_id、audience、visibility_roles、visibility_sites、effective_from、effective_to） | `app/main.py::create_document`, field table in §5 | `tests/test_documents_flow.py::test_create_then_get_detail_roundtrip` |
| 2 | `POST /api/kb/documents/{id}/versions`（上传新版本） | `app/main.py::create_document_version` | `tests/test_documents_flow.py::test_new_version_increments_and_latest_pointer_moves` |
| 3 | 允许类型 pdf、docx、pptx、xlsx、html、png、jpg，按文件头魔数探测真实类型 | `app/kb/content_types.py::detect_kind`（pdf/png/jpg 魔数；OOXML 三兄弟读 ZIP 内 `[Content_Types].xml` 区分；html 文本头嗅探） | `tests/test_content_type.py::test_every_allowed_kind_is_accepted` (7 params), `::test_detect_kind_unit_samples` |
| 4 | 扩展名与内容不符返回 415 | `app/kb/service.py::_check_content`（扩展名不在白名单 / 魔数未知 / 两者不一致 → 41500） | `tests/test_content_type.py::test_exe_renamed_to_pdf_is_rejected_with_415`, `::test_docx_renamed_to_pdf_is_rejected_with_415`, `::test_pdf_renamed_to_png_is_rejected_with_415`, `::test_unlisted_extension_txt_is_rejected_with_415`, `::test_missing_extension_is_rejected_with_415` |
| 5 | 大小上限读环境变量 KB_MAX_FILE_MB（默认 50），超出返回 413 | `app/config.py::kb_max_file_mb` + `app/kb/service.py::_stage_upload`（原始流单次读取至有界临时 spool，超限最多读取至 limit+1） | `tests/test_upload_limits.py::test_oversize_returns_413_when_limit_is_1mb`, `::test_same_file_passes_when_limit_is_default_50`, `::test_invalid_env_value_falls_back_to_50` |
| 6 | 同一文档内 sha256 重复返回 409 并给出已有版本号 | `app/kb/service.py::_store_version`；数据库层再加部分唯一索引 `uq_kb_versions_doc_sha256 (document_id, sha256) WHERE deleted_at IS NULL` | `tests/test_upload_limits.py::test_second_upload_of_same_file_returns_409_with_existing_version`, `::test_duplicate_creates_no_extra_version`, `::test_older_version_content_conflicts_after_v2`, `::test_same_content_in_another_document_is_allowed` |
| 7 | 文件写入客户对象存储，键 `kb/{org_id}/{document_id}/{version_no}/原文件名` | `app/storage/interface.py`（`ObjectStorage` Protocol）+ `app/storage/local.py`（`LocalDiskStorage` 桩，根目录 `KB_STORAGE_DIR`，双层防穿越） | `tests/test_documents_flow.py::test_storage_layout_matches_the_work_order_key`, `::test_multi_version_storage_keys_per_version` |
| 8 | 文件名做路径穿越清洗 | `app/kb/filename.py` | `tests/test_filename.py`（11 条单元测试） |
| 9 | 成功后创建入库任务（状态 queued） | `app/models/business.py::KbInventoryTask`（`status='queued'`，`task_kind='kb_ingest'`），每次上传（建文档/新版本）各一条 | `tests/test_permissions.py::test_knowledge_manager_gets_201_and_queued_task`, `tests/test_upload_limits.py::test_duplicate_creates_no_extra_version` |
| 10 | 仅知识管理员、运营专员、运营主管可上传 | `app/iam/interface.py` + `app/iam/stub.py`（5+1 个虚构角色行）、`app/kb/service.py::UPLOAD_ROLES` | `tests/test_permissions.py`（10 条；含授权先于 multipart 解析的回归测试） |
| 11 | 每次上传写审计日志（操作人、文档、版本、文件摘要） | `app/audit/interface.py` + `app/audit/stub.py` | `tests/test_audit.py`（3 条） |
| 12 | 对象存储与审计接口未就绪时用桩 | `app/dependencies.py`（绑定点集中在这里，见 §7） | 由 §7 的绑定位置证明（代码只依赖 Protocol） |
| 13 | 交付物：接口代码、请求与响应 schema、对象存储适配器桩、测试、README（权限与限制说明） | 代码见 §2 上文；schema `app/schemas.py`；存储桩 `app/storage/`；当前测试 81 条；权限与限制说明 §5/§6 | `pytest` 全量 81 passed（当前安全修订，§8.7） |

## 3. Repository layout

```
app/
  main.py            FastAPI endpoints + unified envelope handlers
  schemas.py         request/response schema (envelope payloads)
  errors.py          AppError (HTTP status + business code)
  config.py          env-only configuration (KB_MAX_FILE_MB lazy read)
  db.py, identity.py session factory, UserContext from headers
  kb/
    service.py       check order: 403 → 400 → 413 → 415 → 409 → store
    content_types.py magic-number sniffing (incl. OOXML disambiguation)
    filename.py      sanitize_filename / storage_key (pure functions)
  storage/            ObjectStorage Protocol + LocalDiskStorage pile
  audit/              AuditClient Protocol + AuditStub pile
  iam/                IamClient Protocol + IamStub pile (fictional roles)
  models/             AuditMixin base + kb_documents / kb_document_versions /
                      kb_inventory_tasks
alembic/              env.py + 0001_initial.py (full upgrade/downgrade)
tests/                pytest suite (83 tests in current revision), real PostgreSQL 16
scripts/smoke.py      stdlib-only HTTP smoke against a running uvicorn
```

## 4. Check order (each step returns the work-order status)

`upload-route IAM gate before body parsing (403) → service IAM check (403) → field validation (400) → one-pass multipart staging/hash/size (413) → staged-copy content type/extension (415) → lock document row → sha256 duplicate (409) → store`

`authorize_upload_before_body_parse` resolves the principal from `request.state.authenticated_user`, which must be set by trusted authentication middleware, then checks its roles through IAM before FastAPI parses multipart fields. Caller-supplied identity headers are not accepted by default. The opt-in `KB_ENABLE_HEADER_IDENTITY_STUB=true` adapter exists only for local HTTP smoke runs and must not be enabled in deployments. Missing identity returns 422 before multipart parsing. The service then reads the original upload handle once into a size-bounded `SpooledTemporaryFile`; SHA-256 is computed in that same pass. Type detection reads the staged copy and storage consumes that copy, so neither operation rewinds or rereads the original multipart handle.

Version uploads lock the owning PostgreSQL document row before checking the
hash and assigning the next version number. Concurrent identical requests are
serialized: the winner commits, and the following request returns 409 with the
winner's version number.

* create_document additionally returns 404 never (new document); versions on a
  missing / non-UUID / soft-deleted document → 40400 / 40000 / 40400.
* Duplicate rule is **per document** (work order: 「同一文档内」): the same
  bytes in another document are accepted.

## 5. API reference

Both endpoints return the unified envelope `{"code":0,"message":"ok","data":{...},"meta":{...}}`.

The production authentication layer must place an authenticated `UserContext` in `request.state.authenticated_user`; IAM then resolves that principal's role grants. Raw `X-Org-Id`, `X-Site-Id`, and `X-User-Id` headers are never trusted by the production dependency. For local smoke only, explicitly set `KB_ENABLE_HEADER_IDENTITY_STUB=true`; that opt-in stub maps fictional headers to fictional IAM grants and is not an authentication mechanism.

### POST /api/kb/documents (multipart, 201)

| Field | Type | Notes |
|---|---|---|
| `file` | file | required; one of pdf/docx/pptx/xlsx/html/png/jpg (detected, not trusted) |
| `space_id` | string ≤64 | required |
| `category_id` | string ≤64 | required |
| `title` | string ≤200 | required |
| `owner_staff_id` | string ≤64 | required |
| `audience` | string | required; one of `all` / `staff` / `member` |
| `visibility_roles` | repeated field or comma-separated | optional list |
| `visibility_sites` | repeated field or comma-separated | optional list |
| `effective_from` | `YYYY-MM-DD` | optional; ≤ `effective_to` |
| `effective_to` | `YYYY-MM-DD` | optional |

201 `data`: `document_id, version_no=1, task_id, task_status="queued",
storage_key, file_name, size_bytes, content_kind, sha256, title, space_id,
category_id, owner_staff_id, audience, visibility_roles, visibility_sites,
effective_from, effective_to, latest_version_no` — schema in
`app/schemas.py::UploadCreated`.

### POST /api/kb/documents/{id}/versions (multipart, 201)

Same file rules; the document must exist in the caller's org and not be
soft-deleted. 201 `data`: `document_id, version_no (= latest+1), task_id,
task_status, storage_key, file_name, size_bytes, content_kind, sha256`.

### Error envelope

| HTTP | code | when |
|---|---|---|
| 400 | 40000 | business field errors (unknown `audience`, bad ISO date, `effective_from > effective_to`), or a missing/inactive/out-of-scope space, category, category ancestor, or owner staff reference |
| 403 | 40300 | caller lacks the three upload roles (front desk, member viewer, unknown user) |
| 404 | 40400 | document not found in this org / soft-deleted |
| 409 | 40900 | sha256 already present in this document; `data.existing_version_no` carries the work-order-required existing version number |
| 413 | 41300 | `size > KB_MAX_FILE_MB`; `data.limit_mb` |
| 415 | 41500 | extension not in the allowed list, header magic unknown, or extension ≠ detected kind |
| 422 | 42200 | missing form fields / missing identity headers (FastAPI validation) |

### GET /api/kb/documents/{id} (read surface, stub)

Read-only detail view (fields + version list) so reviewers and the smoke
script can see what was persisted.  Real read permissions are an S2-IAM
integration point, deliberately not invented here.

## 6. Permission and restriction notes (deliverable requirement)

Upload permission matrix (roles from the IAM pile; swap §7 for the real one):

| Role | user in tests | upload result |
|---|---|---|
| knowledge_manager 知识管理员 | `user-km-001` | 201 |
| operation_specialist 运营专员 | `user-os-001` | 201 |
| operation_manager 运营主管 | `user-om-001` | 201 |
| front_desk 前台 | `user-fd-001` | 403 |
| member_viewer | `user-view-001` | 403 |
| unknown user | `user-nobody-999` | 403 |

Restrictions: size cap from `KB_MAX_FILE_MB` (default 50 MB = 50,000,000 bytes;
1 MB is decimal, and a bad value falls back to 50); the upload is counted and hashed
in 1 MiB chunks without collecting the complete file in application memory; only the seven listed extensions; content must match the
extension by header sniffing; duplicates inside one document are rejected with
409; file names are cleaned before they ever reach a storage key; the storage
pile additionally refuses any key that would escape its root. Upload database
changes run inside savepoints. If storage or audit raises (including a timeout
whose remote result is uncertain), the service rolls back the document/version,
task, and latest-version pointer, then invokes idempotent external compensation.
`ObjectStorage.delete(key)` must remove an absent or possibly written object;
`AuditClient.delete_upload(document_id, version_no)` must remove a possibly
persisted event. A real adapter must implement both operations with idempotent
semantics; if compensation fails, an `ExceptionGroup` carries the original
operation exception and every compensation exception to the caller.

## 7. Integration points (piles → real services)

| Dependency | Order | Interface | Pile used here | Swap location |
|---|---|---|---|---|
| S2-IAM identity/roles | #1895 depends on S2-IAM | `app/iam/interface.py::IamClient` | `app/iam/stub.py::IamStub` (fictional role rows) | `app/dependencies.py::get_iam_client` |
| S2-AUDIT audit log | #1895 depends on S2-AUDIT | `app/audit/interface.py::AuditClient` | `app/audit/stub.py::AuditStub` (in-memory entries) | `app/dependencies.py::get_audit_client` |
| S2-INFRA object storage | work order: 文件写入客户对象存储 | `app/storage/interface.py::ObjectStorage` | `app/storage/local.py::LocalDiskStorage` (root from `KB_STORAGE_DIR`) | `app/dependencies.py::get_storage` |
| Space/category catalog and staff directory | `space_id`, `category_id`, `owner_staff_id` must resolve inside the caller's org/site | `app/kb/associations.py::AssociationClient` | `app/kb/associations.py::AssociationStub` (fictional catalog tree) | `app/dependencies.py::get_association_client` |

Before `create_document` reads or persists the upload, the association client
checks that the space, category and owner staff are active and belong to the
request's `org_id` and `site_id`. It walks the category's `parent_id` chain to
the root, rejecting missing or inactive ancestors, cross-space links, and
cycles. The stub has a small fictional three-level category chain; unknown IDs
resolve to missing records. When the real catalog and staff directory services
are available, replace `AssociationStub` with adapters implementing
`AssociationClient` and bind them in `get_association_client`; keep the service
validation and tests against that interface. Invalid references return HTTP
400 (`40000`) before a document, version, ingestion task, storage object, or
audit event is created.

The service functions (`app/kb/service.py`) and the tests use these Protocols —
swapping a pile for the real client changes its factory binding and adapter.

## 8. Earlier verification records (from the supplied prebuilt package)

The PostgreSQL and smoke transcripts below were present in the prebuilt package; they were not reproduced in this delivery workspace. Current checks and limitations are recorded in §8.5.

Environment: Windows 11 (win32 10.0.26200), Python 3.14.3 (venv from
requirements.txt: fastapi 0.118.0, uvicorn 0.37.0, sqlalchemy 2.0.44,
alembic 1.16.5, psycopg 3.2.10, pydantic 2.12.3, python-multipart 0.0.20,
pytest 8.4.2, httpx 0.28.1), PostgreSQL **16.10** compiled by Visual C++ build
1944 (portable EDB binaries, `select version()` below).

### 8.1 Migration round-trip on a freshly created database

```
$ psql -U postgres -c "drop database if exists kb_docs" -c "create database kb_docs"
$ .venv/Scripts/python.exe -m alembic upgrade head
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
INFO  [alembic.runtime.migration] Running upgrade  -> 0001, Initial migration for order #1895.
$ .venv/Scripts/python.exe -m alembic downgrade base
INFO  [alembic.runtime.migration] Running downgrade 0001 -> , Initial migration for order #1895.
$ .venv/Scripts/python.exe -m alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade  -> 0001, Initial migration for order #1895.
$ psql -d kb_docs -c "\dt"
 public | alembic_version      | table
 public | kb_document_versions | table
 public | kb_documents         | table
 public | kb_inventory_tasks   | table
```

### 8.2 pytest (real PostgreSQL 16.10, per-file counts from --collect-only)

```
$ .venv/Scripts/python.exe -m pytest --collect-only -q
      3 tests/test_audit.py
     13 tests/test_content_type.py
     15 tests/test_documents_flow.py
     11 tests/test_filename.py
      8 tests/test_permissions.py
      7 tests/test_upload_limits.py
57 tests collected in 0.02s

$ .venv/Scripts/python.exe -m pytest -q
57 passed, 1 warning in 1.13s
```

The single warning is Starlette's own deprecation notice inside the test
client (`anyio.abc.BlockingPortal alias is deprecated`) — it comes from
starlette 0.41+ internals, not from this codebase, and does not affect any
result.

### 8.3 HTTP smoke (9 steps, stdlib client against running uvicorn)

```
$ export APP_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/kb_docs
$ export KB_MAX_FILE_MB=1 KB_STORAGE_DIR=<tmp dir>
$ export KB_ENABLE_HEADER_IDENTITY_STUB=true  # local smoke only; never use in deployment
$ .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8321
$ .venv/Scripts/python.exe scripts/smoke.py http://127.0.0.1:8321
 1. [PASS] GET /healthz -> 200 {ok:true}
 2. [PASS] POST /api/kb/documents (km, handbook.pdf) -> 201, version 1, task queued — document_id=3ea6525b-...
 3. [PASS] GET /api/kb/documents/{id} -> 200, one version at kb/{org}/{doc}/1/handbook.pdf
 4. [PASS] POST /api/kb/documents (exe renamed to .pdf) -> 415 / 41500
 5. [PASS] POST /api/kb/documents (1.2 MB, KB_MAX_FILE_MB=1) -> 413 / 41300
 6. [PASS] POST /api/kb/documents/{id}/versions (same file again) -> 409 / existing_version_no=1
 7. [PASS] POST /api/kb/documents (front desk) -> 403 / 40300
 8. [PASS] POST /api/kb/documents (filename ../evil.pdf) -> 201, storage key cleaned
 9. [PASS] POST without identity headers -> 422 / 42200
SMOKE OK: 9/9 steps passed
```

The storage pile wrote exactly two files in the smoke run (list of the smoke
storage root):

```
kb/org-demo/3ea6525b-d414-4a72-b503-fc10ed9db947/1/handbook.pdf
kb/org-demo/4d6603f1-d981-44f3-96dd-1d80e8fb9dc5/1/evil.pdf
```

### 8.4 Environment facts recorded during the run

```
$ .venv/Scripts/python.exe --version
Python 3.14.3
$ psql -U postgres -c "select version();"
 PostgreSQL 16.10, compiled by Visual C++ build 1944, 64-bit
```

### 8.5 Verification records

The migration round-trip and 9-step HTTP smoke below are earlier verification records; they were not rerun in this third revision. This round used Python 3.14.3, pytest 8.4.2, and PostgreSQL 16.10.

Association-specific tests (`python -m pytest -q tests/test_associations.py`):

```
14 passed, 1 warning in 0.35s
```

Full suite (`python -m pytest -q`, from the repository root):

```
75 passed, 1 warning in 0.99s
```

The added association tests cover nonexistent space/category/staff IDs, org and site mismatches for each record type, inactive/missing/cyclic/wrong-space category ancestors, successful validation across a three-level category tree, and absence of partial records on invalid references. The warning is Starlette's test-client deprecation notice recommending `httpx2`.

Migration round-trip (`alembic upgrade head`, `alembic downgrade base`, `alembic upgrade head`) from the first revision:

```
INFO  [alembic.runtime.migration] Running upgrade  -> 0001, Initial migration for order #1895.
INFO  [alembic.runtime.migration] Running downgrade 0001 -> , Initial migration for order #1895.
INFO  [alembic.runtime.migration] Running upgrade  -> 0001, Initial migration for order #1895.
```

HTTP smoke (`scripts/smoke.py` against the running API):

```
 1. [PASS] GET /healthz -> 200 {ok:true}
 2. [PASS] POST /api/kb/documents (km, handbook.pdf) -> 201, version 1, task queued — document_id=7c96aa1e-1435-456c-a575-e712bc09861e
 3. [PASS] GET /api/kb/documents/{id} -> 200, one version at kb/{org}/{doc}/1/handbook.pdf — storage_key=kb/org-demo/7c96aa1e-1435-456c-a575-e712bc09861e/1/handbook.pdf
 4. [PASS] POST /api/kb/documents (exe renamed to .pdf) -> 415 / 41500
 5. [PASS] POST /api/kb/documents (1.2 MB, KB_MAX_FILE_MB=1) -> 413 / 41300
 6. [PASS] POST /api/kb/documents/{id}/versions (same file again) -> 409 / existing_version_no=1
 7. [PASS] POST /api/kb/documents (front desk) -> 403 / 40300
 8. [PASS] POST /api/kb/documents (filename ../evil.pdf) -> 201, storage key cleaned — storage_key=kb/org-demo/d1a54fd1-c474-4fdc-aed0-536b7dcc3501/1/evil.pdf
 9. [PASS] POST without identity headers -> 422 / 42200
SMOKE OK: 9/9 steps passed
```

### 8.6 Previous revision verification (historical)

This section records the earlier 77-test revision and its previous smoke and migration runs. The current revision's commands and raw outcomes are in §8.7.

### 8.7 Previous revision verification (historical)

Python 3.14.3 and PostgreSQL 16.10. Tests use the isolated database `clawhunt_1895_test`, created by the fixture via the admin connection; each case runs in a rolled-back transaction. Command:

```
APP_DATABASE_ADMIN_URL='postgresql+psycopg://postgres@127.0.0.1:5432/postgres' APP_DATABASE_TEST_URL='postgresql+psycopg://postgres@127.0.0.1:5432/clawhunt_1895_test' python -m pytest -q
........................................................................ [ 88%]
.........                                                                [100%]
======================== 81 passed, 1 warning in 1.51s =========================
```

The warning is Starlette's test-client deprecation notice recommending `httpx2`. New assertions verify that unauthorized callers receive 403 before malformed multipart, oversized content, or invalid file type is parsed, and that the original stream is never rewound while oversize reads stop at limit plus one byte.

PostgreSQL migration round trip used isolated database `clawhunt_1895_migration`: `python -m alembic upgrade head`, `python -m alembic downgrade base`, then `python -m alembic upgrade head`; each returned exit status 0. The HTTP smoke ran against this revision on an isolated port, database and storage path with `KB_MAX_FILE_MB=1`; nine cases passed: health 200, allowed upload 201/queued, detail 200, disguised exe 415, oversize 413, duplicate 409, front desk 403, traversal name cleaned, missing identity 422. Terminal ended `SMOKE OK: 9/9 steps passed`.

### 8.8 Current trusted-identity revision

The production dependency accepts only `request.state.authenticated_user`, populated by trusted authentication middleware. A request with only caller-controlled `X-User-Id` / `X-Org-Id` values is rejected with 422 before multipart parsing. `KB_ENABLE_HEADER_IDENTITY_STUB=true` explicitly enables the fictional header mapping for local smoke only; it is not an authentication mechanism and must remain unset in deployments.

Full suite command: `pytest -q` (isolated PostgreSQL test database; each case rolls back its transaction):

```
........................................................................ [ 86%]
...........                                                              [100%]
83 passed, 1 warning in 1.12s
```

The warning is Starlette's test-client deprecation notice recommending `httpx2`. Regression coverage includes `test_spoofed_identity_headers_are_not_authenticated`, exact-limit upload, missing identity 422, pre-parse denial, and the normal role/limit/version flows.

HTTP smoke command: `python scripts/smoke.py http://127.0.0.1:8322`, run with a separate PostgreSQL database, `KB_MAX_FILE_MB=1`, temporary `KB_STORAGE_DIR`, and the local-only `KB_ENABLE_HEADER_IDENTITY_STUB=true` setting:

```
 1. [PASS] GET /healthz -> 200 {ok:true}
 2. [PASS] POST /api/kb/documents (km, handbook.pdf) -> 201, version 1, task queued
 3. [PASS] GET /api/kb/documents/{id} -> 200, one version at kb/{org}/{doc}/1/handbook.pdf
 4. [PASS] POST /api/kb/documents (exe renamed to .pdf) -> 415 / 41500
 5. [PASS] POST /api/kb/documents (1.2 MB, KB_MAX_FILE_MB=1) -> 413 / 41300
 6. [PASS] POST /api/kb/documents/{id}/versions (same file again) -> 409 / existing_version_no=1
 7. [PASS] POST /api/kb/documents (front desk) -> 403 / 40300
 8. [PASS] POST /api/kb/documents (filename ../evil.pdf) -> 201, storage key cleaned
 9. [PASS] POST without identity headers -> 422 / 42200
SMOKE OK: 9/9 steps passed
```

## 9. Hard-constraint compliance

* **Fictional data only** — every identifier (org-demo, site-east, space-1001,
  cat-2001, staff-7001, user-km-001 … user-km-west-001) is invented for this
  order; no real person, company, or customer name appears.
* **No money fields** — the work order has no amounts, so the integer-cent
  rule has no application surface; stated explicitly rather than silently.
* **Configuration from environment variables only** — see `.env.example`
  (`APP_DATABASE_URL`, `APP_DATABASE_ADMIN_URL`, `APP_DATABASE_TEST_URL`,
  `KB_MAX_FILE_MB`, `KB_STORAGE_DIR`, `APP_HOST`, `APP_PORT`, and the local-only
`KB_ENABLE_HEADER_IDENTITY_STUB` opt-in). No credentials
  are included in the example configuration.
* **No SDK that sends data overseas** — dependencies are FastAPI/SQLAlchemy/
  Alembic/psycopg/pydantic/python-multipart/uvicorn/pytest/httpx only.
* **Unified business-table fields** — all three tables carry `id (UUID),
  org_id, site_id, created_at, created_by, updated_at, deleted_at` via
  `AuditMixin`; business queries filter `deleted_at IS NULL`
  (`tests/test_documents_flow.py::test_versions_on_soft_deleted_document_is_40400`).
* **PostgreSQL only** — tests create the test database via the admin URL and
  never touch SQLite; the partial unique index uses a `WHERE deleted_at IS
  NULL` PostgreSQL predicate.

## 10. How to run (stranger → same result)

**Required service: PostgreSQL 16.** The integration agreement specifies PostgreSQL 16 and this project uses PostgreSQL row locks plus a partial unique index; SQLite and offline-only execution are unsupported. The test runner connects to an admin database to create `APP_DATABASE_TEST_URL` when absent. Each pytest case uses a transaction rolled back at teardown; `Base.metadata.create_all` initializes the isolated test database. For migrations or HTTP smoke, create a separate empty database and run Alembic there. Do not point test setup at production data.

For local HTTP smoke only, `KB_ENABLE_HEADER_IDENTITY_STUB=true` lets the script send fictional `X-User-Id`/`X-Org-Id`/`X-Site-Id` values; `IamStub` maps the fictional knowledge-manager identity to 201 and front-desk identity to 403. This explicit development adapter is disabled by default and is not an authentication mechanism. Production installs must populate `request.state.authenticated_user` only after authenticating the caller.

```
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt   # Linux/macOS: .venv/bin/python
cp .env.example .env                                          # or export the vars
export APP_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/kb_docs
export APP_DATABASE_ADMIN_URL=postgresql+psycopg://postgres@127.0.0.1:5432/postgres
export APP_DATABASE_TEST_URL=postgresql+psycopg://postgres@127.0.0.1:5432/kb_docs_test
export KB_ENABLE_HEADER_IDENTITY_STUB=true  # local smoke only; unset in deployments
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8321
.venv/Scripts/python.exe scripts/smoke.py http://127.0.0.1:8321
```

A second terminal (or CI job) can run the two POST endpoints directly; §5
documents every field and every error code.
