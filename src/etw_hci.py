"""
Real-time Windows ETW consumer for Microsoft-Windows-BTH-BTHPORT.
Captures live BLE HCI ACL notifications directly from kernel memory
(zero temp .etl files, zero external btvs.exe required).
"""

import ctypes
import ctypes.wintypes as wt
import threading
import time
from typing import Callable, Optional

# {8A1F9517-3A8C-4A9E-A018-4F17A200F277} Microsoft-Windows-BTH-BTHPORT
class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.ULONG),
        ("Data2", wt.USHORT),
        ("Data3", wt.USHORT),
        ("Data4", ctypes.c_ubyte * 8),
    ]


BTHPORT_GUID = GUID(
    0x8A1F9517,
    0x3A8C,
    0x4A9E,
    (ctypes.c_ubyte * 8)(0xA0, 0x18, 0x4F, 0x17, 0xA2, 0x00, 0xF2, 0x77),
)

WNODE_FLAG_TRACED_GUID = 0x00020000
EVENT_TRACE_REAL_TIME_MODE = 0x00000100
PROCESS_TRACE_MODE_REAL_TIME = 0x00000100
PROCESS_TRACE_MODE_EVENT_RECORD = 0x10000000
EVENT_TRACE_CONTROL_STOP = 1
EVENT_TRACE_CONTROL_FLUSH = 3
EVENT_CONTROL_CODE_ENABLE_PROVIDER = 1
INVALID_PROCESSTRACE_HANDLE = ctypes.c_uint64(-1).value
ERROR_SUCCESS = 0
ERROR_ALREADY_EXISTS = 183


class WNODE_HEADER(ctypes.Structure):
    _fields_ = [
        ("BufferSize", wt.ULONG),
        ("ProviderId", wt.ULONG),
        ("HistoricalContext", ctypes.c_uint64),
        ("TimeStamp", ctypes.c_int64),
        ("Guid", GUID),
        ("ClientContext", wt.ULONG),
        ("Flags", wt.ULONG),
    ]


class EVENT_TRACE_PROPERTIES(ctypes.Structure):
    _fields_ = [
        ("Wnode", WNODE_HEADER),
        ("BufferSize", wt.ULONG),
        ("MinimumBuffers", wt.ULONG),
        ("MaximumBuffers", wt.ULONG),
        ("MaximumFileSize", wt.ULONG),
        ("LogFileMode", wt.ULONG),
        ("FlushTimer", wt.ULONG),
        ("EnableFlags", wt.ULONG),
        ("AgeLimit", ctypes.c_long),
        ("NumberOfBuffers", wt.ULONG),
        ("FreeBuffers", wt.ULONG),
        ("EventsLost", wt.ULONG),
        ("BuffersWritten", wt.ULONG),
        ("LogBuffersLost", wt.ULONG),
        ("RealTimeBuffersLost", wt.ULONG),
        ("LoggerThreadId", wt.HANDLE),
        ("LogFileNameOffset", wt.ULONG),
        ("LoggerNameOffset", wt.ULONG),
    ]


class EVENT_DESCRIPTOR(ctypes.Structure):
    _fields_ = [
        ("Id", wt.USHORT),
        ("Version", ctypes.c_ubyte),
        ("Channel", ctypes.c_ubyte),
        ("Level", ctypes.c_ubyte),
        ("Opcode", ctypes.c_ubyte),
        ("Task", wt.USHORT),
        ("Keyword", ctypes.c_uint64),
    ]


class EVENT_HEADER(ctypes.Structure):
    _fields_ = [
        ("Size", wt.USHORT),
        ("HeaderType", wt.USHORT),
        ("Flags", wt.USHORT),
        ("EventProperty", wt.USHORT),
        ("ThreadId", wt.ULONG),
        ("ProcessId", wt.ULONG),
        ("TimeStamp", ctypes.c_int64),
        ("ProviderId", GUID),
        ("EventDescriptor", EVENT_DESCRIPTOR),
        ("KernelTime", wt.ULONG),
        ("UserTime", wt.ULONG),
        ("ActivityId", GUID),
    ]


class ETW_BUFFER_CONTEXT(ctypes.Structure):
    _fields_ = [
        ("ProcessorNumber", ctypes.c_ubyte),
        ("Alignment", ctypes.c_ubyte),
        ("LoggerId", wt.USHORT),
    ]


class EVENT_RECORD(ctypes.Structure):
    _fields_ = [
        ("EventHeader", EVENT_HEADER),
        ("BufferContext", ETW_BUFFER_CONTEXT),
        ("ExtendedDataCount", wt.USHORT),
        ("UserDataLength", wt.USHORT),
        ("ExtendedData", ctypes.c_void_p),
        ("UserData", ctypes.POINTER(ctypes.c_ubyte)),
        ("UserContext", ctypes.c_void_p),
    ]


