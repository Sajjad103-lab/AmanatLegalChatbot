"""Only contact the provider chosen for this turn."""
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


def groq_models(key):
    response = requests.get("https://api.groq.com/openai/v1/models",
                            headers={"Authorization": f"Bearer {key}"},
                            timeout=6, allow_redirects=False)
    response.raise_for_status()
    available = {item["id"] for item in response.json()["data"] if item.get("active", True)}
    return [name for name in GROQ_MODELS if name in available]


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
            with genai.Client(api_key=key, http_options=types.HttpOptions(timeout=45000)) as client:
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
                             timeout=(6, 150 if provider == LOCAL else 60), allow_redirects=False)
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


def explain(provider, exc):
    code = getattr(exc, "code", None)
    prefix = f"{provider} · HTTP {code}" if code else provider
    if code == 429:
        fix = "Quota reached. Wait for reset or switch to Ollama."
    elif provider == LOCAL and code == 404:
        fix = "Run ollama pull with the selected model name."
    elif code in (401, 403) and provider != LOCAL:
        fix = f"Check {PROVIDERS[provider][0]} and account access or switch to Ollama."
    elif code in (400, 404, 422):
        fix = "Switch Model in the sidebar and retry."
    elif code:
        fix = "Retry later or switch providers."
    elif isinstance(exc, (ValueError, KeyError, IndexError, TypeError, AttributeError)):
        fix = "No readable message received. Retry or switch models."
    elif provider == LOCAL:
        fix = "Check that Ollama is running on localhost:11434 with ollama serve."
    else:
        fix = "Connection failed. Check your network or switch to Ollama."
    return f"{prefix} — {fix}"
