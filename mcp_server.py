"""MCP server exposing practical tools to any MCP-compatible AI client.

Tools:   calculate, get_current_time, save_note, read_note, list_notes,
         search_notes, search_files, fetch_url
Resource: notes://index  (lists all saved notes)
Prompt:   summarize_notes

Run standalone (stdio transport):  python mcp_server.py
"""
from __future__ import annotations

import ast
import ipaddress
import operator
import os
import re
import socket
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ai-assistant-tools")

NOTES_DIR = Path(os.getenv("NOTES_DIR", "./notes")).resolve()
WORKSPACE_DIR = Path(os.getenv("WORKSPACE_DIR", ".")).resolve()
MAX_FETCH_CHARS = 8000
MAX_FILE_RESULTS = 25

# --------------------------------------------------------------------------
# Calculator (safe AST evaluation, no eval())
# --------------------------------------------------------------------------
_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent too large")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.operand))
    raise ValueError("Unsupported expression")


@mcp.tool()
def calculate(expression: str) -> str:
    """Safely evaluate an arithmetic expression, e.g. '(12 + 8) * 3 / 4'."""
    try:
        tree = ast.parse(expression, mode="eval")
        return str(_eval_node(tree.body))
    except ZeroDivisionError:
        return "Error: division by zero"
    except (ValueError, SyntaxError) as exc:
        return f"Error: {exc}"


@mcp.tool()
def get_current_time(tz: str = "UTC") -> str:
    """Return the current date/time. `tz` may be 'UTC' or an IANA name like 'Asia/Kolkata'."""
    try:
        from zoneinfo import ZoneInfo

        zone = timezone.utc if tz.upper() == "UTC" else ZoneInfo(tz)
        return datetime.now(zone).strftime("%Y-%m-%d %H:%M:%S %Z")
    except Exception:
        return f"Error: unknown timezone '{tz}'"


# --------------------------------------------------------------------------
# Notes (persistent memory for the assistant)
# --------------------------------------------------------------------------
def _note_path(title: str) -> Path:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", title.strip()).strip("-").lower()
    if not slug:
        raise ValueError("Title must contain letters or numbers")
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    return NOTES_DIR / f"{slug[:80]}.md"


@mcp.tool()
def save_note(title: str, content: str) -> str:
    """Save (or overwrite) a note with a title and text content."""
    try:
        path = _note_path(title)
    except ValueError as exc:
        return f"Error: {exc}"
    path.write_text(content, encoding="utf-8")
    return f"Saved note '{path.stem}'"


@mcp.tool()
def read_note(title: str) -> str:
    """Read a previously saved note by title."""
    try:
        path = _note_path(title)
    except ValueError as exc:
        return f"Error: {exc}"
    if not path.exists():
        return f"Error: note '{title}' not found"
    return path.read_text(encoding="utf-8")


@mcp.tool()
def list_notes() -> list[str]:
    """List the titles of all saved notes."""
    if not NOTES_DIR.exists():
        return []
    return sorted(p.stem for p in NOTES_DIR.glob("*.md"))


@mcp.tool()
def search_notes(query: str) -> list[str]:
    """Return titles of notes whose title or content contains the query (case-insensitive)."""
    q = query.lower()
    if not NOTES_DIR.exists():
        return []
    return sorted(
        p.stem
        for p in NOTES_DIR.glob("*.md")
        if q in p.stem.lower() or q in p.read_text(encoding="utf-8").lower()
    )


@mcp.resource("notes://index")
def notes_index() -> str:
    """Markdown index of all saved notes."""
    titles = list_notes()
    return "\n".join(f"- {t}" for t in titles) or "(no notes yet)"


@mcp.prompt()
def summarize_notes() -> str:
    """Prompt template asking the model to summarize all saved notes."""
    return (
        "Use list_notes and read_note to read every saved note, then give me a "
        "concise summary grouped by theme, plus any action items you find."
    )


# --------------------------------------------------------------------------
# Workspace file search (sandboxed to WORKSPACE_DIR)
# --------------------------------------------------------------------------
@mcp.tool()
def search_files(pattern: str, contains: str = "") -> list[str]:
    """Find files in the workspace by glob pattern (e.g. '**/*.py'), optionally
    filtering to files whose text contains `contains`. Paths are workspace-relative."""
    results: list[str] = []
    for path in WORKSPACE_DIR.glob(pattern):
        try:
            resolved = path.resolve()
            resolved.relative_to(WORKSPACE_DIR)  # block escaping the sandbox
        except ValueError:
            continue
        if not resolved.is_file():
            continue
        if contains:
            try:
                if contains.lower() not in resolved.read_text(encoding="utf-8", errors="ignore").lower():
                    continue
            except OSError:
                continue
        results.append(str(resolved.relative_to(WORKSPACE_DIR)))
        if len(results) >= MAX_FILE_RESULTS:
            break
    return results


# --------------------------------------------------------------------------
# Web fetch (with basic SSRF protection)
# --------------------------------------------------------------------------
def _is_public_host(host: str) -> bool:
    try:
        for info in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        return True
    except (socket.gaierror, ValueError):
        return False


@mcp.tool()
def fetch_url(url: str) -> str:
    """Fetch a public web page and return its readable text (truncated)."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return "Error: only http(s) URLs are supported"
    if not _is_public_host(parsed.hostname):
        return "Error: refusing to fetch private or unresolvable hosts"
    try:
        resp = httpx.get(url, timeout=10, follow_redirects=False,
                         headers={"User-Agent": "mcp-ai-assistant/1.0"})
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        return f"Error: {exc}"
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", resp.text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_FETCH_CHARS]


if __name__ == "__main__":
    mcp.run()  # stdio transport