class SYSTEMTIME(ctypes.Structure):
    _fields_ = [
        ("wYear", wt.WORD), ("wMonth", wt.WORD), ("wDayOfWeek", wt.WORD), ("wDay", wt.WORD),
        ("wHour", wt.WORD), ("wMinute", wt.WORD), ("wSecond", wt.WORD), ("wMilliseconds", wt.WORD),
    ]


class TIME_ZONE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("Bias", ctypes.c_long),
        ("StandardName", wt.WCHAR * 32),
        ("StandardDate", SYSTEMTIME),
        ("StandardBias", ctypes.c_long),
        ("DaylightName", wt.WCHAR * 32),
        ("DaylightDate", SYSTEMTIME),
        ("DaylightBias", ctypes.c_long),
    ]


class TRACE_LOGFILE_HEADER(ctypes.Structure):
    _fields_ = [
        ("BufferSize", wt.ULONG),
        ("Version", wt.ULONG),
        ("ProviderVersion", wt.ULONG),
        ("NumberOfProcessors", wt.ULONG),
        ("EndTime", ctypes.c_int64),
        ("TimerResolution", wt.ULONG),
        ("MaximumFileSize", wt.ULONG),
        ("LogFileMode", wt.ULONG),
        ("BuffersWritten", wt.ULONG),
        ("StartBuffers", wt.ULONG),
        ("PointerSize", wt.ULONG),
        ("EventsLost", wt.ULONG),
        ("CpuSpeedInMHz", wt.ULONG),
        ("LoggerName", wt.LPWSTR),
        ("LogFileName", wt.LPWSTR),
        ("TimeZone", TIME_ZONE_INFORMATION),
        ("BootTime", ctypes.c_int64),
        ("PerfFreq", ctypes.c_int64),
        ("StartTime", ctypes.c_int64),
        ("ReservedFlags", wt.ULONG),
        ("BuffersLost", wt.ULONG),
    ]


EVENT_RECORD_CALLBACK = ctypes.WINFUNCTYPE(None, ctypes.POINTER(EVENT_RECORD))
BUFFER_CALLBACK = ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)


class EVENT_TRACE_HEADER(ctypes.Structure):
    _fields_ = [
        ("Size", wt.USHORT),
        ("FieldTypeFlags", wt.USHORT),
        ("Version", wt.ULONG),
        ("ThreadId", wt.ULONG),
        ("ProcessId", wt.ULONG),
        ("TimeStamp", ctypes.c_int64),
        ("Guid", GUID),
        ("KernelTime", wt.ULONG),
        ("UserTime", wt.ULONG),
    ]


class EVENT_TRACE(ctypes.Structure):
    _fields_ = [
        ("Header", EVENT_TRACE_HEADER),
        ("InstanceId", wt.ULONG),
        ("ParentInstanceId", wt.ULONG),
        ("ParentGuid", GUID),
        ("MofData", ctypes.c_void_p),
        ("MofLength", wt.ULONG),
        ("ClientContext", wt.ULONG),
    ]


class EVENT_TRACE_LOGFILEW(ctypes.Structure):
    _fields_ = [
        ("LogFileName", wt.LPWSTR),
        ("LoggerName", wt.LPWSTR),
        ("CurrentTime", ctypes.c_int64),
        ("BuffersRead", wt.ULONG),
        ("ProcessTraceMode", wt.ULONG),
        ("CurrentEvent", EVENT_TRACE),
        ("LogfileHeader", TRACE_LOGFILE_HEADER),
        ("BufferCallback", BUFFER_CALLBACK),
        ("BufferSize", wt.ULONG),
        ("Filled", wt.ULONG),
        ("EventsLost", wt.ULONG),
        ("EventRecordCallback", EVENT_RECORD_CALLBACK),
        ("IsKernelTrace", wt.ULONG),
        ("Context", ctypes.c_void_p),
    ]


advapi32 = ctypes.windll.advapi32
advapi32.StartTraceW.argtypes = [ctypes.POINTER(ctypes.c_uint64), wt.LPCWSTR, ctypes.c_void_p]
advapi32.StartTraceW.restype = wt.ULONG
advapi32.ControlTraceW.argtypes = [ctypes.c_uint64, wt.LPCWSTR, ctypes.c_void_p, wt.ULONG]
advapi32.ControlTraceW.restype = wt.ULONG
advapi32.EnableTraceEx2.argtypes = [
    ctypes.c_uint64, ctypes.POINTER(GUID), wt.ULONG, ctypes.c_ubyte,
    ctypes.c_uint64, ctypes.c_uint64, wt.ULONG, ctypes.c_void_p,
]
advapi32.EnableTraceEx2.restype = wt.ULONG
advapi32.OpenTraceW.argtypes = [ctypes.POINTER(EVENT_TRACE_LOGFILEW)]
advapi32.OpenTraceW.restype = ctypes.c_uint64
advapi32.ProcessTrace.argtypes = [ctypes.POINTER(ctypes.c_uint64), wt.ULONG, ctypes.c_void_p, ctypes.c_void_p]
advapi32.ProcessTrace.restype = wt.ULONG
advapi32.CloseTrace.argtypes = [ctypes.c_uint64]
advapi32.CloseTrace.restype = wt.ULONG

