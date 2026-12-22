"""Model providers for the run engine.

`ClaudeCodeProvider` runs each completion through Claude Code's non-interactive mode
(`claude -p`), so runs use the logged-in Claude account's plan instead of an API key
(the pattern from mikespace/projects/engi). Each call is isolated: no tools, no MCP
servers, no settings, no slash commands, no saved session, our own system prompt and an
empty working directory. Output is constrained with --json-schema and validated again
with pydantic.

`FakeProvider` returns deterministic placeholder notes for offline runs.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

CALL_TIMEOUT_S = 180


class ProviderError(Exception):
    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind  # usage-limit | transient | fatal | invalid-output


@dataclass
class Completion:
    data: BaseModel
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float  # API-equivalent estimate reported by Claude Code; the plan is what's used
    duration_ms: int


class Provider(Protocol):
    id: str
    model: str

    def complete(self, system: str, user: str, schema: type[T], effort: str | None = None) -> Completion: ...


def _classify(result: dict | None, stderr: str) -> ProviderError:
    text = f"{(result or {}).get('result', '')} {stderr}".lower()
    status = (result or {}).get("api_error_status")
    if status == 429 or any(s in text for s in ("usage limit", "rate limit", "limit reached", "quota")):
        return ProviderError(f"usage limit reached: {text[:200]}", "usage-limit")
    if status and status >= 500:
        return ProviderError(f"API error {status}", "transient")
    if any(s in text for s in ("not logged in", "please log in", "authenticat")):
        return ProviderError(f"Claude Code is not logged in: {text[:200]}", "fatal")
    return ProviderError(f"claude -p failed: {text[:300]}", "transient")


class ClaudeCodeProvider:
    id = "claude-code"

    def __init__(self, model: str, effort: str | None = None):
        self.model = model
        self.effort = effort
        self.cwd = Path(tempfile.gettempdir()) / "goldinthemhills-claude-cwd"
        self.cwd.mkdir(parents=True, exist_ok=True)

    def complete(self, system: str, user: str, schema: type[T], effort: str | None = None) -> Completion:
        json_schema = schema.model_json_schema()
        args = [
            "claude", "-p",
            "--model", self.model,
            "--output-format", "json",
            "--tools", "",
            "--strict-mcp-config",
            "--setting-sources", "",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--system-prompt", system,
            "--json-schema", json.dumps(json_schema),
        ]
        if effort or self.effort:
            args += ["--effort", effort or self.effort]
        started = time.time()
        try:
            proc = subprocess.run(args, input=user, capture_output=True, text=True, cwd=self.cwd,
                                  timeout=CALL_TIMEOUT_S)
        except FileNotFoundError as e:
            raise ProviderError(f"could not start claude: {e}", "fatal") from e
        except subprocess.TimeoutExpired as e:
            raise ProviderError(f"claude -p timed out after {CALL_TIMEOUT_S}s", "transient") from e
        try:
            result = json.loads(proc.stdout)
        except json.JSONDecodeError:
            result = None
        if proc.returncode != 0 or not result or result.get("is_error") or result.get("subtype") != "success":
            raise _classify(result, proc.stderr)
        try:
            data = schema.model_validate(result.get("structured_output"))
        except ValidationError as e:
            raise ProviderError(f"output failed validation: {e.errors()[0]['msg']}", "invalid-output") from e
        usage = result.get("usage") or {}
        models = list((result.get("modelUsage") or {}).keys())
        return Completion(
            data=data,
            model=next((m for m in models if self.model in m), models[0] if models else self.model),
            input_tokens=sum(usage.get(k, 0) or 0 for k in
                             ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
            output_tokens=usage.get("output_tokens", 0) or 0,
            cost_usd=result.get("total_cost_usd", 0.0) or 0.0,
            duration_ms=int(result.get("duration_ms") or (time.time() - started) * 1000),
        )


class FakeProvider:
    """Offline, deterministic. Fills every field from the evidence so the pipeline can be tested."""

    id = "fake"

    def __init__(self, model: str = "fake-model"):
        self.model = model

    def complete(self, system: str, user: str, schema: type[T], effort: str | None = None) -> Completion:
        ev = json.loads(user.split("EVIDENCE:", 1)[1])
        name = (ev.get("stretch") or {}).get("stream") or (ev.get("beach") or {}).get("name") or \
            (ev.get("site") or {}).get("name") or "Unnamed place"
        fake: dict = {}
        for field, info in schema.model_fields.items():
            if field == "headline":
                fake[field] = f"{name}: offline placeholder note"
            elif field == "second_opinion":
                fake[field] = {"verdict": "agree", "reason": "Fake provider always agrees."}
            elif "list" in str(info.annotation):
                fake[field] = [f"Placeholder {field.replace('_', ' ')} (run with --provider claude-code)"]
            else:
                fake[field] = f"Placeholder written without a model. Score {ev['score']['total']}."
        return Completion(schema.model_validate(fake), self.model, 0, 0, 0.0, 0)


def make_provider(provider: str, model: str, effort: str | None = None) -> Provider:
    if provider == "claude-code":
        return ClaudeCodeProvider(model, effort)
    if provider == "fake":
        return FakeProvider()
    raise ValueError(f"unknown provider {provider!r}")
