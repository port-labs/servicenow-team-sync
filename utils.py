import re


def sanitize_identifier(value: str) -> str:
    """Sanitize a string for use as a Port entity identifier.

    Replaces spaces with underscores and strips characters that Port
    does not allow in identifiers.
    """
    sanitized = value.replace(" ", "_")
    sanitized = re.sub(r"[^a-zA-Z0-9_\-.]", "", sanitized)
    return sanitized


def to_iso8601(servicenow_dt: str) -> str | None:
    """Convert ServiceNow datetime '2024-01-15 08:30:00' to ISO 8601."""
    if not servicenow_dt:
        return None
    try:
        return servicenow_dt.replace(" ", "T") + "Z"
    except Exception:
        return None


def to_bool(value: object) -> bool:
    """Convert a ServiceNow boolean string ('true'/'false') to a Python bool."""
    if isinstance(value, bool):
        return value
    if not isinstance(value, str):
        return bool(value)
    return value.lower() == "true"


def extract_display_value(field: dict | str | None, fallback: str = "") -> str:
    """Extract display_value from a ServiceNow field that may be a dict or string.

    When sysparm_display_value=all, fields come back as {"value": ..., "display_value": ...}.
    Otherwise they are plain strings.
    """
    if field is None:
        return fallback
    if isinstance(field, dict):
        return field.get("display_value", fallback)
    return field


def extract_value(field: dict | str | None, fallback: str = "") -> str:
    """Extract the raw value from a ServiceNow field that may be a dict or string."""
    if field is None:
        return fallback
    if isinstance(field, dict):
        return field.get("value", fallback)
    return field
