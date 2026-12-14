"""core/version.py — 版本号与自适应更新检测（用户规范《自适应更新检测》/《skill 静默更新》）

规则（SKILL.md 铁律 1）：每次开发完成必须更新 __version__ 和 CHANGELOG。

检查机制：
- 更新源 config.update_manifest_url 未配置 → 整体静默（enabled=false）。
- 已配置 → 每天首次使用时拉取 manifest：{"version", "notes", "download_url"}。
- 落后远端 → UI 顶部横幅：一键更新（进度 + 国内代理提醒）与失败兜底（重试 / 跳转发布页）。
- 检查失败不打断使用，静默用旧版，下次再试。
"""
import datetime
import json
import re
import platform
import sys
import urllib.request

import activity
import config

__version__ = "0.3.21"

CHANGELOG = [
    {"ver":"0.3.21","date":"2026-12-14","items":["统一 Windows 与 Mac 的反馈渠道", "Windows 自启动与关闭行为设置", "CPU 降载、精灵反馈和自动重试", "适配小屏工作区与高 DPI"]},
    {"ver":"0.3.20","date":"2026-12-14","items":["Windows 自启动与关闭行为设置", "CPU 降载、精灵反馈及后台安全重试", "适配小屏工作区与高 DPI"]},
    {"ver":"0.3.19","date":"2026-11-09","items":["更新清单连接中断后，尝试从 GitHub 官方备用接口读取"]},
    {"ver":"0.3.18","date":"2026-11-09","items":["双击桌面小精灵唤起应用窗口", "小精灵状态缩为人物内的两行标签", "设置新增 AI 助手接入提示词和本机接口说明", "修复 Mac 小精灵人物透明"]},
    {"ver":"0.3.17","date":"2026-11-09","items":["正式发布捞鱼文件夹同步新界面与桌面精灵", "自动修复扫描前重新核对当前错误、项目配置和连接", "更新安装与发布校验"]},
    {"ver":"0.3.16","date":"2026-11-09","items":["新增同步排查与安全修复，显示对端离线、文件占用和引擎原始原因", "重做设置与关于页，排查、连接、桌面与日志分组", "桌面小精灵恢复进度环，补回待机动画与白描边"]},
    {"ver":"0.3.15","date":"2026-11-09","items":["正式中文名改为捞鱼文件夹同步", "同步概览优先展示文件状态、项目与下一步，连接细节收进诊断", "采用定稿 Logo 和三组 49 帧桌面精灵，送达状态核实对端索引", "Windows 安装器新增原创表情和非系统盘快捷选择"]},
    {"ver":"0.3.14","date":"2026-10-19","items":["同步网络新增一键自检：引擎归属、本地代理端口、系统层接管、转发痕迹比对与系统代理五项本地旁证", "自检发现外部引擎时可一键接管：经引擎自身接口优雅退出并由小助手按直连偏好重启，不强杀、不自动触发", "设置页常驻三态状态条，直连应用情况（已应用/重启生效/引擎非小助手启动）一眼可见", "自检结论分级呈现并附处理指引，不宣称已验证直连；最终仍以代理软件连接记录为准"]},
    {"ver":"0.3.13","date":"2026-10-19","items":["补齐正式包反馈渠道与构建校验，新增真实评价直达并保留15天免打扰", "新增 Mac 一键更新、窗口就绪确认与失败回退", "更新下载自动比较可信线路，校验后安装；健康确认后的旧版备份自动按保留期清理", "统一表单样式、开发文档和启动器发行登记"]},
    {"ver":"0.3.12","date":"2026-10-19","items":["新增文件同步优先直连设置，忽略引擎环境变量代理并记住选择", "提供 Windows / Mac 常用代理的同步进程直连规则与 TUN 分流说明", "区分设置已保存、重启待应用与外部引擎，避免将设置误报为已验证直连"]},
    {"ver":"0.3.11","date":"2026-10-19","items":["精灵本机网关请求绕过环境代理并拒绝重定向，外部更新代理保留", "助手连接失败或访问被拒绝时不再误报同步引擎未运行", "Windows 与 Mac 共用修复，不改系统代理、同步配置或设备身份"]},
    {"ver":"0.3.10","date":"2026-10-19","items":["更新成功后收起进度横幅，不再常驻显示手动下载", "保留更新失败提示和进行中进度，完成后停止快速轮询", "Windows 与 Mac 共用界面修复，不改同步配置、设备身份或更新回执"]},
    {"ver":"0.3.9","date":"2026-10-15","items":["Mac 新增桌面小精灵，可在设置或右键菜单开启关闭并记住选择", "修复小精灵启动失败、并发开关和退出时的子进程清理", "Mac 应用版本元数据随版本源同步"]},
    {"ver":"0.3.8","date":"2026-10-15","items":["修复 Windows 一键更新实机 5/5 失败回滚：引擎探测 powershell 子进程约每 2 秒继承安装目录为 CWD 并存活占用，更新 helper 只等旧主进程 PID，备份改名必现 WinError 32（取证 verification/win-037）", "启动即把进程 CWD 迁到数据目录（config.relocate_cwd），探测子进程与更新 helper 显式指定 CWD，不再继承安装目录", "更新 helper 备份改名前最多重试 10 秒，等待旧实例残留子进程退出", "0.3.6 及更早版本自更新仍受影响：升级到 0.3.8 需经发布页或软件中心手动完成一次"]},
    {"ver":"0.3.7","date":"2026-10-15","items":["修复 Mac/Linux 退出不停止自启引擎：SIGTERM/SIGINT 统一转 KeyboardInterrupt 走优雅退出清理（实机验收 MAC-QUIT-1/2）", "覆盖后台启动继承 SIG_IGN 的场景，非主线程调用安全跳过", "修复更新暂存清理在 macOS /var 软链与 Windows 8.3 别名目录下的 CI 可移植性，命令行匹配同时比对解析前后路径", "修复 macOS 上非 UTF-8 进程参数导致引擎误判未知进程而拒绝启动"]},
    {"ver":"0.3.6","date":"2026-10-09","items":["修复旧配置访问凭据不匹配时无法接入运行引擎，按本机凭据与设备证书核实唯一配置", "本机引擎请求直接连接且拒绝重定向，不改认证、密钥或设备身份", "多份配置或证书不匹配时保留原配置并提示原因"]},
    {"ver":"0.3.5","date":"2026-10-09","items":["修复引擎失败或超时后仍显示正在热身，首页与小鱼显示原因并可重试", "内置引擎跟随完整包更新，避免启动前独立查新阻塞与改写安装包", "按当前配置识别同步进程，不再将其他实例误当成当前引擎", "诊断保留启动阶段、关键事件和引擎错误，避免轮询日志挤掉故障证据"]},
    {"ver":"0.3.4","date":"2026-10-02","items":["核对当前版本后归档过时更新失败，不再把历史错误显示为当前故障", "更新暂存目录在确认事务结束且相关进程退出后清理，保留历史凭据和同步身份"]},
    {"ver":"0.3.3","date":"2026-10-01","items":["反馈改为一级入口，支持分类与日志预览，直接发至企业微信", "企业微信确认留言与ZIP日志附件，失败保留内容并可续发", "补齐后台版本检查完成后的界面提醒"]},
    {"ver": "0.3.2", "date": "2026-09-30", "items": ["补齐 SyncTrayzor 等旧配置位置与含空格的运行参数识别", "已有项目、待接收项目和网络就绪使用统一状态，不再催促已有用户新建", "桌面小鱼增加清晰状态卡片、中文详情与直接接入入口"]},
    {"ver": "0.3.1", "date": "2026-09-30", "items": ["Windows 无边框标题栏与更简洁的同步概览", "自动识别现有 Tailscale 网络与在线节点", "沿用原有 Syncthing 项目、设备和自定义配置位置，区分网络与文件同步状态"]},
    {"ver": "0.3.0", "date": "2026-09-30", "items": ["内置同步引擎，Windows 安装与便携包", "首次使用引导、可靠状态、共享设置和暂停", "桌面小鱼统一管理、诊断日志复制", "每日版本检查、校验下载、升级重启与失败恢复"]},
    {
        "ver": "0.2.0",
        "date": "2026-09-07",
        "items": [
            "改名「捞鱼同步小助手」，品牌全面焕新",
            "同步改用『项目』制：本机建项目并共享，另一台电脑直接看到、选个位置就接收",
            "添加设备支持『自动接收 TA 分享的项目』",
            "界面全面翻新：浏览文件夹按钮、进度环动画、空状态小鱼贴纸",
            "失败文件直接列出并附人话说明，不再丢给英文页面",
            "桌面小精灵换新形象：一条会摆尾吐泡的小蓝鱼",
        ],
    },
    {
        "ver": "0.1.0",
        "date": "2026-09-07",
        "items": [
            "首个版本：本地核心服务 + 网页管理界面",
            "添加设备向导：二维码 / 待确认设备一键接受 / 按 ID 添加并共享文件夹",
            "仪表盘实时同步进度、添加同步文件夹、动态事件流",
            "桌面小精灵插件接入管理界面",
        ],
    },
]

