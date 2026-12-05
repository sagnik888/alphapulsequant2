"""Thread-safe Multi-Window Token-Bucket & Adaptive Rate Limiter for AlphaPulse Quant v6.0.

Enforces both per-second token-bucket pacing (clamped to 90-95%, default 92.5%) AND
rolling 1-minute and 30-minute multi-window quotas (e.g., Upstox 500/min and 2,000/30min):
  - Upstox shared conservative group: 10.0 req/s ceiling (route-specific ceilings vary), 500/min, 2000/30min
  - Angel One SmartAPI getCandleData:  3.0 req/s ceiling, 180/min, 3000/30min
  - Yahoo Finance v8 HTTP Chart API:   8.0 req/s ceiling, 400/min, 6000/30min
  - Yahoo Finance Batch Downloader:    1.25 batch/s, 60/min, 1200/30min
  - NSE Archives / Bhavcopy / Deals:   3.0 req/s ceiling, 120/min, 1500/30min
"""
from __future__ import annotations
from collections import deque
import random
import threading
import time
from dataclasses import dataclass, field


def clamp_utilization(u: float) -> float:
    """Enforce the 90% - 95% max ping utilization band."""
    return max(0.90, min(0.95, float(u)))


@dataclass
class TokenBucketLimiter:
    name: str
    max_rate_per_sec: float
    utilization: float = 0.95
    burst_capacity: float = 1.0
    jitter_sec: float = 0.005
    max_per_min: int = 500
    max_per_30min: int = 2000
    _tokens: float = field(init=False)
    _last_refill: float = field(init=False)
    _cooldown_until: float = field(default=0.0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _history_1800s: deque = field(default_factory=deque, init=False, repr=False)
    total_requests: int = field(default=0, init=False)
    throttled_waits: int = field(default=0, init=False)
    total_wait_sec: float = field(default=0.0, init=False)
    backoff_events: int = field(default=0, init=False)

    def __post_init__(self):
        self.utilization = clamp_utilization(self.utilization)
        self.burst_capacity = max(1.0, float(self.burst_capacity))
        self._tokens = self.burst_capacity
        self._last_refill = time.monotonic()

    @property
    def effective_rate(self) -> float:
        return self.max_rate_per_sec * self.utilization

    @property
    def effective_per_min(self) -> int:
        return max(1, int(self.max_per_min * self.utilization))

    @property
    def effective_per_30min(self) -> int:
        return max(1, int(self.max_per_30min * self.utilization))

    def set_utilization(self, u: float) -> None:
        with self._lock:
            self.utilization = clamp_utilization(u)

    def _prune_history(self, now: float) -> tuple[int, int]:
        cut_30m = now - 1800.0
        cut_1m = now - 60.0
        while self._history_1800s and self._history_1800s[0] < cut_30m:
            self._history_1800s.popleft()
        cnt_30m = len(self._history_1800s)
        cnt_1m = sum(1 for ts in self._history_1800s if ts >= cut_1m)
        return cnt_1m, cnt_30m

    def acquire(self, tokens: float = 1.0, simulate_only: bool = False, *, cancel_check=None) -> float:
        """Acquire `tokens` from the bucket, enforcing 1s, 1m, and 30m multi-window limits."""
        if cancel_check is not None:
            cancel_check()
        wait_needed = 0.0
        with self._lock:
            now = time.monotonic()
            if now < self._cooldown_until:
                wait_needed += self._cooldown_until - now
                now = self._cooldown_until

            cnt_1m, cnt_30m = self._prune_history(now)
            if cnt_1m >= self.effective_per_min and self._history_1800s:
                # Find oldest request within 60s window
                in_1m = [ts for ts in self._history_1800s if ts >= now - 60.0]
                if in_1m:
                    w_1m = max(0.0, (in_1m[0] + 60.0) - now)
                    wait_needed += w_1m
                    now += w_1m
            if cnt_30m >= self.effective_per_30min and self._history_1800s:
                w_30m = max(0.0, (self._history_1800s[0] + 1800.0) - now)
                wait_needed += w_30m
                now += w_30m

            elapsed = max(0.0, now - self._last_refill)
            eff = self.effective_rate
            self._tokens = min(self.burst_capacity, self._tokens + elapsed * eff)
            self._last_refill = now

            if self._tokens >= tokens:
                self._tokens -= tokens
            else:
                deficit = tokens - self._tokens
                wait_needed += deficit / eff
                if self.jitter_sec > 0:
                    wait_needed += random.uniform(0.0, self.jitter_sec)
                self._tokens = 0.0
                self._last_refill = now + wait_needed
                self.throttled_waits += 1
                self.total_wait_sec += wait_needed

            self.total_requests += 1
            self._history_1800s.append(now + wait_needed)

        if wait_needed > 0 and not simulate_only:
            if cancel_check is None:
                time.sleep(wait_needed)
            else:
                remaining = wait_needed
                while remaining > 0:
                    cancel_check()
                    step = min(0.25, remaining)
                    time.sleep(step)
                    remaining -= step
                cancel_check()
        return wait_needed

    def penalize_429(self, retry_after_sec: float | None = None, attempt: int = 0) -> float:
        """Record an HTTP 429 / throttle event and apply a shared cooldown across worker threads."""
        with self._lock:
            self.backoff_events += 1
            cooldown = float(retry_after_sec) if retry_after_sec and retry_after_sec > 0 else min(30.0, (2.0 ** attempt) * 1.5)
            self._cooldown_until = max(self._cooldown_until, time.monotonic() + cooldown)
            self._tokens = 0.0
            return cooldown

    def telemetry(self) -> dict:
        with self._lock:
            now = time.monotonic()
            cnt_1m, cnt_30m = self._prune_history(now)
            return {
                "provider": self.name,
                "max_rate_per_sec": round(self.max_rate_per_sec, 3),
                "utilization_pct": round(self.utilization * 100.0, 1),
                "effective_rate_per_sec": round(self.effective_rate, 3),
                "max_per_min": self.max_per_min,
                "effective_per_min": self.effective_per_min,
                "requests_1m": cnt_1m,
                "max_per_30min": self.max_per_30min,
                "effective_per_30min": self.effective_per_30min,
                "requests_30m": cnt_30m,
                "burst_capacity": round(self.burst_capacity, 1),
                "tokens_available": round(self._tokens, 2),
                "total_requests": self.total_requests,
                "throttled_waits": self.throttled_waits,
                "total_wait_sec": round(self.total_wait_sec, 3),
                "backoff_events": self.backoff_events,
            }


# Global singleton registry of provider rate limiters calibrated to 95.0% utilization
LIMITERS: dict[str, TokenBucketLimiter] = {
    "upstox": TokenBucketLimiter(name="upstox", max_rate_per_sec=10.0, utilization=0.95, burst_capacity=12.0, jitter_sec=0.003, max_per_min=500, max_per_30min=2000),
    # Retained from enterprise variant solely for quota monitoring / future engineering.
    # The v6.6 server intentionally NEVER dispatches live broker orders.
    "upstox_orders": TokenBucketLimiter(name="upstox_orders", max_rate_per_sec=10.0, utilization=0.95, burst_capacity=5.0, jitter_sec=0.005, max_per_min=500, max_per_30min=2000),
    "angelone_orders": TokenBucketLimiter(name="angelone_orders", max_rate_per_sec=10.0, utilization=0.95, burst_capacity=5.0, jitter_sec=0.005, max_per_min=300, max_per_30min=3000),
    "angelone": TokenBucketLimiter(name="angelone", max_rate_per_sec=3.0, utilization=0.95, burst_capacity=3.0, jitter_sec=0.010, max_per_min=180, max_per_30min=3000),
    "yahoo_v8": TokenBucketLimiter(name="yahoo_v8", max_rate_per_sec=8.0, utilization=0.95, burst_capacity=6.0, jitter_sec=0.005, max_per_min=400, max_per_30min=6000),
    "yahoo_batch": TokenBucketLimiter(name="yahoo_batch", max_rate_per_sec=1.25, utilization=0.95, burst_capacity=2.0, jitter_sec=0.015, max_per_min=60, max_per_30min=1200),
    "nse_archives": TokenBucketLimiter(name="nse_archives", max_rate_per_sec=3.0, utilization=0.95, burst_capacity=3.0, jitter_sec=0.010, max_per_min=120, max_per_30min=1500),
}


def get_limiter(name: str, utilization: float | None = None) -> TokenBucketLimiter:
    lim = LIMITERS[name]
    if utilization is not None:
        lim.set_utilization(utilization)
    return lim


def get_all_telemetry(utilization: float | None = None) -> dict[str, dict]:
    if utilization is not None:
        for lim in LIMITERS.values():
            lim.set_utilization(utilization)
    return {k: v.telemetry() for k, v in LIMITERS.items()}
