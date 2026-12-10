const STORAGE_KEY = 'acessibus_admin_token';
let currentTab = 'overview';
let currentLogLevel = 'ALL';
let currentTokenDays = 30;

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function getToken() {
  return sessionStorage.getItem(STORAGE_KEY) || '';
}

function setToken(token) {
  if (token) sessionStorage.setItem(STORAGE_KEY, token);
  else sessionStorage.removeItem(STORAGE_KEY);
}

let toastTimer = null;
function showToast(msg, isError = false) {
  const el = $('#toast');
  el.textContent = msg;
  el.style.borderColor = isError ? 'var(--danger)' : 'var(--primary)';
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3500);
}

function escapeHtml(str) {
  return String(str ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function formatUptime(sec) {
  const s = Number(sec) || 0;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${rem}s`;
  return `${rem}s`;
}

async function api(path, options = {}) {
  const token = getToken();
  const res = await fetch(`./${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
      ...(options.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401) {
      setToken('');
      updateAuthVisibility();
    }
    throw new Error(data.detail || `Erro HTTP ${res.status}`);
  }
  return data;
}

function updateAuthVisibility() {
  const hasToken = Boolean(getToken());
  $('#panel-main').hidden = !hasToken;
  $('#panel-empty').hidden = hasToken;
  if (!hasToken) {
    $('#status-dot').className = 'dot';
  }
}

async function renderOverview() {
  const data = await api('overview');
  const dot = $('#status-dot');
  dot.className = data.maintenance ? 'dot maintenance' : 'dot online';

  $('#tab-overview').innerHTML = `
    <div class="grid">
      <div class="card">
        <div class="kpi-label">Status</div>
        <div class="kpi-value">${data.maintenance ? 'Manutenção' : 'Online'}</div>
        <div class="kpi-sub">Uptime: ${formatUptime(data.uptime_sec)}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Chamadas de Voz Ativas</div>
        <div class="kpi-value">${data.active_audio_sessions}</div>
        <div class="kpi-sub">Sessões salvas: ${data.persisted_sessions}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Modelo de Áudio</div>
        <div class="kpi-value" style="font-size:1.05rem">${escapeHtml(data.audio_model)}</div>
        <div class="kpi-sub">Texto: ${escapeHtml(data.text_model)}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Usuários Cadastrados</div>
        <div class="kpi-value">${data.users_count}</div>
        <div class="kpi-sub">SQLite · Cadastro ${data.allow_registration ? 'aberto' : 'fechado'}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Cache Maps (Hit Rate)</div>
        <div class="kpi-value">${data.maps_cache ? `${data.maps_cache.hit_rate_pct}%` : '0%'}</div>
        <div class="kpi-sub">${data.maps_cache ? `${data.maps_cache.hits} hits · ${data.maps_cache.misses} misses · ${data.maps_cache.place_ids_cached} Place IDs` : 'Sem dados'}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Telemetria Anonimizada</div>
        <div class="kpi-value">${data.telemetry_samples ?? 0}</div>
        <div class="kpi-sub">${data.telemetry_lines ?? 0} linha(s) com tempos reais · Auth rotas: ${data.require_auth ? 'Obrigatório' : 'Opcional'}</div>
      </div>
      <div class="card">
        <div class="kpi-label">Latência Média (APIs)</div>
        <div class="kpi-value" style="font-size:1.15rem">${data.latencies?.maps_routes?.count ? `${data.latencies.maps_routes.avg_ms} ms` : '—'}</div>
        <div class="kpi-sub">Routes p95: ${data.latencies?.maps_routes?.p95_ms ?? 0} ms · Places: ${data.latencies?.maps_places?.avg_ms ?? 0} ms · Urbes: ${data.latencies?.urbes?.avg_ms ?? 0} ms</div>
      </div>
      <div class="card">
        <div class="kpi-label">Tokens (30 dias)</div>
        <div class="kpi-value">${Number(data.tokens_30d_total ?? 0).toLocaleString('pt-BR')}</div>
        <div class="kpi-sub">${Number(data.tokens_30d_requests ?? 0).toLocaleString('pt-BR')} chamadas · Logfire: ${data.logfire_enabled ? 'Ativo' : 'Off'}</div>
      </div>
    </div>

    <div class="card">
      <h3>Ações Rápidas do Servidor</h3>
      <p class="hint">O modo manutenção bloqueia novas mensagens de chat temporariamente. O backup baixa uma cópia consistente (WAL-safe) do banco SQLite.</p>
      <div class="actions-row">
        <button id="btn-toggle-reg" class="btn ${data.allow_registration ? 'btn-warning' : 'btn-primary'}" type="button">
          ${data.allow_registration ? 'Desabilitar Cadastro de Contas' : 'Habilitar Cadastro de Contas'}
        </button>
        <button id="btn-toggle-auth" class="btn ${data.require_auth ? 'btn-warning' : ''}" type="button">
          ${data.require_auth ? 'Auth nas Rotas: Obrigatório' : 'Auth nas Rotas: Opcional'}
        </button>
        <button id="btn-backup-db" class="btn btn-primary" type="button">Baixar Backup (.db)</button>
        <button id="btn-export-csv" class="btn" type="button">Exportar Telemetria (.csv)</button>
        <button id="btn-clear-cache" class="btn" type="button">Limpar Cache (Urbes + Maps)</button>
        <button id="btn-toggle-maint" class="btn btn-warning" type="button">
          ${data.maintenance ? 'Desativar Modo Manutenção' : 'Ativar Modo Manutenção'}
        </button>
        <button id="btn-restart-srv" class="btn btn-danger" type="button">Reiniciar Backend</button>
      </div>
    </div>
  `;

  $('#btn-toggle-reg').onclick = async () => {
    try {
      await api('registration', {
        method: 'POST',
        body: JSON.stringify({ enabled: !data.allow_registration }),
      });
      showToast(`Cadastro público de contas ${!data.allow_registration ? 'habilitado' : 'desabilitado'}.`);
      await renderOverview();
    } catch (e) {
      showToast(e.message, true);
    }
  };

  $('#btn-toggle-auth').onclick = async () => {
    const next = !data.require_auth;
    if (next && !confirm('Exigir token Bearer em todas as rotas de usuário (/chat, /favorites, /update-position, /ws)? Certifique-se de que o frontend já envia o token.')) return;
    try {
      await api('require-auth', {
        method: 'POST',
        body: JSON.stringify({ enabled: next }),
      });
      showToast(`Proteção obrigatória por token ${next ? 'ativada' : 'desativada'}.`);
      await renderOverview();
    } catch (e) {
      showToast(e.message, true);
    }
  };

  $('#btn-backup-db').onclick = async () => {
    try {
      const res = await fetch('./backup', {
        headers: { Authorization: `Bearer ${getToken()}` },
      });
      if (!res.ok) throw new Error(`Erro HTTP ${res.status} ao gerar backup`);
      const blob = await res.blob();
      const cd = res.headers.get('content-disposition') || '';
      const m = cd.match(/filename="?([^"]+)"?/i);
      const fname = m ? m[1] : 'acessibus-backup.db';
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(`Backup ${fname} baixado com sucesso.`);
    } catch (e) {
      showToast(e.message, true);
    }
  };

  $('#btn-export-csv').onclick = async () => {
    try {
      const res = await fetch('./telemetry/csv', {
        headers: { Authorization: `Bearer ${getToken()}` },
      });
      if (!res.ok) throw new Error(`Erro HTTP ${res.status} ao exportar CSV`);
      const blob = await res.blob();
      const cd = res.headers.get('content-disposition') || '';
      const m = cd.match(/filename="?([^"]+)"?/i);
      const fname = m ? m[1] : 'acessibus-telemetry.csv';
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(`CSV ${fname} exportado.`);
    } catch (e) {
      showToast(e.message, true);
    }
  };

  $('#btn-clear-cache').onclick = async () => {
    try {
      await api('cache/clear', { method: 'POST' });
      showToast('Caches da Urbes e Google Maps limpos.');
      await renderOverview();
    } catch (e) {
      showToast(e.message, true);
    }
  };

  $('#btn-toggle-maint').onclick = async () => {
    try {
      await api('maintenance', {
        method: 'POST',
        body: JSON.stringify({ enabled: !data.maintenance }),
      });
      showToast(`Modo manutenção ${!data.maintenance ? 'ativado' : 'desativado'}.`);
      await renderOverview();
    } catch (e) {
      showToast(e.message, true);
    }
  };

  $('#btn-restart-srv').onclick = async () => {
    if (!confirm('Reiniciar o backend agora? Chamadas de voz abertas serão desconectadas.')) return;
    try {
      await api('restart', { method: 'POST' });
      showToast('Backend reiniciando... aguardando reconexão.');
      setTimeout(() => loadCurrentTab(), 3000);
    } catch (e) {
      showToast(e.message, true);
    }
  };
}

