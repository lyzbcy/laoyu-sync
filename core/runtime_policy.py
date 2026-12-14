"""Desktop preferences. No login writes during startup or polling."""
import ctypes
import os
import platform
import sys
import threading
import time

import activity
import config
import sync_repair

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = 'LaoyuSync'
WINDOWS = platform.system() == 'Windows'


def login_command():
    if not WINDOWS or not getattr(sys, 'frozen', False) or os.environ.get('LAOYU_SYNC_DATA'):
        return ''
    return f'"{sys.executable}" --login'


def login_enabled():
    command = login_command()
    if not command:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
            value, kind = winreg.QueryValueEx(key, VALUE)
            return kind == winreg.REG_SZ and value == command
    except FileNotFoundError:
        return False


def set_login(enabled):
    command = login_command()
    if type(enabled) is not bool or not command:
        raise ValueError('请在 Windows 正式安装的桌面客户端中设置自启动。')
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        try:
            old, kind = winreg.QueryValueEx(key, VALUE)
        except FileNotFoundError:
            old, kind = None, None
        if old is not None and (kind != winreg.REG_SZ or old != command):
            raise ValueError('已有其他路径的启动项，请先在系统中确认。')
        if enabled:
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, command)
        elif old is not None:
            winreg.DeleteValue(key, VALUE)
    return login_enabled()


def sample():
    if WINDOWS:
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        if not ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(x) for x in (idle, kernel, user))):
            raise OSError('CPU sample failed')
        return idle.value, kernel.value + user.value
    return min(100, round(100 * os.getloadavg()[0] / (os.cpu_count() or 1)))


def pressure(previous, current):
    if isinstance(current, int):
        return current
    if not previous or current[1] <= previous[1]:
        return None
    return max(0, min(100, round(100 * (1 - (current[0] - previous[0]) / (current[1] - previous[1])))))


class EngineBudget:
    """Only an engine we created and its future children enter this unnamed job."""
    def __init__(self):
        self.job = None
        self.process = None
        self.limited = False

    def attach(self, process):
        if not WINDOWS:
            return
        k = ctypes.windll.kernel32
        k.CreateJobObjectW.restype = ctypes.c_void_p
        handle = k.CreateJobObjectW(None, None)
        if not handle:
            return
        job = ctypes.c_void_p(handle)
        if not k.AssignProcessToJobObject(job, ctypes.c_void_p(int(process._handle))):
            k.CloseHandle(job)
            return
        if self.job:
            k.CloseHandle(self.job)
        self.job, self.process, self.limited = job, process, False

    def apply(self, high):
        if not self.job or self.process.poll() is not None:
            return False
        if high != self.limited:
            # JobObjectCpuRateControlInformation: ENABLE | HARD_CAP, 35% of host CPU.
            info = (ctypes.c_uint32 * 2)(5, 3500) if high else (ctypes.c_uint32 * 2)(0, 0)
            if ctypes.windll.kernel32.SetInformationJobObject(self.job, 15, ctypes.byref(info), ctypes.sizeof(info)):
                self.limited = high
        return self.limited


budget = EngineBudget()


class Policy:
    def __init__(self):
        self.state = dict(high=False, limited=False, load=None)
        self.previous = None
        self.next_check = 0
        self.failures = 0
        self.stop = threading.Event()

    def tick(self, mgr, now):
        enabled = config.get('optimize')
        current = sample() if enabled else None
        load = pressure(self.previous, current) if enabled else None
        self.previous = current
        high = load is not None and load >= (65 if self.state['high'] else 85)
        limited = budget.apply(high)
        self.state = dict(high=high, limited=limited, load=load)
        if high or not config.get('auto_repair') or now < self.next_check:
            return
        self.next_check = now + 90
        snap = mgr.status()
        failed = any(f.get('pullErrors') or f.get('errors') or f.get('state') == 'error'
                     for f in snap.get('folders', []) if not f.get('paused'))
        if not failed and snap['syncthing']['api_ok']:
            self.failures = 0
            return
        self.failures = min(5, self.failures + 1)
        self.next_check = now + 90 * (2 ** (self.failures - 1))
        if self.stop.is_set() or not config.get('auto_repair'):
            return
        result = sync_repair.run(mgr, repair=True)
        for action in result['actions']:
            activity.user('后台修复：' + action)

    def run(self, mgr):
        self.next_check = time.monotonic() + 90
        while not self.stop.wait(5):
            try:
                self.tick(mgr, time.monotonic())
            except Exception as exc:
                activity.error('runtime policy unavailable: %s', type(exc).__name__)


policy = Policy()
