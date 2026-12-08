import { expect, test } from '@playwright/test';

// Страница игроков: реальная разметка и js/players.js, API замокан. Backend/Telegram не нужны.
const USERS = [
  { id: 9, telegram_id: 5027592714, username: 'artem', roblox_username: 'rob_player', balance_units: 5000,
    balance_freebets: 50, segment: 'active', region: null, first_deposit_at: null, created_at: '2026-12-01T00:00:00Z' },
  { id: 8, telegram_id: 5027592713, username: null, roblox_username: null, balance_units: 4900,
    balance_freebets: 51, segment: 'new', region: null, first_deposit_at: '2026-11-30T10:00:00Z', created_at: '2026-12-01T00:00:00Z' },
];

const TOKEN = 'players-token';

async function mockPlayers(page, options: { sessionStatus?: number; detail?: string; credit?: Record<string, unknown> } = {}) {
  const calls: string[] = [];
  const creditBodies: unknown[] = [];
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url());
    if (!['localhost', '127.0.0.1'].includes(url.hostname)) return route.abort();
    const path = url.pathname;
    if (path === '/admin/users/credit') {
      creditBodies.push(route.request().postDataJSON());
      return route.fulfill({ json: options.credit ?? { user_id: 9, credits: 250, currency: 'gold', duplicate: false, balance_units: 5250, balance_freebets: 50 } });
    }
    if (path === '/admin/users/session') {
      if (options.sessionStatus) return route.fulfill({ status: options.sessionStatus, json: { detail: options.detail } });
      return route.fulfill({ json: { access_token: TOKEN, expires_in: 43200 } });
    }
    if (path.startsWith('/admin/')) {
      calls.push(`${route.request().method()} ${path}${url.search} ${route.request().headers()['authorization'] ?? ''}`);
      if (path === '/admin/users/summary') {
        return route.fulfill({ json: { users: 2, joined_24h: 1, played_24h: 1, gold: 9900, copper: 101, staked_24h: 900 } });
      }
      return route.fulfill({ json: { total: USERS.length, limit: 50, offset: 0, items: USERS } });
    }
    return route.fallback();
  });
  return { calls, creditBodies };
}

async function signIn(page) {
  await page.goto('/players.html');
  await page.locator('#password').fill('correct horse battery');
  await page.locator('#login-btn').click();
}

test('password sign-in renders summary and rows', async ({ page }) => {
  const { calls } = await mockPlayers(page);
  await signIn(page);
  await expect(page.locator('#whoami')).toHaveText('доступ подтверждён');
  await expect(page.locator('#login')).toBeHidden();
  await expect(page.locator('#s-users')).toHaveText('2');
  await expect(page.locator('#s-new')).toHaveText('+1');
  await expect(page.locator('#s-played')).toHaveText('1');
  await expect(page.locator('#s-gold')).toHaveText('9 900');
  await expect(page.locator('#s-staked')).toHaveText('900');
  await expect(page.locator('#rows tr')).toHaveCount(2);
  await expect(page.locator('#rows tr').first()).toContainText('@artem');
  await expect(page.locator('#pager')).toContainText('1–2 из 2');
  expect(calls.length).toBeGreaterThan(0);
  expect(calls.every(c => c.endsWith('Bearer ' + TOKEN))).toBe(true);
});

test('players page search sends q to the admin API', async ({ page }) => {
  const { calls } = await mockPlayers(page);
  await signIn(page);
  await expect(page.locator('#rows tr')).toHaveCount(2);
  await page.locator('#q').fill('artem');
  await page.locator('#filters button[type=submit]').click();
  await expect.poll(() => calls.filter(c => c.includes('q=artem')).length).toBeGreaterThan(0);
});

test('credit form posts target amount and currency', async ({ page }) => {
  const { creditBodies } = await mockPlayers(page);
  await signIn(page);
  await expect(page.locator('#rows tr')).toHaveCount(2);
  await page.locator('#credit-target').fill('@artem');
  await page.locator('#credit-amount').fill('250');
  await page.locator('#credit-currency').selectOption('gold');
  await page.locator('#credit-btn').click();
  await expect(page.locator('#credit-result')).toContainText('Начислено 250 золота игроку #9');
  expect(creditBodies).toHaveLength(1);
  const body = creditBodies[0] as Record<string, unknown>;
  expect(body.target).toBe('@artem');
  expect(body.amount).toBe(250);
  expect(body.currency).toBe('gold');
  expect(String(body.idempotency_key)).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
});

test('wrong password shows the error and no data request', async ({ page }) => {
  const { calls } = await mockPlayers(page, { sessionStatus: 401, detail: 'wrong_password' });
  await signIn(page);
  await expect(page.locator('#error')).toContainText('Неверный пароль');
  await expect(page.locator('#login')).toBeVisible();
  expect(calls).toEqual([]);
});
