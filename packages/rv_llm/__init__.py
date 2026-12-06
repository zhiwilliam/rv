from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml


_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)\}")


def _expand_env(value: str) -> str:
    def repl(m: re.Match[str]) -> str:
        return os.environ.get(m.group(1), "")

    return _ENV_PATTERN.sub(repl, value)


@dataclass
class LLMResponse:
    content: str
    provider: str
    model: str
    usage: dict[str, int] = field(default_factory=dict)
    raw: Any = None


class LLMError(RuntimeError):
    pass


class OpenAICompatibleProvider:
    def __init__(self, name: str, base_url: str, api_key: str | None = None) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.2,
        timeout_sec: float = 60,
        images_b64: list[str] | None = None,
    ) -> LLMResponse:
        # OpenAI-compatible multimodal: attach images to last user message when present
        payload_messages = []
        for i, msg in enumerate(messages):
            m = dict(msg)
            if images_b64 and i == len(messages) - 1 and m.get("role") == "user":
                content_parts: list[dict[str, Any]] = [{"type": "text", "text": m.get("content", "")}]
                for img in images_b64:
                    content_parts.append(
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img}"}}
                    )
                m["content"] = content_parts
            payload_messages.append(m)

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        body = {
            "model": model,
            "messages": payload_messages,
            "temperature": temperature,
            "stream": False,
        }
        url = f"{self.base_url}/chat/completions"
        with httpx.Client(timeout=timeout_sec) as client:
            resp = client.post(url, json=body, headers=headers)
            if resp.status_code >= 400:
                raise LLMError(f"{self.name} HTTP {resp.status_code}: {resp.text[:500]}")
            data = resp.json()

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"unexpected response shape: {data}") from exc

        usage = data.get("usage") or {}
        return LLMResponse(
            content=content or "",
            provider=self.name,
            model=model,
            usage={
                "input_tokens": int(usage.get("prompt_tokens") or 0),
                "output_tokens": int(usage.get("completion_tokens") or 0),
            },
            raw=data,
        )


class LLMClient:
    """Role-routed LLM client. Switch local/cloud via config only."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.policy = config.get("policy") or {}
        self._providers: dict[str, OpenAICompatibleProvider] = {}
        for name, cfg in (config.get("providers") or {}).items():
            kind = cfg.get("kind", "openai_compatible")
            if kind != "openai_compatible":
                raise LLMError(f"unsupported provider kind: {kind}")
            base = _expand_env(str(cfg.get("base_url") or ""))
            key_env = cfg.get("api_key_env")
            api_key = os.environ.get(key_env) if key_env else None
            self._providers[name] = OpenAICompatibleProvider(name, base, api_key)

    @classmethod
    def from_yaml(cls, path: str | Path) -> LLMClient:
        raw = Path(path).read_text(encoding="utf-8")
        return cls(yaml.safe_load(raw))

    def role_config(self, role: str) -> dict[str, Any]:
        roles = self.config.get("roles") or {}
        if role not in roles:
            raise LLMError(f"unknown role: {role}")
        return roles[role]

    def chat(
        self,
        role: str,
        messages: list[dict[str, Any]],
        *,
        images_b64: list[str] | None = None,
    ) -> LLMResponse:
        if images_b64 and not self.policy.get("allow_cloud_vision", False):
            # Only block when the role's provider is not local ollama
            rc = self.role_config(role)
            provider_name = rc["provider"]
            if provider_name != "ollama":
                raise LLMError(
                    "cloud vision blocked by policy.allow_cloud_vision=false; "
                    "keep web_vl on ollama or enable policy with redaction"
                )

        rc = self.role_config(role)
        provider_name = rc["provider"]
        provider = self._providers.get(provider_name)
        if provider is None:
            raise LLMError(f"provider not configured: {provider_name}")

        try:
            return provider.chat(
                model=rc["model"],
                messages=messages,
                temperature=float(rc.get("temperature", 0.2)),
                timeout_sec=float(rc.get("timeout_sec", 60)),
                images_b64=images_b64,
            )
        except Exception as first_err:
            fallback = (self.policy.get("fallback") or {}).get(role)
            if not fallback or fallback == provider_name:
                raise
            fb = self._providers.get(fallback)
            if fb is None:
                raise
            return fb.chat(
                model=self.role_config(role).get("model", rc["model"]),
                messages=messages,
                temperature=float(rc.get("temperature", 0.2)),
                timeout_sec=float(rc.get("timeout_sec", 60)),
                images_b64=images_b64,
            )


class MockLLMClient(LLMClient):
    """Deterministic client for tests; ignores network."""

    def __init__(self, canned: dict[str, str] | None = None) -> None:
        super().__init__(
            {
                "roles": {
                    "planner": {"provider": "mock", "model": "mock"},
                    "search": {"provider": "mock", "model": "mock"},
                    "web_vl": {"provider": "mock", "model": "mock"},
                    "reflect": {"provider": "mock", "model": "mock"},
                },
                "providers": {"mock": {"kind": "openai_compatible", "base_url": "http://mock"}},
                "policy": {"allow_cloud_vision": False},
            }
        )
        self.canned = canned or {}
        self.calls: list[dict[str, Any]] = []

    def chat(
        self,
        role: str,
        messages: list[dict[str, Any]],
        *,
        images_b64: list[str] | None = None,
    ) -> LLMResponse:
        self.calls.append({"role": role, "messages": messages, "images": bool(images_b64)})
        content = self.canned.get(role) or self.canned.get("default") or '{"ok": true}'
        return LLMResponse(content=content, provider="mock", model="mock")
