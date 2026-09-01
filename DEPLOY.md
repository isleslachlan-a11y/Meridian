# Deploy Runbook — Meridian on a single VPS (tester gate)

Manual checklist. Nothing in this file is executed by Claude Code — every
step below is run by a human, in order, on a real machine/console. It
produces one gated HTTPS URL (`https://app.<domain>`) that an allowlisted
tester can reach; everything else (the public `/demo` marketing page, if it
exists, on a separate Vercel hostname) is out of scope here.

Artifacts this runbook deploys: `Dockerfile.api`, `frontend/Dockerfile`,
`docker-compose.yml`, `Caddyfile`, `.env.example` (all in this repo,
committed). Nothing below embeds a secret — every credential is entered by
hand into `.env` on the box, which is never committed (see `.gitignore`).

---

## 1. Provision the VPS (Hetzner, Singapore)

1. Create a **CX32-class** instance (4 vCPU / 8GB RAM class) in the
   **Singapore** region, Ubuntu 22.04 or 24.04 LTS, with your SSH public key
   attached at creation (no password auth).
   - 8GB RAM is sized for the *running* containers (`faiss-cpu` +
     `sentence-transformers` + `torch` in the API process, plus the ReAct
     agent). It is **not** necessarily enough headroom to also *build* the
     API image on-box at the same time other containers are running — see
     the swap step below and the build-strategy note in step 2.
2. Note the box's public IPv4 address — needed for the Cloudflare DNS step.
3. SSH in and add swap, in case you build images on-box (step 2) rather than
   transferring pre-built ones:
   ```bash
   sudo fallocate -l 4G /swapfile
   sudo chmod 600 /swapfile
   sudo mkswap /swapfile
   sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   ```
4. Basic firewall — only SSH/HTTP/HTTPS need to be reachable from the
   internet; `api`/`web` are never published (see `docker-compose.yml`, only
   `caddy` publishes ports):
   ```bash
   sudo ufw allow 22/tcp
   sudo ufw allow 80/tcp
   sudo ufw allow 443/tcp
   sudo ufw enable
   ```

## 2. Install Docker, clone the repo, populate `.env`

1. Install Docker Engine + the Compose plugin (official convenience script,
   or your org's standard hardened install):
   ```bash
   curl -fsSL https://get.docker.com | sudo sh
   sudo usermod -aG docker $USER
   # log out/in (or `newgrp docker`) for the group change to take effect
   ```
2. Clone the repo onto the box and `cd` into `meridian/`.
3. `cp .env.example .env`, then fill in every value — see `.env.example`'s
   own comments for where each one comes from (Anthropic console, Supabase
   dashboard, Resend, and `MERIDIAN_DOMAIN` = your real hostname, e.g.
   `app.meridian.engineer`). **`NEXT_PUBLIC_API_BASE`/`NEXT_PUBLIC_APP_URL`
   must be `https://<MERIDIAN_DOMAIN>` — get this wrong and testers'
   browsers will call an unreachable origin, or password-reset emails will
   link to `localhost`.**
4. **Build strategy — pick one:**
   - **(Recommended) Build off-box, ship the images.** On a machine with
     more headroom (your laptop or CI): `docker compose build`, then
     `docker save meridian-api:latest meridian-web:latest | gzip >
     meridian-images.tar.gz`, `scp` it to the box, `docker load < <(gunzip -c
     meridian-images.tar.gz)`. Avoids the `torch`/`faiss-cpu`/Next.js build
     memory footprint ever touching the VPS at all.
   - **On-box build (fallback).** `docker compose build` directly on the
     box. The swap file from step 1.3 exists specifically so this doesn't
     OOM — the Python deps layer (`torch`+`torchvision`+`faiss-cpu`+
     `sentence-transformers`) and the Next.js production build are both
     memory-heavy. Expect this to take noticeably longer than a CI build.
5. Transfer `documents/` and `index_storage/` onto the box — these are
   gitignored (licensed PDFs, generated indexes) and were never part of the
   git clone. Build the indexes locally first (`python -c "from
   rag.indexer import rebuild_all_indexes; rebuild_all_indexes()"`, see the
   root `CLAUDE.md`), then:
   ```bash
   rsync -avz documents/ user@<box-ip>:~/meridian/documents/
   rsync -avz index_storage/ user@<box-ip>:~/meridian/index_storage/
   ```
   The `api` container has no working retrieval until both directories are
   populated on the host — `docker compose up` will start, and `/health`
   will report OK, but every query will come back with no cited content.
6. Fix ownership on the box so the container's non-root user (uid 1000,
   `meridian`/`nextjs` in the two Dockerfiles) can read the mounted
   volumes and write logs:
   ```bash
   mkdir -p logs usage_logs
   sudo chown -R 1000:1000 documents index_storage logs usage_logs
   ```

## 3. Bring the stack up, verify

