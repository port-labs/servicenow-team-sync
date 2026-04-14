RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 5.0


def get_retry_delay(attempt: int, retry_after: str | None) -> float:
    """Calculate retry delay from Retry-After header or exponential backoff.

    Uses base * 2^attempt (5s, 10s, 20s) rather than base^attempt.
    Handles non-numeric Retry-After values gracefully.
    """
    if retry_after:
        try:
            return float(retry_after)
        except ValueError:
            pass
    return RETRY_BACKOFF_BASE * (2 ** attempt)
