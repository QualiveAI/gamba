/* Страница игроков: читает /admin/users*, не хранит и не выводит секреты или платёжные данные. */
(() => {
  'use strict';
  const tg = window.Telegram?.WebApp;
  if (tg) { tg.ready(); tg.expand(); }
  // Тот же origin, что у Mini App: на Pages — /api (Function), локально — FastAPI :8000.
  const API_ORIGIN = String(window.WINDROP_API_ORIGIN || window.location.origin).replace(/\/+$/, '');
  const WAKE = String(window.WINDROP_WAKE_ORIGIN || '').replace(/\/+$/, '');
  const PAGE = 50;
  // Токен живёт только в памяти этой страницы: в URL и storage его не кладём.
  const state = { token: '', q: '', segment: '', offset: 0, total: 0 };
  const $ = (id) => document.getElementById(id);
  const num = (value) => Number(value || 0).toLocaleString('ru-RU');
  const when = (value) => value ? new Date(value).toLocaleString('ru-RU', { dateStyle: 'short', timeStyle: 'short' }) : '—';

  function fail(error) {
    const box = $('error');
    box.hidden = false;
    box.textContent = error && error.message ? error.message : 'Запрос не выполнен.';
  }

  // URL всегда нужен живой запрос из браузера: Render не поднимается от CF-прокси.
  function wakeUpstream() {
    if (!WAKE) return;
    try { fetch(WAKE + '/health/live', { mode: 'no-cors', cache: 'no-store' }).catch(() => {}); } catch (_) {}
  }

  async function auth() {
    if (state.token) return;
    const initData = typeof tg?.initData === 'string' ? tg.initData.trim() : '';
    if (!initData) throw new Error('Нет доступа: откройте страницу кнопкой админ-бота в Telegram.');
    wakeUpstream();
    const res = await fetch(API_ORIGIN + '/auth/telegram', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ init_data: initData }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || typeof data.access_token !== 'string' || !data.access_token) {
      throw new Error('Нет доступа: откройте страницу кнопкой админ-бота в Telegram.');
    }
    state.token = data.access_token;
  }

  async function api(path) {
    await auth();
    const res = await fetch(API_ORIGIN + path, { headers: { Authorization: 'Bearer ' + state.token } });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) state.token = '';
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Запрос не выполнен.');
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

  async function loadSummary() {
    try {
      const data = await api('/admin/users/summary');
      $('s-users').textContent = num(data.users);
      $('s-new').textContent = '+' + num(data.joined_24h);
      $('s-gold').textContent = num(data.gold);
      $('s-copper').textContent = num(data.copper);
      $('s-staked').textContent = num(data.staked_24h);
      $('stats').hidden = false;
      $('whoami').textContent = 'доступ подтверждён';
    } catch (error) {
      $('whoami').textContent = 'нет доступа';
      fail(error);
    }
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

  loadSummary();
  load().catch(fail);
})();
