"""Shared safe telemetry attribute helpers."""


def error_code_for(error: BaseException) -> str:
    """Return a stable bounded error code without exposing provider payloads."""
    code = getattr(error, "code", None)
    if isinstance(code, str) and code:
        return code
    return type(error).__name__
