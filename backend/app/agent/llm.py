"""One small wrapper around the language model.

It speaks the OpenAI-compatible protocol, so Groq, Gemini and others work by
changing LLM_BASE_URL, LLM_API_KEY and LLM_MODEL in .env.
"""
import threading
import time
from dataclasses import dataclass

import openai

from ..config import settings


class LLMError(RuntimeError):
    """A problem the user can act on: missing key, wrong model, limit reached."""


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

    def _pace(self) -> None:
        """Spread calls out so we stay under the requests-per-minute limit."""
        with self.lock:
            wait = self.next_call - time.monotonic()
            self.next_call = max(self.next_call, time.monotonic()) + 60 / settings.llm_requests_per_minute
        if wait > 0:
            self.sleep(wait)

    def complete(self, messages: list[dict], json_mode: bool = False) -> Reply:
        options = {"response_format": {"type": "json_object"}} if json_mode else {}
        if "gpt-oss" in settings.llm_model:
            options["reasoning_effort"] = "low"  # enough for these questions, and saves tokens
        for attempt in range(5):
            self._pace()
            started = time.monotonic()
            try:
                r = self.client.chat.completions.create(model=settings.llm_model, messages=messages, temperature=0,
                                                        max_completion_tokens=1500, **options)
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
                if "json_validate_failed" in str(e):
                    return Reply("", 0, time.monotonic() - started)  # the agent will ask again
                raise LLMError(f"The model refused the request: {e}") from e
            except openai.NotFoundError as e:
                raise LLMError(f"Model {settings.llm_model} was not found. Check LLM_MODEL in .env.") from e
            except (openai.APIConnectionError, openai.InternalServerError):
                self.sleep(2 ** attempt)
        raise LLMError("The model did not answer after 5 tries. Check your internet connection and try again.")
