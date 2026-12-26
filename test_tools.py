import importlib

import pytest


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTES_DIR", str(tmp_path / "notes"))
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path))
    import mcp_server

    return importlib.reload(mcp_server)


def test_calculate(srv):
    assert srv.calculate("(12 + 8) * 3 / 4") == "15.0"
    assert srv.calculate("2 ** 5") == "32"


def test_calculate_rejects_code(srv):
    assert srv.calculate("__import__('os').system('ls')").startswith("Error")
    assert srv.calculate("1/0") == "Error: division by zero"


def test_notes_roundtrip(srv):
    srv.save_note("Project Ideas", "build an MCP assistant")
    assert srv.list_notes() == ["project-ideas"]
    assert srv.read_note("Project Ideas") == "build an MCP assistant"
    assert srv.search_notes("mcp") == ["project-ideas"]
    assert srv.read_note("missing").startswith("Error")


def test_search_files_stays_in_workspace(srv, tmp_path):
    (tmp_path / "a.py").write_text("hello world")
    assert srv.search_files("*.py", contains="hello") == ["a.py"]
    assert srv.search_files("../*") == []


def test_fetch_blocks_private_hosts(srv):
    assert srv.fetch_url("http://127.0.0.1:8000").startswith("Error")
    assert srv.fetch_url("file:///etc/passwd").startswith("Error")
