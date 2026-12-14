/* 捞鱼文件夹同步前端逻辑（原生 JS，无构建链） */
"use strict";

const $ = (id) => document.getElementById(id);

let TOKEN = "";
try { TOKEN = sessionStorage.getItem("t") || ""; } catch (e) { /* 内嵌浏览器可能禁用存储 */ }
TOKEN = new URLSearchParams(location.search).get("t") || TOKEN;
if (TOKEN) history.replaceState(null, "", location.pathname + location.hash);
try { if (TOKEN) sessionStorage.setItem("t", TOKEN); } catch (e) { /* ignore */ }

if (!TOKEN) {
  document.getElementById("noauth").classList.remove("hidden");
} else {
  document.getElementById("app").classList.remove("hidden");
}

/* ---------------- 基础工具 ---------------- */

async function api(method, path, body) {
  const resp = await fetch(path, {
    method,
    headers: { "X-Token": TOKEN, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = {};
  try { data = await resp.json(); } catch (e) { /* 空响应 */ }
  if (!resp.ok || data.ok === false) throw new Error(data.error || `请求失败（${resp.status}）`);
  return data;
}

function friendly(e) {
  const msg = String(e && e.message || e);
  if (msg.includes("401")) return "本机令牌不对，请关掉窗口，从启动器重新打开";
  if (/\b5\d\d\b|Failed to fetch|NetworkError/i.test(msg)) return "暂时未能完成操作，请稍后重试；可点击侧栏「遇到问题反馈」查看诊断";
  return msg;
}

function fmtBytes(n) {
  n = Number(n) || 0;
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return (i === 0 ? n.toFixed(0) : n.toFixed(1)) + units[i];
}

function fmtSpeed(bps) {
  return bps >= 1 ? fmtBytes(bps) + "/s" : "";
}

function fmtPct(p) {
  return p >= 99.995 ? "100%" : (p >= 99.9 || p < 1 ? p.toFixed(2) : p.toFixed(1)) + "%";
}

function fmtUptime(s) {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${h}小时${m}分` : `${m}分钟`;
}

function ts(t) {
  const d = new Date(t * 1000);
  const pad = (x) => String(x).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function toast(msg, ms = 2800) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._job);
  el._job = setTimeout(() => el.classList.add("hidden"), ms);
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (e) {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  }
}

/* 提交期间禁用按钮，防手抖双击重复提交 */
async function withLoading(btn, fn, loadingText) {
  if (btn.disabled) return;
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = loadingText || "处理中…";
  try {
    return await fn();
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
}

/* pywebview 里 window.open/confirm 都不可用，统一走桥或降级 */
function openExternal(url) {
  try {
    if (window.pywebview && window.pywebview.api && window.pywebview.api.open_external) {
      window.pywebview.api.open_external(url);
      return;
    }
  } catch (e) { /* 降级 */ }
  window.open(url, "_blank");
}

function hasPicker() {
  return !!(window.pywebview && window.pywebview.api && window.pywebview.api.choose_folder);
}

async function chooseFolder(input) {
  if (!hasPicker()) return;
  try {
    const p = await window.pywebview.api.choose_folder();
    if (p) input.value = p;
  } catch (e) { /* 用户取消 */ }
}

/* 通用确认弹窗（代替 window.confirm），resolve(true/false) */
function confirmBox(title, html, okText) {
  return new Promise((resolve) => {
    $("modalTitle").textContent = title;
    $("modalBody").innerHTML = html;
    const ok = $("modalOk"), cancel = $("modalCancel"), close = $("modalClose");
    ok.textContent = okText || "确定";
    ok.classList.remove("hidden");
    cancel.classList.remove("hidden");
    $("modal").classList.remove("hidden");
    const done = (val) => {
      $("modal").classList.add("hidden");
      ok.classList.add("hidden");
      cancel.classList.add("hidden");
      ok.onclick = cancel.onclick = close.onclick = $("modal").onclick = null;
      document.removeEventListener("keydown", onKey);
      resolve(val);
    };
    const onKey = (e) => { if (e.key === "Escape") done(false); };
    document.addEventListener("keydown", onKey);
    ok.onclick = () => done(true);
    cancel.onclick = () => done(false);
    close.onclick = () => done(false);
  });
}

function infoModal(title, html, onClose) {
  $("modalTitle").textContent = title;
  $("modalBody").innerHTML = html;
  $("modalOk").classList.add("hidden");
  $("modalCancel").classList.add("hidden");
  $("modal").classList.remove("hidden");
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    $("modal").classList.add("hidden");
    document.removeEventListener("keydown", escOnce);
    if (onClose) onClose();
  };
  $("modalClose").onclick = close;
  $("modal").onclick = (e) => { if (e.target === $("modal")) close(); };
  const escOnce = (e) => {
    if (e.key === "Escape") {
      close();
    }
  };
  document.addEventListener("keydown", escOnce);
}

/* ---------------- 路由 ---------------- */

const PAGES = ["dash", "devices", "folders", "events", "feedback", "about"];
function route() {
  const name = (location.hash.replace(/^#\//, "") || "dash").split("?")[0];
  const page = PAGES.includes(name) ? name : "dash";
  PAGES.forEach((p) => $("page-" + p).classList.toggle("hidden", p !== page));
  document.querySelectorAll("nav a").forEach((a) => {
    const active = a.dataset.page === page;
    a.classList.toggle("active", active);
    if (active) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  if (page === "devices") refreshDevicesPage();
  if (page === "folders") refreshFoldersPage();
}
window.addEventListener("hashchange", route);

/* 关于页等外链统一走系统浏览器 */
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-external]");
  if (a) { e.preventDefault(); openExternal(a.dataset.external); }
});

/* ---------------- 状态轮询 ---------------- */

let LAST_EVENT = 0;
let LAST_STATUS = null;
let HAS_PICKER = false;
let FAILS = 0;
let STATUS_TIMER, PENDING_TIMER;
let SHARES_KEY = "", DEVICES_KEY = "", PENDING_KEY = "";
let DESKTOP_READY = false;

async function pollStatus() {
  try {
    LAST_STATUS = await api("GET", "/api/status");
    FAILS = 0;
    const rt = LAST_STATUS.runtime;
    $('loadHint').textContent = rt?.limited ? '已限制自管引擎 CPU 至 35%，等待负载恢复'
      : rt?.high ? '负载较高，已降低轮询频率并暂缓后台修复'
      : '负载高时降低轮询频率，暂缓后台修复。';
    renderCapsule();
    renderConnections();
    renderPendingAlert();
    if (!$("page-dash").classList.contains("hidden")) { renderDash(); renderDashErrors(); }
    if (!$("page-devices").classList.contains("hidden")) { renderDeviceList(); renderShareFolders(); }
    if (!$("page-folders").classList.contains("hidden")) { renderFolderList(); renderNewProjectDevices(); }
    if (LAST_STATUS.syncthing.api_ok && !DESKTOP_READY && window.pywebview?.api?.confirm_ready) {
      DESKTOP_READY = await window.pywebview.api.confirm_ready();
    }
  } catch (e) {
    if (++FAILS >= 3) {
      $("statusText").textContent = friendly(e);
      $("statusCapsule").querySelector(".dot").className = "dot red";
    }
  }
  clearTimeout(STATUS_TIMER);
  STATUS_TIMER = setTimeout(pollStatus, LAST_STATUS?.runtime?.high ? 8000 : 2000);
}

async function pollEvents() {
  try {
    const data = await api("GET", "/api/events?since=" + LAST_EVENT);
    if (data.events.length) {
      LAST_EVENT = data.last;
      renderEvents(data.events);
    }
  } catch (e) { /* 忽略，下一轮再试 */ }
  setTimeout(pollEvents, 3000);
}

async function pollPending() {
  try {
    const data = await api("GET", "/api/pending");
    PENDING_DEVICES = data.devices || [];
    PENDING_FOLDERS = data.folders || [];
    $("dot-devices").classList.toggle("hidden", !PENDING_DEVICES.length);
    $("dot-folders").classList.toggle("hidden", !PENDING_FOLDERS.length);
    renderPendingDevices();
    const key = JSON.stringify(PENDING_FOLDERS);
    if (key !== PENDING_KEY) { PENDING_KEY = key; renderPendingProjects(); }
  } catch (e) { /* 忽略 */ }
  clearTimeout(PENDING_TIMER);
  PENDING_TIMER = setTimeout(pollPending, 3000);
}

/* ---------------- 顶部状态胶囊 ---------------- */

function stateOf(s) {
  if (!s.syncthing.api_ok) {
    const startup = s.syncthing.startup || {};
    if (startup.phase === 'failed' || startup.elapsed_seconds >= 50)
      return { key: 'red', text: '同步引擎未就绪，请查看原因并重试', color: 'var(--red)' };
    return { key: 'grey', text: `正在启动同步引擎${startup.elapsed_seconds ? ` · 已等待 ${startup.elapsed_seconds} 秒` : ''}`, color: 'var(--grey)' };
  }
  const fs = s.folders || [];
  if (!fs.length) return {key: "teal", text: s.setup?.title || "正在识别同步项目", color: "var(--teal)"};
  if (fs.some(f => f.state === "unavailable")) return {key: "red", text: "部分项目状态暂时无法读取", color: "var(--red)"};
  if (fs.some(f => f.paused)) return {key: "orange", text: "有项目已暂停", color: "var(--orange)"};
  const badFolders = fs.filter((f) => f.state === "error");
  if (fs.some((f) => f.pullErrors > 0))
    return { key: "red", text: `有 ${fs.reduce((a, f) => a + f.pullErrors, 0)} 个文件没同步成功`, color: "var(--red)" };
  if (badFolders.length)
    return { key: "red", text: `「${badFolders[0].label}」项目出错了`, color: "var(--red)" };
  if (fs.some((f) => f.state === "syncing" || f.state === "sync-preparing"))
    return { key: "blue", text: "正在同步 " + fmtPct(s.total.pct), color: "var(--blue)" };
  if (fs.some((f) => f.state === "scanning"))
    return { key: "teal", text: "正在检查文件变化", color: "var(--teal)" };
  if ((s.total.needItems ?? s.total.needFiles) > 0)
    return { key: "orange", text: `${s.total.needItems ?? s.total.needFiles} 项排队同步中`, color: "var(--orange)" };
  if (!s.total.complete) return {key: "orange", text: "正在确认项目状态", color: "var(--orange)"};
  return { key: "green", text: "本机文件已同步 " + fmtPct(s.total.pct), color: "var(--green)" };
}

function renderCapsule() {
  const s = LAST_STATUS;
  const st = stateOf(s);
  $("statusCapsule").querySelector(".dot").className = "dot " + st.key;
  $("statusText").textContent = st.text;
  const speed = fmtSpeed(s.total.speed);
  $("speedInfo").textContent = speed ? `↑↓ ${speed}` : "";
}

function renderConnections() {
  const s = LAST_STATUS, n = s.network || {state: 'checking', peers: []};
  renderSyncNetwork(s.sync_network);
  const titles = {connected: 'Tailscale 已连接', not_installed: '使用现有网络同步',
    needs_login: 'Tailscale 等待登录', needs_auth: 'Tailscale 等待授权', stopped: 'Tailscale 已暂停',
    starting: 'Tailscale 正在连接', unavailable: 'Tailscale 状态暂时无法读取', checking: '正在识别已有连接'};
  $("networkTitle").textContent = titles[n.state] || titles.unavailable;
  const online = (n.peers || []).filter(p => p.online).length;
  $("networkDetail").textContent = n.connected
    ? `已沿用你的连接 · ${online} 台 Tailscale 设备在线 · 无需重新登录或组网`
    : (n.note || '正在识别本机网络');
  $("networkBadge").textContent = n.connected ? '网络就绪' : n.state === 'checking' ? '检测中' : '网络状态';
  $("connectionCard").classList.toggle('connected', n.connected === true);
  const adopted = s.syncthing.api_ok && s.syncthing.source === 'existing';
  $("onboardingTitle").textContent = s.setup?.title || '正在识别同步项目';
  $("onboardingSteps").textContent = s.setup?.detail || '正在读取本机的同步配置，请稍候';
  $("engineAdoption").textContent = adopted
    ? `已接入原有 Syncthing · 沿用 ${s.folders.length} 个项目和 ${s.devices.filter(d => !d.self).length} 台同步设备，不用重新配对`
    : (s.setup?.detail || '正在读取同步配置');
  $("configLocation").textContent = s.discovery?.home || '正在检测';
  const box = $("tailscalePeers");
  box.classList.toggle('hidden', !n.connected);
  if (n.connected) box.innerHTML = `<h3>已识别你的 Tailscale 网络</h3><p class="mut small">沿用现有连接。下方是网络设备；已有 Syncthing 配对自动沿用，新设备仍需双方确认文件共享。</p><div class="network-peers">${(n.peers || []).map(p => `<div class="network-peer"><span class="dot ${p.online ? 'green' : 'grey'}"></span><strong>${esc(p.name)}</strong><span class="mut small">${p.online ? '网络在线' : '网络离线'}</span></div>`).join('') || '<p class="mut">网络已连接，暂未发现其他节点。</p>'}</div>`;
}

async function initWindowChrome() {
  if (!window.pywebview?.api?.desktop_info) return;
  const info = await window.pywebview.api.desktop_info();
  if (!info.frameless) return;
  document.body.classList.add('desktop-window');
  $('desktopPrefs').classList.remove('hidden');
  const bridge = window.pywebview.api;
  $('quitNow').onclick = () => bridge.window_action('quit');
  bridge.login_status().then(state => {
    const box = $('loginStart');
    box.checked = state.enabled;
    box.disabled = !state.available;
    if (!state.available) $('loginHint').textContent = '请在 Windows 安装版设置';
    box.onchange = async () => {
      box.disabled = true;
      try { box.checked = await bridge.set_login(box.checked); }
      catch { box.checked = !box.checked; toast('启动项未更改，请检查系统权限或已有启动项'); }
      finally { box.disabled = false; }
    };
  }).catch(() => { $('loginHint').textContent = '暂时无法读取启动项'; });
  $("windowBar").classList.remove('hidden');
  document.querySelectorAll('[data-window-action]').forEach(button => {
    button.onclick = async () => {
      try { await window.pywebview.api.window_action(button.dataset.windowAction); }
      catch(e) { toast('窗口操作未完成，请重试'); }
    };
  });
}
window.addEventListener('pywebviewready', () => initWindowChrome().catch(() => {}));
initWindowChrome().catch(() => {});

/* ---------------- 待处理提醒（横幅 + 导航红点） ---------------- */

function renderPendingAlert() {
  const n = PENDING_FOLDERS.length;
  $("pendingAlert").classList.toggle("hidden", !n);
  if (n) {
    $("pendingAlertText").textContent =
      `有 ${n} 个项目从别的电脑分享过来了，选个保存位置就能用`;
  }
}

$("btnGoPending").onclick = () => { location.hash = "#/folders"; };

/* ---------------- 仪表盘 ---------------- */

function stateLabel(f) {
  if (f.paused) return "已暂停";
  if (f.state === "unavailable") return "状态暂时无法读取";
  if (f.state === "error") return "出错了，检查保存位置";
  if (f.pullErrors > 0) return `${f.pullErrors} 个文件待重传`;
  if (f.state === "syncing") return "同步中";
  if (f.state === "scanning") return "检查变化中";
  if ((f.needItems ?? f.needFiles) > 0) return "排队同步中";
  if (f.state === "idle") return "已是最新";
  return f.state;
}

function folderCard(f) {
  const color = f.paused || f.state === 'unavailable' ? 'var(--grey)' : { syncing: "var(--blue)", scanning: "var(--teal)" }[f.state] ||
    (f.pullErrors > 0 || f.state === "error" ? "var(--red)" :
     f.needFiles > 0 ? "var(--orange)" : "var(--green)");
  const extra = [];
  if (f.needFiles > 0) extra.push(`待同步 ${f.needFiles} 个 / ${fmtBytes(f.needBytes)}`);
  if (f.pullErrors > 0) extra.push(`失败 ${f.pullErrors} 项`);
  if (f.state === "error") extra.push("可能是保存位置被移动或删除了");
  const rm = `<button class="btn small danger-ghost" data-remove-folder="${esc(f.id)}" data-folder-name="${esc(f.label)}">移除</button>`;
  return `<div class="folder-card">
    <div class="folder-head">
      <span class="dot" style="background:${color}"></span>
      <span class="folder-label">${esc(f.label)}</span>
      <span class="badge" style="background:${color}">${esc(stateLabel(f))}</span>
      <button class="btn small" data-share-folder="${esc(f.id)}">共享设置</button>
      <button class="btn small" data-pause-folder="${esc(f.id)}" data-paused="${!!f.paused}">${f.paused ? "继续" : "暂停"}</button>${rm}
    </div>
    <div class="bar"><div style="width:${Math.min(100, f.pct)}%;background:${color}"></div></div>
    <div class="folder-sub"><span>${fmtPct(f.pct)}</span><span>共 ${fmtBytes(f.globalBytes)}</span></div>
    ${extra.length ? `<div class="folder-sub"><span></span><span>${esc(extra.join(" · "))}</span></div>` : ""}
  </div>`;
}

$("dashFolders").addEventListener("click", removeFolderClick);
$("folderList").addEventListener("click", removeFolderClick);

async function removeFolderClick(e) {
  const shareId = e.target.dataset.shareFolder;
  if (shareId) {
    const folder = LAST_STATUS.folders.find(f => f.id === shareId);
    const peers = LAST_STATUS.devices.filter(d => !d.self);
    if (!peers.length) { toast("先去设备与配对添加另一台电脑"); return; }
    const ok = await confirmBox("共享设置", peers.map(d => `<label class="check-line"><input type="checkbox" data-share-choice value="${esc(d.id)}" ${(folder.deviceIDs || []).includes(d.id) ? "checked" : ""}>${esc(d.name)}</label>`).join(""), "保存");
    if (!ok) return;
    try { await api("POST", "/api/folder/update", {folder_id: shareId, devices: [...document.querySelectorAll("[data-share-choice]:checked")].map(i => i.value)}); toast("共享已保存，等待对方接受"); pollStatus(); } catch(e) { toast(friendly(e)); }
    return;
  }
  const pauseId = e.target.dataset.pauseFolder;
  if (pauseId) {
    await withLoading(e.target, async () => { try { await api("POST", "/api/folder/update", {folder_id: pauseId, paused: e.target.dataset.paused !== "true"}); pollStatus(); } catch(e) { toast(friendly(e)); } });
    return;
  }
  const id = e.target.dataset && e.target.dataset.removeFolder;
  if (!id) return;
  const name = e.target.dataset.folderName || "这个项目";
  const ok = await confirmBox("移除同步项目？",
    `移除「${esc(name)}」后本机就不再同步这个项目了。<b>本机已收到的文件会保留</b>，只是不再更新。`, "移除");
  if (!ok) return;
  await withLoading(e.target, async () => {
    try {
      await api("POST", "/api/folder/remove", { folder_id: id });
      toast("已移除项目（本机文件保留）");
      pollStatus();
    } catch (err) { toast(friendly(err)); }
  }, "移除中…");
}

function renderDash() {
  const s = LAST_STATUS;
  $("onboarding").classList.toggle("hidden", s.folders.length > 0);
  $("btnEngineStart").classList.toggle('hidden', s.syncthing.api_ok);
  $("btnEngineStart").disabled = !s.syncthing.api_ok && ['starting', 'checking'].includes(s.syncthing.startup?.phase);
  $("btnEngineStart").textContent = $("btnEngineStart").disabled ? '正在启动…' : '重试启动引擎';
  const st = stateOf(s);
  const delivery = s.syncthing.api_ok ? (s.delivery || {}) : {};
  const pendingPeers = s.folders.filter(f => !f.paused && (f.needItems ?? f.needFiles) > 0).flatMap(f => f.deviceIDs || []);
  const waitingForPeers = pendingPeers.length > 0 && pendingPeers.every(id =>
    s.devices.some(d => d.id === id && !d.connected));
  const offline = delivery.state === 'offline' || (waitingForPeers && st.key !== 'red');
  const delivered = delivery.state === 'delivered';
  const sending = delivery.state === 'sending';
  const first = s.syncthing.api_ok && !s.folders.length;
  const syncing = st.key === 'blue';
  const activeFolder = s.folders.find(f => ['syncing', 'sync-preparing'].includes(f.state));
  const activePeer = activeFolder && s.devices.find(d => d.connected && activeFolder.deviceIDs?.includes(d.id));
  const title = offline ? '等对方上线' : delivered ? '文件已送达' : sending ? '正在发送文件'
    : syncing ? '正在同步文件' : first && s.setup?.key === 'empty' ? '先配对另一台电脑' : st.text;
  if ($("heroState").textContent !== title) $("heroState").textContent = title;
  $("syncHero").dataset.tone = offline ? 'offline' : st.key === 'red' ? 'error' : '';
  const detail = offline ? delivery.device ? `${delivery.device} · 对方上线后会继续同步` : "共享设备暂未连接，上线后会继续同步"
    : delivered ? `${s.folders.length} 个项目 · ${delivery.devices} 台电脑已同步`
    : sending ? `${delivery.device} · 对方正在接收文件`
    : syncing ? [activeFolder?.label, activePeer?.name, s.total.needFiles ? `还有 ${s.total.needFiles} 个文件` : ''].filter(Boolean).join(' · ')
    : first ? s.setup?.detail : s.syncthing.api_ok
      ? `${s.folders.length} 个项目 · ${s.devices.filter(d => !d.self && d.connected).length} 台电脑在线`
      : s.syncthing.note;
  $("heroDetail").textContent = detail || '';
  const sticker = offline ? '困困' : delivered ? '敬礼' : syncing || sending ? '加油' : '挥手';
  const art = '/assets/stickers/第12弹-' + sticker + '.png';
  if ($("heroSticker").getAttribute('src') !== art) $("heroSticker").src = art;
  $("localProgress").classList.toggle('hidden', !syncing);
  $("syncMeter").value = Math.max(0, Math.min(100, s.total.pct));
  $("ringPct").textContent = fmtPct(s.total.pct);
  const routes = {
    receive: ['#/folders', '接收已有项目'],
    other_config: ['#/devices', '查看已有连接']
  };
  const next = st.key === 'red' ? ['#/about', '排查同步问题'] : offline ? ['#/devices', '查看设备']
    : first ? (routes[s.setup?.key] || ['#/devices', '去配对'])
    : s.folders.length ? ['#/folders', '查看同步项目'] : null;
  const nextMarkup = next ? `<a class="btn primary" href="${next[0]}">${next[1]} →</a>` : '';
  const heroNext = $("heroNext");
  if (heroNext.dataset.link !== nextMarkup) {
    heroNext.innerHTML = nextMarkup;
    heroNext.dataset.link = nextMarkup;
  }
  $("dashFolders").innerHTML = s.folders.map(f => {
    const peers = s.devices.filter(d => f.deviceIDs?.includes(d.id));
    const names = peers.map(d => d.name).join('、');
    const status = delivery.state === 'offline' && peers.some(d => !d.connected) && !f.paused && f.state === 'idle'
      ? '对方离线' : f.state === 'idle' && !f.paused && !(f.needItems ?? f.needFiles) ? '本机已同步' : stateLabel(f);
    return `<a class="dash-project" href="#/folders"><span class="project-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg></span>
      <span><strong>${esc(f.label)}</strong><small>${esc(names ? '本机 ⇄ ' + names : '尚未共享给其他设备')}</small></span>
      <span class="project-state">${esc(status)}</span></a>`;
  }).join("") || `<p class="dash-empty">${esc(s.setup?.detail || '配对后可以添加文件夹。')}</p>`;
  $("dashDevices").innerHTML = s.devices.map((d) =>
    `<span class="chip"><span class="dot ${d.self || d.connected ? "green" : "grey"}"></span>${esc(d.name)}${d.self ? "（本机）" : d.connected ? "" : " · 离线"}</span>`
  ).join("");
}

async function renderDashErrors() {
  const fs = (LAST_STATUS.folders || []);
  const bad = fs.some((f) => f.pullErrors > 0 || f.state === "error");
  const box = $("dashErrors");
  if (!bad) { box.classList.add("hidden"); box._loaded = false; return; }
  box.classList.remove("hidden");
  if (box._loaded) return;
  box._loaded = true;
  box.innerHTML = "正在看是哪几个文件…";
  try {
    const data = await api("GET", "/api/folder-errors");
    const lines = [];
    data.folders.forEach((f) => {
      lines.push(`「${esc(f.folder)}」的失败原因（最多显示 ${f.count} 条）：`);
      f.items.forEach((it) => lines.push(`<span class="mono">…${esc(it.path.slice(-46))}</span>：${esc(it.message || "引擎未提供具体原因")}`));
    });
    box.innerHTML = lines.join("<br>");
  } catch (e) {
    box.innerHTML = "失败详情暂时无法读取，请稍后重试，或复制诊断日志排查。";
    box._loaded = false;
  }
}

function emptyWith(sticker, text) {
  return `<div class="sticker-empty"><img src="/assets/stickers/${sticker}" alt="">${esc(text)}</div>`;
}

/* ---------------- 设备与配对 ---------------- */

let MY_DEVICE = null;
let PENDING_DEVICES = [];
let PENDING_FOLDERS = [];

async function refreshDevicesPage() {
  loadMyDevice();
  renderShareFolders();
  renderPendingDevices();
  renderDeviceList();
}

async function loadMyDevice() {
  if (!MY_DEVICE) {
    try { MY_DEVICE = await api("GET", "/api/mydevice"); } catch (e) { return; }
  }
  $("myName").textContent = MY_DEVICE.name;
  $("myId").textContent = MY_DEVICE.id;
  $("myQr").src = `/api/qr?token=${encodeURIComponent(TOKEN)}&text=${encodeURIComponent(MY_DEVICE.id)}`;
}

$("btnCopyId").onclick = async () => {
  if (MY_DEVICE && (await copyText(MY_DEVICE.id))) toast("号码已复制。微信发给另一台电脑的主人，让 TA 在「认识一台新电脑」里粘贴");
};

function renderShareFolders() {
  if (!LAST_STATUS) return;
  const key = JSON.stringify(LAST_STATUS.folders.map(f => [f.id, f.label]));
  if (key === SHARES_KEY) return;
  const selected = new Set([...document.querySelectorAll("#shareFolders input:checked")].map(i => i.value));
  SHARES_KEY = key;
  $("shareFolders").innerHTML = LAST_STATUS.folders.map((f) =>
    `<label class="check-line"><input type="checkbox" value="${esc(f.id)}" ${selected.has(f.id) ? "checked" : ""}>${esc(f.label)}</label>`
  ).join("") || `<span class="mut small">还没有同步项目，可以先去「同步项目」页建一个</span>`;
}

function renderPendingDevices() {
  const list = PENDING_DEVICES;
  $("pendingBox").classList.toggle("hidden", !list.length);
  $("pendingList").innerHTML = list.map((p, i) =>
    `<div class="pending-row"><span>${esc(p.name || "一台新设备")}</span>
     <span class="mono mut small">${esc(p.deviceID.slice(0, 14))}…</span>
     <button class="btn small primary" data-pending-device="${i}">接受并添加</button></div>`
  ).join("");
}

$("pendingList").addEventListener("click", async (e) => {
  const idx = e.target.dataset && e.target.dataset.pendingDevice;
  if (idx === undefined) return;
  const p = PENDING_DEVICES[Number(idx)];
  if (!p) return;
  const btn = e.target;
  await withLoading(btn, async () => {
    const ok = await confirmBox(
      "接受这台设备？",
      `「${esc(p.name || p.deviceID.slice(0, 14))}」将能和你同步文件。${LAST_STATUS.folders.length ? "目前不共享任何项目，接受后可再去项目里勾选共享。" : ""}`,
      "接受");
    if (!ok) return;
    try {
      await api("POST", "/api/device/add", { device_id: p.deviceID, name: p.name, folders: [] });
      toast("已接受，现在两边认识了");
      pollPending();
      renderDeviceList();
    } catch (err) { toast(friendly(err)); }
  }, "接受中…");
});

$("addDeviceForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("btnAddDevice");
  if (btn.disabled) return;
  const device_id = $("inDeviceId").value.trim();
  if (!device_id) { toast("先把对方的「电脑号码」粘贴进来"); return; }
  const folders = [...document.querySelectorAll("#shareFolders input:checked")].map((i) => i.value);
  if (!folders.length) {
    const ok = await confirmBox("先确认一下", "你还没有勾选任何要共享的项目——这样连是连上了，但两边不会有任何文件来回。要就这样添加吗？", "就这样添加");
    if (!ok) return;
  }
  const msg = $("addDeviceMsg");
  msg.className = "form-msg";
  msg.textContent = "正在添加…";
  btn.disabled = true;
  try {
    const result = await api("POST", "/api/device/add", {
      device_id, name: $("inDeviceName").value.trim(), folders,
      auto_accept: $("inAutoAccept").checked,
    });
    msg.className = "form-msg ok";
    msg.textContent = result.warning || result.tip || "设备已添加，等待对方接受";
    await pollStatus();
    $("inDeviceId").value = "";
    $("inDeviceName").value = "";
    renderDeviceList();
  } catch (err) {
    msg.className = "form-msg bad";
    msg.textContent = friendly(err);
  } finally { btn.disabled = false; }
});

function renderDeviceList() {
  if (!LAST_STATUS) return;
  const rows = LAST_STATUS.devices.map((d) => {
    const dot = d.self || d.connected ? "green" : "grey";
    const sub = d.self ? "本机" :
      d.connected ? `在线 · ${esc(d.address)} · v${esc(d.clientVersion)}` : "离线（回来后文件自动补齐）";
    const tags = [];
    if (d.autoAccept) tags.push(`<span class="mini-tag">自动接收 TA 的项目</span>`);
    const rm = d.self ? "" :
      `<button class="btn small danger-ghost" data-remove="${esc(d.id)}" data-name="${esc(d.name)}">移除</button>`;
    return `<div class="dev-row"><span class="dot ${dot}"></span>
      <div class="grow"><div class="dev-name">${esc(d.name)}${d.self ? "（本机）" : ""} ${tags.join("")}</div>
      <div class="dev-sub">${sub}</div><div class="dev-sub mono">${esc(d.id)}</div></div>${rm}</div>`;
  });
  $("deviceList").innerHTML = rows.join("") ||
    emptyWith("第12弹-挥手.png", "还没有别的电脑。把上面那串号码发给对方，或把对方的号码粘贴进来");
}

$("deviceList").addEventListener("click", async (e) => {
  const id = e.target.dataset && e.target.dataset.remove;
  if (!id) return;
  const name = e.target.dataset.name || "这台设备";
  const ok = await confirmBox("移除设备？",
    `移除「${esc(name)}」后，两边就不再同步了（已同步到本机的文件会保留）。`, "移除");
  if (!ok) return;
  await withLoading(e.target, async () => {
    try {
      await api("POST", "/api/device/remove", { device_id: id });
      toast("已移除");
      pollStatus();
    } catch (err) { toast(friendly(err)); }
  }, "移除中…");
});

/* ---------------- 同步项目 ---------------- */

async function refreshFoldersPage() {
  renderPendingProjects();
  renderNewProjectDevices();
  renderFolderList();
}

function renderNewProjectDevices() {
  if (!LAST_STATUS) return;
  const key = JSON.stringify(LAST_STATUS.devices.map(d => [d.id, d.name]));
  if (key === DEVICES_KEY) return;
  DEVICES_KEY = key;
  $("newProjectDevices").innerHTML = LAST_STATUS.devices.filter((d) => !d.self).map((d) =>
    `<label class="check-line"><input type="checkbox" value="${esc(d.id)}" ${d.connected ? "" : ""}>${esc(d.name)}${d.connected ? "" : "（离线，上线后会收到）"}</label>`
  ).join("") || `<span class="mut small">还没有别的电脑。先去「设备与配对」添加一台，回来就能勾选共享</span>`;
}

function renderPendingProjects() {
  const list = PENDING_FOLDERS;
  $("pendingProjects").classList.toggle("hidden", !list.length);
  $("pendingProjectList").innerHTML = list.map((p, i) => `
    <div class="pending-project">
      <div class="pp-head"><b>「${esc(p.folderLabel)}」</b><span class="mut small">来自 ${esc(p.deviceName)}</span></div>
      <div class="pp-row">
        <input class="pp-path" data-pp-path="${i}" placeholder="选一个本机保存位置">
        <button class="btn small" data-pp-browse="${i}" type="button">浏览…</button>
        <label class="check-line small"><input type="checkbox" data-pp-auto="${i}"> 以后自动接收</label>
        <button class="btn small primary" data-pp-accept="${i}" type="button">接收</button>
      </div>
      <div class="pp-msg form-msg" data-pp-msg="${i}"></div>
    </div>`).join("");
}

$("pendingProjectList").addEventListener("click", async (e) => {
  const d = e.target.dataset;
  if (d.ppBrowse !== undefined) {
    const input = document.querySelector(`[data-pp-path="${d.ppBrowse}"]`);
    await chooseFolder(input);
    return;
  }
  if (d.ppAccept === undefined) return;
  const i = Number(d.ppAccept);
  const p = PENDING_FOLDERS[i];
  if (!p) return;
  const path = document.querySelector(`[data-pp-path="${i}"]`).value.trim();
  const auto = document.querySelector(`[data-pp-auto="${i}"]`).checked;
  const msgEl = document.querySelector(`[data-pp-msg="${i}"]`);
  const btn = e.target;
  if (!path) { msgEl.className = "pp-msg form-msg bad"; msgEl.textContent = "先选一个保存在本机的位置"; return; }
  await withLoading(btn, async () => {
    msgEl.className = "pp-msg form-msg";
    msgEl.textContent = "正在接收…";
    try {
      await api("POST", "/api/folder/accept", {
        folder_id: p.folderID, label: p.folderLabel, path,
        device_id: p.deviceID, auto_accept: auto,
      });
      msgEl.className = "pp-msg form-msg ok";
      msgEl.textContent = "接收成功！文件正在过来，到「仪表盘」看进度";
      toast(`「${p.folderLabel}」接收成功`);
      pollStatus();
    } catch (err) {
      msgEl.className = "pp-msg form-msg bad";
      msgEl.textContent = friendly(err);
    }
  }, "接收中…");
});

$("btnBrowseNew").onclick = async () => {
  if (!hasPicker()) { toast("请直接粘贴文件夹路径"); return; }
  await chooseFolder($("inFolderPath"));
};

$("addFolderForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = $("addFolderMsg");
  const share = [...document.querySelectorAll("#newProjectDevices input:checked")].map((i) => i.value);
  await withLoading($("btnAddFolder"), async () => {
    msg.className = "form-msg";
    msg.textContent = "正在创建…";
    try {
      const r = await api("POST", "/api/folder/add", {
        path: $("inFolderPath").value.trim(),
        label: $("inFolderLabel").value.trim(),
        share_with: share,
      });
      msg.className = "form-msg ok";
      msg.textContent = r.shared.length ? "创建成功，已发出共享邀请" : "创建成功，正在首次扫描";
      $("inFolderPath").value = "";
      $("inFolderLabel").value = "";
      toast(`项目创建成功${r.shared.length ? `，共享邀请已发给 ${r.shared.length} 台电脑` : ""}`);
      pollStatus();
      renderNewProjectDevices();
    } catch (err) {
      msg.className = "form-msg bad";
      msg.textContent = friendly(err);
    }
  }, "创建中…");
});

function renderFolderList() {
  if (!LAST_STATUS) return;
  $("folderList").innerHTML = LAST_STATUS.folders.map(folderCard).join("") ||
    emptyWith("第12弹-加油.png", LAST_STATUS.setup?.detail || "正在读取同步项目，请稍候");
}

/* ---------------- 动态 ---------------- */

function renderEvents(events) {
  $("eventEmpty").classList.add("hidden");
  const box = $("eventList");
  const rows = events.map((e) =>
    `<div class="event ${e.level}"><span class="t">${ts(e.ts)}</span><span>${esc(e.text)}</span></div>`
  );
  box.insertAdjacentHTML("afterbegin", rows.join(""));
  while (box.children.length > 120) box.lastChild.remove();
}

/* ---------------- 关于 / 反馈 / 更新 ---------------- */

let FEEDBACK_CONFIGURED = false;
let VERSION_TIMER;
let FEEDBACK_REQUEST_ID, FEEDBACK_SIGNATURE;

$("btnFeedback").onclick = async () => {
  const text = $("inFeedback").value.trim();
  if (!text) { toast("先写点什么再发"); return; }
  await withLoading($("btnFeedback"), async () => {
    if (!FEEDBACK_CONFIGURED) {
      $("fbMsg").textContent = "企业微信反馈渠道尚未配置，内容保留在此处，没有发送。";
      return;
    }
    try {
      const category = $("feedbackCategory").value, include_logs = $("feedbackLogs").checked;
      const signature = JSON.stringify([text, category, include_logs]);
      if (signature !== FEEDBACK_SIGNATURE) { FEEDBACK_SIGNATURE = signature; FEEDBACK_REQUEST_ID = crypto.randomUUID(); }
      const r = await api("POST", "/api/feedback", { text, category, include_logs, request_id: FEEDBACK_REQUEST_ID });
      if (r.ok) { $("fbMsg").textContent = `接收方已确认送达（${r.receipt_id}），谢谢你！`; $("inFeedback").value = ""; }
    } catch (e) {
      $("fbMsg").textContent = friendly(e) + "；你的内容仍保留，可重试或复制。";
    }
  }, "发送中…");
};
$("previewFeedbackLogs").onclick = async () => {
  try { $("feedbackLogPreview").textContent = (await api('GET', '/api/diagnostics')).text; }
  catch(e) { $("feedbackLogPreview").textContent = friendly(e); }
};
$("btnCopyFeedback").onclick = async () => {
  await withLoading($("btnCopyFeedback"), async () => {
    try {
      const v = await api('GET', '/api/version');
      const log = $("feedbackLogs").checked ? (await api('GET','/api/diagnostics')).text : '用户选择不附带日志';
      const copied = await copyText(`捞鱼文件夹同步 v${v.version}\n分类：${$("feedbackCategory").value}\n留言：${$("inFeedback").value}\n\n${log}`);
      $("fbMsg").textContent = copied ? '已复制，尚未发送给开发者。' : '复制失败，内容仍保留。';
    } catch(e) { $("fbMsg").textContent = friendly(e); }
  });
};

async function loadVersion() {
  try {
    const v = await api("GET", "/api/version");
    $("verBadge").textContent = "v" + v.version;
    $("verBadge").onclick = () => showChangelog(v);
    const u = v.update || {};
    const transaction = await api("GET", "/api/update/status");
    if (transaction.stage === "failed") {
      $("updateProgress").classList.remove("hidden");
      $("updateMeter").value = transaction.percent;
      $("updateMessage").textContent = transaction.message;
    } else if (["idle", "complete"].includes(transaction.stage)) {
      $("updateProgress").classList.add("hidden");
    }
    if (u.enabled && u.has_update) {
      $("updateBanner").classList.remove("hidden");
      $("updateText").textContent = `发现新版本 v${u.remote_version}（现在 v${v.version}）`;
      $("btnUpdate").onclick = beginUpdate;
      $("btnChangelog2").onclick = () => showChangelog(v);
    }
  } catch (e) { /* ignore */ }
  clearTimeout(VERSION_TIMER);
  VERSION_TIMER = setTimeout(loadVersion, 5000); // local cache only; background check may finish after boot
}

$("btnCheckUpdate").onclick = async () => {
  await withLoading($("btnCheckUpdate"), async () => {
    $("checkUpdateMsg").textContent = "正在打听最新版本…";
    try {
      const r = await api("POST", "/api/version/check");
      const u = r.update || {};
      await loadVersion();
      $("checkUpdateMsg").textContent = u.enabled
        ? (u.error ? u.error : u.has_update ? `有新版本 v${u.remote_version}！顶部有更新按钮` : "当前版本已是最新正式版")
        : "更新源未配置，请前往发布页";
    } catch (e) { $("checkUpdateMsg").textContent = friendly(e); }
  }, "检查中…");
};

function showChangelog(v) {
  infoModal("更新日志", v.changelog.map((c) =>
    `<div class="chg-item"><b>v${esc(c.ver)}</b> <span class="mut small">${esc(c.date)}</span>
     <ul>${c.items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul></div>`
  ).join(""));
}

/* ---------------- 启动 ---------------- */

async function loadMeta() {
  try {
    const meta = await api("GET", "/api/meta");
    FEEDBACK_CONFIGURED = !!meta.feedback_url_configured;
    $("btnFeedback").disabled = !FEEDBACK_CONFIGURED;
    $("feedbackChannel").textContent = FEEDBACK_CONFIGURED ? '留言和勾选的日志附件直接发送至作者的企业微信群，不经过捞鱼服务器；企业微信确认接收后才显示成功。' : '企业微信反馈渠道尚未配置，目前不能直达开发者；可先复制反馈与诊断。';
    HAS_PICKER = !!meta.has_window_picker;
    for (const [key, initial] of Object.entries(meta.runtime_settings || {})) {
      const control = $(key);
      if (!control) continue;
      const select = key === 'minimize_on_close';
      const show = enabled => { if (select) control.value = enabled ? 'yes' : 'no'; else control.checked = enabled; };
      show(initial);
      control.disabled = false;
      control.onchange = async () => {
        const value = select ? control.value === 'yes' : control.checked;
        control.disabled = true;
        try { await api('POST', '/api/settings', {[key]: value}); }
        catch (err) { show(!value); toast(friendly(err)); }
        finally { control.disabled = false; }
      };
    }
    $("petEnabled").checked = meta.pet_enabled;
    $("detailedLogging").checked = !!meta.detailed_logging;
    $("petSetting").classList.toggle("hidden", !meta.pet_supported);
    renderSyncNetwork(meta.sync_network);
    $("expertLink").dataset.external = meta.engine_url;
    if (meta.review_due) showReview();
  } catch (e) { /* ignore */ }
}

function boot() {
  if (!TOKEN) return;
  route();
  loadMeta();
  pollStatus();
  pollEvents();
  pollPending();
  loadVersion();
}

$("petEnabled").onchange = async e => {
  const control = e.target, enabled = control.checked;
  control.disabled = true;
  try { await api("POST", "/api/settings", {pet_enabled: enabled}); }
  catch(err) { control.checked = !enabled; toast(friendly(err)); }
  finally { control.disabled = false; }
};
$("detailedLogging").onchange = async e => {
  const control = e.target, enabled = control.checked;
  control.disabled = true;
  try {
    await api('POST', '/api/settings', {detailed_logging: enabled});
    toast(enabled ? '详细排障日志已开启' : '详细排障日志已关闭');
  } catch (err) { control.checked = !enabled; toast(friendly(err)); }
  finally { control.disabled = false; }
};
function renderSyncNetwork(preference) {
  if (!preference) return;
  $("syncNetworkMode").value = preference.mode;
  $("syncNetworkStatus").textContent = preference.note + (preference.mode === 'direct' ? ' ' + preference.caveat : '');
  const pillText = {
    applied: preference.mode === 'direct' ? ["good", "直连已应用到引擎"] : ["neutral", "沿用环境代理"],
    restart_required: ["warn", "重启小助手后生效"],
    external_or_stopped: ["warn", "引擎非小助手启动"],
  }[preference.state] || ["neutral", preference.state];
  const pill = $("syncStatePill");
  pill.className = "nc-pill " + pillText[0];
  pill.textContent = pillText[1];
}
const NETWORK_CHECK_ICONS = { pass: "✓", warn: "!", fail: "✕", info: "i" };
function renderNetworkCheck(report) {
  const rows = report.checks.map((c) => `
    <div class="nc-row">
      <span class="nc-icon nc-${esc(c.level)}">${NETWORK_CHECK_ICONS[c.level] || "i"}</span>
      <div class="nc-body">
        <strong>${esc(c.title)}</strong>
        <p class="small mut">${esc(c.evidence)}</p>
        <p class="small">${esc(c.conclusion)}${c.action ? ` <span class="nc-action">${esc(c.action)}</span>` : ""}</p>
      </div>
    </div>`).join("");
  // 外部引擎正在运行时才提供接管：引擎本来就没跑时，小助手本来就会自己启动。
  const takeover = report.engine_running && report.state === "external_or_stopped" ? `
    <div class="nc-takeover">
      <button id="btnEngineTakeover" class="btn small primary" type="button">一键接管：退出独立引擎并由小助手启动</button>
      <p class="small mut">经引擎自身接口优雅退出，不强杀进程、不改同步配置和设备身份。开机自启的独立引擎下次登录可能再次启动，届时重复本操作或在原工具里关闭其自启。</p>
    </div>` : "";
  $("networkCheckReport").innerHTML =
    `<div class="nc-summary nc-${esc(report.summary.level)}">${esc(report.summary.text)}</div>${takeover}${rows}` +
    `<p class="small mut">${esc(report.note)}</p>`;
  const btn = document.getElementById("btnEngineTakeover");
  if (btn) btn.onclick = onEngineTakeover;
}
function waitEngineApplied(seconds) {
  const deadline = Date.now() + seconds * 1000;
  return new Promise((resolve) => {
    const tick = async () => {
      try {
        const p = await api("GET", "/api/network-preference");
        if (p.state === "applied") return resolve();
      } catch (_) { /* 引擎重启间隙的瞬时失败，继续等 */ }
      if (Date.now() >= deadline) return resolve();
      setTimeout(tick, 3000);
    };
    tick();
  });
}
async function onEngineTakeover() {
  const go = await confirmBox(
    "退出独立引擎？",
    "将通过引擎自身接口优雅退出当前的独立 Syncthing，再由小助手按「优先直连」环境启动引擎。全程不修改同步配置、设备身份和项目文件。",
    "退出并接管");
  if (!go) return;
  const btn = $("btnEngineTakeover");
  btn.disabled = true;
  btn.textContent = "正在退出并接管…";
  try {
    const result = await api("POST", "/api/engine/takeover");
    toast(result.stopped_external ? "独立引擎已退出，小助手正在启动引擎…" : "正在由小助手启动引擎…");
    await waitEngineApplied(30);
    $("btnNetworkCheck").onclick();
  } catch (err) {
    toast(friendly(err));
    btn.disabled = false;
    btn.textContent = "一键接管：退出独立引擎并由小助手启动";
  }
}
async function runSyncDiagnosis(repair) {
  const repairButton = $("btnSyncRepair");
  const diagnoseButton = $("btnSyncDiagnose");
  const report = $("syncRepairReport");
  repairButton.disabled = diagnoseButton.disabled = true;
  report.classList.remove("hidden");
  report.textContent = repair ? "正在检查并尝试安全修复…" : "正在检查本机同步状态…";
  try {
    const result = repair ? await api("POST", "/api/sync-repair", {}) : await api("GET", "/api/sync-diagnose");
    const actions = result.actions.map(action => `<p class="repair-action">${esc(action)}</p>`).join("");
    const issues = result.issues.map(item => `<article class="repair-item">
      <strong>${esc(item.title)}${item.folder ? ` · ${esc(item.folder)}` : ""}</strong>
      <p>${esc(item.action)}</p>
      ${item.evidence ? `<details><summary>查看引擎原始原因</summary><p>${esc(item.file)}<br>${esc(item.evidence)}</p></details>` : ""}
    </article>`).join("");
    report.innerHTML = actions + (result.notice ? `<p class="repair-action">${esc(result.notice)}</p>` : "")
      + (issues || (!result.notice ? '<p class="repair-action">本轮未发现需要处理的同步问题。</p>' : ""));
    if (repair && result.actions.length) pollStatus();
  } catch (error) {
    report.textContent = friendly(error);
  } finally {
    repairButton.disabled = diagnoseButton.disabled = false;
  }
}
$("btnSyncRepair").onclick = () => runSyncDiagnosis(true);
$("btnSyncDiagnose").onclick = () => runSyncDiagnosis(false);

$("btnNetworkCheck").onclick = async () => {
  const btn = $("btnNetworkCheck"), box = $("networkCheckReport");
  btn.disabled = true;
  const label = btn.textContent;
  btn.textContent = "检测中…（约几秒）";
  box.classList.remove("hidden");
  box.innerHTML = '<p class="small mut">正在收集引擎连接与路由旁证…</p>';
  try {
    renderNetworkCheck(await api("GET", "/api/network-check"));
  } catch (err) {
    box.innerHTML = `<div class="nc-summary nc-fail">${esc(friendly(err))}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
};
$("syncNetworkMode").onchange = async e => {
  const control = e.target;
  control.disabled = true;
  try {
    const result = await api('POST', '/api/settings', {sync_network_mode: control.value});
    renderSyncNetwork(result.sync_network);
    toast('同步网络设置已保存');
  } catch (err) {
    toast(friendly(err));
    try { renderSyncNetwork(await api('GET', '/api/network-preference')); } catch (_) { /* keep error visible */ }
  } finally { control.disabled = false; }
};
$("btnSyncRules").onclick = async () => {
  try {
    const rules = await api('GET', '/api/network-rules?format=' + encodeURIComponent($("syncRuleFormat").value));
    infoModal('同步直连规则 · ' + rules.name,
      `<p>${esc(rules.help)}</p><textarea id="syncRulesText" readonly rows="9" style="width:100%">${esc(rules.text)}</textarea><button id="btnCopySyncRules" class="btn small">复制规则</button><p class="small mut">这是配置片段，请加入对应配置段，保存并重新加载代理配置；使用规则分流模式。规则是否命中请以代理软件连接记录为准。</p>`);
    $("btnCopySyncRules").onclick = async () => {
      if (await copyText(rules.text)) toast('规则已复制，添加并加载后请检查连接记录');
      else { $("syncRulesText").focus(); $("syncRulesText").select(); toast('请手动复制选中的规则'); }
    };
  } catch (err) { toast(friendly(err)); }
};
window.addEventListener('focus', loadMeta);
$("btnCopyAgentPrompt").onclick = async () => {
  const prompt = `请接入这台电脑上运行的「捞鱼文件夹同步」。
先在本机读取 ${location.origin}/agent/SKILL.md，按说明访问同一地址的本机 API。
先只读检查同步状态和异常，用中文告诉我哪些项目还没同步及原因。需要修复或修改项目、设备设置时，先说明动作并等我同意。
令牌只用于发往本机的 X-Token 请求头。回复里请隐藏令牌、设备 ID、网络地址和完整文件路径。`;
  if (await copyText(prompt)) toast("提示词已复制，可发给本机 Agent");
  else infoModal("复制接入提示词", `<textarea readonly rows="8" style="width:100%">${esc(prompt)}</textarea>`);
};
$("btnAgentGuide").onclick = async () => {
  try {
    const response = await fetch('/agent/SKILL.md');
    if (!response.ok) throw new Error('接口说明暂时打不开');
    const guide = await response.text();
    infoModal("AI 助手接口说明",
      `<textarea id="agentGuideText" readonly rows="13" style="width:100%">${esc(guide)}</textarea><button id="btnCopyAgentGuide" class="btn small" type="button">复制说明</button>`);
    $("btnCopyAgentGuide").onclick = async () => {
      if (await copyText(guide)) toast("接口说明已复制");
      else { $("agentGuideText").focus(); $("agentGuideText").select(); }
    };
  } catch (error) { toast(friendly(error)); }
};
$("btnLogs").onclick = async () => { try { const d = await api("GET", "/api/diagnostics"); if (await copyText(d.text)) toast("诊断日志已复制；可能包含路径和设备名称，请检查后再分享"); else infoModal("请手动复制诊断日志", `<p>自动复制失败，请选中下面内容复制；分享前检查路径和设备名称。</p><textarea rows="12" style="width:100%">${esc(d.text)}</textarea>`); } catch(e) { toast(friendly(e)); } };
$("btnEngineStart").onclick = async () => { try { await api("POST", "/api/engine/start"); toast("正在尝试启动引擎，请查看动态"); } catch(e) { toast(friendly(e)); } };
let REVIEW_OPEN = false;
function showReview() {
  if (REVIEW_OPEN || !$("modal").classList.contains('hidden')) return;
  REVIEW_OPEN = true;
  infoModal('小助手帮上忙了吗？', '<p>欢迎写下真实感受，也可以给开源项目点个 Star。关闭后至少 15 天不再提醒。</p><div class="row"><button id="btnWriteReview" class="btn primary">写真实评价</button><button id="btnReviewStar" class="btn">去点 Star</button></div>', () => {
    REVIEW_OPEN = false;
    api('POST', '/api/settings', {dismiss_review: true}).catch(error => toast(friendly(error)));
  });
  $("btnWriteReview").onclick = () => {
    $("modalClose").click();
    location.hash = '#/feedback';
    $("feedbackCategory").value = '建议与评价';
    $("inFeedback").focus();
  };
  $("btnReviewStar").onclick = () => {
    $("modalClose").click();
    openExternal('https://github.com/lyzbcy/laoyu-sync');
  };
}
async function beginUpdate() {
  const ok = await confirmBox("更新并重启", "更新会保留你的同步配置和文件。国内 GitHub 下载较慢时可开启代理。完成后窗口会自动重新打开。", "更新");
  if (!ok) return;
  try { await api("POST", "/api/update/start"); $("updateProgress").classList.remove("hidden"); watchUpdate(); } catch(e) { toast(friendly(e), 6000); }
}
async function watchUpdate() {
  try {
    const u = await api("GET", "/api/update/status");
    $("updateProgress").classList.toggle("hidden", ["idle", "complete"].includes(u.stage));
    $("updateMeter").value = u.percent;
    $("updateMessage").textContent = u.message;
    $("btnUpdate").disabled = !["failed", "idle"].includes(u.stage);
    if (!["failed", "idle", "complete"].includes(u.stage)) setTimeout(watchUpdate, 700);
  } catch(e) { $("updateMessage").textContent = "正在重启；若没有自动打开，请重新打开软件。"; }
}
boot();
