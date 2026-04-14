class ServiceNowSyncError(Exception):
    """Base exception for the ServiceNow team sync script."""


class ServiceNowConnectionError(ServiceNowSyncError):
    """Raised when the ServiceNow instance is unreachable or hibernating."""


class RecordLimitExceededError(ServiceNowSyncError):
    """Raised when the number of fetched records exceeds the safety limit."""


class RetryExhaustedError(ServiceNowSyncError):
    """Raised when all retry attempts have been exhausted."""
