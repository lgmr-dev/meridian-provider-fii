MAX_DISPLAY_TEXT_CHARACTERS = 200


def is_valid_optional_display_text(value: object) -> bool:
    """Return whether optional provider display metadata is safe to render."""
    return value is None or (
        isinstance(value, str) and len(value) <= MAX_DISPLAY_TEXT_CHARACTERS and value.isprintable()
    )
