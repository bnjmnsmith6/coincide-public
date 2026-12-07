# Deploying Coincide on Railway

This file is a checklist. Nothing here deploys itself: a person approves the deploy in Railway.

## Settings

| Variable | Value |
|---|---|
| `COINCIDE_DB` | `/data/coincide.db` |
| `COINCIDE_REQUIRE_VOLUME` | `1` (app refuses to start if `/data` is not a mounted volume) |
| `COINCIDE_PASSCODE` | the code for creating trips (never commit it) |
| `COINCIDE_SECRET` | long random string that signs the unlock cookie |
| `COINCIDE_LIVE_PROVIDERS` | `1` |

- Attach a **volume mounted at `/data`** to the service.
- Start command and health check come from `railway.json` (`/api/health`).
- Turn on Railway's "wait for CI" and keep production deploys manual so a merge is not a deploy.
- A redeploy with a volume means a few seconds of downtime.

If `COINCIDE_REQUIRE_VOLUME=1` and the volume is missing, the deploy crashes at startup with
`... is not a mounted volume`. That is on purpose: without it, trips would be written to a
disk that is wiped on every redeploy.

## Passcode

- `COINCIDE_PASSCODE` gates **creating** trips only. Share links, joining, swiping and matches stay open.
- 5 wrong tries per minute per IP, and 20 wrong tries per minute across all IPs, then HTTP 429.
  The global cap is there because a client can still prepend fake addresses to `X-Forwarded-For`.
- The code is sent once in a POST body, never in a URL or a log. After that a signed
  `HttpOnly; Secure; SameSite=Lax` cookie (30 days) remembers the browser.
- Changing the passcode or `COINCIDE_SECRET` signs everyone out.
- If `COINCIDE_PASSCODE` is unset the app starts open and logs a warning (never the code).
- On a volume-backed deploy (`COINCIDE_REQUIRE_VOLUME=1`) with a passcode set, the app
  refuses to start without `COINCIDE_SECRET`. Without a stable secret, every redeploy
  would mint a new cookie key and log everyone out.

### Proxy headers and the rate-limit IP

The start command uses `--proxy-headers --forwarded-allow-ips='*'` so uvicorn honours
`X-Forwarded-Proto` from Railway's edge and can mark the unlock cookie `Secure`. The
tradeoff is that uvicorn's `request.client.host` becomes the *left-most* `X-Forwarded-For`
value, which a client can invent.

Rate limiting does not use that value. Railway's proxy *appends* the address it observed,
so we take the **right-most hop** of `X-Forwarded-For` as the client IP. Prepended spoofed
addresses are ignored. If the header is missing we fall back to the socket peer. The
global 20-per-minute cap is the backstop if the header is ever wrong or absent.

Accepted trade-off: that global cap means a stranger can lock everyone out of `/unlock`
for a minute. That is fine for a 2-person app, because already-unlocked phones keep
their 30-day cookie.

## Backups

Take a backup **before every deploy that changes the database** (it uses SQLite's backup API, so it
is safe while the app is running; do not `cp` a live SQLite file):

```
python scripts/backup_db.py --db /data/coincide.db
```

With `COINCIDE_REQUIRE_VOLUME=1` the default output directory is `<directory-of-COINCIDE_DB>/backups`
(so `/data/backups` when the DB is `/data/coincide.db`), not `./backups` on the throwaway
container disk. Pass `--out` only to override that.

That writes `coincide-YYYYMMDDTHHMMSSZ.db` and a matching `.db.sha256`, and checks the copy with
`PRAGMA integrity_check`. Copy it off the volume as well: a backup on the same volume is not a
second copy.

### One-line restore

Stop the service first, then (replace the timestamp):

```
cd /data/backups && sha256sum -c coincide-20261205T150405Z.db.sha256 && rm -f /data/coincide.db-wal /data/coincide.db-shm && cp coincide-20261205T150405Z.db /data/coincide.db
```

Start the service again and check `/api/health`.

## After deploy: smoke check

1. `GET /api/health` returns `{"ok": true}`.
2. `POST /api/trips` without unlocking returns 401.
3. Unlock with the code, create a trip, open its share link in a private window and join.
4. On an iPhone in Safari: Share, then Add to Home Screen. It opens full screen with the Coincide icon.

## Home-screen app notes

- `manifest.webmanifest`, icons in `app/static/icons/` (regenerate with `python scripts/make_icons.py`, needs Pillow).
- `sw.js` caches only the app shell (HTML, CSS, JS, icons). It never caches `/api/` or trip URLs.
- No iOS splash images yet: iOS shows the background color (`#f3ecdf`) while launching.
