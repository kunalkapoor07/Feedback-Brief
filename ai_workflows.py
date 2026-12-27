"""Bounded Claude workflows using an injectable provider adapter.

The API must authorize access and CSV consent *before* calling these functions.
The module does not retain conversation text or feedback across requests.
"""
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from hashlib import blake2b
from math import ceil
import os
import re
import secrets
from threading import Lock
from time import monotonic
from typing import Callable

from insights import validate_actions, validate_claims

# Cap both rows and raw input bytes per call. Large datasets are sampled evenly
# so that one request never needs more than MAX_BATCHES provider calls.
BATCH_MAX_ROWS = 50
BATCH_MAX_BYTES = 24_000
BATCH_WORKERS = 4
MAX_BATCHES = 8
Summarize = Callable[[str, list[dict], bool], tuple[list[dict], list[dict]]]
BatchSummarize = Callable[[str, list[dict], bool], tuple[list[dict], list[dict]] | tuple[list[dict], list[dict], list[dict]]]
SENTIMENT_LABELS = ("positive", "negative", "neutral", "mixed")


def _partition(sources: list[dict]) -> list[list[dict]]:
    batches: list[list[dict]] = []
    chunk: list[dict] = []
    size = 0
    for source in sources:
        row_size = len(source["id"].encode("utf-8")) + len(source["text"].encode("utf-8")) + 30
        if chunk and (len(chunk) >= BATCH_MAX_ROWS or size + row_size > BATCH_MAX_BYTES):
            batches.append(chunk)
            chunk, size = [], 0
        chunk.append(source)
        size += row_size
    if chunk:
        batches.append(chunk)
    return batches


def batch_request_count(sources: list[dict]) -> int:
    """Exact number of provider calls; reserve quota before starting."""
    return len(_partition(sources))


