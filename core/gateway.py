"""core/gateway.py — 本地 HTTP 网关：/api/* + 托管 ui/ 静态文件

仅监听 127.0.0.1；/api/* 需要请求头 X-Token（core/config.json）。
静态页面不带鉴权（无敏感数据），API 全部带。
"""
import io
import hmac
import os
import re
import threading
import time
import json
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import activity
import config
import version
import wizard
import updater
import feedback
import network_check
import sync_network
import sync_repair
from runtime_policy import policy
import stmanager
from wizard import WizardError

MIME = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".png": "image/png",
    ".svg": "image/svg+xml", ".ico": "image/x-icon", ".json": "application/json",
    ".md": "text/plain; charset=utf-8",
}

# pywebview 窗口就绪后由 app.py 置 True，前端据此显示“浏览…”按钮
PICKER_AVAILABLE = False
PET_CALLBACK = None
PET_SUPPORTED = False
WINDOW_CALLBACK = None
WINDOW_ROUTES = ('', '#/dash', '#/folders', '#/devices')


_pet_settings_lock = threading.RLock()


def start_pet_from_settings():
    with _pet_settings_lock:
        if PET_CALLBACK:
            PET_CALLBACK(bool(config.get('pet_enabled')))


def set_pet_enabled(enabled):
    if not isinstance(enabled, bool):
        raise WizardError('小精灵开关必须是开启或关闭')
    with _pet_settings_lock:
        previous = bool(config.get('pet_enabled'))
        if PET_CALLBACK:
            PET_CALLBACK(enabled)
        try:
            config.set('pet_enabled', enabled)
        except Exception:
            # config.set updates its cache before writing; restore both cache and process.
            try:
                config.set('pet_enabled', previous)
            finally:
                if PET_CALLBACK:
                    PET_CALLBACK(previous)
            raise


