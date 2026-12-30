"""One small wrapper around the language model.

It speaks the OpenAI-compatible protocol, so Groq, Gemini and others work by
changing LLM_BASE_URL, LLM_API_KEY and LLM_MODEL in .env.
"""
import json
import re
import threading
import time
from dataclasses import dataclass
from typing import TypeVar

import openai
from pydantic import BaseModel, ValidationError

from ..config import settings

Model = TypeVar("Model", bound=BaseModel)


class LLMError(RuntimeError):
    """A problem the user can act on: missing key, wrong model, limit reached."""


class FormatError(LLMError):
    """The model kept replying with the wrong JSON."""


class BudgetExceeded(RuntimeError):
    """One investigation has used all the model calls it is allowed."""


@dataclass
class Reply:
    text: str
    tokens: int = 0
    seconds: float = 0.0


class LLM:
    MAX_WAIT = 90  # a longer wait means the daily limit, so stop instead

    def __init__(self, http_client=None, sleep=time.sleep):
        if not settings.llm_api_key:
            raise LLMError("No API key. Add LLM_API_KEY to your .env file, then run: docker compose up")
        self.client = openai.OpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url,
                                    timeout=60, max_retries=0, http_client=http_client)
        self.sleep = sleep
        self.lock = threading.Lock()
        self.next_call = 0.0
        self.recent: list[list[float]] = []  # [start time, tokens] of calls in the last minute

    def _pace(self, estimate: int) -> list[float]:
        """Wait for a free slot, so parallel agents together stay under both limits."""
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_call)
            self.recent = [c for c in self.recent if c[0] > start - 60]
            while self.recent and sum(c[1] for c in self.recent) + estimate > settings.llm_tokens_per_minute:
                start = max(start, self.recent.pop(0)[0] + 60)
            self.next_call = start + 60 / settings.llm_requests_per_minute
            slot = [start, estimate]
            self.recent.append(slot)
        if start > now:
            self.sleep(start - now)
        return slot

    def complete(self, messages: list[dict], json_mode: bool = False, effort: str = "low") -> Reply:
        options = {"response_format": {"type": "json_object"}} if json_mode else {}
        if "gpt-oss" in settings.llm_model:
            options["reasoning_effort"] = effort
        estimate = sum(len(m["content"]) for m in messages) // 4 + 600
        for attempt in range(6):
            slot = self._pace(estimate)
            started = time.monotonic()
            try:
                r = self.client.chat.completions.create(model=settings.llm_model, messages=messages, temperature=0,
                                                        max_completion_tokens=2500, **options)
                if r.usage:
                    slot[1] = r.usage.total_tokens  # replace the estimate with the real number
                return Reply(r.choices[0].message.content or "", r.usage.total_tokens if r.usage else 0,
                             time.monotonic() - started)
            except openai.RateLimitError as e:
                try:
                    wait = float(e.response.headers.get("retry-after", 15))
                except ValueError:
                    wait = 15
                if wait > self.MAX_WAIT:
                    raise LLMError(f"The model's usage limit is reached. Try again in {wait / 60:.0f} minutes, "
                                   "or set another LLM_MODEL in .env.") from e
                self.sleep(wait + 1)
            except openai.AuthenticationError as e:
                raise LLMError("The API key was rejected. Check LLM_API_KEY in .env.") from e
            except openai.BadRequestError as e:
                # Groq rejects a reply that is not perfect JSON. Ask again without its strict
                # JSON mode: ask_for() finds and checks the JSON in normal text by itself.
                if "response_format" in options and "json" in f"{e} {e.code}".lower():
                    del options["response_format"]
                    continue
                raise LLMError(f"The model refused the request: {e}") from e
            except openai.NotFoundError as e:
                raise LLMError(f"Model {settings.llm_model} was not found. Check LLM_MODEL in .env.") from e
            except (openai.APIConnectionError, openai.InternalServerError):
                self.sleep(2 ** attempt)
            except openai.APIStatusError as e:  # anything else, such as a request that is too large
                raise LLMError(f"The model service returned an error: {e}") from e
        raise LLMError("The model did not answer after 6 tries. Check your internet connection and try again.")


class BudgetedLLM:
    """Counts the cost of one investigation and limits it.

    When max_calls is reached, investigators stop. Essential calls (planner, skeptic,
    reporter) still go through, so there is always a report. They are few and fixed.
    """

    def __init__(self, llm, max_calls: int = 12):
        self.llm, self.max_calls = llm, max_calls
        self.calls = self.tokens = 0
        self.seconds = 0.0
        self.lock = threading.Lock()

    def complete(self, messages, json_mode=False, effort="low", essential=False) -> Reply:
        with self.lock:
            if self.calls >= self.max_calls and not essential:
                raise BudgetExceeded(f"The limit of {self.max_calls} model calls was reached.")
            self.calls += 1
        reply = self.llm.complete(messages, json_mode=json_mode, effort=effort)
        with self.lock:
            self.tokens += reply.tokens
            self.seconds += reply.seconds
        return reply


def ask_for(shape: type[Model], llm: BudgetedLLM, messages: list[dict], **options) -> Model:
    """Asks for JSON and checks it has the right shape. One correction is allowed."""
    problem = ""
    for _ in range(2):
        text = llm.complete(messages, json_mode=True, **options).text
        try:
            match = re.search(r"\{.*\}", text, re.DOTALL)
            return shape.model_validate(json.loads(match.group(0) if match else text))
        except (json.JSONDecodeError, ValidationError) as e:
            problem = str(e)[:400]
            messages = messages + [{"role": "assistant", "content": text or "(empty)"},
                                   {"role": "user", "content": f"That was not in the required format: {problem}\nReply with the corrected JSON only."}]
    raise FormatError(f"The model kept replying in the wrong format: {problem}")
