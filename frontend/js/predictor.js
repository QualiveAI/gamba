/* Предсказатель: подписка и вероятности. Токен JWT живёт только в памяти страницы. */
(() => {
  'use strict';
  const tg = window.Telegram?.WebApp;
  if (tg) { tg.ready(); tg.expand(); }
  const API_ORIGIN = String(window.WINDROP_API_ORIGIN || window.location.origin).replace(/\/+$/, '');
  const WAKE = String(window.WINDROP_WAKE_ORIGIN || '').replace(/\/+$/, '');
  // Бот, открывший Web App: для отдельного бота предсказателя его id приходит в URL.
  const botParam = new URLSearchParams(window.location.search).getAll('auth_bot_id');
  const authBotId = botParam.length === 1 && /^[1-9]\d{0,18}$/.test(botParam[0]) ? Number(botParam[0]) : undefined;
  const state = { token: '' };
  const $ = (id) => document.getElementById(id);
  const num = (value, digits = 2) => Number(value || 0).toLocaleString('ru-RU', { maximumFractionDigits: digits });
  const pct = (value) => (Number(value || 0) * 100).toFixed(2) + '%';

  function fail(error) {
    const box = $('error');
    box.hidden = false;
    box.textContent = error && error.message ? error.message : 'Запрос не выполнен.';
  }

  function wakeUpstream() {
    if (!WAKE) return;
    try { fetch(WAKE + '/health/live', { mode: 'no-cors', cache: 'no-store' }).catch(() => {}); } catch (_) {}
  }

  async function auth() {
    if (state.token) return;
    const initData = typeof tg?.initData === 'string' ? tg.initData.trim() : '';
    if (!initData) throw new Error('Откройте страницу кнопкой «Abrir o previsor» в боте Telegram.');
    wakeUpstream();
    const res = await fetch(API_ORIGIN + '/auth/telegram', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(authBotId ? { init_data: initData, auth_bot_id: authBotId } : { init_data: initData }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || typeof data.access_token !== 'string' || !data.access_token) {
      throw new Error(
        `Не удалось войти через Telegram (${res.status}). Отправьте /start боту и откройте предсказатель заново.`
      );
    }
    state.token = data.access_token;
  }

  async function request(path, options = {}) {
    await auth();
    const res = await fetch(API_ORIGIN + path, {
      ...options,
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + state.token, ...(options.headers || {}) },
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) state.token = '';
    if (!res.ok) {
      const detail = typeof data.detail === 'string' ? data.detail : '';
      const messages = {
        predictor_subscription_required: 'Нужна активная подписка.',
        insufficient_balance: 'Недостаточно монет для подписки.',
        predictor_unavailable: 'Сервис предсказателя недоступен, попробуйте позже.',
      };
      throw new Error(messages[detail] || 'Запрос не выполнен.');
    }
    return data;
  }

  function renderStatus(data) {
    $('sub-section').hidden = false;
    $('sub-state').textContent = data.active ? 'активна' : 'не активна';
    $('sub-state').classList.toggle('on', !!data.active);
    $('sub-until').textContent = data.ends_at ? 'до ' + new Date(data.ends_at).toLocaleString('ru-RU') : '';
    $('sub-price').textContent = `Цена: ${num(data.price_units)} монет на ${data.days} дней.`;
    $('calc-section').hidden = !data.active;
    $('whoami').textContent = 'в Telegram';
    $('whoami').classList.add('on');
  }

  async function loadStatus() {
    renderStatus(await request('/predictor/status'));
  }

  async function subscribe() {
    $('buy').disabled = true;
    $('error').hidden = true;
    try {
      const key = (crypto.randomUUID?.() || String(Date.now()) + Math.random().toString(16).slice(2)).replace(/[^A-Za-z0-9_-]/g, '');
      renderStatus(await request('/predictor/subscribe', { method: 'POST', body: JSON.stringify({ idempotency_key: key }) }));
    } catch (error) {
      fail(error);
    } finally {
      $('buy').disabled = false;
    }
  }

  async function calculate(kind) {
    $('error').hidden = true;
    try {
      if (kind === 'mines') {
        const data = await request('/predictor/mines', { method: 'POST', body: JSON.stringify({
          grid_size: Number($('m-grid').value), mine_count: Number($('m-mines').value),
          revealed_safe: Number($('m-seen').value),
        }) });
        $('m-out').innerHTML = `следующая клетка безопасна: <b>${pct(data.next_safe_probability)}</b><br>` +
          `множитель сейчас: <b>${num(data.multiplier_now)}</b> · EV: <b>${num(data.expected_value_now, 4)}</b>`;
      } else if (kind === 'crash') {
        const data = await request('/predictor/crash', { method: 'POST', body: JSON.stringify({ multiplier: Number($('c-mult').value) }) });
        $('c-out').innerHTML = `долетит до множителя: <b>${pct(data.probability)}</b><br>EV кэшаута: <b>${num(data.expected_value, 4)}</b>`;
      } else {
        const data = await request('/predictor/shell', { method: 'POST', body: JSON.stringify({ cups: Number($('s-cups').value) }) });
        $('s-out').innerHTML = `угадать стаканчик: <b>${pct(data.probability)}</b><br>` +
          `множитель: <b>${num(data.multiplier)}</b> · EV: <b>${num(data.expected_value, 4)}</b>`;
      }
    } catch (error) {
      fail(error);
    }
  }

  $('buy').addEventListener('click', subscribe);
  for (const button of document.querySelectorAll('[data-calc]')) {
    button.addEventListener('click', () => calculate(button.dataset.calc));
  }

  loadStatus().catch((error) => {
    $('whoami').textContent = 'нет доступа';
    fail(error);
  });
})();
