"""core/config.py — 网关自身配置（不含 Syncthing 同步配置，那永远以 Syncthing 为准）"""
import json
import secrets
import threading
import os
import sys
from pathlib import Path

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))
if sys.platform == 'win32':
    _data = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'LaoyuSync'
elif sys.platform == 'darwin':
    _data = Path.home() / 'Library/Application Support/LaoyuSync'
else:
    _data = Path.home() / '.local/share/LaoyuSync'
DATA_DIR = Path(os.environ.get('LAOYU_SYNC_DATA', _data)).resolve()
CONFIG_PATH = DATA_DIR / "config.json"
LOG_DIR = DATA_DIR / "logs"
UI_DIR = ROOT / "ui"
PRODUCT_NAME = "捞鱼文件夹同步"
# 0.3.14 and older use this literal to identify a running local instance.
LEGACY_PRODUCT_NAME = "捞鱼同步小助手"

_DEFAULTS = {
    "token": "",
    "port": 8390,
    "update_manifest_url": "https://raw.githubusercontent.com/lyzbcy/laoyu-sync/main/version.json",
    "feedback_url": "",
    "last_update_check": "",
    "review_dismissed_at": "",
    "last_update_attempt": "",
    "pet_enabled": True,
    "minimize_on_close": True,
    "optimize": True,
    "auto_repair": True,
    "detailed_logging": False,
    "sync_network_mode": "system",
    "launch_count": 0,
    "first_used": "",
}

_lock = threading.Lock()
_cache = None


def load():
    global _cache
    with _lock:
        if _cache is None:
            data = {}
            try:
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except Exception:
                pass
            changed = False
            for k, v in _DEFAULTS.items():
                if k not in data:
                    data[k] = v
                    changed = True
            if not data["token"]:
                data["token"] = secrets.token_urlsafe(24)
                changed = True
            if changed:
                _save(data)
            _cache = data
        return dict(_cache)


def _save(data):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = CONFIG_PATH.with_suffix('.tmp')
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(temporary, CONFIG_PATH)


def save():
    with _lock:
        if _cache is not None:
            _save(_cache)


def get(key):
    value = load().get(key, _DEFAULTS.get(key))
    if key == 'feedback_url' and not value:
        path = Path(os.environ.get('LAOYU_FEEDBACK_CONFIG_PATH', ROOT / 'feedback-channel.json'))
        try:
            return json.loads(path.read_text(encoding='utf-8')).get('webhook', '')
        except (OSError, ValueError):
            return ''
    return value


def set(key, value):
    load()
    with _lock:
        _cache[key] = value
        _save(_cache)


def relocate_cwd():
    """启动即把进程 CWD 迁到数据目录：安装目录作 CWD 时，子进程（引擎探测
    powershell 等）会继承并持续占用该目录，更新器的备份改名随之失败
    （实机 WinError 32，verification/win-037）。失败时保持原目录不阻断启动。"""
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        os.chdir(DATA_DIR)
    except OSError:
        pass
