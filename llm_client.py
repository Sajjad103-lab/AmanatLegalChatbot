"""Server-only chat routing for AmanatLegal."""
import logging
import re
import time
from hashlib import sha256
from threading import Lock

import requests

GROQ = "Groq (Free Tier)"
ROUTER = "OpenRouter (Free Models)"
LOCAL = "Ollama (Local Free)"
GEMINI = "Gemini (Optional)"
GROQ_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b")
PROVIDERS = {
    GROQ: ("GROQ_API_KEY", GROQ_MODELS[0]),
    ROUTER: ("OPENROUTER_API_KEY", "openai/gpt-oss-20b:free"),
    LOCAL: (None, "llama3.2:3b"),
    GEMINI: ("GEMINI_API_KEY", "gemini-2.5-flash"),
}
ENDPOINTS = {
    GROQ: "https://api.groq.com/openai/v1/chat/completions",
    ROUTER: "https://openrouter.ai/api/v1/chat/completions",
    LOCAL: "http://localhost:11434/api/chat",
}


# AMANAT_ROUTES is a comma-separated list of provider:model entries.
# Split once because OpenRouter free variants and Ollama tags contain colons.
DEFAULT_ROUTES = ",".join([
    *("groq:" + name for name in GROQ_MODELS),
    "openrouter:openai/gpt-oss-20b:free", "openrouter:openrouter/free",
    "ollama:llama3.2:3b",
])
SERVICES = {"groq": GROQ, "openrouter": ROUTER, "ollama": LOCAL, "gemini": GEMINI}
LOG = logging.getLogger(__name__)
_COOLDOWNS = {}
_LOCK = Lock()
COOLDOWN_SECONDS = 30


def routes(setting):
    configured = setting("AMANAT_ROUTES") or DEFAULT_ROUTES
    candidates = []
    keys = {}
    for entry in configured.split(","):
        name, _, model = entry.strip().partition(":")
        provider = SERVICES.get(name.lower())
        if not provider or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,119}", model):
            LOG.warning("Ignoring invalid AMANAT_ROUTES entry")
            continue
        if provider == ROUTER and not (model.endswith(":free") or model == "openrouter/free"):
            continue
        if provider == LOCAL and model.endswith((":cloud", "-cloud")):
            continue
        variable = PROVIDERS[provider][0]
        if variable not in keys:
            keys[variable] = setting(variable) if variable else ""
        if variable and not keys[variable]:
            continue
        candidate = (provider, model, keys[variable])
        if candidate not in candidates:
            candidates.append(candidate)
    return candidates


class RoutesExhausted(Exception):
    pass


class ProviderError(Exception):
    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__(str(code))


def generate(provider, model, key, system, history):
    if provider == GEMINI:
        from google import genai
        from google.genai import types, errors

        contents = [types.Content(role=role, parts=[types.Part.from_text(text=text)])
                    for role, text, _ in history]
        try:
            with genai.Client(api_key=key, http_options=types.HttpOptions(timeout=20000)) as client:
                result = client.models.generate_content(
                    model=model, contents=contents,
                    config=types.GenerateContentConfig(system_instruction=system,
                                                       temperature=0.2))
            return result.text
        except errors.APIError as exc:
            raise ProviderError(exc.code, str(exc.message).replace(key, "[redacted]")) from exc

    messages = [{"role": "system", "content": system}]
    messages.extend({"role": "assistant" if role == "model" else "user", "content": text}
                    for role, text, _ in history)
    payload = dict(model=model, messages=messages, stream=False)
    headers = {}
    if provider == LOCAL:
        payload.update(options={"temperature": 0.2})
    else:
        headers["Authorization"] = f"Bearer {key}"
        payload.update(temperature=0.2)
    response = requests.post(ENDPOINTS[provider], headers=headers, json=payload,
                             timeout=(4, 45 if provider == LOCAL else 20), allow_redirects=False)
    if response.status_code != 200:
        try:
            error = response.json().get("error", "")
            detail = error.get("message", "") if isinstance(error, dict) else error
        except (ValueError, AttributeError):
            detail = response.reason
        detail = str(detail)
        raise ProviderError(response.status_code, detail.replace(key, "[redacted]") if key else detail)
    data = response.json()
    if data.get("error"):
        error = data["error"]
        code = error.get("code") if isinstance(error, dict) else None
        raise ProviderError(code if isinstance(code, int) else None, str(error))
    if provider == LOCAL:
        return data["message"]["content"]
    return data["choices"][0]["message"]["content"]


def route(candidates, system, history):
    """Try configured routes in order. Never log the prompt or return diagnostics."""
    for provider, model, key in candidates:
        identity = (provider, model, sha256(key.encode()).digest())
        with _LOCK:
            if _COOLDOWNS.get(identity, 0) > time.monotonic():
                continue
            _COOLDOWNS.pop(identity, None)
        try:
            result = generate(provider, model, key, system, history)
            if not isinstance(result, str) or not result.strip():
                raise ValueError("Empty model response")
            return result, provider, model
        except Exception as exc:
            code = getattr(exc, "code", None)
            detail = getattr(exc, "detail", "") or str(exc)
            if key:
                detail = detail.replace(key, "[redacted]")
            LOG.warning("Chat failure provider=%s model=%s status=%s error=%s detail=%r",
                        provider, model, code, type(exc).__name__, detail[:1000])
            with _LOCK:
                _COOLDOWNS[identity] = time.monotonic() + COOLDOWN_SECONDS
    LOG.error("Chat routes exhausted or cooling down (%d configured)", len(candidates))
    raise RoutesExhausted()
