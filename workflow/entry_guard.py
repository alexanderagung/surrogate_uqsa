# Last updated: 2026-09-11 21:32:02 WIB
"""Proteksi tambahan bagi CLI standalone yang masih digunakan langsung."""
from .storage import assert_writable


def guard_outputs(args, names):
    for name in names:
        value = getattr(args, name, None)
        if value:
            assert_writable(value)
