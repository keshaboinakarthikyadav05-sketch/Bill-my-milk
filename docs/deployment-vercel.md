# Frontend Deployment Guide (Vercel)

## 1. Repository Connection
1. Push your `Dairy_Farm` repository to GitHub (ensure `.env` is NOT committed).
2. Log in to [Vercel](https://vercel.com) → **Add New Project** → import your GitHub repository.

## 2. Build & Root Directory Settings
- **Framework Preset**: Vite
- **Root Directory**: `frontend`
- **Build Command**: `npm run build` (runs `tsc -b && vite build`)
- **Output Directory**: `dist`
- **SPA Routing**: Configured via `frontend/vercel.json`, rewriting all routes (`/(.*)`) to `/index.html` and setting security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).

## 3. Environment Variables (Vercel Project Settings)
Configure separate environments (**Production** vs **Preview**):

| Variable | Value Example | Secret? |
| :--- | :--- | :--- |
| `VITE_API_BASE_URL` | `https://dairyflow-api.onrender.com/api/v1` | No (public build-time URL) |

> **WARNING**: Never place `SECRET_KEY`, `JWT_SECRET_KEY`, `DATABASE_URL`, S3 keys, or `META_WHATSAPP_TOKEN` in Vercel environment variables or any `VITE_*` variable.

## 4. Custom Domain & CORS Alignment
1. Attach your custom domain (e.g., `app.yourdomain.com`) in Vercel → **Settings → Domains**.
2. Set `FRONTEND_URL` and `CORS_ORIGINS` on the Render backend to include both `https://app.yourdomain.com` and your `*.vercel.app` production origin (comma-separated, no trailing slashes).
3. For optimal cross-browser `HttpOnly` refresh-cookie reliability (especially Safari), use a shared root domain (`app.yourdomain.com` on Vercel + `api.yourdomain.com` on Render) with `JWT_COOKIE_SAMESITE=Lax` and `JWT_COOKIE_SECURE=true`. If using separate `*.vercel.app` and `*.onrender.com` hostnames, set `JWT_COOKIE_SAMESITE=None` and `JWT_COOKIE_SECURE=true`.

## 5. Production Verification
1. Open the deployed Vercel URL → verify `/login` and `/manager/login` render cleanly without console errors.
2. Refresh a deep link (e.g., `/admin/billing`) directly to confirm `vercel.json` SPA rewrite serves `index.html`.
3. Sign in as administrator and verify network calls target `VITE_API_BASE_URL` with `200 OK`.
