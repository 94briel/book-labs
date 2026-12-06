# services/resilience.py
"""Retries with exponential backoff and full jitter, and a circuit breaker, for calls between services."""
import asyncio
import random
import time

import httpx
from prometheus_client import Gauge

from services.common import log

ATTEMPTS = 4
BASE_DELAY = 0.1
MAX_DELAY = 2.0
RETRYABLE_STATUS = {502, 503, 504}


def is_transient(error: Exception) -> bool:
    """A failure worth another attempt: no answer at all, or an answer that means 'not now'."""
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in RETRYABLE_STATUS
    return isinstance(error, httpx.TransportError)


def describe(error: Exception) -> str:
    return str(error.response.status_code) if isinstance(error, httpx.HTTPStatusError) else type(error).__name__


async def call_with_retry(attempt, what: str):
    for number in range(1, ATTEMPTS + 1):
        try:
            result = await attempt()
        except Exception as error:
            if not is_transient(error) or number == ATTEMPTS:
                raise
            delay = random.uniform(0, min(MAX_DELAY, BASE_DELAY * 2 ** number))
            log("WARN", f"{what} failed on attempt {number} ({describe(error)}), retrying in {delay:.3f} s")
            await asyncio.sleep(delay)
        else:
            if number > 1:
                log("INFO", f"{what} succeeded on attempt {number}")
            return result


CIRCUIT_STATE = Gauge("fleet_circuit_state", "Circuit breaker state: 0 closed, 1 half-open, 2 open", ["target"])
STATE_VALUES = {"CLOSED": 0, "HALF_OPEN": 1, "OPEN": 2}


class CircuitOpenError(httpx.HTTPError):
    """Raised instead of calling a dependency whose circuit is open."""


class CircuitBreaker:
    """CLOSED lets calls through, OPEN refuses them, and HALF_OPEN lets one trial call through."""

    def __init__(self, target: str, threshold: int = 3, reset_after: float = 10.0) -> None:
        self.target, self.threshold, self.reset_after = target, threshold, reset_after
        self.state, self.failures, self.opened_at = "CLOSED", 0, 0.0
        CIRCUIT_STATE.labels(target).set(0)

    def move(self, state: str) -> None:
        if state != self.state:
            log("WARN", f"circuit for {self.target}: {self.state} -> {state}")
            self.state = state
            CIRCUIT_STATE.labels(self.target).set(STATE_VALUES[state])

    async def call(self, operation):
        if self.state != "CLOSED":
            if time.monotonic() - self.opened_at < self.reset_after:
                raise CircuitOpenError(f"circuit for {self.target} is {self.state.lower()}")
            self.opened_at = time.monotonic()
            self.move("HALF_OPEN")
        try:
            result = await operation()
        except Exception as error:
            if is_transient(error):
                self.failures += 1
                if self.state == "HALF_OPEN" or self.failures >= self.threshold:
                    self.opened_at = time.monotonic()
                    self.move("OPEN")
            else:
                self.failures = 0
                self.move("CLOSED")
            raise
        self.failures = 0
        self.move("CLOSED")
        return result
