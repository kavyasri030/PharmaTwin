/* ==========================================================================
   PHARMATWIN AI — SHARED MULTI-PAGE CORE ENGINE
   Auth, API Client, Real-Time WebSocket Sync, Shared Navbar & Floating Llama 3 Chat
   ========================================================================== */

(function () {
  const STORAGE_KEYS = {
    access: 'pt_access_token',
    refresh: 'pt_refresh_token',
    user: 'pt_user_profile',
  };

  let API_BASE_URL = '/api/v1';
  let WS_SYNC_URL = '';
  let syncSocket = null;
  let wsReconnectTimer = null;
  let latestSyncSnapshot = null;

  const chatHistory = [];
  const renderedChatKeys = new Set();

  function getToken() {
    return localStorage.getItem(STORAGE_KEYS.access) || '';
  }

  function getRefreshToken() {
    return localStorage.getItem(STORAGE_KEYS.refresh) || '';
  }

  function getCurrentUser() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEYS.user) || 'null');
    } catch {
      return null;
    }
  }

  function saveAuthSession(data) {
    localStorage.setItem(STORAGE_KEYS.access, data.access_token || '');
    localStorage.setItem(STORAGE_KEYS.refresh, data.refresh_token || '');
    localStorage.setItem(
      STORAGE_KEYS.user,
      JSON.stringify({
        id: data.user_id || '',
        name: data.name || 'User',
        email: data.email || '',
        role: data.role || 'researcher',
      })
    );
  }

  function clearAuthSession() {
    localStorage.removeItem(STORAGE_KEYS.access);
    localStorage.removeItem(STORAGE_KEYS.refresh);
    localStorage.removeItem(STORAGE_KEYS.user);
  }

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatMarkdown(text) {
    let safe = escapeHtml(text);
    safe = safe.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    safe = safe.replace(/\*(.+?)\*/g, '<em>$1</em>');
    safe = safe.replace(/`([^`]+)`/g, '<code>$1</code>');
    safe = safe.replace(/\n/g, '<br>');
    return safe;
  }

  function clampVal(val, min, max) {
    return Math.min(Math.max(Number(val) || 0, min), max);
  }

  function formatTimestamp(iso) {
    if (!iso) return '--';
    const raw = String(iso).trim();
    const normalized = /(Z|[+-]\d{2}:\d{2})$/i.test(raw) ? raw : `${raw}Z`;
    const dt = new Date(normalized);
    if (Number.isNaN(dt.getTime())) return raw.slice(0, 16);
    const diffSec = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 1000));
    if (diffSec < 15) return 'Just now';
    if (diffSec < 60) return `${diffSec}s ago`;
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin}m ago`;
    return dt.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  }

  function showToast(message) {
    const stack = document.getElementById('toast-stack');
    if (!stack) return;
    const item = document.createElement('div');
    item.className = 'toast-item';
    item.innerHTML = `<i class="fa-solid fa-bolt accent-cyan" style="margin-right:0.45rem;"></i>${escapeHtml(message)}`;
    stack.appendChild(item);
    setTimeout(() => item.remove(), 4000);
  }

  async function resolveEndpoints() {
    const { protocol, host, hostname, port, pathname } = window.location;
    const wsProto = protocol === 'https:' ? 'wss:' : 'ws:';

    if (pathname.startsWith('/web') || port === '8000') {
      API_BASE_URL = `${window.location.origin}/api/v1`;
      WS_SYNC_URL = `${wsProto}//${host}/api/v1/ws/sync?client=web`;
      return;
    }

    try {
      const res = await fetch('/api/client-config');
      if (res.ok) {
        const cfg = await res.json();
        API_BASE_URL = cfg.apiBaseUrl || '/api/v1';
        WS_SYNC_URL = cfg.wsUrl || `${wsProto}//${hostname}:8000/api/v1/ws/sync?client=web`;
        return;
      }
    } catch {
      // Fallback below
    }

    API_BASE_URL = `${window.location.origin}/api/v1`;
    WS_SYNC_URL = `${wsProto}//${hostname}:8000/api/v1/ws/sync?client=web`;
  }

  function signOutUser() {
    clearAuthSession();
    if (wsReconnectTimer) clearTimeout(wsReconnectTimer);
    if (syncSocket) {
      try { syncSocket.close(); } catch {}
      syncSocket = null;
    }
    window.location.href = 'login.html';
  }

  async function apiFetch(path, options = {}) {
    const token = getToken();
    const headers = { ...(options.headers || {}) };
    if (token && !path.startsWith('/auth/email-') && path !== '/auth/login' && path !== '/auth/register') {
      headers.Authorization = `Bearer ${token}`;
    }
    if (options.body && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json';
    }

    const skipRedirect = Boolean(options.skipAuthRedirect) || path.startsWith('/auth/');
    let res = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });

    if (res.status === 401 && !skipRedirect && getRefreshToken()) {
      try {
        const refRes = await fetch(`${API_BASE_URL}/auth/refresh`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: getRefreshToken() }),
        });
        if (refRes.ok) {
          const tokenData = await refRes.json();
          saveAuthSession(tokenData);
          headers.Authorization = `Bearer ${tokenData.access_token}`;
          res = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });
        } else {
          signOutUser();
        }
      } catch {
        signOutUser();
      }
    } else if (res.status === 401 && !skipRedirect) {
      signOutUser();
    }

    return res;
  }

  function ensureAuthBanner() {
    if (document.getElementById('auth-verifying-banner')) return;
    const banner = document.createElement('div');
    banner.id = 'auth-verifying-banner';
    banner.className = 'auth-verifying-banner';
    banner.innerHTML = '<i class="fa-solid fa-shield-halved fa-beat"></i><span>VERIFYING CREDENTIALS...</span>';
    document.body.prepend(banner);
  }

  function revealAuthenticatedUi() {
    document.body.classList.remove('auth-checking');
    const banner = document.getElementById('auth-verifying-banner');
    if (banner) banner.remove();
  }

  async function requireAuth() {
    ensureAuthBanner();
    await resolveEndpoints();
    const token = getToken();
    if (!token) {
      window.location.replace('login.html');
      return false;
    }
    try {
      const meRes = await apiFetch('/auth/me');
      if (!meRes.ok) {
        clearAuthSession();
        window.location.replace('login.html');
        return false;
      }
      const me = await meRes.json();
      localStorage.setItem(STORAGE_KEYS.user, JSON.stringify(me));
      revealAuthenticatedUi();
      return true;
    } catch {
      clearAuthSession();
      window.location.replace('login.html');
      return false;
    }
  }

  async function redirectIfAuthed() {
    await resolveEndpoints();
    if (!getToken()) return false;
    try {
      const res = await fetch(`${API_BASE_URL}/auth/me`, {
        headers: { Authorization: `Bearer ${getToken()}` },
      });
      if (res.ok) {
        window.location.href = 'index.html';
        return true;
      }
    } catch {
      // stay on auth page
    }
    clearAuthSession();
    return false;
  }

  function initParticleCanvas() {
    const canvas = document.getElementById('particle-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let width = (canvas.width = window.innerWidth);
    let height = (canvas.height = window.innerHeight);

    window.addEventListener('resize', () => {
      width = canvas.width = window.innerWidth;
      height = canvas.height = window.innerHeight;
    });

    const particles = [];
    const particleCount = 42;
    for (let i = 0; i < particleCount; i++) {
      particles.push({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.4,
        vy: (Math.random() - 0.5) * 0.4,
        radius: Math.random() * 2 + 1,
        color: Math.random() > 0.5 ? 'rgba(0, 245, 255, ' : 'rgba(123, 47, 255, ',
        alpha: Math.random() * 0.5 + 0.2,
      });
    }

    function animate() {
      ctx.clearRect(0, 0, width, height);
      for (let i = 0; i < particleCount; i++) {
        const p = particles[i];
        p.x += p.vx;
        p.y += p.vy;
        if (p.x < 0 || p.x > width) p.vx *= -1;
        if (p.y < 0 || p.y > height) p.vy *= -1;

        ctx.beginPath();
        ctx.arc(p.x, p.y, p.radius, 0, Math.PI * 2);
        ctx.fillStyle = p.color + p.alpha + ')';
        ctx.fill();

        for (let j = i + 1; j < particleCount; j++) {
          const p2 = particles[j];
          const dx = p.x - p2.x;
          const dy = p.y - p2.y;
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < 120) {
            ctx.beginPath();
            ctx.moveTo(p.x, p.y);
            ctx.lineTo(p2.x, p2.y);
            ctx.strokeStyle = `rgba(0, 245, 255, ${0.14 * (1 - dist / 120)})`;
            ctx.lineWidth = 0.6;
            ctx.stroke();
          }
        }
      }
      requestAnimationFrame(animate);
    }
    animate();
  }

  function mountAppShell(activePage) {
    const user = getCurrentUser() || { name: 'User', email: '' };
    const initial = (user.name || user.email || 'U').trim().charAt(0).toUpperCase() || 'U';
    const navItems = [
      { id: 'dashboard', href: 'index.html', icon: 'fa-chart-pie', label: 'DASHBOARD' },
      { id: 'digital-twin', href: 'digital-twin.html', icon: 'fa-cube', label: 'DIGITAL TWIN' },
      { id: 'predictions', href: 'predictions.html', icon: 'fa-wand-magic-sparkles', label: 'AI PREDICTOR' },
      { id: 'batches', href: 'batches.html', icon: 'fa-vials', label: 'BATCHES' },
      { id: 'simulation', href: 'simulation.html', icon: 'fa-diagram-project', label: 'MONTE CARLO' },
      { id: 'reports', href: 'reports.html', icon: 'fa-file-pdf', label: 'REPORTS' },
      { id: 'assistant', href: 'assistant.html', icon: 'fa-robot', label: 'LLAMA 3 AI' },
      { id: 'admin', href: 'admin.html', icon: 'fa-sliders', label: 'ADMIN' },
    ];

    const headerHost = document.getElementById('app-navbar-host');
    if (headerHost) {
      headerHost.innerHTML = `
        <header class="navbar">
          <a href="index.html" class="nav-brand" style="text-decoration:none;color:inherit;">
            <div class="brand-logo"><i class="fa-solid fa-atom pulse-glow"></i></div>
            <div class="brand-text">
              <span class="brand-title">PHARMATWIN <span class="accent-cyan">AI</span></span>
              <span class="brand-subtitle"><i class="fa-solid fa-circle status-dot"></i> MULTI-PAGE REAL-TIME PLATFORM</span>
            </div>
          </a>

          <nav class="nav-links">
            ${navItems
              .map(
                (item) => `
                  <a href="${item.href}" class="nav-btn ${activePage === item.id ? 'active' : ''}">
                    <i class="fa-solid ${item.icon}"></i>
                    <span>${item.label}</span>
                  </a>`
              )
              .join('')}
          </nav>

          <div class="nav-actions">
            <div class="api-status-badge" id="llama-status-badge" title="Llama 3 AI Engine Status">
              <span class="status-indicator" style="background:#7B2FFF;"></span> <span>Llama 3 Checking...</span>
            </div>
            <div class="api-status-badge" id="api-status" title="Real-Time Sync Status">
              <span class="status-indicator live"></span> <span>Syncing...</span>
            </div>
            <div class="user-pill" title="${escapeHtml(user.email || user.name)}">
              <span class="user-avatar" style="width:26px;height:26px;font-size:0.75rem;">${escapeHtml(initial)}</span>
              <span>${escapeHtml(user.name || 'User')}</span>
            </div>
            <button class="btn btn-outline" id="logout-btn" title="Sign Out" style="padding: 0.45rem 0.8rem; font-size: 0.7rem;">
              <i class="fa-solid fa-right-from-bracket"></i> Sign Out
            </button>
          </div>
        </header>
        <div id="toast-stack" class="toast-stack"></div>
      `;

      document.getElementById('logout-btn')?.addEventListener('click', signOutUser);
    }

    if (activePage !== 'assistant') {
      const chatHost = document.getElementById('floating-chat-host');
      if (chatHost) {
        chatHost.innerHTML = `
          <button class="fab-chat" id="open-chat-fab" title="Open Llama 3 AI Assistant">
            <i class="fa-solid fa-comment-dots"></i>
          </button>
          <div class="chat-drawer" id="chat-drawer">
            <div class="chat-header">
              <div class="chat-header-title">
                <i class="fa-solid fa-sparkles accent-cyan"></i>
                <span>LLAMA 3 · PHARMATWIN AI</span>
              </div>
              <div style="display:flex;align-items:center;gap:0.6rem;">
                <a href="assistant.html" title="Open Full AI Page" style="color:var(--neon-cyan);font-size:0.85rem;"><i class="fa-solid fa-up-right-from-square"></i></a>
                <button class="chat-close-btn" id="close-chat-btn"><i class="fa-solid fa-xmark"></i></button>
              </div>
            </div>
            <div class="chat-messages" id="chat-messages-container">
              <div class="message assistant">
                <div class="msg-avatar"><i class="fa-solid fa-robot"></i></div>
                <div class="msg-body"><p>Ask Llama 3 about drug stability, formulations, or alternatives.</p></div>
              </div>
            </div>
            <div class="chat-input-area">
              <input type="text" id="chat-input-field" placeholder="Ask Llama 3 about stability, drugs...">
              <button id="send-chat-btn"><i class="fa-solid fa-paper-plane"></i></button>
            </div>
          </div>
        `;
        initFloatingChat();
      }
    }
  }

  function updateLlamaBadge(llama) {
    const badge = document.getElementById('llama-status-badge');
    if (!badge) return;
    if (llama && llama.available) {
      badge.innerHTML = `<span class="status-indicator live"></span> <span>Llama 3 (${escapeHtml(llama.model || 'llama3')})</span>`;
      badge.style.borderColor = 'rgba(0, 255, 136, 0.35)';
    } else {
      badge.innerHTML = `<span class="status-indicator" style="background:#FFD60A;"></span> <span>Llama 3 Standby</span>`;
      badge.style.borderColor = 'rgba(255, 214, 10, 0.35)';
    }
  }

  function updateSyncBadge(connected, clients) {
    const badge = document.getElementById('api-status');
    if (!badge) return;
    if (connected) {
      let countLabel = '';
      if (clients) {
        const w = clients.web ?? 0;
        const a = clients.app ?? 0;
        countLabel = a > 0 ? ` (W:${w} · A:${a})` : ` (${clients.total || 1} live)`;
      }
      badge.innerHTML = `<span class="status-indicator live"></span> <span>Synced${countLabel}</span>`;
      badge.style.borderColor = 'rgba(0, 255, 136, 0.35)';
    } else {
      badge.innerHTML = `<span class="status-indicator" style="background:#FFD60A;"></span> <span>Reconnecting...</span>`;
      badge.style.borderColor = 'rgba(255, 214, 10, 0.35)';
    }
  }

  async function checkApiHealth() {
    try {
      const res = await fetch(`${API_BASE_URL}/health`);
      if (!res.ok) return null;
      const data = await res.json();
      updateLlamaBadge(data.llama);
      return data;
    } catch {
      updateLlamaBadge({ available: false });
      return null;
    }
  }

  function initRealtimeSync(onEvent) {
    const token = getToken();
    if (!WS_SYNC_URL || !token) return;
    if (syncSocket && (syncSocket.readyState === WebSocket.OPEN || syncSocket.readyState === WebSocket.CONNECTING)) {
      return;
    }

    const sep = WS_SYNC_URL.includes('?') ? '&' : '?';
    const authedWsUrl = `${WS_SYNC_URL}${sep}token=${encodeURIComponent(token)}`;

    try {
      syncSocket = new WebSocket(authedWsUrl);
    } catch {
      scheduleWsReconnect(onEvent);
      return;
    }

    syncSocket.onopen = () => updateSyncBadge(true, null);
    syncSocket.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.clients) updateSyncBadge(true, msg.clients);
        if (msg.type === 'sync_connected' && msg.payload) {
          latestSyncSnapshot = msg.payload;
          if (msg.payload.llama_status) updateLlamaBadge(msg.payload.llama_status);
          if (msg.payload.clients) updateSyncBadge(true, msg.payload.clients);
          if (document.getElementById('chat-messages-container')) {
            loadChatHistoryInto('chat-messages-container');
          }
        } else if (msg.type === 'clients_updated') {
          updateSyncBadge(true, msg.payload);
        } else if (msg.type === 'chat_message' && msg.payload) {
          const p = msg.payload;
          const key = `${p.role}|${p.created_at || ''}|${(p.content || '').slice(0, 60)}`;
          if (!renderedChatKeys.has(key)) {
            appendChatToContainer('chat-messages-container', p.role, p.content, p.source || 'Llama 3', key);
          }
        }
        if (typeof onEvent === 'function') onEvent(msg);
      } catch (err) {
        console.warn('Invalid WS message', err);
      }
    };
    syncSocket.onclose = () => {
      updateSyncBadge(false, null);
      if (getToken()) scheduleWsReconnect(onEvent);
    };
    syncSocket.onerror = () => updateSyncBadge(false, null);
  }

  function scheduleWsReconnect(onEvent) {
    if (wsReconnectTimer) clearTimeout(wsReconnectTimer);
    wsReconnectTimer = setTimeout(() => initRealtimeSync(onEvent), 3000);
  }

  function sendWsEvent(type, payload) {
    if (syncSocket && syncSocket.readyState === WebSocket.OPEN) {
      syncSocket.send(JSON.stringify({ type, payload, source: 'web' }));
      return true;
    }
    return false;
  }

  function appendChatToContainer(containerId, sender, text, source = 'Llama 3', dedupKey = null) {
    const container = document.getElementById(containerId);
    if (!container) return;
    if (dedupKey) renderedChatKeys.add(dedupKey);
    const lastText = container.lastElementChild?.querySelector('.msg-body p')?.textContent || '';
    if (lastText.trim() === String(text || '').trim()) return;
    const msgDiv = document.createElement('div');
    msgDiv.className = `message ${sender === 'user' ? 'user' : 'assistant'}`;
    const badge =
      sender !== 'user' && source
        ? `<div style="font-size:0.65rem;color:var(--neon-cyan);margin-bottom:0.25rem;font-family:var(--font-display);">${escapeHtml(source)}</div>`
        : '';
    msgDiv.innerHTML = `
      <div class="msg-avatar"><i class="fa-solid fa-${sender === 'user' ? 'user' : 'robot'}"></i></div>
      <div class="msg-body">${badge}<p>${formatMarkdown(text)}</p></div>
    `;
    container.appendChild(msgDiv);
    container.scrollTop = container.scrollHeight;
  }

  async function loadChatHistoryInto(containerId) {
    try {
      const res = await apiFetch('/chat/history?limit=25');
      if (!res.ok) return;
      const rows = await res.json();
      rows.forEach((m) => {
        const key = `${m.role}|${m.created_at || ''}|${(m.content || '').slice(0, 60)}`;
        if (!renderedChatKeys.has(key)) {
          appendChatToContainer(containerId, m.role, m.content, m.source || 'Llama 3', key);
        }
      });
    } catch {
      // ignore
    }
  }

  async function sendChatMessage(containerId, inputId) {
    const input = document.getElementById(inputId);
    if (!input) return;
    const message = input.value.trim();
    if (!message) return;

    const userKey = `user|local|${Date.now()}|${message.slice(0, 40)}`;
    appendChatToContainer(containerId, 'user', message, 'You', userKey);
    chatHistory.push({ role: 'user', content: message });
    input.value = '';

    const container = document.getElementById(containerId);
    const typingId = 'typing-' + Date.now();
    if (container) {
      const div = document.createElement('div');
      div.id = typingId;
      div.className = 'message assistant';
      div.innerHTML = `<div class="msg-avatar"><i class="fa-solid fa-robot"></i></div><div class="msg-body"><p><i class="fa-solid fa-spinner fa-spin"></i> Llama 3 is thinking...</p></div>`;
      container.appendChild(div);
      container.scrollTop = container.scrollHeight;
    }

    try {
      const res = await apiFetch('/chat/ask', {
        method: 'POST',
        body: JSON.stringify({ message, history: chatHistory.slice(-10), client: 'web' }),
      });
      document.getElementById(typingId)?.remove();
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.reply) {
        const replyKey = `assistant|local|${Date.now()}|${(data.reply || '').slice(0, 40)}`;
        appendChatToContainer(containerId, 'assistant', data.reply, data.source || 'Llama 3', replyKey);
        chatHistory.push({ role: 'assistant', content: data.reply });
        return data;
      }
      const errDetail = data.detail || `Server returned HTTP ${res.status}`;
      appendChatToContainer(containerId, 'assistant', `Could not process request: ${errDetail}`, 'Notice');
      return null;
    } catch (err) {
      document.getElementById(typingId)?.remove();
      appendChatToContainer(containerId, 'assistant', `Could not reach backend: ${err?.message || 'Network error'}`, 'Connection Notice');
      return null;
    }
  }

  function initFloatingChat() {
    const drawer = document.getElementById('chat-drawer');
    document.getElementById('open-chat-fab')?.addEventListener('click', () => {
      drawer?.classList.add('open');
      loadChatHistoryInto('chat-messages-container');
    });
    document.getElementById('close-chat-btn')?.addEventListener('click', () => drawer?.classList.remove('open'));
    document.getElementById('send-chat-btn')?.addEventListener('click', () =>
      sendChatMessage('chat-messages-container', 'chat-input-field')
    );
    document.getElementById('chat-input-field')?.addEventListener('keypress', (e) => {
      if (e.key === 'Enter') sendChatMessage('chat-messages-container', 'chat-input-field');
    });
  }

  function setAuthSession(tokenOrData, userObj) {
    if (typeof tokenOrData === 'object' && tokenOrData !== null) {
      saveAuthSession(tokenOrData);
      return;
    }
    const u = userObj || {};
    saveAuthSession({
      access_token: tokenOrData || '',
      refresh_token: getRefreshToken(),
      user_id: u.id || u.user_id || '',
      name: u.name || 'User',
      email: u.email || '',
      role: u.role || 'researcher',
    });
  }

  async function downloadReportPdf(reportRef, fallbackFilename) {
    if (!reportRef) {
      showToast('Report ID is not available yet', 'error');
      return false;
    }
    try {
      const res = await apiFetch(`/reports/${encodeURIComponent(reportRef)}/pdf`, { method: 'GET' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = fallbackFilename || `PharmaTwin_Report_${reportRef}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      showToast(`Downloaded ${a.download}`);
      return true;
    } catch (err) {
      showToast(`PDF download failed: ${err.message}`, 'error');
      return false;
    }
  }

  window.PharmaCore = {
    get apiBaseUrl() { return API_BASE_URL; },
    get wsSyncUrl() { return WS_SYNC_URL; },
    get latestSyncSnapshot() { return latestSyncSnapshot; },
    getToken,
    getCurrentUser,
    initParticleCanvas,
    initBackgroundParticles: initParticleCanvas,
    resolveEndpoints,
    requireAuth,
    redirectIfAuthed,
    mountAppShell,
    apiFetch,
    saveAuthSession,
    setAuthSession,
    clearAuthSession,
    signOutUser,
    checkApiHealth,
    initRealtimeSync,
    sendWsEvent,
    updateLlamaBadge,
    updateSyncBadge,
    loadChatHistoryInto,
    sendChatMessage,
    appendChatToContainer,
    escapeHtml,
    formatMarkdown,
    formatTimestamp,
    clampVal,
    showToast,
    downloadReportPdf,
  };
})();
