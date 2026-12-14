"""Monitor-relative geometry in native coordinates (negative origins supported)."""
import ctypes
import platform
from ctypes import wintypes


def fit(area, size, point=None):
    left, top, right, bottom = area
    w = min(size[0], max(1, right-left))
    h = min(size[1], max(1, bottom-top))
    x, y = point or ((left+right-w)//2, (top+bottom-h)//2)
    return max(left, min(x, right-w)), max(top, min(y, bottom-h)), w, h


def windows_area(x, y):
    class Monitor(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('monitor', wintypes.RECT),
                    ('work', wintypes.RECT), ('flags', wintypes.DWORD)]
    api = ctypes.windll.user32
    api.MonitorFromPoint.restype = ctypes.c_void_p
    handle = api.MonitorFromPoint(wintypes.POINT(x, y), 2)
    info = Monitor()
    info.cbSize = ctypes.sizeof(info)
    if not api.GetMonitorInfoW(ctypes.c_void_p(handle), ctypes.byref(info)):
        raise OSError('monitor unavailable')
    r = info.work
    return r.left, r.top, r.right, r.bottom


def area_at(x, y, fallback):
    try:
        if platform.system() == 'Windows':
            return windows_area(x, y)
        if platform.system() == 'Darwin':
            from AppKit import NSScreen
            screens = NSScreen.screens()
            height = screens[0].frame().size.height
            def rect(s):
                r = s.visibleFrame()
                return tuple(map(int, (r.origin.x, height-r.origin.y-r.size.height,
                                       r.origin.x+r.size.width, height-r.origin.y)))
            return next((a for a in map(rect, screens) if a[0]<=x<a[2] and a[1]<=y<a[3]),
                        rect(NSScreen.mainScreen()))
    except (OSError, ImportError, AttributeError, IndexError):
        pass
    return fallback


def initial():
    # pywebview converts logical sizes to WinForms physical pixels once.
    area = area_at(0, 0, (0, 0, 1180, 780))
    scale = 1
    if platform.system() == 'Windows':
        try:
            scale = max(1, ctypes.windll.user32.GetDpiForSystem()/96)
        except AttributeError:
            pass
    w, h = int((area[2]-area[0])/scale), int((area[3]-area[1])/scale)
    return dict(width=min(1180, w), height=min(780, h),
                min_size=(min(460, w), min(300, h)))


def bind_windows(window, exiting, minimize_on_close, login):
    from System import Action
    from System.Drawing import Size
    from System.Windows.Forms import FormWindowState, CloseReason, Screen, Timer
    form = window.native

    def install():
        timer = Timer()
        timer.Interval = 220
        def clamp(*_):
            timer.Stop()
            if form.IsDisposed or form.WindowState != FormWindowState.Normal:
                return
            r = Screen.FromControl(form).WorkingArea
            dpi = getattr(form, 'DeviceDpi', 96)/96
            form.MinimumSize = Size(min(r.Width, int(460*dpi)), min(r.Height, int(300*dpi)))
            current = form.Left, form.Top, form.Width, form.Height
            target = fit((r.Left, r.Top, r.Right, r.Bottom), current[2:], current[:2])
            if current != target:
                form.SetBounds(*target)
        def schedule(*_):
            timer.Stop()
            timer.Start()
        def close(sender, args):
            if (args.CloseReason == CloseReason.UserClosing and not exiting.is_set()
                    and minimize_on_close()):
                args.Cancel = True
                form.WindowState = FormWindowState.Minimized
        form.FormClosing += close
        form.LocationChanged += schedule
        form.Resize += schedule
        if hasattr(form, 'DpiChanged'):
            form.DpiChanged += schedule
        # WM_DISPLAYCHANGE/WM_SETTINGCHANGE may not move a previously visible window.
        from Microsoft.Win32 import SystemEvents
        def changed(*_):
            if not form.IsDisposed and form.IsHandleCreated:
                form.BeginInvoke(Action(schedule))
        SystemEvents.DisplaySettingsChanged += changed
        SystemEvents.UserPreferenceChanged += changed
        def release(*_):
            SystemEvents.DisplaySettingsChanged -= changed
            SystemEvents.UserPreferenceChanged -= changed
            timer.Dispose()
        form.FormClosed += release
        timer.Tick += clamp
        clamp()
        if login:
            form.WindowState = FormWindowState.Minimized
    form.Invoke(Action(install))
