"""Interactive AI assistant that discovers and calls tools from an MCP server.

Flow: start MCP server over stdio -> list its tools -> give them to Claude ->
run an agent loop (model requests tool -> we execute it via MCP -> return result)
until the model produces a final answer.

Usage:  python assistant.py            (interactive chat)
        python assistant.py "question"  (one-shot)
"""
from __future__ import annotations

import asyncio
import os
import sys
from contextlib import AsyncExitStack

from anthropic import AsyncAnthropic
from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

load_dotenv()

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
MAX_TURNS = 10  # safety cap on tool-use iterations per question
SYSTEM = (
    "You are a helpful assistant with access to tools via MCP. Use tools when they "
    "help (math, notes, files, web pages, time). Be concise and say which tools you used."
)


class MCPAssistant:
    def __init__(self, server_script: str = "mcp_server.py") -> None:
        self.server_script = server_script
        self.stack = AsyncExitStack()
        self.session: ClientSession | None = None
        self.llm = AsyncAnthropic()
        self.tools: list[dict] = []
        self.history: list[dict] = []

    async def connect(self) -> None:
        params = StdioServerParameters(command=sys.executable, args=[self.server_script])
        read, write = await self.stack.enter_async_context(stdio_client(params))
        self.session = await self.stack.enter_async_context(ClientSession(read, write))
        await self.session.initialize()
        listed = await self.session.list_tools()
        self.tools = [
            {"name": t.name, "description": t.description or "", "input_schema": t.inputSchema}
            for t in listed.tools
        ]
        print(f"Connected. Tools: {', '.join(t['name'] for t in self.tools)}\n")

    async def ask(self, question: str) -> str:
        assert self.session, "call connect() first"
        self.history.append({"role": "user", "content": question})

        for _ in range(MAX_TURNS):
            resp = await self.llm.messages.create(
                model=MODEL, max_tokens=1500, system=SYSTEM,
                tools=self.tools, messages=self.history,
            )
            self.history.append({"role": "assistant", "content": resp.content})

            if resp.stop_reason != "tool_use":
                return "".join(b.text for b in resp.content if b.type == "text")

            results = []
            for block in resp.content:
                if block.type != "tool_use":
                    continue
                print(f"  [tool] {block.name}({block.input})")
                try:
                    out = await self.session.call_tool(block.name, block.input)
                    text = "\n".join(c.text for c in out.content if hasattr(c, "text"))
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": text or "(empty)", "is_error": bool(out.isError)})
                except Exception as exc:  # report tool failures back to the model
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": f"Tool error: {exc}", "is_error": True})
            self.history.append({"role": "user", "content": results})

        return "Stopped: too many tool-use steps."

    async def close(self) -> None:
        await self.stack.aclose()


async def main() -> None:
    if not os.getenv("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY (see .env.example).")

    bot = MCPAssistant()
    await bot.connect()
    try:
        if len(sys.argv) > 1:
            print(await bot.ask(" ".join(sys.argv[1:])))
            return
        print("Type a message, or 'quit' to exit.")
        while True:
            q = input("\nyou> ").strip()
            if q.lower() in {"quit", "exit"}:
                break
            if q:
                print(f"\nassistant> {await bot.ask(q)}")
    finally:
        await bot.close()


if __name__ == "__main__":
    asyncio.run(main())