# L2CAP len=63 (0x003F), CID=0x0004 (ATT), ATT Notify (0x1B), handle=0x0033
DANGBEI_VOICE_NEEDLE = bytes.fromhex("3f0004001b3300")
# L2CAP len=11 (0x000B), CID=0x0004 (ATT), ATT Notify (0x1B), handle=0x002F (Keyboard 8B)
DANGBEI_KBD_NEEDLE = bytes.fromhex("0b0004001b2f00")
# L2CAP len=9 (0x0009), CID=0x0004 (ATT), ATT Notify (0x1B), handle=0x003A (Consumer Control 6B)
DANGBEI_CC_NEEDLE = bytes.fromhex("090004001b3a00")
# Generic ATT Notify marker: CID=0x0004 + opcode=0x1B
ATT_NOTIFY_MARKER = bytes.fromhex("04001b")


def _alloc_props(session_name: str):
    name_bytes = (session_name + "\x00").encode("utf-16le")
    total_size = ctypes.sizeof(EVENT_TRACE_PROPERTIES) + len(name_bytes) + 64
    buf = (ctypes.c_ubyte * total_size)()
    props = EVENT_TRACE_PROPERTIES.from_buffer(buf)
    props.Wnode.BufferSize = total_size
    props.Wnode.Flags = WNODE_FLAG_TRACED_GUID
    props.Wnode.ClientContext = 1
    props.BufferSize = 4
    props.MinimumBuffers = 8
    props.MaximumBuffers = 64
    props.LogFileMode = EVENT_TRACE_REAL_TIME_MODE
    props.FlushTimer = 1
    props.LoggerNameOffset = ctypes.sizeof(EVENT_TRACE_PROPERTIES)
    ctypes.memmove(ctypes.addressof(buf) + props.LoggerNameOffset, name_bytes, len(name_bytes))
    return buf, props


