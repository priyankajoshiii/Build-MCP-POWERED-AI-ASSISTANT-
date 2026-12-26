# MCP-Powered AI Assistant

An AI assistant built on the **Model Context Protocol (MCP)**. A custom MCP server exposes tools, resources and prompts; a Claude-powered client discovers them at runtime and runs an agent loop to answer questions using those tools.

```
 you ──► assistant.py (MCP client + Claude agent loop)
              │  stdio (MCP)
              ▼
         mcp_server.py (tools · resources · prompts)
```

## Features

| Tool | What it does |
|------|--------------|
| `calculate` | Safe math via AST parsing (no `eval`) |
| `get_current_time` | Current time in any IANA timezone |
| `save_note` / `read_note` / `list_notes` / `search_notes` | Persistent notes as the assistant's memory |
| `search_files` | Glob + content search, sandboxed to a workspace folder |
| `fetch_url` | Fetch and clean a web page, with SSRF protection |

Also includes an MCP **resource** (`notes://index`) and an MCP **prompt** (`summarize_notes`).

## Quick start

```bash
git clone <your-repo-url> && cd mcp-ai-assistant
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # then add your ANTHROPIC_API_KEY
python assistant.py
```

Example prompts:
- `What is (1450 * 12) / 7? Save the result in a note called budget.`
- `Search my workspace for Python files that mention "mcp".`
- `Fetch https://example.com and summarize it in two sentences.`

One-shot mode: `python assistant.py "list my notes"`

## Use the server with other MCP clients

`mcp_server.py` is a standard MCP server. For Claude Desktop, add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "ai-assistant-tools": {
      "command": "python",
      "args": ["/absolute/path/to/mcp_server.py"]
    }
  }
}
```

## Tests

```bash
pytest -q
```

## Security notes

- Calculator uses a whitelist AST evaluator, never `eval()`.
- `search_files` cannot read outside `WORKSPACE_DIR`.
- `fetch_url` allows only http(s), blocks private/loopback hosts and does not follow redirects.
- Keep your API key in `.env` (git-ignored).

## Extending

Add a function to `mcp_server.py` with the `@mcp.tool()` decorator and a docstring. The client picks it up automatically, no client changes needed.

## License

MIT

## Tech Stack

- **Python 3.10+**: core language
- **MCP Python SDK (FastMCP)**: tool server over stdio
- **Anthropic SDK**: Claude agent loop with tool use
- **asyncio / httpx**: async client and web fetching
- **pytest**: unit tests for all tools
