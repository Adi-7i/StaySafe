"""Shared text validation for request schemas."""


def require_text(value: str | None) -> str | None:
    """Reject text made only of whitespace, leaving an omitted optional value alone."""
    if value is not None and not value.strip():
        raise ValueError("This field cannot be blank.")
    return value
