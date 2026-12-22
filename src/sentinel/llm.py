"""Model providers behind one small interface.

The investigation runtime speaks a neutral message format:
    {"role": "system"|"user"|"assistant"|"tool", "content": str,
     "tool_calls": [{"id", "name", "arguments"}],   # assistant only
     "tool_call_id": str, "name": str}               # tool only
Assistant messages may also carry "reasoning" (the model's thinking), which
some hosted APIs require to be sent back during tool use.
Providers translate it to their wire format:
  * OllamaProvider   - local open-weights model (default; free, offline, seeded)
  * SarvamProvider   - hosted models (DeepSeek V4.1 Flash by default) through the
                       Sarvam AI SDK (`sarvamai`), opt-in, with a hard spending
                       cap (INR) enforced before every request.
  * DeepSeekProvider - DeepSeek's own API (OpenAI-compatible), opt-in, same cap.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Turn:
    text: str
    thinking: str
    tool_calls: list[ToolCall]
    input_tokens: int
    output_tokens: int
    latency_s: float
    model: str
    raw: dict[str, Any] = field(default_factory=dict)


class LLMError(RuntimeError):
    pass


class _Deadline:
    """Lets the runtime bound every model request by the time left for the incident."""

    deadline: float | None = None  # epoch seconds, set by the runtime
    timeout_s: int

    def _timeout(self) -> float:
        if self.deadline is None:
            return self.timeout_s
        return max(1.0, min(self.timeout_s, self.deadline - time.time()))


class OllamaProvider(_Deadline):
    name = "ollama"

    def __init__(self, model: str = "qwen3:8b", host: str = "http://localhost:11434", num_ctx: int = 16384,
                 temperature: float = 0.2, seed: int = 7, think: bool = True, timeout_s: int = 600):
        self.model, self.host, self.num_ctx = model, host.rstrip("/"), num_ctx
        self.temperature, self.seed, self.think, self.timeout_s = temperature, seed, think, timeout_s

    def describe(self) -> dict[str, Any]:
        info: dict[str, Any] = {"provider": "ollama", "model": self.model, "host": self.host, "num_ctx": self.num_ctx,
                                "temperature": self.temperature, "seed": self.seed, "think": self.think}
        try:
            show = self._post("/api/show", {"model": self.model})
            det = show.get("details", {})
            info.update({"modified_at": show.get("modified_at"), "family": det.get("family"),
                         "parameter_size": det.get("parameter_size"), "quantization": det.get("quantization_level"),
                         "license": (show.get("license") or "")[:80]})
        except Exception as e:  # noqa: BLE001 - description is best-effort
            info["describe_error"] = str(e)
        try:
            for m in self._get("/api/tags").get("models", []):
                if m.get("name") == self.model or m.get("model") == self.model:
                    info["digest"] = m.get("digest")
        except Exception:  # noqa: BLE001
            pass
        try:
            info["ollama_version"] = self._get("/api/version").get("version")
        except Exception:  # noqa: BLE001
            pass
        return info

    # ----------------------------------------------------------------- http
    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(self.host + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self._timeout()) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise LLMError(f"Ollama {path} HTTP {e.code}: {e.read().decode()[:400]}") from e
        except urllib.error.URLError as e:
            raise LLMError(f"Cannot reach Ollama at {self.host} ({e.reason}). Is `ollama serve` running?") from e

    def _get(self, path: str) -> dict[str, Any]:
        with urllib.request.urlopen(self.host + path, timeout=10) as r:
            return json.loads(r.read())

    # ----------------------------------------------------------------- chat
    @staticmethod
    def _wire_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for m in messages:
            if m["role"] == "assistant":
                w: dict[str, Any] = {"role": "assistant", "content": m.get("content", "")}
                if m.get("tool_calls"):
                    w["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["arguments"]}} for c in m["tool_calls"]]
                out.append(w)
            elif m["role"] == "tool":
                out.append({"role": "tool", "content": m["content"], "tool_name": m.get("name", "")})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None,
             json_schema: dict[str, Any] | None = None, think: bool | None = None, max_tokens: int | None = None) -> Turn:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": self._wire_messages(messages),
            "stream": False,
            "think": self.think if think is None else think,
            "options": {"temperature": self.temperature, "seed": self.seed, "num_ctx": self.num_ctx},
        }
        if max_tokens:
            body["options"]["num_predict"] = max_tokens  # bound runaway generation (e.g. whitespace loops under a JSON grammar)
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                               "parameters": t["input_schema"]}} for t in tools]
        if json_schema:
            body["format"] = json_schema
        t0 = time.time()
        r = self._post("/api/chat", body)
        msg = r.get("message", {})
        calls = []
        for i, c in enumerate(msg.get("tool_calls") or []):
            fn = c.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"_unparsed": args}
            calls.append(ToolCall(id=f"call_{int(t0)}_{i}", name=fn.get("name", ""), arguments=args))
        return Turn(text=msg.get("content", "") or "", thinking=msg.get("thinking", "") or "", tool_calls=calls,
                    input_tokens=r.get("prompt_eval_count", 0) or 0, output_tokens=r.get("eval_count", 0) or 0,
                    latency_s=time.time() - t0, model=r.get("model", self.model),
                    raw={k: r.get(k) for k in ("done_reason", "total_duration", "load_duration", "prompt_eval_count",
                                               "prompt_eval_duration", "eval_count", "eval_duration")})


class BudgetExceeded(LLMError):
    pass


# USD per 1M tokens at DeepSeek's PEAK rate (conservative; off-peak is half). Source: api-docs.deepseek.com/quick_start/pricing,
# read 2026-12-18. Update if pricing changes.
DEEPSEEK_PRICES = {
    "deepseek-flash": {"hit": 0.006, "miss": 0.30, "out": 1.20},
    "deepseek-v4-pro": {"hit": 0.044, "miss": 1.32, "out": 3.96},
}


class SpendLedger:
    """Cumulative API spend across runs, persisted to disk, checked before every paid request."""

    def __init__(self, path: Path, cap: float, currency: str = "USD"):
        self.path, self.cap, self.currency = path, cap, currency

    def spent(self) -> float:
        try:
            d = json.loads(self.path.read_text())
            return float(d.get("amount", d.get("usd", 0.0)))
        except (FileNotFoundError, ValueError):
            return 0.0

    def add(self, amount: float) -> None:
        """Locked and atomic, so parallel investigations cannot lose or reset the recorded spend."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path.with_name(self.path.name + ".lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps({"amount": round(self.spent() + amount, 6), "currency": self.currency, "cap": self.cap,
                                       "updated": datetime.now(timezone.utc).isoformat()}))
            os.replace(tmp, self.path)


