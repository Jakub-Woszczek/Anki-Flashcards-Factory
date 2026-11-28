"""Shared conservative request budgets and authoritative provider quota observations."""

import fcntl
import json
import time
from contextlib import contextmanager
from pathlib import Path

SEARCH_DAILY_LIMIT = 40
EXPORT_DAILY_LIMIT = 120
RESERVE = 2


class QuotaStop(Exception):
    """A saved run can be resumed after its request window resets."""


class RequestBudget:
    def __init__(self, root: Path):
        self.path = root / "request-budget.json"

    @contextmanager
    def state(self):
        with self.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = (
                json.loads(self.path.read_text())
                if self.path.exists()
                else {
                    "events": [],
                    "providers": {},
                }
            )
            state["events"] = [
                event for event in state["events"] if event["time"] > time.time() - 86400
            ]
            try:
                yield state
            finally:
                temporary = self.path.with_suffix(".tmp")
                temporary.write_text(json.dumps(state, indent=2) + "\n")
                temporary.replace(self.path)

    def check(self, provider: str, count: int, *, kind: str = "search", reserve: bool = False):
        now = time.time()
        with self.state() as state:
            events = [
                event
                for event in state["events"]
                if event["provider"] == provider and event["kind"] == kind
            ]
            daily_limit = SEARCH_DAILY_LIMIT if kind == "search" else EXPORT_DAILY_LIMIT
            if len(events) + count > daily_limit:
                raise QuotaStop(f"{provider}: local 24-hour {kind} budget would be exceeded")
            if kind == "search":
                window, limit = (3600, 40) if provider == "unsplash" else (60, 80)
                if sum(event["time"] > now - window for event in events) + count > limit:
                    raise QuotaStop(f"{provider}: local search-window budget would be exceeded")
            observed = state["providers"].get(provider, {})
            if now < observed.get("valid_until", 0):
                if (
                    observed.get("blocked", False)
                    or observed.get("remaining", 100000) < count + RESERVE
                ):
                    raise QuotaStop(f"{provider}: preserving quota reserve; resume after reset")
                if reserve and "remaining" in observed:
                    observed["remaining"] -= count
            if reserve:
                state["events"].append({"provider": provider, "kind": kind, "time": now})

    def observe(self, provider: str, headers, status: int):
        normalized = {str(key).lower(): str(value) for key, value in headers.items()}
        now = time.time()
        with self.state() as state:
            previous = state["providers"].get(provider, {})
            values = {}
            for field in ("limit", "remaining"):
                raw = normalized.get(f"x-ratelimit-{field}", "")
                if raw.isdigit():
                    values[field] = int(raw)
            reset = normalized.get("x-ratelimit-reset", "")
            retry = normalized.get("retry-after", "")
            default_window = 3600 if provider == "unsplash" else 60
            delay = int(reset) if reset.isdigit() else default_window
            if retry.isdigit():
                delay = max(delay, int(retry))
            # Some APIs use epoch seconds; Pixabay documents a remaining-seconds value.
            until = delay if delay > 10**9 else now + delay
            if values or status == 429:
                if (
                    now < previous.get("valid_until", 0)
                    and "remaining" in values
                    and "remaining" in previous
                ):
                    # Concurrent requests can return headers out of order; never refund
                    # another request's reservation within the observed quota window.
                    values["remaining"] = min(values["remaining"], previous["remaining"])
                state["providers"][provider] = {
                    **previous,
                    **values,
                    "observed_at": now,
                    "valid_until": until,
                    "blocked": status == 429,
                }

    def snapshot(self) -> dict:
        with self.state() as state:
            return {
                "providers": state["providers"],
                "search_daily_limit": SEARCH_DAILY_LIMIT,
                "export_daily_limit": EXPORT_DAILY_LIMIT,
                "events": list(state["events"]),
            }