async function renderEnv() {
  const data = await api('env');
  const fieldsHtml = data.items.map((item) => `
    <div class="field">
      <label for="env-${escapeHtml(item.key)}">
        <span>${escapeHtml(item.label)}</span>
        <code>${escapeHtml(item.key)}</code>
      </label>
      <input
        id="env-${escapeHtml(item.key)}"
        name="${escapeHtml(item.key)}"
        type="${item.secret ? 'password' : 'text'}"
        value="${item.secret ? '' : escapeHtml(item.value)}"
        placeholder="${item.secret ? (item.configured ? `Atual: ${escapeHtml(item.value)} (deixe vazio para manter)` : 'Não configurada') : ''}"
        autocomplete="off"
      >
    </div>
  `).join('');

  $('#tab-env').innerHTML = `
    <div class="card">
      <h3>Variáveis de Ambiente em Tempo Real</h3>
      <p class="hint">As alterações são aplicadas imediatamente nos agentes (modelos e Google Maps) e persistidas no volume <code>sessions/runtime_env.json</code>. Chaves secretas deixadas em branco permanecem inalteradas.</p>
      <form id="env-form" class="form-grid">
        ${fieldsHtml}
        <div class="actions-row">
          <button type="submit" class="btn btn-primary">Salvar e Aplicar Agora</button>
        </div>
      </form>
    </div>
  `;

  $('#env-form').onsubmit = async (e) => {
    e.preventDefault();
    const formData = new FormData(e.target);
    const updates = {};
    for (const [k, v] of formData.entries()) {
      updates[k] = String(v);
    }
    try {
      const res = await api('env', {
        method: 'POST',
        body: JSON.stringify({ updates }),
      });
      const count = Object.keys(res.changed || {}).length;
      showToast(count > 0 ? `${count} variável(is) atualizada(s) e recarregada(s)!` : 'Nenhuma variável alterada.');
      await renderEnv();
    } catch (err) {
      showToast(err.message, true);
    }
  };
}