class BthEtwSniffer:
    """Real-time in-memory ETW sniffer for Dangbei HBG BLE HID voice & key packets."""

    def __init__(
        self,
        session_name: str = "DangbeiRemoteMicETW",
        on_voice_frame: Optional[Callable[[bytes], None]] = None,
        on_key_report: Optional[Callable[[bytes], None]] = None,
        on_consumer_report: Optional[Callable[[bytes], None]] = None,
        on_raw_notify: Optional[Callable[[int, bytes], None]] = None,
        on_truncated: Optional[Callable[[], None]] = None,
    ):
        self.session_name = session_name
        self.on_voice_frame = on_voice_frame
        self.on_key_report = on_key_report
        self.on_consumer_report = on_consumer_report
        self.on_raw_notify = on_raw_notify
        self.on_truncated = on_truncated
        self._session_handle = ctypes.c_uint64(0)
        self._trace_handle = ctypes.c_uint64(INVALID_PROCESSTRACE_HANDLE)
        self._thread: Optional[threading.Thread] = None
        self._flush_thread: Optional[threading.Thread] = None
        self._stop_ev = threading.Event()
        self._running = False
        self._cb_ref = None
        self._buf_cb_ref = None
        self.stats = {"voice_frames": 0, "truncated_frames": 0, "key_reports": 0, "events": 0}

    def start(self):
        if self._running:
            return
        self._stop_ev.clear()
        self.stop_existing_session()
        time.sleep(0.15)

        buf, _ = _alloc_props(self.session_name)
        rc = advapi32.StartTraceW(ctypes.byref(self._session_handle), self.session_name, buf)
        if rc != ERROR_SUCCESS:
            raise PermissionError(f"StartTraceW failed (err={rc}). Please run as Administrator.")

        rc = advapi32.EnableTraceEx2(
            self._session_handle,
            ctypes.byref(BTHPORT_GUID),
            EVENT_CONTROL_CODE_ENABLE_PROVIDER,
            5,  # TRACE_LEVEL_VERBOSE
            0xFFFFFFFFFFFFFFFF,
            0,
            0,
            None,
        )
        if rc != ERROR_SUCCESS:
            self.stop()
            raise RuntimeError(f"EnableTraceEx2 failed (err={rc})")

        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="BthEtwReader", daemon=True)
        self._thread.start()
        self._flush_thread = threading.Thread(target=self._flush_loop, name="BthEtwFlusher", daemon=True)
        self._flush_thread.start()

    def _flush_loop(self):
        """Actively flush the kernel ETW buffer every 40ms so audio latency is ~40ms instead of 1000ms."""
        buf, props = _alloc_props(self.session_name)
        total_size = len(buf)
        while not self._stop_ev.is_set() and self._running:
            time.sleep(0.04)
            if self._stop_ev.is_set() or not self._session_handle.value:
                break
            try:
                props.Wnode.BufferSize = total_size
                props.LoggerNameOffset = ctypes.sizeof(EVENT_TRACE_PROPERTIES)
                advapi32.ControlTraceW(self._session_handle, None, buf, EVENT_TRACE_CONTROL_FLUSH)
            except Exception:
                pass

    def stop_existing_session(self):
        buf, _ = _alloc_props(self.session_name)
        advapi32.ControlTraceW(0, self.session_name, buf, EVENT_TRACE_CONTROL_STOP)

    def _run_loop(self):
        @EVENT_RECORD_CALLBACK
        def _on_event(rec_ptr):
            if self._stop_ev.is_set():
                return
            rec = rec_ptr.contents
            ulen = rec.UserDataLength
            if ulen < 11 or not rec.UserData:
                return
            self.stats["events"] += 1
            raw = ctypes.string_at(rec.UserData, ulen)

            # Voice 60B frame check
            idx = raw.find(DANGBEI_VOICE_NEEDLE)
            if idx >= 0:
                avail = ulen - (idx + 7)
                if avail >= 60:
                    self.stats["voice_frames"] += 1
                    if self.on_voice_frame:
                        self.on_voice_frame(raw[idx + 7:idx + 67])
                else:
                    self.stats["truncated_frames"] += 1
                    if self.on_truncated and self.stats["truncated_frames"] == 1:
                        self.on_truncated()
                return

            # Keyboard 8B HID report check (handle 0x002F, e.g. F5 = 0x3E, Up/Down/Left/Right/OK)
            kidx = raw.find(DANGBEI_KBD_NEEDLE)
            if kidx >= 0 and ulen >= kidx + 7 + 8:
                self.stats["key_reports"] += 1
                if self.on_key_report:
                    self.on_key_report(raw[kidx + 7:kidx + 15])
                return

            # Consumer Control 6B HID report check (handle 0x003A, e.g. Home/Back/Vol/Power/Side)
            cidx = raw.find(DANGBEI_CC_NEEDLE)
            if cidx >= 0 and ulen >= cidx + 7 + 6:
                self.stats["key_reports"] += 1
                if self.on_consumer_report:
                    self.on_consumer_report(raw[cidx + 7:cidx + 13])
                return

            # Fallback: capture any other short ATT Notify handle (for vendor side buttons)
            midx = raw.find(ATT_NOTIFY_MARKER)
            if midx >= 2 and ulen >= midx + 6:
                l2len = int.from_bytes(raw[midx - 2:midx], "little")
                hnd = int.from_bytes(raw[midx + 3:midx + 5], "little")
                plen = l2len - 3
                if 1 <= plen <= 20 and hnd not in (0x002F, 0x0033, 0x003A) and ulen >= midx + 5 + plen:
                    payload = raw[midx + 5:midx + 5 + plen]
                    if any(payload) and self.on_raw_notify:
                        self.stats["key_reports"] += 1
                        self.on_raw_notify(hnd, payload)

        @BUFFER_CALLBACK
        def _on_buffer(_logfile):
            return 0 if self._stop_ev.is_set() else 1

        self._cb_ref = _on_event
        self._buf_cb_ref = _on_buffer

        logfile = EVENT_TRACE_LOGFILEW()
        logfile.LoggerName = self.session_name
        logfile.ProcessTraceMode = PROCESS_TRACE_MODE_REAL_TIME | PROCESS_TRACE_MODE_EVENT_RECORD
        logfile.EventRecordCallback = self._cb_ref
        logfile.BufferCallback = self._buf_cb_ref

        h = advapi32.OpenTraceW(ctypes.byref(logfile))
        if h == INVALID_PROCESSTRACE_HANDLE:
            self._running = False
            return
        self._trace_handle = ctypes.c_uint64(h)
        arr = (ctypes.c_uint64 * 1)(h)
        advapi32.ProcessTrace(arr, 1, None, None)
        self._running = False

    def stop(self):
        self._stop_ev.set()
        if self._trace_handle.value != INVALID_PROCESSTRACE_HANDLE:
            try:
                advapi32.CloseTrace(self._trace_handle)
            except Exception:
                pass
            self._trace_handle = ctypes.c_uint64(INVALID_PROCESSTRACE_HANDLE)
        self.stop_existing_session()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._running = False
