import random

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 5.0


def get_retry_delay(attempt: int, retry_after: str | None) -> float:
    """Calculate retry delay from Retry-After header or exponential backoff.

    Uses base * 2^attempt with jitter (5-10s, 10-20s, 20-40s) to avoid
    thundering herd when multiple requests retry simultaneously.
    Handles non-numeric Retry-After values gracefully.
    """
    if retry_after:
        try:
            return float(retry_after)
        except ValueError:
            pass
    base_delay = RETRY_BACKOFF_BASE * (2 ** attempt)
    return base_delay * (0.5 + random.random())
