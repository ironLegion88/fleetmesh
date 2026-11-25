"""Describe the host boot and clock behind monotonic trace timestamps."""

from pathlib import Path
import platform
from time import get_clock_info
import uuid


def clock_domain():
    boot = None
    if platform.system() == "Linux":
        boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    elif platform.system() == "Windows":
        import ctypes

        # SystemBootEnvironmentInformation begins with the Windows boot GUID.
        buffer = ctypes.create_string_buffer(64)
        size = ctypes.c_ulong()
        status = ctypes.windll.ntdll.NtQuerySystemInformation(90, ctypes.byref(buffer), len(buffer), ctypes.byref(size))
        if status == 0 and size.value >= 16:
            boot = str(uuid.UUID(bytes_le=buffer.raw[:16]))
    return {"boot_id": boot, "monotonic_clock": get_clock_info("monotonic").implementation}