class DeepSeekProvider(_Deadline):
    """DeepSeek chat-completions API (OpenAI-compatible wire format)."""

    name = "deepseek"

    def __init__(self, model: str = "deepseek-flash", base_url: str = "https://api.deepseek.com", think: bool = True,
                 effort: str = "high", num_ctx: int = 65536, timeout_s: int = 300, max_run_usd: float = 0.75,
                 budget_usd: float | None = None, ledger: str | Path = "runs/.deepseek_spend.json", **_: Any):
        self.key = os.environ.get("DEEPSEEK_API_KEY", "")
        if not self.key:
            raise LLMError("DEEPSEEK_API_KEY is not set. Export it in your own shell (never paste keys into chat or files).")
        self.model, self.base_url, self.think, self.effort = model, base_url.rstrip("/"), think, effort
        self.num_ctx, self.timeout_s = num_ctx, timeout_s  # num_ctx: our own prompt budget, keeps cost bounded
        self.prices = DEEPSEEK_PRICES.get(model, DEEPSEEK_PRICES["deepseek-v4-pro"])
        self.max_run_usd = max_run_usd
        self.run_usd = 0.0
        cap = budget_usd if budget_usd is not None else float(os.environ.get("SENTINEL_BUDGET_USD", "10"))
        self.ledger = SpendLedger(Path(ledger), cap)
        self.temperature, self.seed = None, None

    def describe(self) -> dict[str, Any]:
        return {"provider": "deepseek", "model": self.model, "base_url": self.base_url, "think": self.think,
                "reasoning_effort": self.effort, "prompt_budget_tokens": self.num_ctx,
                "prices_usd_per_mtok_peak": self.prices, "max_run_usd": self.max_run_usd, "budget_cap_usd": self.ledger.cap,
                "spent_before_run_usd": round(self.ledger.spent(), 4),
                "note": "hosted model: no seed; temperature is ignored in thinking mode"}

    def _wire(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for m in messages:
            if m["role"] == "assistant":
                w: dict[str, Any] = {"role": "assistant", "content": m.get("content", "") or ""}
                if m.get("tool_calls"):
                    w["tool_calls"] = [{"id": c["id"], "type": "function",
                                        "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                                       for c in m["tool_calls"]]
                if m.get("reasoning"):
                    w["reasoning_content"] = m["reasoning"]  # required back with tools in thinking mode
                out.append(w)
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m.get("tool_call_id", ""), "content": m["content"]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(self.base_url + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        delay = 2.0
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=self._timeout()) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:400]
                if e.code in (429, 500, 502, 503) and attempt < 3:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise LLMError(f"DeepSeek HTTP {e.code}: {detail}") from e
            except urllib.error.URLError as e:
                if attempt < 3:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise LLMError(f"Cannot reach DeepSeek API ({e.reason})") from e
        raise LLMError("DeepSeek request failed after retries")

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None,
             json_schema: dict[str, Any] | None = None, think: bool | None = None, max_tokens: int | None = None) -> Turn:
        spent = self.ledger.spent()
        if spent >= self.ledger.cap:
            raise BudgetExceeded(f"DeepSeek budget cap reached: ${spent:.2f} of ${self.ledger.cap:.2f} (ledger {self.ledger.path})")
        if self.run_usd >= self.max_run_usd:
            raise BudgetExceeded(f"per-investigation cap reached: ${self.run_usd:.3f} of ${self.max_run_usd:.2f}")
        thinking = self.think if think is None else think
        body: dict[str, Any] = {"model": self.model, "messages": self._wire(messages), "stream": False,
                                "thinking": {"type": "enabled" if thinking else "disabled"}}
        if thinking:
            body["reasoning_effort"] = self.effort
        else:
            body["temperature"] = 0.2
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                               "parameters": t["input_schema"]}} for t in tools]
        if json_schema:
            # DeepSeek offers JSON mode (not schema-constrained); the schema goes in the prompt, the validator enforces it
            body["response_format"] = {"type": "json_object"}
            body["messages"].append({"role": "user", "content": "Return one JSON object that follows this JSON schema "
                                     "exactly:\n" + json.dumps(json_schema)})
        if max_tokens:
            body["max_tokens"] = max_tokens + (4000 if thinking else 0)  # thinking tokens count toward the limit
        t0 = time.time()
        r = self._post(body)
        choice = (r.get("choices") or [{}])[0]
        msg = choice.get("message", {})
        u = r.get("usage", {}) or {}
        hit = u.get("prompt_cache_hit_tokens", 0) or 0
        miss = u.get("prompt_cache_miss_tokens", (u.get("prompt_tokens", 0) or 0) - hit) or 0
        out_tok = u.get("completion_tokens", 0) or 0
        cost = (hit * self.prices["hit"] + miss * self.prices["miss"] + out_tok * self.prices["out"]) / 1e6
        self.run_usd += cost
        self.ledger.add(cost)
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function", {})
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"_unparsed": fn.get("arguments")}
            calls.append(ToolCall(id=c.get("id") or f"call_{int(t0)}", name=fn.get("name", ""), arguments=args))
        text = msg.get("content") or ""
        if json_schema and not text.strip():
            text = "<empty response>"  # JSON mode blanks unparseable output; the caller's retry loop handles it
        return Turn(text=text, thinking=msg.get("reasoning_content") or "", tool_calls=calls,
                    input_tokens=u.get("prompt_tokens", hit + miss) or 0, output_tokens=out_tok,
                    latency_s=time.time() - t0, model=r.get("model", self.model),
                    raw={"done_reason": choice.get("finish_reason"), "cache_hit_tokens": hit, "cache_miss_tokens": miss,
                         "cost_usd": round(cost, 6), "usage": u})


