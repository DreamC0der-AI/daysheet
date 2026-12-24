"""Run Horizon with the Claude plan signed in on this computer instead of an API key.

Horizon normally needs a paid API key. This starts it unchanged, but answers each
AI request with `claude -p`, Claude Code's official scripted mode, which counts
toward the plan's usage limits. daily.sh starts this file; options go to Horizon.

It also makes Horizon's web searches take turns, because two at once can freeze it,
and removes stories that appear in both World and Tech.
"""

import asyncio
import json
import os
import shutil
import tempfile

import src.orchestrator
from src.ai.client import AIClient
from src.ai.errors import AIProviderUnavailableError
from src.ai.tokens import record_usage
from src.main import main
from src.processing.tools import WebSearchTool

TIMEOUT_SECONDS = 360
KEEP = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN"}


def plan_environment() -> dict[str, str]:
    """Drop API keys and Claude settings, which would override the plan sign-in."""
    return {
        name: value
        for name, value in os.environ.items()
        if name in KEEP or not name.startswith(("ANTHROPIC_", "CLAUDE"))
    }


class ClaudePlanClient(AIClient):
    def __init__(self, config):
        self.model = config.model
        self.command = shutil.which("claude")
        if not self.command:
            raise AIProviderUnavailableError(
                "Claude Code was not found. Install it, run `claude`, and sign in with your plan."
            )

    async def complete(self, system, user, temperature=None, max_tokens=None) -> str:
        # News text is untrusted, so Claude gets no tools and none of this computer's
        # Claude settings. `temperature` and `max_tokens` don't exist in this mode.
        answer, _ = await self.run(system, user, "--tools", "", "--output-format", "json")
        return answer

    async def search_and_complete(self, system, user) -> tuple[str, list[str]]:
        """Let Claude search the web before it answers. Also returns the results it saw."""
        # Searching is its only tool: it can't open pages or files, or run commands.
        answer, events = await self.run(
            system, user, "--tools", "WebSearch", "--allowedTools", "WebSearch",
            "--output-format", "stream-json", "--verbose",
        )
        results = [
            part["content"]
            for event in events if event.get("type") == "user"
            for part in event["message"]["content"]
            if isinstance(part, dict) and isinstance(part.get("content"), str) and not part.get("is_error")
        ]
        return answer, results

    async def run(self, system, user, *options) -> tuple[str, list[dict]]:
        process = await asyncio.create_subprocess_exec(
            self.command, "-p", "--safe-mode", "--strict-mcp-config", "--no-session-persistence",
            "--model", self.model, "--system-prompt", system, *options,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=tempfile.gettempdir(),
            env=plan_environment(),
        )
        try:
            out, err = await asyncio.wait_for(process.communicate(user.encode()), TIMEOUT_SECONDS)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

        try:
            events = [json.loads(line) for line in out.splitlines() if line.strip()]
            reply = next(event for event in reversed(events) if event.get("type") == "result")
        except (ValueError, StopIteration):
            detail = (err or out).decode(errors="replace").strip()[-300:]
            raise RuntimeError(f"Claude Code gave no usable answer: {detail}") from None

        text = reply.get("result") or ""
        if reply.get("is_error"):
            # Sign-in, access, model and plan-limit problems affect every story: stop the run.
            if reply.get("api_error_status") in {401, 403, 404, 429} or "login" in text.lower():
                raise AIProviderUnavailableError(f"Claude Code: {text}")
            raise RuntimeError(f"Claude Code: {text}")

        usage = reply.get("usage") or {}
        record_usage(
            "claude plan",
            input_tokens=sum(
                usage.get(name) or 0
                for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
            ),
            output_tokens=usage.get("output_tokens") or 0,
        )
        return text, events


# Two web searches at once can freeze the search library, so they take turns.
search_turn = asyncio.Lock()
search = WebSearchTool.execute


async def search_in_turn(self, arguments):
    async with search_turn:
        return await search(self, arguments)


# Horizon looks for repeats within each section only. This also compares the sections with each other,
# before the final stories are picked, so the next best story takes the free place.
filter_one_section_at_a_time = src.orchestrator.HorizonOrchestrator.filter_items


async def filter_across_sections(self, items, *, topic_dedup=True, apply_balance=True, log=True, **options):
    result = await filter_one_section_at_a_time(
        self, items, topic_dedup=topic_dedup, apply_balance=apply_balance, log=log, **options
    )
    if topic_dedup and not apply_balance:
        before = len(result.items)
        result.items = await self.merge_topic_duplicates(result.items, log=log)
        result.topic_dedup_count = len(result.items)
        result.topic_dedup_removed += before - len(result.items)
    return result


src.orchestrator.create_ai_client = ClaudePlanClient
WebSearchTool.execute = search_in_turn
src.orchestrator.HorizonOrchestrator.filter_items = filter_across_sections

if __name__ == "__main__":
    main()