1. `caddy validate --config Caddyfile` isn't runnable without the `caddy`
   binary locally — validate it the easy way instead, by watching the
   `caddy` container's logs in the next step; a Caddyfile syntax error
   surfaces immediately as a crash-loop.
2. `docker compose up -d`
3. `docker compose ps` — all three services should reach `healthy`
   (`api`/`web` have `HEALTHCHECK`s baked into their own Dockerfiles;
   `caddy` has no explicit healthcheck but will crash-loop visibly if its
   config is bad).
4. `docker compose logs -f caddy` — confirm it obtained a certificate for
   `MERIDIAN_DOMAIN` with no ACME errors. (This step will fail until DNS in
   section 4 actually points at this box — do section 4 first if `caddy`
   is stuck retrying the ACME challenge.)
5. From the box itself: `curl -fsS http://localhost:8000/health` (bypasses
   Caddy, confirms `api` directly) and `curl -fsSI http://localhost:3000/`
   (confirms `web` directly).
6. Once DNS (section 4) has propagated: `curl -fsSI https://<MERIDIAN_DOMAIN>/`
   from your own machine, and separately `curl -fsS
   https://<MERIDIAN_DOMAIN>/health` — confirm the second one reaches the
   `api` container (proves Caddy's `@api` path routing works end-to-end,
   not just that the site loads).

## 4. Cloudflare DNS

1. Move the domain's nameservers to Cloudflare (if not already), or add the
   zone if Cloudflare doesn't already manage it.
2. Add an **A record**: `app` → `<box public IPv4>`, **proxied** (orange
   cloud on). Proxied is required for step 5 (Cloudflare Access gates
   traffic at Cloudflare's edge, in front of the origin) — a grey-cloud
   (DNS-only) record would let anyone bypass the gate by hitting the box's
   IP/hostname directly once they learn it.
3. Wait for propagation, then re-run the `caddy` log check from section 3
   step 4 to confirm the certificate issued.

## 5. Cloudflare Access — the tester gate

1. In the Cloudflare dashboard for this zone: **Zero Trust → Access →
   Applications → Add an application → Self-hosted**.
2. **Application domain: the entire `app.<domain>` hostname** — do not scope
   this to a sub-path. The whole app (chat, calculators, workspace,
   knowledge, precedents, drawings, and every `/query`/`/calculators/*`/etc.
   API path behind it) must sit behind one gate; a path-scoped policy would
   leave the API reachable unauthenticated at other paths.
3. **Identity provider: Google** (add/enable it under Access → Authentication
   if not already configured for this Cloudflare account).
4. **Policy: Allow**, rule = **Emails** — list each tester's email address
   individually (not a domain-wildcard rule, unless you specifically want
   anyone `@yourfirm.com` in).
5. Save, then confirm from a fresh/incognito browser: navigating to
   `https://app.<domain>/` shows the Cloudflare Access / Google login
   challenge **before** any Meridian UI renders. If the app loads first and
   only individual API calls fail, the Access application is scoped wrong —
   re-check step 2.
6. This gate is deliberately **not** application auth — it's a separate,
   removable layer in front of the app's own Supabase auth (still fully
   active underneath). A tester passes Cloudflare Access first, then still
   logs into the app itself with real Supabase credentials.

## 6. Before a live demo — token usage

Every gated tester who queries the Standards Specialist burns a real
`claude-sonnet-4-6` (or `-haiku-4-5`, concise path) API call against your
Anthropic account — there is no mock/demo mode. Check `logs/query_log.jsonl`
on the box (or `scripts/routing_report.py` / `scripts/timing_report.py`
against it) for recent volume before/during a live demo session, so a
tester's exploratory clicking doesn't surprise you on spend.

---

## Teardown / rollback

- **Remove the gate only** (keep the app running, make it unauthenticated
  again): delete the Access application in Cloudflare Zero Trust. Nothing
  in the repo or on the box needs to change — the gate lives entirely at
  Cloudflare's edge.
- **Tear down the app, keep the box**: `docker compose down` (add `-v` only
  if you also want to discard Caddy's cert cache — `documents/`/
  `index_storage/`/`logs/`/`usage_logs/` are host bind-mounts, not compose
  volumes, so they're untouched either way).
- **Full rebuild from scratch**: the whole stack is reproducible from this
  repo + a populated `.env` + `documents/`/`index_storage/` — there is no
  hand-configured state on the box itself worth preserving beyond those.
- **Region move (e.g. Singapore → London later)**: provision the new box,
  repeat sections 1–4 there, repoint the Cloudflare A record. This is a
  region swap of the *same* containers/compose file, not a rebuild — nothing
  in `Dockerfile.api`, `frontend/Dockerfile`, `docker-compose.yml`, or
  `Caddyfile` is Singapore-specific. Only the Supabase Postgres project's own
  region (already fixed, see `backend/app/entitlements.py`'s
  `SUPABASE_POOLER_HOST`) stays wherever it already is — moving the app
  server doesn't move the database.