async function renderSessions() {
  const data = await api('sessions');
  const rows = data.sessions.length
    ? data.sessions.map((s) => `
        <tr>
          <td><code>${escapeHtml(s.session_id)}</code></td>
          <td><span class="badge ${s.audio_connected ? 'ok' : ''}">${s.audio_connected ? 'Áudio Live' : 'Inativa'}</span></td>
          <td>${s.user_lat != null ? `${Number(s.user_lat).toFixed(5)}, ${Number(s.user_lng).toFixed(5)}` : '—'}</td>
          <td>${s.target_lat != null ? `${Number(s.target_lat).toFixed(5)}, ${Number(s.target_lng).toFixed(5)}` : '—'}</td>
          <td>
            <button class="btn btn-inject" data-sid="${escapeHtml(s.session_id)}" type="button">Enviar Alerta GPS</button>
          </td>
        </tr>
      `).join('')
    : `<tr><td colspan="5" style="color:var(--muted);text-align:center;">Nenhuma sessão de voz ativa no momento.</td></tr>`;

  $('#tab-sessions').innerHTML = `
    <div class="card">
      <h3>Sessões de Voz em Tempo Real</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Session ID</th>
              <th>Status</th>
              <th>GPS Usuário</th>
              <th>Destino</th>
              <th>Ação</th>
            </tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>
  `;

  $$('.btn-inject').forEach((btn) => {
    btn.onclick = async () => {
      const sid = btn.dataset.sid;
      const msg = prompt(`Mensagem de aproximação para a sessão ${sid}:`, 'Atenção! Você está a cerca de 150 metros do seu ponto de descida.');
      if (!msg) return;
      try {
        await api(`sessions/${encodeURIComponent(sid)}/inject`, {
          method: 'POST',
          body: JSON.stringify({ message: msg }),
        });
        showToast(`Alerta enviado para ${sid}.`);
      } catch (e) {
        showToast(e.message, true);
      }
    };
  });
}

