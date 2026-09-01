# syntax=docker/dockerfile:1
#
# Next.js 16 / React 19 frontend. Production build only -- next build then
# next start via the output:"standalone" server bundle (see next.config.ts).
# `next dev` must never appear in this file; if it does, that's a shipping
# error, not a style choice (single-origin prod deployment needs the
# optimized build, not the dev server).
#
# Build context is frontend/ -- see .dockerignore.

# ---- deps ------------------------------------------------------------
FROM node:20-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

# ---- builder ---------------------------------------------------------
FROM node:20-slim AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

# NEXT_PUBLIC_* vars are inlined into the client bundle at `next build` time,
# not read at container start -- a runtime-only env/env_file entry can never
# reach the browser bundle, it must arrive as a --build-arg. Several of these
# have `?? "http://localhost:..."` fallbacks in application code (lib/api.ts,
# forgot-password/page.tsx) that are fine for local dev but would silently
# ship a broken production bundle (pointing the browser at localhost) if a
# build arg is forgotten here -- so the required ones are asserted below
# rather than trusting those fallbacks to save us in prod.
ARG NEXT_PUBLIC_API_BASE
ARG NEXT_PUBLIC_SUPABASE_URL
ARG NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY
ARG NEXT_PUBLIC_APP_URL
# Optional -- points at the (not-deployed-by-this-compose) Streamlit
# Knowledge Hub management UI. Falls back to a localhost dev URL in
# lib/api.ts if unset; that fallback is acceptable here since a tester
# clicking a dead "Manage cards" link is a known, accepted gap (see
# DEPLOY.md), not a broken core flow.
ARG NEXT_PUBLIC_KNOWLEDGE_HUB_URL

RUN missing="" && \
    [ -n "$NEXT_PUBLIC_API_BASE" ] || missing="$missing NEXT_PUBLIC_API_BASE"; \
    [ -n "$NEXT_PUBLIC_SUPABASE_URL" ] || missing="$missing NEXT_PUBLIC_SUPABASE_URL"; \
    [ -n "$NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY" ] || missing="$missing NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY"; \
    [ -n "$NEXT_PUBLIC_APP_URL" ] || missing="$missing NEXT_PUBLIC_APP_URL"; \
    if [ -n "$missing" ]; then \
        echo "FATAL: required build arg(s) not set:$missing" >&2; \
        echo "Pass them via docker compose build --build-arg or docker-compose.yml's build.args (sourced from .env)." >&2; \
        exit 1; \
    fi

ENV NEXT_PUBLIC_API_BASE=$NEXT_PUBLIC_API_BASE \
    NEXT_PUBLIC_SUPABASE_URL=$NEXT_PUBLIC_SUPABASE_URL \
    NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=$NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY \
    NEXT_PUBLIC_APP_URL=$NEXT_PUBLIC_APP_URL \
    NEXT_PUBLIC_KNOWLEDGE_HUB_URL=$NEXT_PUBLIC_KNOWLEDGE_HUB_URL

RUN npm run build

# ---- runtime -----------------------------------------------------------
FROM node:20-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production
RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin nextjs

# output:"standalone" traces only the deps actually used at runtime -- no
# full node_modules copy needed here.
COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nextjs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nextjs /app/.next/static ./.next/static

USER nextjs

EXPOSE 3000
ENV PORT=3000 HOSTNAME=0.0.0.0

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD node -e "require('http').get('http://localhost:3000/', r => process.exit(r.statusCode < 500 ? 0 : 1)).on('error', () => process.exit(1))"

CMD ["node", "server.js"]
