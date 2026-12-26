"""A TCP or UDP port as a request gives it."""


def port_number(value):
    """The port of *value*, a number or its decimal digits; None for anything but 1 to 65535."""
    if isinstance(value, str) and value.strip().isdecimal():
        digits = value.strip().lstrip('0')
        # int() refuses thousands of digits with an error of its own
        value = int(digits) if 0 < len(digits) <= 5 else None
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 1 <= value <= 65535 else None
