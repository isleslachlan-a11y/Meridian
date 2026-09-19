# Meridian — Marketing / Demo Site

A standalone Next.js app (no imports from `frontend/` or any other part of the `meridian` repo)
serving the public landing page and citation-capability demo. Lives on the
`marketing/scaffold-standalone-app` branch — intentionally not merged into `main`, which is the
product app's own history.

## Local development

```bash
npm install
npm run dev -- -p 3001   # default port 3000 collides with frontend/'s dev server
```

Open [http://localhost:3001/demo](http://localhost:3001/demo).

## Environment variables

```bash
cp .env.example .env.local
```

Only one variable: `NEXT_PUBLIC_API_BASE` — the FastAPI backend the demo-request form posts to
(`POST /demo-request`, public, no auth). Defaults to `http://localhost:8000` if unset.

## Deploying (Vercel)

This app is designed to deploy straight from the `meridian` monorepo via Vercel's **Root
Directory** setting — no separate repo needed, no `vercel.json`.

1. In Vercel, **Add New… → Project**, import the `meridian` GitHub repo.
2. **Root Directory**: `marketing`.
3. **Production Branch** (Project Settings → Git): `marketing/scaffold-standalone-app` — this
   branch, not `main`, since the marketing site's own history was deliberately kept separate.
4. Framework preset: Next.js (auto-detected).
5. **Environment Variables**: add `NEXT_PUBLIC_API_BASE` pointing at the deployed FastAPI backend
   (e.g. `https://app.meridian.engineer`) for Production/Preview.
6. Deploy. Every push to `marketing/scaffold-standalone-app` redeploys Production; any other
   branch pushed to this repo gets its own Preview deployment scoped to `marketing/` only, since
   Root Directory confines the build to this subtree.