async function renderUsers() {
  const data = await api('users');
  const rows = data.users.map((u) => `
    <tr>
      <td><code>${escapeHtml(u.username)}</code></td>
      <td>${escapeHtml(u.name)}</td>
      <td>
        <button class="btn btn-danger btn-del-user" data-user="${escapeHtml(u.username)}" type="button">Remover</button>
      </td>
    </tr>
  `).join('');

  $('#tab-users').innerHTML = `
    <div class="card" style="margin-bottom:1.25rem;">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;">
        <div>
          <h3 style="margin:0 0 0.25rem 0;">Cadastro Público de Contas (<code>POST /register</code>)</h3>
          <p class="hint" style="margin:0;">Status atual: <strong>${data.allow_registration ? 'Habilitado (aberto)' : 'Desabilitado (somente admin cria contas)'}</strong></p>
        </div>
        <button id="btn-users-toggle-reg" class="btn ${data.allow_registration ? 'btn-warning' : 'btn-primary'}" type="button">
          ${data.allow_registration ? 'Desabilitar Cadastro' : 'Habilitar Cadastro'}
        </button>
      </div>
    </div>

    <div class="card" style="margin-bottom:1.25rem;">
      <h3>Adicionar Usuário</h3>
      <form id="user-form" class="form-grid" style="grid-template-columns:repeat(auto-fit,minmax(180px,1fr));align-items:end;">
        <div class="field">
          <label for="u-username">Usuário</label>
          <input id="u-username" name="username" required minlength="2" placeholder="ex: joao">
        </div>
        <div class="field">
          <label for="u-name">Nome</label>
          <input id="u-name" name="name" required minlength="2" placeholder="ex: João Silva">
        </div>
        <div class="field">
          <label for="u-pass">Senha</label>
          <input id="u-pass" name="password" type="password" required minlength="4" placeholder="Mín. 4 caracteres">
        </div>
        <button type="submit" class="btn btn-primary">Criar Usuário</button>
      </form>
    </div>

    <div class="card">
      <h3>Usuários Cadastrados (${data.users.length})</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Username</th><th>Nome</th><th>Ação</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>
  `;

  $('#btn-users-toggle-reg').onclick = async () => {
    try {
      await api('registration', {
        method: 'POST',
        body: JSON.stringify({ enabled: !data.allow_registration }),
      });
      showToast(`Cadastro público de contas ${!data.allow_registration ? 'habilitado' : 'desabilitado'}.`);
      await renderUsers();
    } catch (err) {
      showToast(err.message, true);
    }
  };

  $('#user-form').onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('users', {
        method: 'POST',
        body: JSON.stringify({
          username: fd.get('username'),
          name: fd.get('name'),
          password: fd.get('password'),
        }),
      });
      showToast('Usuário criado com sucesso.');
      await renderUsers();
    } catch (err) {
      showToast(err.message, true);
    }
  };

  $$('.btn-del-user').forEach((btn) => {
    btn.onclick = async () => {
      const username = btn.dataset.user;
      if (!confirm(`Remover o usuário "${username}"?`)) return;
      try {
        await api(`users/${encodeURIComponent(username)}`, { method: 'DELETE' });
        showToast(`Usuário "${username}" removido.`);
        await renderUsers();
      } catch (err) {
        showToast(err.message, true);
      }
    };
  });
}

