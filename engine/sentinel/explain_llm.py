"""Cited, validated AI narrative for a flagged cluster.

The model sees only numbered, anonymous facts (F1, F2, ...). It must tag every sentence with the facts it uses,
and its answer is accepted only if: every sentence cites at least one known fact; every number in a sentence
matches a fact cited in that same sentence; no identifier leaks; no recommendation or accusation is made.
Anything else falls back to a deterministic template that cites the same facts. The model explains; it never
decides or enforces.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from typing import Callable, List, Optional, Tuple

from sentinel.evidence import RULE_NUMBERS, fact_list, template_narrative

LLM = Callable[[str], str]

CITE = re.compile(r"\[F(\d+)\]")
BANNED = ("recommend", "should approve", "should reject", "should block", "definitely", "certainly",
          "confirmed fraud", "guilty")
NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split())}
IDENTIFIERS = [re.compile(p) for p in (
    r"\b\d{1,3}(?:\.\d{1,3}){3}\b",        # IPv4
    r"[\w.+-]+@[\w-]+\.[\w.]+",            # email
    r"\bacct_\w+", r"\brsli?_\w+", r"\b(?:sk|pk|whsec)_\w+",
)]


def build_prompt(facts: List[dict]) -> str:
    table = "\n".join(f"{f['id']} | {f['label']} | {f['display']}" for f in facts)
    return (
        "You are helping a fraud reviewer check why a group of linked payment accounts was flagged. "
        "Write 2 to 3 plain sentences using ONLY the numbered facts below.\n"
        "Rules: after each fact you use, add its tag, for example [F1]; every sentence must contain at least one "
        "tag; use only numbers from the facts you cite in that sentence; do not mention any identifiers; do not "
        "speculate about intent or guilt; do not recommend an action. Reply with only the final sentences: "
        "no plan, no drafts, no labels such as S1, no notes.\n"
        f"Facts (id | meaning | value):\n{table}"
    )


def validate(text: str, facts: List[dict]) -> Tuple[bool, List[str]]:
    if not text.strip():
        return False, ["empty answer"]
    by_id = {f["id"]: f for f in facts}
    reasons: List[str] = []
    if len(text) > 900:
        reasons.append("too long")
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
    if not 1 <= len(sentences) <= 4:
        reasons.append("expected 1 to 4 sentences")
    for s in sentences:
        ids = [f"F{n}" for n in CITE.findall(s)]
        if not ids:
            reasons.append(f"sentence without a citation: {s[:40]}")
            continue
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            reasons.append(f"unknown citation: {unknown[0]}")
            continue
        allowed = {float(by_id[i]["value"]) for i in ids} | RULE_NUMBERS
        bare = CITE.sub("", s)
        for tok in re.findall(r"\d[\d,]*(?:\.\d+)?", bare):
            val = float(tok.replace(",", ""))
            if not any(abs(val - a) < 1e-9 for a in allowed):
                reasons.append(f"number {tok} is not in the facts cited in its sentence")
        for w in re.findall(r"[a-z]+", bare.lower()):
            if w in NUMBER_WORDS and float(NUMBER_WORDS[w]) not in allowed:
                reasons.append(f"number word '{w}' is not in the facts cited in its sentence")
    for rx in IDENTIFIERS:
        if rx.search(CITE.sub("", text)):
            reasons.append("contains an identifier")
            break
    low = text.lower()
    reasons += [f"forbidden phrase: {b}" for b in BANNED if b in low]
    return (not reasons), reasons


def clean_answer(text: str) -> str:
    """Remove reasoning blocks some models emit inline (<think>...</think>) and surrounding whitespace."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S | re.I)
    text = re.sub(r"</?think>", "", text, flags=re.I)
    return text.strip()


def trim_incomplete(text: str) -> str:
    """If the answer was cut off mid-sentence, drop the unfinished last sentence (the rest is still validated)."""
    t = text.rstrip()
    if not t or t[-1] in ".!?":
        return t
    cut = max(t.rfind(". "), t.rfind("! "), t.rfind("? "))
    return t[: cut + 1] if cut != -1 else t


