"""Real executable smoke test with isolated data and engine; verifies visible UI."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

def windows_for(pid, titles=('捞鱼同步小助手', '捞鱼文件夹同步')):
    u = ctypes.windll.user32
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    found = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        owner = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        text = ctypes.create_unicode_buffer(512)
        u.GetWindowTextW(hwnd, text, 512)
        if owner.value == pid and u.IsWindowVisible(hwnd) and text.value in titles:
            found.append(int(hwnd))
        return True
    u.EnumWindows(callback_type(callback), 0)
    return found

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('executable')
    parser.add_argument('--profile', default='verification/native-smoke')
    parser.add_argument('--port', type=int, default=20390)
    parser.add_argument('--gui', type=int, default=20384)
    parser.add_argument('--allow-unconfigured-feedback', action='store_true', help='Explicitly verify packages that retain the existing unconfigured channel state')
    args = parser.parse_args()
    profile = Path(args.profile).resolve()
    profile.mkdir(parents=True, exist_ok=True)
    ack = profile / 'healthy.json'
    if ack.exists():
        ack.unlink()
    env = dict(os.environ, LAOYU_SYNC_DATA=str(profile / 'data'), LAOYU_ST_HOME=str(profile / 'engine'), LAOYU_ST_GUI=f'127.0.0.1:{args.gui}', LAOYU_SYNC_PORT=str(args.port))
    # Hosted Windows runners can take over five seconds on their first WMI query.
    # Warm only the read-only inventory provider before the product's bounded probe.
    warm_started = time.monotonic()
    warm = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
        "$ErrorActionPreference='Stop'; Get-CimInstance Win32_Process -Filter \"Name='syncthing.exe'\" | Measure-Object | Select-Object -ExpandProperty Count"],
        capture_output=True, timeout=30, creationflags=0x08000000)
    if warm.returncode:
        raise RuntimeError('Read-only Windows process inventory is unavailable in this test session')
    warm_seconds = round(time.monotonic() - warm_started, 3)
    child = subprocess.Popen([str(Path(args.executable).resolve()), '--upgrade-ack', str(ack)], env=env)
    result = {'pid': child.pid, 'inventory_warmup_seconds': warm_seconds}
    def pet_children():
        script = f"Get-CimInstance Win32_Process | Where-Object {{ $_.ParentProcessId -eq {child.pid} -and $_.Name -eq 'LaoyuSync.exe' -and $_.CommandLine -match '--pet' }} | Select-Object -ExpandProperty ProcessId | ConvertTo-Json -Compress"
        output = subprocess.check_output(['powershell', '-NoProfile', '-NonInteractive', '-Command', script], text=True, timeout=15).strip()
        data = json.loads(output) if output else []
        return data if isinstance(data, list) else [data]
    try:
        deadline = time.time() + 45
        while time.time() < deadline and not ack.exists() and child.poll() is None:
            time.sleep(.5)
        if not ack.is_file():
            result['health_error'] = 'renderer/engine health ACK missing'
            result['process_exit_code'] = child.poll()
            result['visible_windows'] = windows_for(child.pid)
        assert ack.is_file(), 'renderer/engine health ACK missing'
        result['ack'] = json.loads(ack.read_text(encoding='utf-8'))
        assert result['ack']['renderer_ready'] and result['ack']['engine_ready']
        windows = windows_for(child.pid, titles=('捞鱼文件夹同步',))
        assert windows, 'main application window is not visible'
        result['visible_windows'] = windows
        token = json.loads((profile / 'data/config.json').read_text(encoding='utf-8'))['token']
        def api(path, body=None):
            request = urllib.request.Request(f'http://127.0.0.1:{args.port}' + path,
                data=json.dumps(body).encode() if body is not None else None,
                headers={'X-Token': token, 'Content-Type':'application/json'})
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.load(response)
        result['engine_ready'] = api('/api/status')['syncthing']['api_ok']
        assert result['engine_ready']
        meta = api('/api/meta')
        assert meta['product_name'] == '捞鱼文件夹同步'
        assert meta['product'] == '捞鱼同步小助手', 'legacy identity changed'
        result['product_name'] = meta['product_name']
        result['feedback_url_configured'] = meta['feedback_url_configured']
        if not args.allow_unconfigured_feedback:
            assert result['feedback_url_configured'], 'packaged feedback channel missing'
        api('/api/settings', {'pet_enabled':False})
        assert not pet_children(), 'pet remains after disabling'
        api('/api/settings', {'pet_enabled':True})
        time.sleep(1)
        pet_pids = pet_children()
        assert pet_pids, 'pet missing after enabling'
        result['pet_toggle'] = True
        result['pet_child_pids'] = pet_pids
        result['preferences'] = meta['runtime_settings']
        if not meta['runtime_settings']['minimize_on_close']:
            api('/api/settings', {'minimize_on_close':True})
        user32 = ctypes.windll.user32
        hwnd = wintypes.HWND(windows[0])
        # Alt+F4 sends SC_CLOSE. A bare WM_CLOSE is treated by WinForms as TaskManagerClosing.
        user32.PostMessageW(hwnd, 0x112, 0xF060, 0)
        for _ in range(50):
            if user32.IsIconic(hwnd) or child.poll() is not None:
                break
            time.sleep(.1)
        result['minimized'] = bool(user32.IsIconic(hwnd))
        assert result['minimized'] and api('/api/status')['syncthing']['api_ok']
        api('/api/window/show', {})
        for _ in range(50):
            if not user32.IsIconic(hwnd):
                break
            time.sleep(.1)
        assert user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd)
        result['minimize_and_restore'] = True
        api('/api/settings', {'minimize_on_close': False})
        result['ok'] = True
    finally:
        windows = windows_for(child.pid)
        if windows and 'api' in locals():
            try:
                api('/api/settings', {'minimize_on_close':False})
            except OSError:
                pass
        for hwnd in windows:
            ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), 0x112, 0xF060, 0)
        try:
            child.wait(timeout=20)
            result['clean_exit'] = True
            assert not pet_children(), 'pet remains after main window closes'
            result['pet_clean_exit'] = True
        except subprocess.TimeoutExpired:
            subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'], capture_output=True)
            result['clean_exit'] = False
        (profile / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    assert result.get('clean_exit'), 'window failed to quit cleanly'
    print(json.dumps(result))

if __name__ == '__main__':
    main()