# INR per 1M tokens (excl. GST), docs.sarvam.ai/api/getting-started/pricing, read 2026-12-18 (introductory prices).
SARVAM_PRICES_INR = {
    "deepseekv4.1-flash-1214": {"in": 14.0, "cached": 0.25, "out": 55.0},
    "deepseekv4.1-flash-1017": {"in": 14.0, "cached": 0.25, "out": 55.0},
    "deepseekv4.1-flash-1017-interactive": {"in": 25.0, "cached": 0.5, "out": 105.0},
    "deepseekv4-pro": {"in": 115.0, "cached": 4.0, "out": 350.0},
    "sarvam-105b": {"in": 10.0, "cached": 0.25, "out": 25.0},
}


class SarvamProvider(_Deadline):
    """Sarvam AI chat completions V2 via the official `sarvamai` SDK (OpenAI-like request/response shape)."""

    name = "sarvam"

    def __init__(self, model: str = "deepseekv4.1-flash-1214", think: bool = True, effort: str = "high",
                 num_ctx: int = 65536, timeout_s: int = 300, max_run_inr: float = 60.0, budget_inr: float | None = None,
                 ledger: str | Path = "runs/.sarvam_spend.json", **_: Any):
        try:
            from sarvamai import SarvamAI
        except ImportError as e:
            raise LLMError("The Sarvam SDK is not installed: run `uv sync`.") from e
        key = os.environ.get("SARVAM_API_KEY", "")
        if not key:
            raise LLMError("SARVAM_API_KEY is not set. Export it in your own shell (never paste keys into chat or files), "
                           "or run fully offline with `--provider ollama`.")
        self.client = SarvamAI(api_subscription_key=key, timeout=timeout_s)
        self.timeout_s = timeout_s
        self.model, self.think, self.effort, self.num_ctx = model, think, effort, num_ctx
        self.prices = SARVAM_PRICES_INR.get(model, SARVAM_PRICES_INR["deepseekv4-pro"])
        self.max_run_inr, self.run_inr = max_run_inr, 0.0
        cap = budget_inr if budget_inr is not None else float(os.environ.get("SENTINEL_BUDGET_INR", "850"))
        self.ledger = SpendLedger(Path(ledger), cap, "INR")
        self.temperature, self.seed = 0.2, 7
        self._send_reasoning = True  # pass reasoning back during tool use; disabled automatically if the API rejects it
        self._schema_mode = True     # json_schema structured output; falls back to json_object if rejected

    def describe(self) -> dict[str, Any]:
        import sarvamai

        return {"provider": "sarvam", "sdk": f"sarvamai {getattr(sarvamai, '__version__', '?')}", "model": self.model,
                "think": self.think, "reasoning_effort": self.effort if self.think else "none",
                "prompt_budget_tokens": self.num_ctx, "temperature": self.temperature, "seed": self.seed,
                "prices_inr_per_mtok": self.prices, "max_run_inr": self.max_run_inr, "budget_cap_inr": self.ledger.cap,
                "spent_before_run_inr": round(self.ledger.spent(), 2), "endpoint": "https://api.sarvam.ai/v2/chat/completions",
                "note": "hosted model: seed is best-effort only"}

    def _wire(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for m in messages:
            if m["role"] == "assistant":
                w: dict[str, Any] = {"role": "assistant", "content": m.get("content", "") or ""}
                if m.get("tool_calls"):
                    w["tool_calls"] = [{"id": c["id"], "type": "function",
                                        "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                                       for c in m["tool_calls"]]
                if m.get("reasoning") and self._send_reasoning:
                    w["reasoning_content"] = m["reasoning"]
                out.append(w)
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m.get("tool_call_id", ""), "content": m["content"]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    def _call(self, **kw: Any) -> Any:
        from sarvamai.core.api_error import ApiError

        try:
            left = self._timeout()  # with little time left, a retry would overrun the incident's limit
            return self.client.chat.completions_v2(**kw, request_options={
                "max_retries": 4 if left >= self.timeout_s else 1, "timeout_in_seconds": int(left)})
        except ApiError as e:
            body = str(e.body)[:400]
            if e.status_code == 402:
                raise BudgetExceeded(f"Sarvam account is out of credits (HTTP 402): {body}") from e
            if e.status_code == 400 and self._send_reasoning and "reasoning" in body.lower():
                self._send_reasoning = False
                kw["messages"] = [{k: v for k, v in m.items() if k != "reasoning_content"} for m in kw["messages"]]
                return self._call(**kw)
            if e.status_code == 400 and kw.get("response_format", {}).get("type") == "json_schema":
                self._schema_mode = False
                return self._call(**{**kw, **self._json_object(kw)})
            raise LLMError(f"Sarvam API HTTP {e.status_code}: {body}") from e

    @staticmethod
    def _json_object(kw: dict[str, Any]) -> dict[str, Any]:
        schema = kw["response_format"]["json_schema"]["schema"]
        msgs = list(kw["messages"]) + [{"role": "user", "content": "Return one JSON object that follows this JSON schema "
                                        "exactly:\n" + json.dumps(schema)}]
        return {"response_format": {"type": "json_object"}, "messages": msgs}

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None,
             json_schema: dict[str, Any] | None = None, think: bool | None = None, max_tokens: int | None = None) -> Turn:
        spent = self.ledger.spent()
        if spent >= self.ledger.cap:
            raise BudgetExceeded(f"Sarvam budget cap reached: Rs {spent:.2f} of Rs {self.ledger.cap:.2f} (ledger {self.ledger.path})")
        if self.run_inr >= self.max_run_inr:
            raise BudgetExceeded(f"per-investigation cap reached: Rs {self.run_inr:.2f} of Rs {self.max_run_inr:.2f}")
        thinking = self.think if think is None else think
        kw: dict[str, Any] = {"model": self.model, "messages": self._wire(messages),
                              "reasoning_effort": self.effort if thinking else "none", "seed": self.seed}
        if not thinking:
            kw["temperature"] = self.temperature
        if tools:
            kw["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                             "parameters": t["input_schema"]}} for t in tools]
            kw["tool_choice"] = "auto"
        if json_schema:
            kw["response_format"] = {"type": "json_schema", "json_schema": {"name": "diagnosis", "schema": json_schema,
                                                                            "strict": False}}
            if not self._schema_mode:
                kw.update(self._json_object(kw))
        # reasoning tokens count toward max_tokens
        kw["max_tokens"] = (max_tokens or 4096) + (6000 if thinking else 0)
        t0 = time.time()
        r = self._call(**kw)
        choice = r.choices[0] if r.choices else None
        msg = getattr(choice, "message", None)
        u = r.usage
        prompt = getattr(u, "prompt_tokens", 0) or 0
        cached = (getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0) if u else 0
        out_tok = getattr(u, "completion_tokens", 0) or 0
        cost = ((prompt - cached) * self.prices["in"] + cached * self.prices["cached"] + out_tok * self.prices["out"]) / 1e6
        self.run_inr += cost
        self.ledger.add(cost)
        calls = []
        for c in (getattr(msg, "tool_calls", None) or []):
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"_unparsed": c.function.arguments}
            calls.append(ToolCall(id=c.id or f"call_{int(t0)}", name=c.function.name, arguments=args))
        text = getattr(msg, "content", None) or ""
        if json_schema and not text.strip():
            text = "<empty response>"
        return Turn(text=text, thinking=getattr(msg, "reasoning_content", None) or "", tool_calls=calls,
                    input_tokens=prompt, output_tokens=out_tok, latency_s=time.time() - t0, model=r.model,
                    raw={"done_reason": getattr(choice, "finish_reason", None), "cached_tokens": cached,
                         "cost_inr": round(cost, 4), "send_reasoning": self._send_reasoning, "schema_mode": self._schema_mode})


def make_provider(name: str, **kw: Any) -> Any:
    if name == "ollama":
        return OllamaProvider(**{k: v for k, v in kw.items() if k in ("model", "host", "num_ctx", "temperature", "seed", "think")})
    if name == "deepseek":
        return DeepSeekProvider(**{k: v for k, v in kw.items() if k not in ("host", "seed", "temperature")})
    if name == "sarvam":
        return SarvamProvider(**{k: v for k, v in kw.items() if k not in ("host", "seed", "temperature")})
    raise ValueError(f"unknown provider {name!r} (available: ollama, sarvam, deepseek)")
