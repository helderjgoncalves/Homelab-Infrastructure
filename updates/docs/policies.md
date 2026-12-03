# What each run does

Part of [Container updates](../README.md).

```mermaid
flowchart TD
  app["App in config.toml"] --> up{"Its containers running?"}
  up -- no --> skip["Skipped"]
  up -- yes --> policy{"policy"}
  policy -- report --> report["Newer release: pushed once,<br/>row in the Sunday mail"]
  policy -- floating --> pull["Pull the tag it runs"]
  pull --> changed{"Image changed?"}
  changed -- yes --> major{"Another major,<br/>with hold_major?"}
  major -- no --> recreate["Recreate and health check"]
  major -- yes --> past
  changed -- no --> past
  policy -- semver --> gh["Read the GitHub releases"]
  gh --> which{"Newest release"}
  which -- "patch, or minor<br/>past wait_days" --> recreate
  which -- "minor inside<br/>wait_days" --> waiting["Newer releases row,<br/>installs itself later"]
  which -- "major, or minor<br/>with pin_minor" --> past
  past{"Release past the tag?"}
  past -- no --> nothing["Nothing to do"]
  past -- "yes, auto set" --> judged["Checks in code,<br/>then Workers AI"]
  past -- "yes, no auto" --> hand["Pushed, and a row in the<br/>Sunday mail: by hand"]
  judged -- "the tag change is all it takes" --> recreate
  judged -- "needs a hand" --> hand
```

Floating and semver apps need all their containers running, and they move together; a report app needs only its first. [When an update fails](failures.md) covers what follows a recreate, and [By itself](auto.md) what Workers AI is asked.

`config.toml` lists the apps, one `[apps.<key>]` table each, and each app has a policy. Its header explains every field. A container in no app is left alone.

| Policy | Action | Today |
| --- | --- | --- |
| `floating` | Pull the tag the containers run and recreate only if the image changed. The tag is how far it moves: a minor tag (`v3.7`) takes patches, a major tag (`2`) minors too, `latest` everything. The newest release past the tag is a **Newer releases** row in the Sunday mail, moved to by hand by changing the tag. With `hold_major = true`, for images with no major tag, a pulled image whose version label is another major gets the old image's tag back and is a **Newer releases** row instead. With `image`, any other tag is reported and left alone. | The exact version, every release judged by Workers AI: Home Assistant (`2026.11.3`), Homer (`v26.11.4`). Patches only: Zigbee2MQTT (`2.14`). Within a major: Mosquitto (`2`, `variant = "-alpine"`), Traefik (`v3`), Uptime Kuma (`2`), Beszel and its agent (`0`), Dockge (`1`), Maintainerr (`3`), Seerr (`v3`); Radarr, Sonarr, Prowlarr, qBittorrent and the socket proxy (`latest` with `hold_major`). Everything: Cloudflared (`latest`, calendar versions) |
| `semver` | Follows the GitHub releases. A patch is taken that morning. A new minor is taken that morning too, unless the app sets `wait_days`: then its `.0` waits that many days, and a patch of that minor meanwhile is taken that morning. Immich has `wait_days = 7`. The exact tag is pulled and retagged as the tag the containers run (`:v3`), then Compose starts it with `--pull never`. Another major is never taken; it is a **Newer releases** row. With `pin_minor = true` only patches are; a newer minor is a **Newer releases** row too. Not rolled back unless `rollback = true`. | Immich server and machine learning (`:v3`, no rollback); AdGuard Home (`:v1.0`, a local tag because AdGuard publishes no minor tag, patches only, rolled back) |
| `report` | Never bumped. A newer release is included once, in the Sunday mail. | OpenCloud (its upgrade is a procedure, see `opencloud/AGENTS.md`), QTS |
| `package` | A QNAP package, installed by the updater. Each stable release goes in the first morning nobody is using it; a running package is stopped, updated and started again. While it is in use the release waits, a row in the Sunday mail. A new major is pushed once and mailed, installed by hand. | Plex (in use: someone watching, or a download or conversion), Tailscale (in use: another device connected) |

The services the house or the network stops without (AdGuard Home, Zigbee2MQTT) take patches only: their minors may carry breaking changes, so those are read and moved to by hand, or judged by Workers AI where the app has `auto`. Home Assistant has calendar versions, where a patch can break things as well as a new month, so it is pinned to its exact version and Workers AI decides on every release. Mosquitto takes 2.x minors: it has no notes to judge, releases a minor every few years, and a new major, mailed, is where its defaults changed last (2.0). Traefik carries all ingress but takes v3 minors: its behaviour changes ship in patches as often as in minors, so a minor tag would add work without avoiding them. The rest take everything but a new major.

`critical = true` is on Immich, Traefik and AdGuard Home: their new majors are always installed by hand, never asked about, even with `auto`. `update.sh --check` lists what a new patch, minor and major does to each app, and fails if a critical app's tag would take a major by itself.

