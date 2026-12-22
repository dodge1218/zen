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


class MemoryEx2(Memory):
    _fields_ = [("private_commit", c.c_size_t), ("private_ws", c.c_size_t),
                ("shared_commit", c.c_ulonglong)]


class ProcessEntry(c.Structure):
    _fields_ = [(s, w.DWORD) for s in ("size", "usage", "pid")] + [
        ("heap", c.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
        ("ppid", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD),
        ("name", w.WCHAR * 260)]


kernel.CreateToolhelp32Snapshot.restype = w.HANDLE


def entries():
    """Capture the PID graph once. A parent PID alone is not an identity."""
    cutoff = c.c_ulonglong()
    kernel.GetSystemTimeAsFileTime(c.byref(cutoff))
    snapshot = w.HANDLE(kernel.CreateToolhelp32Snapshot(2, 0))  # TH32CS_SNAPPROCESS
    if snapshot.value == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        entry = ProcessEntry()
        entry.size = c.sizeof(entry)
        rows = {}
        ok = kernel.Process32FirstW(snapshot, c.byref(entry))
        while ok:
            if entry.pid:
                rows[entry.pid] = (entry.ppid, entry.name)
            ok = kernel.Process32NextW(snapshot, c.byref(entry))
        if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise c.WinError(c.get_last_error())
        return rows, cutoff.value
    finally:
        kernel.CloseHandle(snapshot)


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
        m = MemoryEx2()
        if psapi.GetProcessMemoryInfo(h, c.byref(m), c.sizeof(m)) and m.cb == c.sizeof(m):
            if 0 < m.private_ws <= m.rss:
                data["private_ws_bytes"] = m.private_ws
            data.update(rss_bytes=m.rss, peak_bytes=m.peak)
        else:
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


def _owner(handle):
    security = c.WinDLL("advapi32", use_last_error=True)
    token = w.HANDLE()
    if not security.OpenProcessToken(handle, 8, c.byref(token)):  # TOKEN_QUERY
        return None
    try:
        buf = c.create_string_buffer(256)  # TOKEN_USER and SID
        size = w.DWORD()
        if not security.GetTokenInformation(token, 1, buf, len(buf), c.byref(size)):
            return None
        sid = c.cast(buf, c.POINTER(w.LPVOID)).contents
        return c.string_at(sid, security.GetLengthSid(sid))
    finally:
        kernel.CloseHandle(token)


def same_user(node):
    """Unknown ownership is never positive evidence."""
    handle = kernel.OpenProcess(0x1000, False, node.pid)
    if not handle:
        return False
    try:
        owner = _owner(w.HANDLE(handle))
        data = process(node.pid, handle)
        return bool(owner and owner == _owner(w.HANDLE(-1)) and data
                    and int(data["identity"]) == node.birth)
    except OSError:
        return False
    finally:
        kernel.CloseHandle(handle)
