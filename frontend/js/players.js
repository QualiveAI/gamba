/* Страница игроков: пароль → короткоживущий токен на чтение /admin/users*.
   Секретов и платёжных данных страница не хранит и не выводит. */
(() => {
  'use strict';
  // Тот же origin, что у Mini App: на Pages — /api (Function), локально — FastAPI :8000.
  const API_ORIGIN = String(window.WINDROP_API_ORIGIN || window.location.origin).replace(/\/+$/, '');
  const WAKE = String(window.WINDROP_WAKE_ORIGIN || '').replace(/\/+$/, '');
  const TOKEN_KEY = 'players_token';
  const PAGE = 50;
  const state = { token: sessionStorage.getItem(TOKEN_KEY) || '', q: '', segment: '', offset: 0, total: 0 };
  const $ = (id) => document.getElementById(id);
  const num = (value) => Number(value || 0).toLocaleString('ru-RU');
  const when = (value) => value ? new Date(value).toLocaleString('ru-RU', { dateStyle: 'short', timeStyle: 'short' }) : '—';

  function fail(error) {
    const box = $('error');
    box.hidden = false;
    box.textContent = error && error.message ? error.message : 'Запрос не выполнен.';
  }

  function clearToken() {
    state.token = '';
    sessionStorage.removeItem(TOKEN_KEY);
  }

  // Render free засыпает: живой запрос из браузера его будит, CF-прокси — нет.
  function wakeUpstream() {
    if (!WAKE) return;
    try { fetch(WAKE + '/health/live', { mode: 'no-cors', cache: 'no-store' }).catch(() => {}); } catch (_) {}
  }

  async function login(password) {
    wakeUpstream();
    const res = await fetch(API_ORIGIN + '/admin/users/session', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || typeof data.access_token !== 'string' || !data.access_token) {
      const detail = typeof data.detail === 'string' ? data.detail : '';
      const messages = {
        wrong_password: 'Неверный пароль.',
        too_many_attempts: 'Слишком много попыток. Подождите 10 минут.',
        players_password_disabled: 'Вход по паролю не настроен на сервере.',
      };
      throw new Error(messages[detail] || 'Не удалось войти.');
    }
    state.token = data.access_token;
    sessionStorage.setItem(TOKEN_KEY, state.token);
  }

  async function api(path) {
    if (!state.token) throw new Error('Войдите по паролю.');
    const res = await fetch(API_ORIGIN + path, { headers: { Authorization: 'Bearer ' + state.token } });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) clearToken();
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Запрос не выполнен.');
    return data;
  }

  async function post(path, body) {
    if (!state.token) throw new Error('Войдите по паролю.');
    const res = await fetch(API_ORIGIN + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + state.token },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) clearToken();
    if (!res.ok) {
      const detail = typeof data.detail === 'string' ? data.detail : '';
      const messages = {
        target_not_found: 'Игрок не найден.',
        target_ambiguous: 'Подходит несколько игроков — уточните @username.',
        target_required: 'Укажите игрока.',
      };
      throw new Error(messages[detail] || 'Не удалось начислить.');
    }
    return data;
  }

  function cell(tr, text, cls) {
    const td = document.createElement('td');
    td.textContent = text == null ? '' : String(text);
    if (cls) td.className = cls;
    tr.appendChild(td);
    return td;
  }

  function renderRows(items) {
    const body = $('rows');
    body.replaceChildren();
    if (!items.length) {
      const tr = document.createElement('tr');
      const td = cell(tr, 'Никого не найдено.', 'empty');
      td.colSpan = 9; // число колонок таблицы
      body.appendChild(tr);
      return;
    }
    for (const user of items) {
      const tr = document.createElement('tr');
      cell(tr, user.id, 'num');
      cell(tr, user.username ? '@' + user.username : '—');
      cell(tr, user.telegram_id ?? '—');
      cell(tr, user.roblox_username || '—', 'hide-sm');
      cell(tr, num(user.balance_units), 'num gold');
      cell(tr, num(user.balance_freebets), 'num copper');
      cell(tr, user.segment, 'hide-sm');
      cell(tr, when(user.first_deposit_at), 'hide-sm');
      cell(tr, when(user.created_at));
      body.appendChild(tr);
    }
  }

  function renderPager() {
    const from = state.total ? state.offset + 1 : 0;
    const to = Math.min(state.offset + PAGE, state.total);
    const pager = $('pager');
    pager.replaceChildren(document.createTextNode(`${from}–${to} из ${num(state.total)} `));
    const make = (label, offset, disabled) => {
      const button = document.createElement('button');
      button.textContent = label;
      button.disabled = disabled;
      button.addEventListener('click', () => { state.offset = offset; load().catch(fail); });
      pager.appendChild(button);
    };
    make('‹ назад', Math.max(0, state.offset - PAGE), state.offset <= 0);
    make('вперёд ›', state.offset + PAGE, state.offset + PAGE >= state.total);
  }

  function showLogin(message) {
    $('content').hidden = true;
    $('login').hidden = false;
    $('whoami').textContent = 'вход по паролю';
    $('password').value = '';
    if (message) fail(new Error(message));
  }

  function showContent() {
    $('login').hidden = true;
    $('content').hidden = false;
    $('whoami').textContent = 'доступ подтверждён';
  }

  async function loadSummary() {
    const data = await api('/admin/users/summary');
    $('s-users').textContent = num(data.users);
    $('s-new').textContent = '+' + num(data.joined_24h);
    $('s-played').textContent = num(data.played_24h);
    $('s-gold').textContent = num(data.gold);
    $('s-copper').textContent = num(data.copper);
    $('s-staked').textContent = num(data.staked_24h);
    $('stats').hidden = false;
  }

  async function load() {
    $('error').hidden = true;
    const query = new URLSearchParams({ limit: String(PAGE), offset: String(state.offset) });
    if (state.q) query.set('q', state.q);
    if (state.segment) query.set('segment', state.segment);
    const data = await api('/admin/users?' + query.toString());
    state.total = Number(data.total || 0);
    if (state.offset >= state.total && state.offset > 0) {
      state.offset = Math.max(0, Math.floor((state.total - 1) / PAGE) * PAGE);
      return load();
    }
    renderRows(Array.isArray(data.items) ? data.items : []);
    renderPager();
  }

  async function enter() {
    showContent();
    try {
      await loadSummary();
      await load();
    } catch (error) {
      if (!state.token) return showLogin(error.message);
      fail(error);
    }
  }

  $('login-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    $('error').hidden = true;
    $('login-btn').disabled = true;
    try {
      await login($('password').value);
      await enter();
    } catch (error) {
      fail(error);
    } finally {
      $('login-btn').disabled = false;
    }
  });
  $('filters').addEventListener('submit', (event) => {
    event.preventDefault();
    state.q = $('q').value;
    state.segment = $('segment').value;
    state.offset = 0;
    load().catch(fail);
  });
  $('reset').addEventListener('click', () => {
    $('q').value = '';
    $('segment').value = '';
    state.q = state.segment = '';
    state.offset = 0;
    load().catch(fail);
  });
  $('credit-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    $('error').hidden = true;
    $('credit-result').hidden = true;
    $('credit-btn').disabled = true;
    try {
      // Ключ на один клик: ретрай того же запроса не начислит второй раз.
      const data = await post('/admin/users/credit', {
        target: $('credit-target').value.trim(),
        amount: Number($('credit-amount').value),
        currency: $('credit-currency').value,
        idempotency_key: (crypto.randomUUID?.() || String(Date.now()) + Math.random().toString(16).slice(2)).replace(/[^A-Za-z0-9_-]/g, ''),
      });
      const cur = data.currency === 'copper' ? 'меди' : 'золота';
      $('credit-result').textContent = (data.duplicate ? 'Уже начислено ранее: ' : 'Начислено ') +
        `${data.credits} ${cur} игроку #${data.user_id} (баланс ${num(data.balance_units)} / ${num(data.balance_freebets)})`;
      $('credit-result').hidden = false;
      $('credit-amount').value = '';
      await loadSummary();
      await load();
    } catch (error) {
      fail(error);
    } finally {
      $('credit-btn').disabled = false;
    }
  });

  if (state.token) enter();
  else showLogin('');
})();