def explain(v: dict, llm: Optional[LLM], template_fn: Callable[[dict], str] = template_narrative) -> dict:
    facts = fact_list(v)
    prompt = build_prompt(facts)
    sha = hashlib.sha256(prompt.encode()).hexdigest()[:12]
    fallback = lambda why: {"text": template_fn(v), "source": "template", "reasons": why, "prompt_sha": sha}
    if llm is None:
        return fallback(["no LLM configured"])
    try:
        text = trim_incomplete(clean_answer(llm(prompt)))
    except Exception as exc:  # network, quota, bad response: never break the dashboard
        print(f"LLM call failed: {exc}", file=sys.stderr, flush=True)
        return fallback([f"LLM error: {type(exc).__name__}"])
    ok, reasons = validate(text, facts)
    if ok:
        return {"text": text, "source": "llm", "reasons": [], "prompt_sha": sha}
    print(f"LLM answer rejected: {text[:800]!r} reasons={reasons[:3]}", file=sys.stderr, flush=True)
    return fallback(reasons)


PROVIDERS = {
    "gemini": ("GEMINI_API_KEY", "gemini-3.5-flash"),
    "groq": ("GROQ_API_KEY", "openai/gpt-oss-120b"),
    "anthropic": ("ANTHROPIC_API_KEY", "claude-haiku-5-5"),
}


def provider() -> str:
    """LLM_PROVIDER if set, else the first provider whose API key is present, else '' (template only)."""
    p = (os.environ.get("LLM_PROVIDER") or "").strip().lower()
    if p in PROVIDERS:
        return p
    for name, (key_env, _) in PROVIDERS.items():
        if os.environ.get(key_env):
            return name
    return ""


def model_name() -> str:
    p = provider()
    return os.environ.get("LLM_MODEL") or (PROVIDERS[p][1] if p else "none")


def _post(url: str, headers: dict, payload: dict) -> dict:
    import requests
    r = requests.post(url, headers=headers, json=payload, timeout=float(os.environ.get("LLM_TIMEOUT") or 60))
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json()


def max_tokens() -> int:
    return int(os.environ.get("LLM_MAX_TOKENS") or 4096)


def gemini_llm(key: str) -> LLM:
    def call(prompt: str) -> str:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name()}:generateContent"
        data = _post(url, {"x-goog-api-key": key, "Content-Type": "application/json"},
                     {"contents": [{"parts": [{"text": prompt}]}],
                      "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens()}})
        cand = data["candidates"][0]
        if cand.get("finishReason") == "MAX_TOKENS":
            print("LLM output hit the token limit (raise LLM_MAX_TOKENS)", file=sys.stderr, flush=True)
        return "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
    return call


def groq_llm(key: str) -> LLM:
    def call(prompt: str) -> str:
        body = {"model": model_name(), "temperature": 0.2, "max_completion_tokens": max_tokens(),
                "messages": [{"role": "user", "content": prompt}]}
        if "gpt-oss" in model_name():
            body["reasoning_effort"] = "low"  # reasoning tokens count toward the budget; keep them small
            body["include_reasoning"] = False  # keep the model's reasoning out of the answer text
        data = _post("https://api.groq.com/openai/v1/chat/completions",
                     {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, body)
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            print("LLM output hit the token limit (raise LLM_MAX_TOKENS)", file=sys.stderr, flush=True)
        return choice["message"].get("content") or ""
    return call


def anthropic_llm_with_key(key: str) -> LLM:
    def call(prompt: str) -> str:
        data = _post("https://api.anthropic.com/v1/messages",
                     {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                     {"model": model_name(), "max_tokens": 250,
                      "messages": [{"role": "user", "content": prompt}]})
        return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
    return call


def default_llm() -> Optional[LLM]:
    """The configured provider's completion function, or None (template narrative only)."""
    p = provider()
    if not p:
        return None
    key = os.environ.get(PROVIDERS[p][0], "")
    if not key:
        return None
    return {"gemini": gemini_llm, "groq": groq_llm, "anthropic": anthropic_llm_with_key}[p](key)