def select_for_ai(sources: list[dict]) -> list[dict]:
    """Every record when it fits in MAX_BATCHES calls, otherwise an even sample."""
    picked = sources
    size = min(len(sources), BATCH_MAX_ROWS * MAX_BATCHES)
    while batch_request_count(picked) > MAX_BATCHES or len(picked) > size:
        picked = [sources[i * len(sources) // size] for i in range(size)]
        size = max(1, size * 9 // 10)
    return picked


def _normalize(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _round_robin(batches: list[dict], field: str, text_field: str, limit: int) -> list[dict]:
    """Promote distinct findings from different successful batches.

    Keep batch results intact; the headline is only a navigation aid and does
    not claim to synthesize or rank the prevalence of findings.
    """
    picked = []
    seen = set()
    width = max((len(batch[field]) for batch in batches), default=0)
    for position in range(width):
        for batch in batches:
            if position >= len(batch[field]):
                continue
            item = batch[field][position]
            key = _normalize(item[text_field])
            if key in seen:
                continue
            picked.append(item)
            seen.add(key)
            if len(picked) >= limit:
                return picked
    return picked


def validate_record_labels(labels, allowed_ids: set[str]) -> list[dict]:
    """Accept exact known IDs and allowed labels; reject ambiguous duplicates.

    Malformed or unknown rows do not inflate coverage. A duplicated allowed
    ID is invalid even if its two proposed labels agree.
    """
    if not isinstance(labels, list):
        return []
    valid = {}
    seen = set()
    duplicates = set()
    for item in labels:
        if not isinstance(item, dict):
            continue
        ref = item.get("id")
        if not isinstance(ref, str) or ref not in allowed_ids:
            continue
        if ref in seen:
            duplicates.add(ref)
        seen.add(ref)
        sentiment = item.get("sentiment")
        if sentiment in SENTIMENT_LABELS:
            valid[ref] = sentiment
    return [{"id": ref, "sentiment": label} for ref, label in valid.items()
            if ref not in duplicates]


def run_batch_analysis(question: str, sources: list[dict], summarize: BatchSummarize) -> dict:
    """Process every in-scope row across bounded parallel Claude calls.

    Coverage counts rows only when the corresponding provider response has
    valid cited findings. An empty, malformed, or failed batch is disclosed,
    not silently counted as processed. Claims/actions are proposals, not
    prevalence measures; batch-specific findings preserve each result.
    Providers may also supply individual sentiment labels as a third tuple
    item. Those labels are validated and counted independently from claims.
    """
    chunks = _partition(sources)

    def analyze(chunk: list[dict]) -> dict:
        allowed = {row["id"] for row in chunk}
        labels = []
        try:
            # Only record ID and text are needed; don't expose user or team.
            payload = [{"id": row["id"], "text": row["text"]} for row in chunk]
            output = summarize(
                f"{question}\nAnalyze all supplied records in this batch. Avoid prevalence estimates.", payload, True,
            )
            if len(output) == 3:
                claims, actions, raw_labels = output
                labels = validate_record_labels(raw_labels, allowed)
            else:
                claims, actions = output
            claims = validate_claims({"claims": claims}, allowed, {row["id"]: row["text"] for row in chunk})
            actions = validate_actions({"actions": actions}, allowed) if claims else []
        except Exception:
            # Suppress provider errors here: raw exception messages could contain
            # request details. Failure is represented explicitly in the result.
            claims, actions = [], []
        return {
            "record_count": len(chunk),
            "status": "complete" if claims else "unavailable",
            "claims": claims,
            "actions": actions,
            "record_labels": labels,
            "sentiment_classified": len(labels),
        }

    if chunks:
        with ThreadPoolExecutor(max_workers=min(BATCH_WORKERS, len(chunks))) as pool:
            batches = list(pool.map(analyze, chunks))
    else:
        batches = []
    for i, batch in enumerate(batches, 1):
        batch["batch"] = i

    successful = [batch for batch in batches if batch["status"] == "complete"]
    analyzed = sum(batch["record_count"] for batch in successful)
    complete = bool(sources) and analyzed == len(sources)
    cited = {
        ref
        for batch in successful
        for item in batch["claims"] + batch["actions"]
        for ref in item["citations"]
    }

    sentiment_records = [item for batch in batches for item in batch["record_labels"]]
    sentiment_counts = {label: 0 for label in SENTIMENT_LABELS}
    for item in sentiment_records:
        sentiment_counts[item["sentiment"]] += 1
    classified = len(sentiment_records)

    return {
        "ai_sentiment": {
            "counts": sentiment_counts,
            "classified": classified,
            "total": len(sources),
            "complete": bool(sources) and classified == len(sources),
            "records": sentiment_records,
        },
        "claims": _round_robin(successful, "claims", "text", 8),
        "ai_actions": _round_robin(successful, "actions", "title", 6),
        "sources": [row for row in sources if row["id"] in cited],
        "batches": batches,
        "coverage": {
            "total_records": len(sources),
            "analyzed_records": analyzed,
            "failed_records": len(sources) - analyzed,
            "successful_batches": len(successful),
            "total_batches": len(batches),
            "complete": complete,
            "method": "All scoped feedback assigned to bounded batches; cited findings validated per batch.",
        },
        "mode": "claude_batch" if complete else "claude_batch_partial" if successful else "claude_fallback",
    }


def contextual_question(question: str, history: list | None = None) -> str:
    """Add at most the last three USER questions for retrieval and generation.

    Assistant/model messages are deliberately discarded: prior generated text
    must never become evidence. History is request-scoped, untrusted context.
    """
    prior = []
    for message in (history or [])[-12:]:
        if isinstance(message, dict):
            role, content = message.get("role"), message.get("content")
        else:
            role, content = getattr(message, "role", None), getattr(message, "content", None)
        if role == "user" and isinstance(content, str) and content.strip():
            prior.append(content.strip()[:300])
    question = question.strip()[:300]
    if not prior:
        return question
    return question + "\nPrevious user questions (context only):\n" + "\n".join(prior[-3:])


def grounded_followup(
    question: str, sources: list[dict], history: list | None, summarize: Summarize
) -> tuple[list[dict], list[dict]]:
    """Answer with original retrieved records, never conversation assertions."""
    if not sources:
        return [], []
    payload = [{"id": row["id"], "text": row["text"]} for row in sources]
    claims, actions = summarize(contextual_question(question, history), payload, False)
    allowed = {row["id"] for row in payload}
    claims = validate_claims({"claims": claims}, allowed, {row["id"]: row["text"] for row in payload})
    return claims, validate_actions({"actions": actions}, allowed) if claims else []


class RateLimitExceeded(Exception):
    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = retry_after


class QuotaLimiter:
    """Process-local sliding-window provider-call quota.

    Count each reserved outbound API call, including failed attempts, and reserve
    batches atomically. This is a backstop, not durable cross-instance billing
    protection on serverless hosting. Use provider workspace spend limits and a
    shared limiter for production traffic.
    """

    MINUTE = 60
    DAY = 24 * 60 * 60

    def __init__(self, per_minute=12, per_day=120, global_minute=60, global_day=800, clock=monotonic):
        limits = (per_minute, per_day, global_minute, global_day)
        if any(not isinstance(limit, int) or limit < 1 for limit in limits):
            raise ValueError("Quotas must be positive integers.")
        self.per_minute, self.per_day, self.global_minute, self.global_day = limits
        self.clock = clock
        self._clients = {}
        self._global = deque()
        self._lock = Lock()
        self._salt = secrets.token_bytes(16)

    @staticmethod
    def _purge(events: deque, now: float) -> None:
        while events and events[0][0] <= now - QuotaLimiter.DAY:
            events.popleft()

    @staticmethod
    def _enforce(events: deque, now: float, window: int, limit: int, amount: int, label: str) -> None:
        recent = [(time, count) for time, count in events if time > now - window]
        if amount > limit:
            raise RateLimitExceeded(f"This batch needs {amount} provider calls; the {label} limit is {limit}.", window)
        total = sum(count for _, count in recent)
        if total + amount <= limit:
            return
        to_expire = total + amount - limit
        released = 0
        for time, count in recent:
            released += count
            if released >= to_expire:
                retry = max(1, ceil(time + window - now))
                raise RateLimitExceeded(f"Claude {label} quota reached; try again in {retry} seconds.", retry)

    def reserve(self, client_id: str, amount: int = 1) -> None:
        if not isinstance(amount, int) or amount < 1:
            raise ValueError("A reservation must contain at least one call.")
        # Store only a per-process pseudonymous key; don't retain the raw IP or
        # any access code, text, or other identifying content.
        key = blake2b(str(client_id).encode(), key=self._salt, digest_size=16).hexdigest()
        with self._lock:
            now = self.clock()
            self._purge(self._global, now)
            for existing, events in list(self._clients.items()):
                self._purge(events, now)
                if not events:
                    del self._clients[existing]
            client = self._clients.get(key, deque())
            self._enforce(client, now, self.MINUTE, self.per_minute, amount, "per-client minute")
            self._enforce(client, now, self.DAY, self.per_day, amount, "per-client daily")
            self._enforce(self._global, now, self.MINUTE, self.global_minute, amount, "global minute")
            self._enforce(self._global, now, self.DAY, self.global_day, amount, "global daily")
            client.append((now, amount))
            self._clients[key] = client
            self._global.append((now, amount))


def _positive_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


_LIMITER = QuotaLimiter(
    per_minute=_positive_env("CLAUDE_CLIENT_CALLS_PER_MINUTE", 12),
    per_day=_positive_env("CLAUDE_CLIENT_CALLS_PER_DAY", 120),
    global_minute=_positive_env("CLAUDE_GLOBAL_CALLS_PER_MINUTE", 60),
    global_day=_positive_env("CLAUDE_GLOBAL_CALLS_PER_DAY", 800),
)


def reserve_ai_requests(client_id: str, request_count: int = 1) -> None:
    """Reserve provider calls before making an authorized Claude request."""
    _LIMITER.reserve(client_id, request_count)
