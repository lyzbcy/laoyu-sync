"""core/app.py — 同步精灵入口

启动顺序：单实例检查 → 起 HTTP 网关 → 后台确保 Syncthing 就绪 → 后台版本检查 →
打开窗口（pywebview，缺依赖则回退默认浏览器）。

用法：
  python core/app.py            正常启动（pythonw 下无黑框）
  python core/app.py --console  调试：日志同时打到控制台
"""
import argparse
import logging
import os
import platform
import subprocess
import sys
import threading
import time
import webbrowser
import json
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import activity  # noqa: E402
import config  # noqa: E402
import gateway  # noqa: E402
import version  # noqa: E402
import updater
import runtime_policy
import workarea
from exit_signals import install_exit_signals  # noqa: E402
from stmanager import STManager, stop_owned  # noqa: E402


def background_init(mgr):
    """网关先起、页面先亮，耗时的引擎拉起与更新检查放后台（日志系统规范：让用户立刻看到界面与状态提示）。"""
    threading.Thread(target=mgr.ensure_running, daemon=True).start()
    threading.Thread(target=version.check, daemon=True).start()
    from update_cleanup import cleanup_finished
    def cleanup_worker():
        while True:
            cleanup_finished()
            time.sleep(120)
    threading.Thread(target=cleanup_worker, daemon=True).start()


class Bridge:
    """暴露给页面 JS 的本地能力（pywebview 才有；浏览器打开时自动降级）。"""

    def __init__(self, mgr, ack=None):
        self.mgr = mgr
        self.ack = ack
        self._exiting = threading.Event()

    def _quit(self):
        import webview
        self._exiting.set()
        webview.windows[0].destroy()

    def login_status(self):
        return dict(available=bool(runtime_policy.login_command()), enabled=runtime_policy.login_enabled())

    def set_login(self, enabled):
        return runtime_policy.set_login(enabled)

    def confirm_ready(self):
        """Only the successfully booted renderer can confirm a healthy upgrade."""
        if not self.ack:
            return True
        if not self.mgr.client.api_ok():
            return False
        import webview
        if platform.system() == 'Windows' and not webview.windows[0].native.Visible:
            return False
        if platform.system() == 'Darwin' and not webview.windows[0].native.isVisible():
            return False
        Path(self.ack).write_text(json.dumps({'version': version.__version__, 'engine_ready': True, 'renderer_ready': True}), encoding='utf-8')
        return True

    def choose_folder(self):
        import webview
        result = webview.windows[0].create_file_dialog(webview.FOLDER_DIALOG)
        if isinstance(result, (list, tuple)) and result:
            return str(result[0])
        return ""

    def window_action(self, action):
        import webview
        window = webview.windows[0]
        if action == 'minimize':
            window.minimize()
        elif action == 'maximize':
            if window.native.WindowState.ToString() == 'Maximized':
                window.restore()
            else:
                window.maximize()
        elif action == 'close' and platform.system() == 'Windows' and config.get('minimize_on_close'):
            window.minimize()
        elif action in ('close', 'quit'):
            # Return the JS bridge result before destroying WKWebView. Otherwise
            # pywebview's result callback can wait forever on a closed renderer,
            # leaving a non-daemon bridge thread alive after the window closes.
            closer = threading.Timer(.2, self._quit)
            closer.daemon = True
            closer.start()
        else:
            raise ValueError('未知窗口操作')

    def desktop_info(self):
        return {'frameless': platform.system() == 'Windows'}

    def open_external(self, url):
        """pywebview 里 window.open 打不开系统浏览器，用系统方式开外链。"""
        parsed = urllib.parse.urlsplit(str(url))
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('只能打开有效的网页链接')
        if platform.system() == "Windows":
            os.startfile(url)  # noqa: S606
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", url])
        else:
            subprocess.Popen(["xdg-open", url])
        return ""


def configure_native_session():
    if platform.system() != 'Darwin':
        return
    try:
        from Foundation import NSUserDefaults
    except ImportError:
        return  # Source/headless use does not require the Cocoa GUI dependency.
    # The optional pet is intentionally terminated on close. Its shared bundle
    # identity must not ask the next process to restore stale native windows.
    NSUserDefaults.standardUserDefaults().registerDefaults_({
        'ApplePersistenceIgnoreState': True,
        'NSQuitAlwaysKeepsWindows': False,
    })