def make_handler(mgr):
    class Handler(BaseHTTPRequestHandler):
        server_version = "SyncSprite/" + version.__version__

        def log_message(self, fmt, *args):  # 访问日志进开发日志（日志系统规范）
            text = re.sub(r'([?&](?:t|token)=)[^&\s"]+', r'\1[hidden]', fmt % args)
            # Successful polling used to erase all meaningful startup evidence from log tails.
            if re.search(r'"GET /api/(?:status|events|pending|version|update/status)(?:[? ][^"\n]*)? HTTP/1\.[01]" 200', text) and not activity.detailed_enabled():
                return
            # Ordinary failures keep INFO evidence; repetitive success polling is DEBUG-only.
            log = activity.detail if re.search(r'" 200(?: |$)', text) else activity.dev
            log("http %s %s", self.address_string(), text)

        # ---------- 工具

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _err(self, msg, code=400):
            self._json({"ok": False, "error": msg}, code)

        def _authorized(self):
            host = self.headers.get('Host', '')
            origin = self.headers.get('Origin')
            expected = '127.0.0.1:' + str(self.server.server_port)
            return host == expected and (not origin or origin == 'http://' + expected) and hmac.compare_digest(self.headers.get('X-Token', ''), config.get('token'))

        def _body(self):
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length < 0 or length > 65536:
                    raise WizardError('请求内容过大')
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                if not isinstance(body, dict):
                    raise WizardError('请求格式不正确')
                return body
            except (ValueError, UnicodeError):
                raise WizardError('请求不是有效 JSON')

        # ---------- 路由

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = urllib.parse.unquote(parsed.path)
            qs = urllib.parse.parse_qs(parsed.query)
            try:
                if path.startswith("/api/"):
                    # <img>/<a> 标签发不了自定义头，允许 ?token= 兜底
                    qs_token = qs.get("token", [""])[0]
                    if not self._authorized() and not (path == '/api/qr' and self.headers.get('Host') == '127.0.0.1:' + str(self.server.server_port) and hmac.compare_digest(qs_token, config.get('token'))):
                        return self._err("本机令牌校验失败，请从启动器进入管理界面", 401)
                    self.route_api(path, qs)
                else:
                    self.serve_static(path)
            except BrokenPipeError:
                pass
            except (WizardError, ValueError) as exc:
                self._err(str(exc))
            except Exception as exc:
                activity.error("GET %s failed: %s", path, exc)
                self._err(f"服务内部错误：{exc}", 500)

        def do_POST(self):
            if urllib.parse.urlparse(self.path).path in ('/api/feedback', '/api/sync-repair', '/api/window/show'):
                return self._post()
            # Serialize configuration mutations; Syncthing remains the source of truth.
            with wizard.MUTATION_LOCK:
                self._post()

        def _post(self):
            path = urllib.parse.urlparse(self.path).path
            try:
                if not self._authorized():
                    return self._err("本机令牌校验失败，请从启动器进入管理界面", 401)
                body = self._body()
                if path == '/api/window/show':
                    route = body.get('route', '')
                    if route not in WINDOW_ROUTES:
                        return self._err('未知的应用页面')
                    callback = WINDOW_CALLBACK
                    if callback is None:
                        return self._err('桌面窗口尚未就绪', 409)
                    callback(route)
                    return self._json({'ok': True})
                if path == '/api/folder/update':
                    return self._json(wizard.update_folder_flow(mgr, body.get('folder_id'), body.get('devices'), body.get('paused')))
                if path == '/api/sync-repair':
                    return self._json(sync_repair.run(mgr, repair=True))
                if path == '/api/engine/start':
                    threading.Thread(target=mgr.ensure_running, daemon=True).start()
                    return self._json({'ok': True})
                if path == '/api/engine/takeover':
                    # 用户明确确认后才走这里：优雅退出外部引擎，再由小助手
                    # 启动自己的引擎（应用当前同步网络偏好）。绝不自动触发。
                    external_running = stmanager.process_running()
                    if external_running:
                        stopped, reason = stmanager.shutdown_external()
                        if not stopped:
                            return self._err(reason, 409)
                    threading.Thread(target=mgr.ensure_running, daemon=True).start()
                    return self._json({'ok': True, 'stopped_external': external_running})
                if path == '/api/update/start':
                    return self._json(updater.start())
                if path == '/api/settings':
                    if 'detailed_logging' in body:
                        activity.set_detailed(body['detailed_logging'])
                    if 'sync_network_mode' in body:
                        sync_network.set_mode(body['sync_network_mode'])
                    for key in ('optimize', 'auto_repair', 'minimize_on_close'):
                        if key in body:
                            if type(body[key]) is not bool:
                                raise ValueError('设置值必须为开关')
                            config.set(key, body[key])
                    if 'pet_enabled' in body:
                        set_pet_enabled(body['pet_enabled'])
                    if body.get('dismiss_review'):
                        config.set('review_dismissed_at', time.time())
                    return self._json({'ok': True, 'sync_network': stmanager.network_preference()})
                if path == "/api/device/add":
                    result = wizard.add_device_flow(
                        mgr, body.get("device_id", ""), body.get("name", ""),
                        body.get("folders", []),
                        auto_accept=bool(body.get("auto_accept")))
                    return self._json(result)
                if path == "/api/device/remove":
                    return self._json(wizard.remove_device_flow(mgr, body.get("device_id", "")))
                if path == "/api/device/autoaccept":
                    return self._json(wizard.set_auto_accept_flow(
                        mgr, body.get("device_id", ""), bool(body.get("enabled"))))
                if path == "/api/folder/add":
                    return self._json(wizard.add_folder_flow(
                        mgr, body.get("path", ""), body.get("label", ""),
                        share_with=body.get("share_with") or []))
                if path == "/api/folder/accept":
                    return self._json(wizard.accept_folder_flow(
                        mgr, body.get("folder_id", ""), body.get("label", ""),
                        body.get("path", ""), body.get("device_id", ""),
                        auto_accept=bool(body.get("auto_accept"))))
                if path == "/api/folder/remove":
                    return self._json(wizard.remove_folder_flow(mgr, body.get("folder_id", "")))
                if path == "/api/version/check":
                    return self._json({"ok": True, "update": version.check(force=True)})
                if path == "/api/feedback":
                    return self.route_feedback(body)
                return self._err("未知接口", 404)
            except (WizardError, ValueError) as exc:
                self._err(str(exc))
            except Exception as exc:
                activity.error("POST %s failed: %s", path, exc)
                self._err(f"服务内部错误：{exc}", 500)

        # ---------- API 实现

        def route_api(self, path, qs):
            if path == '/api/sync-diagnose':
                return self._json(sync_repair.run(mgr))
            if path == '/api/network-rules':
                return self._json(sync_network.bypass_rules(qs.get('format', ['clash'])[0]))
            if path == '/api/network-preference':
                return self._json(stmanager.network_preference())
            if path == '/api/network-check':
                # 快照类检测要跑系统命令（秒级），只按需触发，不进轮询接口。
                return self._json(network_check.run())
            if path == '/api/update/status':
                return self._json(updater.status())
            if path == '/api/diagnostics':
                return self._json({'text': feedback.diagnostics(mgr.client.key, mgr.startup_status())})
            if path == "/api/status":
                return self._json(dict(mgr.status(), runtime=policy.state))
            if path == "/api/events":
                last = int(qs.get("since", ["0"])[0])
                events = activity.since(last)
                return self._json({"events": events, "last": events[-1]["id"] if events else last})
            if path == "/api/mydevice":
                return self._json(mgr.my_device())
            if path == "/api/pending":
                return self._json({"devices": mgr.pending_devices(),
                                   "folders": mgr.pending_folders()})
            if path == "/api/folders":
                return self._json({"folders": mgr.list_folders()})
            if path == "/api/folder-errors":
                return self._json({"folders": mgr.folder_errors()})
            if path == "/api/version":
                return self._json(version.local_info())
            if path == "/api/meta":
                return self._json({
                    "product": config.LEGACY_PRODUCT_NAME,
                    "product_name": config.PRODUCT_NAME,
                    "has_window_picker": PICKER_AVAILABLE,
                    "feedback_url_configured": bool(config.get("feedback_url")),
                    "pet_enabled": bool(config.get('pet_enabled')),
                    "detailed_logging": activity.detailed_enabled(),
                    "pet_supported": PET_SUPPORTED,
                    "runtime_settings": {k: config.get(k) for k in ('optimize', 'auto_repair', 'minimize_on_close')},
                    "sync_network": stmanager.network_preference(),
                    "platform": __import__('platform').system(),
                    "engine_url": mgr.client.base,
                    "review_due": config.get('launch_count') >= 5 and time.time() - float(config.get('first_used') or time.time()) > 7 * 86400 and time.time() - float(config.get('review_dismissed_at') or 0) > 15 * 86400,
                })
            if path == "/api/qr":
                text = qs.get("text", [""])[0]
                if not text:
                    return self._err("缺少 text 参数")
                return self.serve_qr(text)
            return self._err("未知接口", 404)

        def route_feedback(self, body):
            result = feedback.submit(body, mgr.client.key, mgr.startup_status())
            activity.user('反馈接收方已确认送达')
            return self._json(result)

        # ---------- 静态与二维码

        def serve_qr(self, text):
            import qrcode
            import qrcode.image.svg
            img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage,
                              box_size=12, border=2)
            buf = io.BytesIO()
            img.save(buf)
            body = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def serve_static(self, path):
            if path in ("/", ""):
                path = "/index.html"
            rel = path.lstrip("/")
            target = (config.UI_DIR / rel).resolve()
            if not target.is_relative_to(config.UI_DIR.resolve()) or not target.is_file():
                return self._err("页面不存在", 404)
            body = target.read_bytes()
            ext = target.suffix.lower()
            self.send_response(200)
            self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

    return Handler


def start(mgr, port):
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(mgr))
    thread = __import__("threading").Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
