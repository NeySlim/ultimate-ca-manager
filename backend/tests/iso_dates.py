"""Times without a zone in a JSON answer: a browser reads '2026-12-01T10:00:00' as its own local
time, so every date and time the API sends ends in 'Z', an offset or a named UTC."""
import re

_DATETIME = re.compile(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?')
_ZONED = re.compile(r'(Z|[+-]\d{2}:?\d{2}| UTC| GMT)$')


def naive_times(value, path='$'):
    """Paths of the date-time strings in `value` that name no zone (a date alone is a day, kept)."""
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in naive_times(v, f'{path}.{k}')]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in naive_times(v, f'{path}[{i}]')]
    if isinstance(value, str) and _DATETIME.match(value) and not _ZONED.search(value):
        return [f'{path}={value}']
    return []