def show_desktop_window(window, route):
    system = platform.system()
    if system == 'Darwin' or (system == 'Windows'
                              and window.native.WindowState.ToString() == 'Minimized'):
        window.restore()
    window.show()
    if route:
        window.run_js('location.hash = ' + json.dumps(route))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--console", action="store_true", help="日志同时输出到控制台")
    parser.add_argument('--headless', action='store_true')
    parser.add_argument('--pet', action='store_true')
    parser.add_argument('--login', action='store_true')
    parser.add_argument('--apply-update')
    parser.add_argument('--upgrade-ack')
    args = parser.parse_args()
    configure_native_session()
    if args.apply_update:
        updater.apply_update(args.apply_update)
        return
    # 安装目录不能作为长期 CWD：探测子进程会继承并占住目录，阻断更新改名
    config.relocate_cwd()
    if args.pet:
        from pet import run
        run()
        return
    if args.console:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # SIGTERM/SIGINT 统一转 KeyboardInterrupt，保证退出清理（server.shutdown+stop_owned）执行
    install_exit_signals()

    cfg = config.load()
    if platform.system() == 'Windows':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('studio.laoyu.sync')
    port = int(os.environ.get('LAOYU_SYNC_PORT', cfg['port']))
    url = f"http://127.0.0.1:{port}/?t={cfg['token']}"

    mgr = STManager()
    try:
        server = gateway.start(mgr, port)
    except OSError:
        try:
            req = urllib.request.Request(f'http://127.0.0.1:{port}/api/meta', headers={'X-Token': cfg['token']})
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *args):
                    return None
            local = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
            with local.open(req, timeout=2) as resp:
                existing = json.load(resp)
            if existing.get('product') != config.LEGACY_PRODUCT_NAME:
                raise RuntimeError('端口被其他软件占用')
            if not args.headless and not args.login:
                # Reopen the existing desktop window even after close-to-taskbar.
                try:
                    show = urllib.request.Request(f'http://127.0.0.1:{port}/api/window/show',
                        data=b'{}', headers={'X-Token': cfg['token'], 'Content-Type': 'application/json'})
                    with local.open(show, timeout=3) as response:
                        response.read()
                except OSError:
                    webbrowser.open(url)
            return
        except Exception as exc:
            activity.error('cannot start gateway: %s', exc)
            if platform.system() == 'Windows' and not args.headless:
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, '本机端口被占用，请关闭已有程序或更改配置端口。', '捞鱼文件夹同步', 0x10)
            raise RuntimeError('本机服务端口被占用') from exc
    activity.dev("gateway serving on loopback port %s", port)
    config.set('launch_count', int(config.get('launch_count') or 0) + 1)
    if not config.get('first_used'):
        config.set('first_used', time.time())
    background_init(mgr)

    from pet_control import PetController
    pet_controller = PetController(port, headless=args.headless)
    gateway.PET_CALLBACK = pet_controller.set_enabled
    gateway.PET_SUPPORTED = pet_controller.supported
    cleanup_lock = threading.Lock()
    cleaned_up = False
    def cleanup():
        nonlocal cleaned_up
        with cleanup_lock:
            if cleaned_up:
                return
            runtime_policy.policy.stop.set()
            gateway.WINDOW_CALLBACK = None
            pet_controller.close()
            server.shutdown()
            stop_owned()
            activity.flush()
            cleaned_up = True
    if args.headless:
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            cleanup()
        return

    try:
        import webview
        gateway.PICKER_AVAILABLE = True
    except ImportError:
        activity.user("未安装 pywebview，改用默认浏览器打开管理界面")
        webbrowser.open(url)
        try:
            try:
                gateway.start_pet_from_settings()
            except Exception as error:
                activity.error('desktop pet startup failed: %s', error)
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
        finally:
            cleanup()
        return

    bridge = Bridge(mgr, args.upgrade_ack)
    window = webview.create_window(
        config.PRODUCT_NAME, url, **workarea.initial(),
        background_color="#EEF2E9", js_api=bridge,
        frameless=platform.system() == 'Windows', easy_drag=False,
    )
    if platform.system() == 'Darwin':
        def style_native_titlebar():
            from AppKit import NSColor
            window.native.setTitlebarAppearsTransparent_(True)
            window.native.setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(.933, .949, .914, 1))
        window.events.before_show += style_native_titlebar
    activity.user(config.PRODUCT_NAME + "已启动")
    def loaded():
        with cleanup_lock:
            if cleaned_up:
                return
            gateway.WINDOW_CALLBACK = lambda route: show_desktop_window(window, route)
        def start_pet():
            try:
                gateway.start_pet_from_settings()
            except Exception as error:
                activity.error('desktop pet startup failed: %s', error)
        threading.Thread(target=start_pet, daemon=True).start()
    window.events.loaded += loaded
    # Cocoa Cmd-Q can terminate without returning from webview.start().
    if platform.system() == "Windows":
        def bind_native():
            try:
                workarea.bind_windows(window, bridge._exiting, lambda: config.get('minimize_on_close'), args.login)
                activity.dev('window policy active')
            except Exception as error:
                activity.error('window policy unavailable: %s', str(error)[:180])
        window.events.shown += bind_native
    else:
        window.events.closing += cleanup
    updater.EXIT_CALLBACK = bridge._quit
    threading.Thread(target=runtime_policy.policy.run, args=(mgr,), daemon=True).start()
    try:
        webview.start()
    finally:
        cleanup()


if __name__ == "__main__":
    main()
