"""How much memory this computer has, without any extra package: used to decide how many voices to keep loaded."""

from __future__ import annotations

import ctypes
import os
import sys


def memory_mb() -> tuple[int | None, int | None]:
    """(total, available) memory in MB; ``None`` for a value that cannot be read on this system."""
    try:
        if sys.platform == "win32":
            class _Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("tpage", ctypes.c_ulonglong), ("apage", ctypes.c_ulonglong),
                            ("tvirt", ctypes.c_ulonglong), ("avirt", ctypes.c_ulonglong), ("ext", ctypes.c_ulonglong)]

            s = _Status()
            s.length = ctypes.sizeof(_Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
                return int(s.total // 2**20), int(s.avail // 2**20)
        elif os.path.exists("/proc/meminfo"):
            values = {}
            with open("/proc/meminfo", encoding="ascii") as f:
                for line in f:
                    key, _, rest = line.partition(":")
                    values[key] = int(rest.split()[0]) // 1024  # kB -> MB
            return values.get("MemTotal"), values.get("MemAvailable")
        elif hasattr(os, "sysconf"):  # macOS and others: the total only
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2**20, None
    except Exception:  # noqa: BLE001 - unknown is an answer
        pass
    return None, None


def automatic_voice_limit(total_mb: int | None) -> int:
    """How many Indian-language voices (about 150 MB each) to keep loaded when ``max_loaded`` is 0 (automatic): all five
    on a computer with plenty of memory, fewer on a small one where the other models need the room."""
    if total_mb is None:
        return 2
    if total_mb >= 12_000:
        return 5
    if total_mb >= 8_000:
        return 3
    return 2
