# Homelab Infrastructure

A NAS-based private cloud — self-hosted, declarative, version-controlled. This repo holds every Compose definition and env template needed to stand the stacks back up on a fresh host. It is not a complete disaster-recovery kit on its own: see [What is not in Git](#what-is-not-in-git) for the state that lives elsewhere.

> **Status:** living repository. Anything in production is described here; anything not described here shouldn't be in production.

> **Generated from a private repository.** This is a reviewed subset: hostnames and user names are placeholders (`example.com`, `nasuser`), LAN addresses are random, configs that would map the network or the household are samples with invented values, and each commit is a snapshot, not a hand edit (see [Publishing](#publishing)). Good places to start: [`updates/`](./updates/), the morning updater with its tests, and [`media-automation/`](./media-automation/), a stack that runs only when it is needed.

---

## Stacks

One folder per stack at the repo root. Each is a self-contained Compose project — managed by [Dockge](https://github.com/louislam/dockge), which reads them from the directory named in its `STACKS_DIR` (the repo checkout itself), or run with `docker compose up -d` from inside the folder.

| Stack | Purpose | Notes |
| --- | --- | --- |
| [`adguard/`](./adguard/) | LAN DNS + ad/tracker blocking + local DNS rewrites, DoH upstream | macvlan IP; needs `nas-host/` set up first |
| [`beszel/`](./beszel/) | Lightweight server + container monitoring | Hub + agent on the NAS; SQLite history |
| [`cloudflared/`](./cloudflared/) | Cloudflare Tunnel — outbound-only ingress | Token-based; routes managed in CF dashboard |
| [`dockge/`](./dockge/) | Compose stack manager (web UI) | Manages every stack in this repo from `STACKS_DIR` |
| [`homeassistant/`](./homeassistant/) | Home automation | `network_mode: host` for device/mDNS discovery, HTTP bound to `127.0.0.1` behind Traefik; Zigbee through [`zigbee2mqtt/`](./zigbee2mqtt/), not ZHA |
| [`homer/`](./homer/) | Static start page / service launcher | nginx + YAML (`assets/config.yml`); ~10–20 MB RAM, loopback `:8085` |
| [`immich/`](./immich/) | Photo/video library + phone backup | Intel iGPU passthrough (`/dev/dri`); CPU machine-learning image |
| [`media-automation/`](./media-automation/) | Media library automation — indexing, requests, fetching and retention | Single `DATA_DIR` mount for hardlinks; WebUIs on loopback; legacy download-client mounts in the gitignored override |
| [`music/`](./music/) | Music library tools (not a stack) | The Mac-side scripts that take music from Soulseek, qBittorrent and YouTube into the Plex library: inventory, staging with store tags and covers, `flac2aac.sh` to Apple AAC, then copy and merge into the share. [`README.md`](./music/README.md) lists them by workflow step; the `curating-music-for-plex` skill and the intake folder's `AGENTS.md` are next to them |
| [`ntfy/`](./ntfy/) | Push notification server | Alert sink for Kuma + Beszel; iOS via the ntfy.sh upstream relay |
| `opencloud/` | File sync + collaboration suite | OpenCloud + Collabora + Keycloak + LDAP behind Traefik |
| [`socket-proxy/`](./socket-proxy/) | Read-only Docker API for Uptime Kuma and the Beszel agent | GET only, on containers, images and info; Kuma uses `http://socket-proxy:2375`, the agent `127.0.0.1:2375` |
| [`traefik/`](./traefik/) | Reverse proxy — TLS + per-host routing | Routes in `dynamic/routes.yml`, one cert per hostname via Cloudflare DNS-01 |
| [`updates/`](./updates/) | Morning container updates + weekly update mail (not a stack) | NAS cron runs `update.sh` in `python:3.14-alpine` with the Docker socket; apps and policies in `config.toml`; Compose through Dockge |
| [`uptime-kuma/`](./uptime-kuma/) | Uptime monitoring | Liveness probes + outbound deadman heartbeat + push monitor for the morning updates |
| [`zigbee2mqtt/`](./zigbee2mqtt/) | Zigbee coordinator + MQTT broker | SONOFF Dongle-M over TCP; Mosquitto on loopback; Home Assistant connects over MQTT |

Each stack folder typically contains:

- `docker-compose.yml` (or `compose.yaml` for `devbox/` and `dockge/`)
- `.env.example` — copy to `.env` and fill in. Only stacks that actually
  reference variables have one; `homeassistant/`, `uptime-kuma/` and `devbox/`
  need no configuration
- host-level prep (the DNS macvlan network, shim and boot hook) lives in `nas-host/`, not in a stack

Out of scope: Plex / Plexamp run on the NAS but are not tracked here.

---

## Architecture overview

```
                  ┌────────────────────────────────────────────┐
                  │                Internet                    │
                  └───────────────────┬────────────────────────┘
                                      │ HTTPS only
                          ┌───────────▼───────────┐
                          │  Cloudflare (Edge)    │
                          │  - DNS (public)       │
                          │  - WAF / TLS          │
                          │  - Access (OAuth/SSO) │
                          │  - mTLS / svc tokens  │
                          └───────────┬───────────┘
                                      │ Cloudflare Tunnel
                                      │ (no inbound ports)
┌─────────────────────────────────────▼──────────────────────────────────────┐
│                                  Homelab                                   │
│                                                                            │
│   ┌──────────────┐    ┌────────────────┐    ┌──────────────────────────┐   │
│   │ cloudflared  │───▶│ Reverse Proxy  │───▶│ Self-hosted services     │   │
│   │ (tunnel)     │    │ (Traefik)      │    │ Immich, OpenCloud,       │   │
│   └──────────────┘    └────────────────┘    │ ntfy, media automation,  │   │
│                                             │ Home Assistant           │   │
│                                             └──────────────────────────┘   │
│                                                                            │
│   ┌──────────────┐    ┌────────────────┐    ┌──────────────────────────┐   │
│   │ AdGuard Home │    │ Dockge         │    │ Monitoring               │   │
│   │ (DNS + local │    │ (stack mgmt)   │    │ Uptime Kuma + Beszel     │   │
│   │  rewrites)   │    │                │    │ → ntfy (push alerts)     │   │
│   └──────────────┘    └────────────────┘    └──────────────────────────┘   │
│                                                                            │
│              NAS (storage, Docker host, container runtime)                 │
└────────────────────────────────────────────────────────────────────────────┘
```

### Key design choices

- **No inbound ports.** All external traffic enters via **Cloudflare Tunnel**; the home router exposes nothing.
- **One name everywhere.** Public hostnames (e.g. `photos.example.com`) resolve to Cloudflare from the internet, and to internal IPs from the LAN via **AdGuard Home DNS rewrites**. Same URLs and same TLS anywhere; the auth in front of them depends on the path taken (see **Auth at the edge**).
- **HTTPS everywhere**, including LAN-only paths. No plaintext between hops.
- **Auth at the edge.** Cloudflare Access enforces SSO/OAuth for humans; service tokens and **mTLS** for machine-to-machine — every policy is evaluated at the Cloudflare layer, not inside the apps.
- **Loopback-bound UIs.** Service WebUIs publish to `127.0.0.1` so the normal path is via Traefik (+ Cloudflare Access for public names) rather than a LAN bypass. Traefik itself runs `network_mode: host` to reach those loopback origins, and publishes only 80/443 — its dashboard is a LAN-only route, not an open port.
- **Declarative.** Every stack is described as code (`docker-compose.yml`, env templates). Config lives here; runtime data does not.

---

## Monitoring

Four layers, each catches what the others can't, all alerts converge on **ntfy**.

| Layer | Tool | Where | Watches | Why it exists |
| --- | --- | --- | --- | --- |
| 1. Liveness | [Uptime Kuma](./uptime-kuma/) | NAS (internal) | Per-container Docker state + loopback HTTP-keyword probes | Catches "app crashed" / "container restart loop" before users notice |
| 2. Resources | [Beszel](./beszel/) | NAS (internal) | CPU, RAM, disk, temperature, per-container metrics | Catches "disk filling", "OOM kills", "thermal throttling" — thresholds, not liveness |
| 3. End-to-end | [Better Stack](https://betterstack.com/) (free tier) | External | Public probes of user-facing services (Immich, OpenCloud) | Validates the full path: DNS → CF edge → tunnel → cloudflared → Traefik → app. Survives the NAS being completely down. |
| 4. Deadman | Better Stack heartbeat | External (Kuma pings out) | NAS itself is alive and on the internet | Layers 1–2 can't alert when they're the thing that's down. Kuma hits the heartbeat URL on every check; absence = page. |

**Alert sink:** all four layers fan out to a self-hosted ntfy instance → push to phone. One channel, one inbox, one rate-limited topic.

**Status page:** `status.example.com` — Better Stack-hosted, lists user-facing services only (Immich, OpenCloud). Bookmark for "is it me or is it down" before contacting support.

**Heartbeat wiring:** the Kuma monitor that probes the Better Stack heartbeat URL doubles as the deadman ping — no cron, no extra moving parts. Period 5 min + grace 5 min = ~10 min worst-case detection.

### Why not just one tool?

- Kuma alone: silent if the NAS dies, blind to thresholds, can't see the public path.
- Beszel alone: doesn't probe HTTP endpoints or alert on "container missing".
- Better Stack alone: 10 free monitors won't cover every container; no resource metrics.

Each tool does what it's cheapest at. Total cost: $0 + ~150 MB RAM.

---

## Outbound email

Transactional user-facing mail (OpenCloud invitations, password resets, share notifications, …) is sent through **[Resend](https://resend.com/)** as an SMTP relay. Any stack that needs to send mail is configured with Resend's SMTP host + a per-stack API key; the sending domain (`example.org`) is DKIM/SPF-verified in Resend so mail lands in inboxes, not spam.

Kept out-of-repo: `SMTP_PASSWORD` (the Resend API key) lives in each stack's ignored `.env`, never in Git. The example templates (`.env.example`) document the key names but not the values.

Why external: running our own MTA on a residential IP is a losing game (RBLs, port 25 blocked at the ISP, DKIM/DMARC alignment friction). Resend's free tier covers homelab volume comfortably.

---

## Conventions

- **Secrets never in Git.** `.env` files are ignored; only `*.example` templates are versioned. See `.gitignore` for the full list.
- **One stack = one folder = one Compose project.** The repo checkout *is* Dockge's stacks dir: point `STACKS_DIR` at it and every folder becomes a managed stack. Dockge mounts that path to the identical path inside its container so the Docker daemon resolves compose paths correctly on the host.
- **Image tags.** Databases are pinned by digest, because an unattended major bump can migrate data irreversibly. Critical services (AdGuard, Home Assistant, Zigbee2MQTT, Mosquitto) track a minor (`:v1.0`, `:2026.11`) and take its patches; other services, Traefik included, track a major (`:v3`, `:2`) or `:latest`. [`updates/`](./updates/) pulls them each morning, one app at a time, and rolls an app back if it does not become healthy. Immich tracks `:v3`, never rolled back. [`updates/config.toml`](./updates/config.toml) says which app gets which. A release past an app's tag goes in the weekly update mail and is moved to by hand after reading its notes.
- **Stack-relative paths.** Because each stack folder *is* the Dockge stack dir, runtime data lives next to the compose file (`./data`, `./appdata`, …). Host-specific paths (shares, external media) are passed in via env vars (`UPLOAD_LOCATION`, `QBT_DOWNLOADS_DIR`, …) so the compose stays portable across hosts.

### Adding a service

Each step's details live in the linked README.

1. **Compose:** a service in its stack's `docker-compose.yml`, shaped like its neighbours: web port on `127.0.0.1`, `mem_limit`, a `healthcheck`, the stack's log rotation, state in `./appdata`. New variables go in `.env.example`.
2. **Power** (`media-automation/` only): add the container to `CONTAINERS` in [`scripts/power.sh`](./media-automation/scripts/power.sh), or it stays off; anything that must run on each wake goes in its `search`.
3. **Route:** a router and a service in `traefik/dynamic/routes.yml`, `private` unless it is meant to be public. If the app checks the Host header, allow its hostname.
4. **Start page:** a tile in `homer/assets/config.yml`, after the route exists.
5. **Updates:** a table in [`updates/config.toml`](./updates/README.md) and a 64×64 icon as `updates/icons/<key>.png` (the dashboard-icons PNG, `sips -Z 64`); the tests fail without it. Check with `updates/update.sh --check`.
6. **Login:** turn on the app's own login unless it has nothing to protect; `private` only limits who reaches it.
7. **Docs:** the stack's README (service table and setup), and the [Stacks](#stacks) table for a new stack.
8. **Monitoring:** an Uptime Kuma monitor for an always-on service; a stack that sleeps has none.

---

## What is not in Git

Compose files and env templates live here; the state below does not, and a
rebuild needs it from elsewhere. Step-by-step restore procedures live in a
runbook kept on the NAS rather than in this repo, since they describe which
admin surfaces are reachable and how they are contained.

| State | Lives in | Recovered from |
| --- | --- | --- |
| TLS certs, ACME account | Traefik (`traefik/acme/acme.json`) | NAS snapshot; certs re-issue on demand (routes themselves are in Git) |
| DNS rewrites, allow/deny lists | AdGuard Home (`adguard/conf/AdGuardHome.yaml`) | Resolvers, lists and rewrites tracked in [`AdGuardHome.yaml.example`](./adguard/conf/AdGuardHome.yaml.example); the rest of the config, query log and stats (`adguard/work`) from NAS snapshot |
| Monitors, notification channels | Uptime Kuma SQLite (`uptime-kuma/`) | NAS snapshot |
| Dashboards, alert rules | Beszel SQLite (`beszel/data`) | NAS snapshot |
| Devices, integrations, users, history | Home Assistant (`homeassistant/config/.storage`, recorder DB) | HA's own backups (`homeassistant/config/backups`) or NAS snapshot; the hand-written YAML is in Git |
| Photos, albums, faces | Immich upload dir + Postgres | NAS snapshot for originals, plus a logical `pg_dump` for the database, restored from the same point in time |
| Tunnel routes, Access policies, DNS | Cloudflare dashboard | Cloudflare account (no local copy) |
| Public probes, status page, heartbeat | Better Stack | Better Stack account (no local copy) |
| Secrets | per-stack `.env` on the host | Recreated from `.env.example` + password manager |

---

## Publishing

This repository is generated from a private one by
[`tools/publish-public/`](./tools/publish-public/): after CI passes on the
private `main`, a workflow pushes one snapshot commit here with a deploy key,
the only actor this repository's rulesets let update `main`.

- `paths.txt` is the allowlist. A path no line matches is never published:
  nothing that helps an attack, and no home automations or household
  routines.
- `replacements.txt` swaps real values for placeholders and `forbidden.txt`
  lists what must never appear. Both hold real values, so neither is
  published.
- In a published file, lines between `<!-- private -->` and
  `<!-- /private -->` (Markdown) or `# private` and `# /private` (YAML,
  shell, TOML) are cut, and a `<!-- public` … `public -->` block, hidden in
  the private copy, is shown.
- `fake/<path>` is published at `<path>`: sample configs with invented
  values in place of the private ones.
- A Markdown link to a path that is not published becomes plain text.
- The leak guard fails the run, before anything is pushed, on a real value,
  a forbidden pattern, a leftover marker or a path that must stay private;
  gitleaks then scans the tree.

---

## License

Personal infrastructure. No license granted — content is shared for reference.
There is intentionally no `LICENSE` file: absent one, default copyright
applies and no reuse rights are granted.
