"""AC5 (unit test): the storage key is cleaned when the file name contains ../."""
from app.kb.filename import sanitize_filename, storage_key


def test_dotdot_slash_is_removed():
    assert sanitize_filename("../../evil.pdf") == "evil.pdf"


def test_dotdot_backslash_is_removed():
    assert sanitize_filename("..\\..\\x.exe.pdf") == "x.exe.pdf"


def test_mixed_traversal_segments():
    assert sanitize_filename("a/b/../../report.docx") == "report.docx"


def test_absolute_posix_path():
    assert sanitize_filename("/abs/path/plan.html") == "plan.html"


def test_absolute_windows_path_with_drive():
    assert sanitize_filename("C:\\docs\\archive\\a.png") == "a.png"


def test_dotdot_only_falls_back():
    assert sanitize_filename("..") == "file"


def test_empty_falls_back():
    assert sanitize_filename("") == "file"


def test_unicode_name_is_kept():
    assert sanitize_filename("上线手册 v2.pdf") == "上线手册 v2.pdf"


def test_control_characters_are_removed():
    assert sanitize_filename("bad\x01name.pdf") == "badname.pdf"


def test_long_name_is_capped_to_255_bytes():
    name = "长" * 400 + ".pdf"
    cleaned = sanitize_filename(name)
    assert len(cleaned.encode("utf-8")) <= 255


def test_storage_key_layout_is_kb_org_document_version_name():
    key = storage_key("org-demo", "8f2b3c1a-0000-4000-8000-000000000001", 2, "../../evil.pdf")
    assert key == "kb/org-demo/8f2b3c1a-0000-4000-8000-000000000001/2/evil.pdf"
    assert len(key.split("/")) == 5  # kb, org, document, version, name
