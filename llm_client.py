"""
Unified Pure-Python LLM Client (Zero External SDK Dependencies)
Supports:
1. Local Ollama (OLLAMA_BASE_URL, default http://localhost:11434)
2. OpenAI Chat Completions API (OPENAI_API_KEY)
3. Anthropic Messages API (ANTHROPIC_API_KEY)
"""

from dataclasses import dataclass
import json
import os
from typing import Dict, List, Optional
import urllib.error
import urllib.request


class LLMUnavailableError(RuntimeError):
    """Raised when no live LLM provider is configured or reachable."""


@dataclass
class LLMResponse:
    content: str
    provider: str
    model: str


def _is_real_key(val: Optional[str]) -> bool:
    if not val:
        return False
    lowered = val.strip().lower()
    return bool(lowered) and not lowered.startswith("your_") and "placeholder" not in lowered


def _post_json(url: str, payload: Dict, headers: Dict[str, str], timeout: int = 30) -> Dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {body[:300]}") from exc
    except urllib.error.URLError as exc:
        raise LLMUnavailableError(f"Cannot reach {url}: {exc.reason}") from exc


def _ollama_reachable(base_url: str, timeout: int = 2) -> bool:
    try:
        req = urllib.request.Request(f"{base_url.rstrip('/')}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def detect_provider() -> Optional[str]:
    """Detects the first configured and reachable LLM provider."""
    forced = os.getenv("LLM_PROVIDER", "").strip().lower()
    if forced in {"openai", "anthropic", "ollama"}:
        return forced
    if _is_real_key(os.getenv("OPENAI_API_KEY")):
        return "openai"
    if _is_real_key(os.getenv("ANTHROPIC_API_KEY")):
        return "anthropic"
    ollama_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip()
    if ollama_url and _ollama_reachable(ollama_url):
        return "ollama"
    return None


def chat_completion(
    messages: List[Dict[str, str]],
    temperature: float = 0.2,
    timeout: int = 30,
) -> LLMResponse:
    """Sends a chat completion request to OpenAI, Anthropic, or local Ollama."""
    provider = detect_provider()
    if not provider:
        raise LLMUnavailableError(
            "No live LLM provider found. Set OPENAI_API_KEY, ANTHROPIC_API_KEY, "
            "or start local Ollama at OLLAMA_BASE_URL."
        )

    if provider == "openai":
        api_key = os.environ["OPENAI_API_KEY"].strip()
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
        data = _post_json(
            "https://api.openai.com/v1/chat/completions",
            {"model": model, "messages": messages, "temperature": temperature},
            {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
        return LLMResponse(
            content=data["choices"][0]["message"]["content"],
            provider="openai",
            model=model,
        )

    if provider == "anthropic":
        api_key = os.environ["ANTHROPIC_API_KEY"].strip()
        model = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest").strip()
        system_parts = [m["content"] for m in messages if m["role"] == "system"]
        chat_msgs = [m for m in messages if m["role"] != "system"]
        payload: Dict = {
            "model": model,
            "max_tokens": 1024,
            "temperature": temperature,
            "messages": chat_msgs,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        data = _post_json(
            "https://api.anthropic.com/v1/messages",
            payload,
            {
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            },
            timeout=timeout,
        )
        text = "".join(
            block.get("text", "") for block in data.get("content", []) if block.get("type") == "text"
        )
        return LLMResponse(content=text, provider="anthropic", model=model)

    # Ollama local server
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip().rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "llama3.1").strip()
    data = _post_json(
        f"{base_url}/api/chat",
        {"model": model, "messages": messages, "stream": False, "options": {"temperature": temperature}},
        {"Content-Type": "application/json"},
        timeout=timeout,
    )
    return LLMResponse(
        content=data["message"]["content"],
        provider="ollama",
        model=model,
    )
