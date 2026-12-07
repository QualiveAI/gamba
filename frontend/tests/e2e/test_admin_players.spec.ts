import { expect, test } from '@playwright/test';
import { mockJwt } from './commerce-mocks';

// Страница игроков: реальная разметка и js/players.js, API замокан. Backend/Telegram не трогаем.
const USERS = [
  { id: 9, telegram_id: 5027592714, username: 'artem', roblox_username: 'rob_player', balance_units: 5000,
    balance_freebets: 50, segment: 'active', region: null, first_deposit_at: null, created_at: '2026-12-01T00:00:00Z' },
  { id: 8, telegram_id: 5027592713, username: null, roblox_username: null, balance_units: 4900,
    balance_freebets: 51, segment: 'new', region: null, first_deposit_at: '2026-11-30T10:00:00Z', created_at: '2026-12-01T00:00:00Z' },
];

const TOKEN = mockJwt();

// Telegram SDK — init-скрипт: иначе page.route перехватывает и документ, и SDK.
async function mockPlayers(page, options: { initData?: string; summaryStatus?: number } = {}) {
  const calls: string[] = [];
  const initData = options.initData ?? 'signed-test-init-data';
  await page.addInitScript((data: string) => {
    (window as any).Telegram = { WebApp: { initData: data, initDataUnsafe: {}, ready() {}, expand() {} } };
  }, initData);
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url());
    if (!['localhost', '127.0.0.1'].includes(url.hostname)) return route.abort();
    const path = url.pathname;
    if (path === '/auth/telegram') return route.fulfill({ json: { access_token: TOKEN } });
    if (path.startsWith('/admin/')) {
      calls.push(`${route.request().method()} ${path}${url.search} ${route.request().headers()['authorization'] ?? ''}`);
      if (options.summaryStatus) return route.fulfill({ status: options.summaryStatus, json: { detail: 'admin_only' } });
      if (path === '/admin/users/summary') {
        return route.fulfill({ json: { users: 2, joined_24h: 1, gold: 9900, copper: 101, staked_24h: 900 } });
      }
      return route.fulfill({ json: { total: USERS.length, limit: 50, offset: 0, items: USERS } });
    }
    return route.fallback();
  });
  return calls;
}

test('players page renders summary and rows from the admin API', async ({ page }) => {
  const calls = await mockPlayers(page);
  await page.goto('/players.html');
  await expect(page.locator('#whoami')).toHaveText('доступ подтверждён');
  await expect(page.locator('#s-users')).toHaveText('2');
  await expect(page.locator('#s-new')).toHaveText('+1');
  await expect(page.locator('#s-gold')).toHaveText('9 900');
  await expect(page.locator('#s-staked')).toHaveText('900');
  await expect(page.locator('#rows tr')).toHaveCount(2);
  await expect(page.locator('#rows tr').first()).toContainText('@artem');
  await expect(page.locator('#pager')).toContainText('1–2 из 2');
  expect(calls.length).toBeGreaterThan(0);
  expect(calls.every(c => c.endsWith('Bearer ' + TOKEN))).toBe(true);
});

test('players page search sends q to the admin API', async ({ page }) => {
  const calls = await mockPlayers(page);
  await page.goto('/players.html');
  await page.locator('#q').fill('artem');
  await page.locator('#filters button[type=submit]').click();
  await expect.poll(() => calls.filter(c => c.includes('q=artem')).length).toBeGreaterThan(0);
});

test('players page without Telegram shows the access error', async ({ page }) => {
  await mockPlayers(page, { initData: '' });
  await page.goto('/players.html');
  await expect(page.locator('#error')).toContainText('Нет доступа');
  await expect(page.locator('#whoami')).toHaveText('нет доступа');
});
