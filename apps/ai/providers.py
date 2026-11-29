"""LLM provider abstraction: add a provider by subclassing LLMProvider. Several models may be listed; the next is tried on 404/408/429/5xx."""
import json
import logging

import requests
from django.conf import settings

log = logging.getLogger(__name__)


class LLMError(Exception):
    pass


class LLMProvider:
    name = "base"
    used_model = ""
    usage = (0, 0)

    def chat(self, messages, json_mode=False, max_tokens=800):
        raise NotImplementedError

    @property
    def label(self):
        return self.name


class OpenAICompatible(LLMProvider):
    """OpenAI, OpenRouter, Groq, vLLM, LM Studio, ... any /chat/completions endpoint."""

    def __init__(self, base_url, api_key, model):
        self.base_url, self.api_key, self.model = base_url.rstrip("/"), api_key, model
        self.name = "openai_compatible"

    @property
    def label(self):
        return f"{self.base_url.split('//')[-1].split('/')[0]} / {self.used_model or self.model}"

    def chat(self, messages, json_mode=False, max_tokens=800):
        last = None
        for model in [m.strip() for m in self.model.split(",") if m.strip()]:
            body = {"model": model, "messages": messages, "temperature": 0.3, "max_tokens": max_tokens}
            try:
                r = requests.post(self.base_url + "/chat/completions", json=body, timeout=settings.AI_TIMEOUT,
                                  headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                                           "HTTP-Referer": settings.PUBLIC_BASE_URL, "X-Title": "Smart Study AI"})
            except requests.RequestException as e:
                last = LLMError(f"network: {e}")
                continue
            if not r.ok:
                last = LLMError(f"HTTP {r.status_code}: {r.text[:160]}")
                if r.status_code in (404, 408, 429) or r.status_code >= 500:
                    continue
                raise last
            try:
                j = r.json()
                out = j["choices"][0]["message"]["content"] or ""
                u = j.get("usage") or {}
                self.usage = (u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
            except Exception:
                last = LLMError("unexpected response shape")
                continue
            if out.strip():
                self.used_model = model
                return out
            last = LLMError("empty reply")
        raise last or LLMError("no model configured")


class Ollama(LLMProvider):
    name = "ollama"

    def __init__(self, url, model):
        self.url, self.model = url.rstrip("/"), model

    @property
    def label(self):
        return f"ollama / {self.model}"

    def chat(self, messages, json_mode=False, max_tokens=800):
        try:
            r = requests.post(self.url + "/api/chat", timeout=settings.AI_TIMEOUT * 4,
                              json={"model": self.model, "messages": messages, "stream": False, "format": "json" if json_mode else None,
                                    "options": {"num_predict": max_tokens}})
        except requests.RequestException as e:
            raise LLMError(f"network: {e}")
        if not r.ok:
            raise LLMError(f"HTTP {r.status_code}")
        j = r.json()
        self.usage = (j.get("prompt_eval_count", 0), j.get("eval_count", 0))
        return j.get("message", {}).get("content", "")


def get_provider():
    """An LLMProvider, or None meaning: use the clearly-labelled offline engine."""
    kind = settings.AI_PROVIDER or "auto"
    if kind == "offline":
        return None
    if kind == "ollama":
        return Ollama(settings.OLLAMA_URL, settings.OLLAMA_MODEL)
    if not settings.AI_API_KEY:
        return None
    return OpenAICompatible(settings.AI_BASE_URL, settings.AI_API_KEY, settings.AI_MODEL)


def extract_json(text):
    text = (text or "").strip()
    s = min([i for i in (text.find("{"), text.find("[")) if i >= 0] or [-1])
    e = max(text.rfind("}"), text.rfind("]"))
    if s < 0 or e < 0:
        raise LLMError("no JSON in reply")
    return json.loads(text[s:e + 1])
