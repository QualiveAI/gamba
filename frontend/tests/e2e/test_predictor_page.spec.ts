import { expect, test } from '@playwright/test';

// Страница предсказателя: разметка и js/predictor.js, API замокан.
async function mockPredictor(page, options: { active?: boolean; status?: number } = {}) {
  const calls: { path: string; body: unknown }[] = [];
  let active = options.active ?? false;
  await page.addInitScript(() => {
    (window as any).Telegram = { WebApp: { initData: 'signed-test-init-data', ready() {}, expand() {} } };
  });
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url());
    if (!['localhost', '127.0.0.1'].includes(url.hostname)) return route.abort();
    const path = url.pathname;
    if (path === '/auth/telegram') return route.fulfill({ json: { access_token: 'predictor-jwt' } });
    if (path === '/predictor/status') {
      if (options.status) return route.fulfill({ status: options.status, json: { detail: 'service_unavailable' } });
      return route.fulfill({
        json: { active, ends_at: active ? '2027-01-08T00:00:00Z' : null, price_units: 500, days: 30 },
      });
    }
    if (path === '/predictor/subscribe') {
      calls.push({ path, body: route.request().postDataJSON() });
      active = true;
      return route.fulfill({ json: { active, ends_at: '2027-01-08T00:00:00Z', price_units: 500, days: 30, charged: true } });
    }
    if (path === '/predictor/mines') {
      calls.push({ path, body: route.request().postDataJSON() });
      return route.fulfill({ json: { next_safe_probability: 0.88, multiplier_now: 1.1, expected_value_now: 0.968 } });
    }
    if (path === '/predictor/crash') {
      calls.push({ path, body: route.request().postDataJSON() });
      return route.fulfill({ json: { probability: 0.485, expected_value: 0.97 } });
    }
    if (path === '/predictor/shell') {
      calls.push({ path, body: route.request().postDataJSON() });
      return route.fulfill({ json: { probability: 0.25, multiplier: 3.6, expected_value: 0.9 } });
    }
    return route.fallback();
  });
  return calls;
}

test('inactive subscription hides calculators and can be bought', async ({ page }) => {
  const calls = await mockPredictor(page);
  await page.goto('/predictor.html');
  await expect(page.locator('#sub-state')).toHaveText('не активна');
  await expect(page.locator('#calc-section')).toBeHidden();
  await expect(page.locator('#sub-price')).toContainText('500');
  await page.locator('#buy').click();
  await expect(page.locator('#sub-state')).toHaveText('активна');
  await expect(page.locator('#calc-section')).toBeVisible();
  expect(calls).toHaveLength(1);
  expect(calls[0].path).toBe('/predictor/subscribe');
  expect(String((calls[0].body as any).idempotency_key)).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
});

test('active subscription calculates mines crash and shell', async ({ page }) => {
  const calls = await mockPredictor(page, { active: true });
  await page.goto('/predictor.html');
  await expect(page.locator('#calc-section')).toBeVisible();

  await page.locator('[data-calc="mines"]').click();
  await expect(page.locator('#m-out')).toContainText('88.00%');
  await expect(page.locator('#m-out')).toContainText('0,968');

  await page.locator('#c-mult').fill('2.5');
  await page.locator('[data-calc="crash"]').click();
  await expect(page.locator('#c-out')).toContainText('48.50%');

  await page.locator('#s-cups').selectOption('5');
  await page.locator('[data-calc="shell"]').click();
  await expect(page.locator('#s-out')).toContainText('25.00%');

  expect(calls.map(c => c.path)).toEqual(['/predictor/mines', '/predictor/crash', '/predictor/shell']);
  expect((calls[2].body as any).cups).toBe(5);
});

test('api failure shows the error', async ({ page }) => {
  await mockPredictor(page, { status: 503 });
  await page.goto('/predictor.html');
  await expect(page.locator('#error')).toContainText('Запрос не выполнен');
  await expect(page.locator('#whoami')).toHaveText('нет доступа');
});

test('auth_bot_id from the URL is forwarded to the API', async ({ page }) => {
  const bodies: unknown[] = [];
  await page.addInitScript(() => {
    (window as any).Telegram = { WebApp: { initData: 'signed-test-init-data', ready() {}, expand() {} } };
  });
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url());
    // telegram.org SDK не грузим: он перетёр бы init-скрипт с initData.
    if (!['localhost', '127.0.0.1'].includes(url.hostname)) return route.abort();
    if (url.pathname === '/auth/telegram') {
      bodies.push(route.request().postDataJSON());
      return route.fulfill({ json: { access_token: 'predictor-jwt' } });
    }
    if (url.pathname === '/predictor/status') {
      return route.fulfill({ json: { active: false, ends_at: null, price_units: 500, days: 30 } });
    }
    return route.fallback();
  });
  await page.goto('/predictor?auth_bot_id=8850991324');
  await expect(page.locator('#sub-state')).toHaveText('не активна');
  expect(bodies).toEqual([{ init_data: 'signed-test-init-data', auth_bot_id: 8850991324 }]);
});
