"""How psycopg sends a Python datetime: always as naive UTC, whatever its offset.

UCM's columns have no time zone. Bound as psycopg does by default, a value with an offset is
converted by the server to the zone of its session: an hour off in Paris, five in New York.
"""
from datetime import datetime

import psycopg
from psycopg.types.datetime import DatetimeNoTzBinaryDumper, DatetimeNoTzDumper

from utils.datetime_utils import to_naive_utc


class _UtcDumper:
    # One key for every datetime: psycopg otherwise picks another dumper for a value with an offset
    def get_key(self, obj, format):
        return self.cls

    def upgrade(self, obj, format):
        return self

    def dump(self, obj):
        return super().dump(to_naive_utc(obj))


class UtcTextDumper(_UtcDumper, DatetimeNoTzDumper):
    pass


class UtcBinaryDumper(_UtcDumper, DatetimeNoTzBinaryDumper):
    pass


def register():
    """For the connections opened afterwards; an SQLAlchemy engine copies the map when created."""
    for dumper in (UtcTextDumper, UtcBinaryDumper):  # psycopg prefers the last one, as it does its own
        psycopg.adapters.register_dumper(datetime, dumper)
