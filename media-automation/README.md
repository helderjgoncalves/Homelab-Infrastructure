# media-automation

Plex Watchlist (synced by Seerr every 3 minutes) or a Seerr request (specific
TV seasons) → Radarr/Sonarr → qBittorrent → hardlink into the Plex library →
Maintainerr deletes it again once watched.

| Service | Port (loopback) | Role |
| --- | --- | --- |
| qBittorrent | `9080` (torrent `51513`) | Downloads into `/data/torrents/<category>` |
| Prowlarr | `9696` | Indexers, pushed to Radarr and Sonarr |
| Radarr | `7878` | Movies → `/data/media/movies` |
| Sonarr | `8989` | TV → `/data/media/tv` |
| Maintainerr | `6246` | Deletes watched and never-watched media by rule, via Radarr/Sonarr |
| Seerr | `5055` | Request portal: pick TV seasons; local logins for managed users |

All services share the `media` network and reach each other by container name.

[`updates/`](../updates/) updates each service every morning while it runs and
rolls one back if it is not healthy; a stopped stack is left alone. A new major
is never installed: it is in the Sunday mail. Maintainerr and Seerr follow their
major tags (`3`, `v3`); the linuxserver images have none, so they follow
`latest` and the updater holds a pulled image of another major.
Plex runs natively on the NAS and picks up new files by watching its folders.

## Power

The stack runs only when it is needed, and Home Assistant holds the rule.

- **Start** (`docker start`) also asks Radarr and Sonarr to search for
  everything missing. While the stack is off their RSS sync misses releases,
  so every start searches. Seerr picks up new Watchlist titles within 3
  minutes of starting.
- **Downloading** counts only items Radarr or Sonarr report as moving (or
  importing). A stalled torrent with no seeds is a warning there, so it never
  keeps the stack on; the next wake searches again.
- **Off:** Seerr is down too, so a request waits for the next start.
- A Home Assistant restart starts or stops nothing. If the stack was on, it
  stops at the end of the next cycle.

Home Assistant runs [`scripts/power.sh`](scripts/power.sh) on the NAS over SSH.

```sh
sh media-automation/scripts/power.sh status   # downloading | idle
sh media-automation/scripts/power.sh start
sh media-automation/scripts/power.sh stop
```

Home Assistant's key (not in Git) is
in `~nasuser/.ssh/authorized_keys` with a forced command, so it runs only this
script and only from the NAS itself:

```
from="127.0.0.1",command="sh /srv/stacks/media-automation/scripts/power.sh",no-pty,no-port-forwarding,no-agent-forwarding,no-X11-forwarding ssh-ed25519 … homeassistant-media-power
```

Log: `media-automation/state/power.log` (gitignored).

## Maintainerr

Four rule groups. Each fills a Plex collection of the same name, shown on Home
and in Recommended, and a title stays there at least 14 days before it is
deleted. A watched title enters it 46 days after the last view, so it goes 60
days after it:

| Rule group | Matches | Action |
| --- | --- | --- |
| A sair: filmes vistos | Movie last watched over 46 days ago, after it was added to Radarr | Delete |
| A sair: temporadas vistas | Season watched in full, last view over 46 days ago and after it was added to Plex, no unaired episodes | Unmonitor and delete the season |
| A sair: filmes nunca vistos | Movie in Radarr over a year, not watched since it was added | Delete |
| A sair: séries nunca vistas | Show in Sonarr over a year, no episode watched since it was added | Delete |

Plex keeps the watch history of a title that is deleted and requested again,
so only views after it was added count: a copy requested again is never
deleted for an old view, and goes after a year if nobody watches it.

Every group also requires:

- **Managed by Radarr/Sonarr**, under `/data/media/movies` or `/data/media/tv`.
  Titles in the older `Movies/` and `TV Shows/` folders are unknown to
  Radarr/Sonarr, so they never match: Maintainerr would otherwise delete them
  through Plex.
- **Not on the Watchlist.** Otherwise Seerr would request it again straight
  away. Removing a title from the Watchlist is how to let it go; to keep one
  that is not on it, exclude it in Maintainerr.

Deleting also clears the Seerr request, so adding the title to the Watchlist
again downloads it again.

Each rule run takes out of the collection whatever no longer matches, so
a title in it is kept if someone watches it (a film to the end, or an episode
of the season; a partial view does not count) or adds it to the Watchlist
before the run that would delete it.
Test a rule against a title, without changing anything, with
`POST /api/rules/test` and `{"rulegroupId": <id>, "mediaId": "<Plex id>"}`.

## Storage

```
$DATA_DIR/
├── torrents/{movies,tv,music}
└── media/{movies,tv,music}
```

`torrents/` and `media/` must be on the same filesystem, and Radarr, Sonarr
and qBittorrent must all see them through the single `/data` mount, or imports
silently fall back to copies.

qBittorrent also keeps its old mounts (`/downloads`, `/movies`, `/tv`,
`/music`) via the gitignored `docker-compose.override.yml`, so torrents added
before this layout keep seeding. Remove each one once nothing uses it.

## Migrating from the old `qbittorrent/` stack

Run on the NAS. Nothing here deletes data.

```sh
DOCKER=/usr/local/bin/docker
STACKS=/srv/stacks
DATA=/srv/media

# 1. Create the data root up front (Docker would otherwise create it as root).
mkdir -p $DATA/torrents/{movies,tv,music} $DATA/media/{movies,tv,music}
chown -R 1000:100 $DATA

# 2. Stop the old stack, then copy its config (settings + torrent list).
$DOCKER exec dockge docker compose -f $STACKS/qbittorrent/docker-compose.yml down
mkdir -p $STACKS/media-automation/appdata
cp -a $STACKS/qbittorrent/appdata $STACKS/media-automation/appdata/qbittorrent

# 3. Start the stack.
$DOCKER exec dockge docker compose -f $STACKS/media-automation/docker-compose.yml up -d
```

Once qBittorrent is confirmed healthy with all torrents present, the old
`qbittorrent/` folder can be removed.

## First-time app configuration

- **qBittorrent:** categories `movies`, `tv` (later `music`) saving to
  `/data/torrents/<category>`; set a seeding ratio/time limit.
- **Prowlarr:** add indexers; Settings → Apps → add Radarr (`http://radarr:7878`)
  and Sonarr (`http://sonarr:8989`) with their API keys.
- **Radarr / Sonarr:**
  - Download client: qBittorrent at `qbittorrent:9080`, category `movies` / `tv`,
    "Remove Completed" on.
  - Root folder: `/data/media/movies` / `/data/media/tv`.
  - Media Management: hardlinks on (default), "Unmonitor deleted" on.
  - No import lists: the Watchlist reaches them through Seerr.
- **Seerr:** sign in with the Plex owner account; add Radarr (`radarr:7878`,
  Ultra-HD/HD-1080p) and Sonarr (`sonarr:8989`, root `/data/media/tv`); turn on
  Watchlist sync for movies and series in the user's settings; create local
  users for managed Plex profiles.
- **Maintainerr:** connect Plex over SSL (Plex requires it; pick the
  `plex.direct` address Maintainerr offers), Radarr
  (`http://radarr:7878`), Sonarr (`http://sonarr:8989`) and Seerr
  (`http://seerr:5055`), then create the rule groups in [Maintainerr](#maintainerr).
- **Plex:** point the Movies and TV libraries at `$DATA_DIR/media/{movies,tv}`,
  keep "Scan my library automatically" on.