MANIFEST_FALLBACK_URL = 'https://api.github.com/repos/lyzbcy/laoyu-sync/contents/version.json?ref=main'


def semver_tuple(v):
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', str(v))
    return tuple(map(int, match.groups())) if match else (0, 0, 0)


def _today():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()


def asset_suffix():
    if sys.platform == 'darwin':
        arch = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x86_64'
        return 'macos-' + arch
    return 'win-x64'


def select_asset(manifest):
    suffix = asset_suffix()
    assets = manifest.get('platforms', {})
    selected = assets.get(suffix)
    if isinstance(selected, dict):
        return selected
    return manifest if suffix == 'win-x64' else {}


def _fetch_manifest(url):
    headers = {"User-Agent": "SyncSprite/" + __version__}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=8) as response:
            raw = response.read()
    except OSError as error:
        activity.dev("update manifest request failed, trying GitHub Contents API: %s", error)
        headers["Accept"] = "application/vnd.github.raw+json"
        request = urllib.request.Request(MANIFEST_FALLBACK_URL, headers=headers)
        with urllib.request.urlopen(request, timeout=8) as response:
            if response.geturl() != MANIFEST_FALLBACK_URL:
                raise ValueError('备用更新源地址发生变化')
            raw = response.read()
    manifest = json.loads(raw.decode("utf-8"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get('version'), str) or not manifest['version']:
        raise ValueError('更新清单缺少版本号')
    return manifest


def check(force=False):
    """返回 update 信息体。每天首次使用检查一次；失败静默。"""
    url = config.get("update_manifest_url")
    if not url:
        return {"enabled": False, "note": "更新源未配置（等 GitHub 仓库建立后在 core/config.json 填 update_manifest_url）"}
    today = _today()
    if not force and config.get("last_update_attempt") == today:
        return _cached()
    config.set('last_update_attempt', today)
    try:
        from updater import trusted_url
        if not trusted_url(url, manifest=True):
            raise ValueError('更新源不在可信仓库范围内')
        manifest = _fetch_manifest(url)
        asset = select_asset(manifest)
        newer = semver_tuple(str(manifest.get('version', ''))) > semver_tuple(__version__)
        if newer and (not asset.get('download_url') or not asset.get('sha256')):
            raise ValueError('新版尚未提供适合本机系统的更新包')
        config.set("last_update_check", today)
        result = {
            "enabled": True,
            "remote_version": str(manifest.get("version", "")),
            "notes": str(manifest.get("notes", "")),
            "download_url": str(asset.get("download_url", "")),
            "has_update": semver_tuple(str(manifest.get("version", ""))) > semver_tuple(__version__),
            "sha256": str(asset.get('sha256', '')),
            "error": "",
        }
        if result["has_update"]:
            activity.user(f"发现新版本 v{result['remote_version']}，可前往“关于”页更新")
        config.set("_update_cache", result)
        return result
    except Exception as exc:
        # 规范要求：更新检查失败静默用旧版，不打断本次使用
        activity.error("update check failed: %s", exc)
        cached = _cached()
        cached['error'] = '检查失败，请检查网络或代理后重试'
        config.set('_update_cache', cached)
        return cached


def _cached():
    cached = config.get("_update_cache") or {}
    return dict(cached, **{
        "enabled": True,
        "remote_version": cached.get("remote_version", ""),
        "notes": cached.get("notes", ""),
        "download_url": cached.get("download_url", ""),
        "has_update": semver_tuple(cached.get('remote_version', '')) > semver_tuple(__version__),
    })


def local_info():
    return {"version": __version__, "changelog": CHANGELOG, "update": _cached()}
