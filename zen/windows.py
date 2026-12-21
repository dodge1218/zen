"""Win32 counters. No elevation, shell subprocesses or WMI service required."""
import ctypes as c
from ctypes import wintypes as w

kernel = c.WinDLL("kernel32", use_last_error=True)
psapi = c.WinDLL("psapi", use_last_error=True)
kernel.OpenProcess.restype = w.HANDLE
kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel.CloseHandle.argtypes = [w.HANDLE]


class Performance(c.Structure):
    _fields_ = [("cb", w.DWORD)] + [
        (s, c.c_size_t) for s in
        "commit limit peak physical available cache paged_total paged nonpaged page_size".split()
    ] + [(s, w.DWORD) for s in "handles processes threads".split()]


class Memory(c.Structure):
    _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [
        (s, c.c_size_t) for s in "peak rss pp p np n file_peak_use file_peak".split()
    ]


def counters():
    p = Performance()
    idle, kernel_time, user = (c.c_ulonglong() for _ in range(3))
    if not psapi.GetPerformanceInfo(c.byref(p), c.sizeof(p)):
        raise c.WinError(c.get_last_error())
    if not kernel.GetSystemTimes(c.byref(idle), c.byref(kernel_time), c.byref(user)):
        raise c.WinError(c.get_last_error())
    return dict(idle=idle.value, ticks=kernel_time.value + user.value,
                available_mib=p.available * p.page_size >> 20,
                total_mib=p.physical * p.page_size >> 20, processes=p.processes,
                commit_free_mib=max(0, p.limit - p.commit) * p.page_size >> 20)


def process(pid, supplied=None):
    handle = supplied or kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        if c.get_last_error() == 87:  # ERROR_INVALID_PARAMETER for absent PID
            return None
        raise c.WinError(c.get_last_error())
    h = w.HANDLE(int(handle))
    try:
        birth, end, system, user = (c.c_ulonglong() for _ in range(4))
        if not kernel.GetProcessTimes(h, *(c.byref(t) for t in (birth, end, system, user))):
            raise c.WinError(c.get_last_error())
        if end.value and not supplied:
            return None
        data = dict(identity=str(birth.value), cpu_s=(system.value + user.value) / 1e7)
        m = Memory()
        if psapi.GetProcessMemoryInfo(h, c.byref(m), c.sizeof(m)):
            data.update(rss_bytes=m.rss, peak_bytes=m.peak)
        io = (c.c_ulonglong * 6)()
        if kernel.GetProcessIoCounters(h, c.byref(io)):
            data.update(read_bytes=io[3], write_bytes=io[4])
        return data
    finally:
        if not supplied:
            kernel.CloseHandle(h)


def largest():
    ids = (w.DWORD * 16384)()
    count = w.DWORD()
    if not psapi.EnumProcesses(ids, c.sizeof(ids), c.byref(count)):
        return []
    rows = []
    for pid in ids[:count.value // 4]:
        if not pid:
            continue
        try:
            item = process(pid)
        except OSError:
            continue
        if item and item.get("rss_bytes"):
            rows.append((item["rss_bytes"] >> 20, pid))
    return sorted(rows, reverse=True)[:5]
