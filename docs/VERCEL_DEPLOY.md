# Vercel — резервная статика

## Роль в схеме

Production-статика Mini App живёт на **Cloudflare Pages** (`windrop-app.pages.dev`),
API и воркеры — на **Render** (`windrop-api.onrender.com`). Vercel оставлен
резервным статическим хостингом: landing и Mini App без API.

| Что | Где |
|---|---|
| Проект Vercel | `shakinartems-projects/windrop` |
| Production URL | https://windrop-three.vercel.app |
| Root Directory | `.` (корень репозитория) |
| API на Vercel | нет: `.vercelignore` исключает `api/`, `backend/`, `infra/` |

Публичный конфиг Mini App выбирает источник API по хосту
(`frontend/js/api-config.js`): на `*.pages.dev` — same-origin `/api`,
на любом другом домене (включая Vercel) — прямой Render.

## Маршрутизация

`vercel.json` использует `cleanUrls: true` + `rewrites`:

- `/` → `landing/index` (лендинг из этого репозитория, демо-конфиг);
- `/app` и `/app/:path*` → `frontend/*` (Mini App);
- всё остальное → `landing/*`.

**Ловушка:** при `cleanUrls: true` в `source` и `destination` нельзя указывать
`.html`. Старый вариант с `routes` и `destination: "/landing/index.html"`
молча игнорировался, и `/` отдавал 404. Не возвращать расширения.

Проверка локально без публикации:

```bash
cd roblox-case-platform
vercel link --yes --project windrop
vercel dev --listen 3456
# /  -> 200 landing
# /app -> 200 Mini App
# /app/styles.css -> 200
```

После проверки `.vercel/` и `.env.local` не коммитить (CLI добавляет их в
`.gitignore`; `VERCEL_OIDC_TOKEN` — секрет).

## Деплой

- Штатно: commit в `main` → Vercel Git integration собирает статику.
- Вручную: `vercel --prod` из корня `roblox-case-platform` (публикация —
  только с разрешения владельца).

Состояние на 26.11.2026: фикс `rewrites` задеплоен в production вручную
(`vercel deploy --prod` из чистого worktree `origin/main`), алиас
`https://windrop-three.vercel.app` обновлён. Проверка с ребра Cloudflare
(из этой сети `*.vercel.app` блокируется на TLS): `/` 200 landing, `/app` 200
Mini App, `/app/styles.css` 200, `/landing` 200.

## Отличия от production

- `landing/config.js` в этом репозитории — безопасный пример с пустыми
  `botUsername`/`supportUsername`; реальный лендинг с оператором и ботом
  лежит в отдельном репозитории `QualiveAI/gamba-landing` (Cloudflare Pages).
- Vercel не проксирует API. Если нужен рабочий Mini App с API на Vercel —
  это отдельная задача: либо прокси-функция, либо переезд на Pages.