`members` are the other containers of an app, such as Immich's Postgres and Valkey or OpenCloud's Collabora and Yjs. They are only named in the log.

Plex is the QNAP package, not a container (`releases = "plex"`), installed by the updater like Tailscale below. The script reads the version from the running Plex on `127.0.0.1:32400`; a Plex that is not running is skipped, because its installer always enables and starts it. The release comes from Plex's public feed, `https://plex.tv/api/downloads/5.json`, which names only public releases (beta builds need a Plex Pass token). The NAS's `uname -m` picks the file (`x86_64` → `PlexMediaServer-<version>-x86_64.qpkg`, `aarch64` → `aarch64`); the feed must name exactly that file on `downloads.plex.tv` with a SHA-1, else the release counts as a failed check. Before anything is downloaded, a root script on the NAS asks Plex who is playing (`/status/sessions`) and whether the transcoder runs (`/transcode/sessions`, downloads and conversions), with the token from Plex's `Preferences.xml`, which never leaves the NAS. Anyone playing, or a transcoder session, makes the release wait for the next morning; a Plex that does not say counts as a failed check. Otherwise the file is downloaded and checked against the SHA-1, its install script must name Plex Media Server and the version QTS lists (`1.43.6` for `1.43.6.11212-fa660d0cd`) and the CPU, and it runs as root on the NAS the same way as Tailscale's. It asks Plex again just before stopping it, stops it with `plex.sh`, runs the installer, which starts Plex again, and checks that QTS lists the new version in the same folder. The installer keeps `Library/`, the database and settings. Plex must then answer with the new version within three minutes, asked from a new container. Anything else is mailed, that version is not tried again, and there is no rollback.

QTS is the NAS firmware (`releases = "qts"`). The script reads the running version, build counter and build date with `getcfg`, and the model and Live Update feed from `/etc/config/uLinux.conf`, the same feed QTS itself checks. A newer version, or a rebuild of the same one, goes in the Sunday mail with its release notes. A model missing from the feed counts as a failed check. It never installs firmware.

Tailscale is the QNAP package (`releases = "tailscale"`). The script reads its version and whether it is enabled from `/etc/config/qpkg.conf`. The release comes from Tailscale's own package server, stable track only: `https://pkgs.tailscale.com/stable/?mode=json` names the version (`QPKGsVersion`) and one file per QNAP CPU. The NAS's `uname -m` picks the file (`x86_64` → `Tailscale_<version>_x86_64.qpkg`, `aarch64` → `arm_64`), and any other CPU, an odd minor (Tailscale's unstable builds) or a file named for another version or CPU is refused. When the package is enabled, the run first reads `tailscale status --json`: a peer marked `Active` (a device with a live session to the NAS) makes the release wait for the next morning, and nothing is downloaded. A tailscaled that does not answer counts as a failed check. Otherwise the run downloads the file to `state/packages/`, checks it against the `.sha256` next to it on the server, checks that the package's own install script names that version and CPU, and runs it as root on the NAS from a privileged one-shot container (`nsenter` into the host's namespaces). The script first moves itself into the host's root cgroups, so the daemon it starts does not die with the container. It stops Tailscale, runs the installer, and starts it again if it was enabled. Both installers get `QINSTALL_PATH`, the volume the package is installed on, as App Center gives it; without it, QNAP's installer puts a second, empty copy on the volume of the Public share. A package QTS then lists in another folder is mailed as a failure. Tailscale's installer keeps `Enable` and its `state/` folder, so it stays as it was and logged in. Then QTS and the `tailscale` binary must both report the new version; otherwise the failure is mailed, that version is not tried again, and the file is deleted either way. A Tailscale that was running must reach the same `BackendState` (`Running`) within a minute, checked from a new container once the installer's is gone; if not, that is mailed. There is no rollback: an install that fails is redone by hand from the same URL. A new major is pushed and mailed, not installed: Tailscale's GitHub notes only link its changelog, too long for Workers AI to read whole.

`--dry-run` reads `tailscale status` and who watches Plex too, to say whether a release would wait, but downloads and installs nothing.

A floating or semver app is skipped unless all its containers are running, and they move together. A report app only needs its first container running.

Compose runs inside `compose_container` (Dockge), with the project, service and every file Compose put on the containers' labels, so an override file such as Immich's is never dropped. A container that Compose did not start is reported and left alone. The compose container's own app is recreated last, from a one-shot container.

If `config.toml` cannot be read or has a mistake, nothing runs. The error is mailed like a failed update, and the run exits 1, so the heartbeat goes down.

An error in one container is reported and the run goes on with the next. If the run is stopped midway, what already moved is kept for the Sunday mail.

A release check that fails (GitHub, Docker Hub, the Plex feed, QTS Live Update or Tailscale's stable feed) is only logged, unless it fails three mornings in a row; then it is mailed once.