async function renderTokens() {
  const data = await api(`tokens?days=${encodeURIComponent(currentTokenDays)}`);
  const fmt = (n) => Number(n || 0).toLocaleString('pt-BR');

  const periods = [
    [1, '24h'],
    [7, '7 dias'],
    [30, '30 dias'],
    [0, 'Tudo'],
  ];
  const periodBtns = periods.map(([val, lbl]) => `
    <button type="button" class="btn ${currentTokenDays === val ? 'btn-primary' : ''} btn-token-days" data-days="${val}">${lbl}</button>
  `).join('');

  const userRows = data.by_user.length
    ? data.by_user.map((u) => `
        <tr>
          <td><code>${escapeHtml(u.user_id)}</code></td>
          <td>${fmt(u.requests)}</td>
          <td>${fmt(u.input_tokens)}</td>
          <td>${fmt(u.output_tokens)}</td>
          <td><strong>${fmt(u.total_tokens)}</strong></td>
        </tr>
      `).join('')
    : `<tr><td colspan="5" style="color:var(--muted);text-align:center;">Nenhum consumo registrado neste período.</td></tr>`;

  const modelRows = data.by_model.length
    ? data.by_model.map((m) => `
        <tr>
          <td><code>${escapeHtml(m.model)}</code></td>
          <td><span class="badge">${escapeHtml(m.channel)}</span></td>
          <td>${fmt(m.requests)}</td>
          <td>${fmt(m.input_tokens)}</td>
          <td>${fmt(m.output_tokens)}</td>
          <td><strong>${fmt(m.total_tokens)}</strong></td>
        </tr>
      `).join('')
    : `<tr><td colspan="6" style="color:var(--muted);text-align:center;">Nenhum consumo registrado neste período.</td></tr>`;

  const userModelRows = data.by_user_model.length
    ? data.by_user_model.map((r) => `
        <tr>
          <td><code>${escapeHtml(r.user_id)}</code></td>
          <td><code>${escapeHtml(r.model)}</code></td>
          <td><span class="badge">${escapeHtml(r.channel)}</span></td>
          <td>${fmt(r.requests)}</td>
          <td>${fmt(r.input_tokens)}</td>
          <td>${fmt(r.output_tokens)}</td>
          <td><strong>${fmt(r.total_tokens)}</strong></td>
        </tr>
      `).join('')
    : `<tr><td colspan="7" style="color:var(--muted);text-align:center;">Sem dados detalhados neste período.</td></tr>`;

  $('#tab-tokens').innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;margin-bottom:1rem;">
      <div class="hint" style="margin:0;">Pydantic Logfire: <strong>${data.logfire_enabled ? 'Conectado (enviando traces ADK/FastAPI/httpx)' : 'Desativado (configure LOGFIRE_TOKEN no .env)'}</strong></div>
      <div class="actions-row">${periodBtns}</div>
    </div>

    <div class="grid" style="margin-bottom:1.25rem;">
      <div class="card">
        <div class="kpi-label">Total de Tokens</div>
        <div class="kpi-value">${fmt(data.totals.total_tokens)}</div>
        <div class="kpi-sub">${fmt(data.totals.requests)} chamadas LLM</div>
      </div>
      <div class="card">
        <div class="kpi-label">Tokens de Entrada (Input)</div>
        <div class="kpi-value">${fmt(data.totals.input_tokens)}</div>
        <div class="kpi-sub">Prompts + áudio/contexto</div>
      </div>
      <div class="card">
        <div class="kpi-label">Tokens de Saída (Output)</div>
        <div class="kpi-value">${fmt(data.totals.output_tokens)}</div>
        <div class="kpi-sub">Respostas + tool calls</div>
      </div>
    </div>

    <div class="card" style="margin-bottom:1.25rem;">
      <h3>Consumo por Usuário</h3>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Usuário</th><th>Chamadas</th><th>Entrada</th><th>Saída</th><th>Total</th></tr></thead>
          <tbody>${userRows}</tbody>
        </table>
      </div>
    </div>

    <div class="card" style="margin-bottom:1.25rem;">
      <h3>Consumo por Modelo</h3>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Modelo</th><th>Canal</th><th>Chamadas</th><th>Entrada</th><th>Saída</th><th>Total</th></tr></thead>
          <tbody>${modelRows}</tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h3>Detalhamento: Usuário × Modelo</h3>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Usuário</th><th>Modelo</th><th>Canal</th><th>Chamadas</th><th>Entrada</th><th>Saída</th><th>Total</th></tr></thead>
          <tbody>${userModelRows}</tbody>
        </table>
      </div>
    </div>
  `;

  $$('.btn-token-days').forEach((btn) => {
    btn.onclick = () => {
      currentTokenDays = Number(btn.dataset.days);
      renderTokens();
    };
  });
}

async function renderLogs() {
  const data = await api(`logs?level=${encodeURIComponent(currentLogLevel)}&limit=100`);
  const badgeClass = (lvl) => (lvl === 'ERROR' ? 'err' : lvl === 'WARN' ? 'warn' : 'ok');
  const rows = data.logs.length
    ? data.logs.map((entry) => `
        <tr>
          <td style="white-space:nowrap;">${new Date(entry.ts * 1000).toLocaleString('pt-BR')}</td>
          <td><span class="badge ${badgeClass(entry.level)}">${escapeHtml(entry.level)}</span></td>
          <td><code>${escapeHtml(entry.source)}</code></td>
          <td style="word-break:break-word;">${escapeHtml(entry.message)}</td>
        </tr>
      `).join('')
    : `<tr><td colspan="4" style="color:var(--muted);text-align:center;">Nenhum log encontrado para este filtro.</td></tr>`;

  const levels = [
    ['ALL', 'Todos'],
    ['ERROR', 'Erros'],
    ['WARN', 'Avisos'],
    ['INFO', 'Info'],
  ];
  const filterBtns = levels.map(([val, lbl]) => `
    <button type="button" class="btn ${currentLogLevel === val ? 'btn-primary' : ''} btn-log-filter" data-lvl="${val}">${lbl}</button>
  `).join('');

  $('#tab-logs').innerHTML = `
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;margin-bottom:1rem;">
        <h3 style="margin:0;">Logs do Backend em Tempo Real</h3>
        <div class="actions-row">${filterBtns}</div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Data/Hora</th><th>Nível</th><th>Origem</th><th>Mensagem</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>
  `;

  $$('.btn-log-filter').forEach((btn) => {
    btn.onclick = () => {
      currentLogLevel = btn.dataset.lvl;
      renderLogs();
    };
  });
}

async function renderAudit() {
  const data = await api('audit');
  const rows = data.events.length
    ? data.events.map((ev) => `
        <tr>
          <td>${new Date(ev.ts * 1000).toLocaleString('pt-BR')}</td>
          <td><span class="badge">${escapeHtml(ev.action)}</span></td>
          <td>${escapeHtml(ev.detail)}</td>
          <td><code>${escapeHtml(ev.ip)}</code></td>
        </tr>
      `).join('')
    : `<tr><td colspan="4" style="color:var(--muted);text-align:center;">Nenhum evento registrado nesta execução.</td></tr>`;

  $('#tab-audit').innerHTML = `
    <div class="card">
      <h3>Log de Auditoria Administrativa</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Data/Hora</th><th>Ação</th><th>Detalhe</th><th>IP</th></tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>
  `;
}

async function loadCurrentTab() {
  if (!getToken()) {
    updateAuthVisibility();
    return;
  }
  try {
    if (currentTab === 'overview') await renderOverview();
    else if (currentTab === 'env') await renderEnv();
    else if (currentTab === 'sessions') await renderSessions();
    else if (currentTab === 'users') await renderUsers();
    else if (currentTab === 'tokens') await renderTokens();
    else if (currentTab === 'logs') await renderLogs();
    else if (currentTab === 'audit') await renderAudit();
  } catch (err) {
    showToast(err.message, true);
  }
}

function openTokenDialog() {
  $('#input-token').value = getToken();
  $('#token-dialog').showModal();
}

$('#btn-token').onclick = openTokenDialog;
$('#btn-open-auth').onclick = openTokenDialog;
$('#btn-cancel-token').onclick = () => $('#token-dialog').close();
$('#btn-clear-token').onclick = () => {
  setToken('');
  $('#token-dialog').close();
  updateAuthVisibility();
  showToast('Token removido da sessão.');
};

$('#token-form').onsubmit = async (e) => {
  e.preventDefault();
  const token = $('#input-token').value.trim();
  setToken(token);
  $('#token-dialog').close();
  updateAuthVisibility();
  await loadCurrentTab();
};

$('#btn-refresh').onclick = () => loadCurrentTab();

$$('.tab').forEach((tabBtn) => {
  tabBtn.onclick = () => {
    currentTab = tabBtn.dataset.tab;
    $$('.tab').forEach((b) => {
      const active = b === tabBtn;
      b.classList.toggle('is-active', active);
      b.setAttribute('aria-selected', String(active));
    });
    $$('.tab-pane').forEach((pane) => {
      pane.classList.toggle('is-active', pane.id === `tab-${currentTab}`);
    });
    loadCurrentTab();
  };
});

updateAuthVisibility();
if (getToken()) {
  loadCurrentTab();
}
