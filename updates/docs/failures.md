# When an update fails

Part of [Container updates](../README.md).

```mermaid
stateDiagram-v2
  direction LR
  [*] --> Pull
  Pull --> Pull: busy or unreachable registry, 4 tries 30, 60 and 120 s apart
  Pull --> PullFailed: still failing, or any other error
  Pull --> Recreate
  Recreate --> Health
  Recreate --> Rollback: recreate fails
  Recreate --> KeptAsIs: fails, no rollback
  Health --> Updated: healthy within 6 min
  Health --> Rollback: unhealthy
  Health --> KeptAsIs: unhealthy, no rollback
  Rollback --> Rejected: previous image back
  Rollback --> PruneHold: restore fails too
  PullFailed: Pull failed, nothing changed, tried again the next morning
  Health: Health check
  Updated: Updated, pushed, row in the Sunday mail
  Rollback: Previous image tagged back (and rollback_files), recreated
  Rejected: Mailed, version in rejected.tsv, not tried again
  PruneHold: Mailed, state/prune.hold written, weekly prune skipped
  KeptAsIs: Immich, mailed and left as it is
```

Every failure is written to `state/cron.log` with its error, as well as mailed. A pull that fails because the registry is busy or out of reach ("too many requests", a timeout, a reset connection, a DNS failure, a 500, 502, 503 or 504) is tried four times, after pauses of 30, 60 and 120 seconds, before it counts as failed. A whole run spends at most 5 minutes on such pulls, failed tries and pauses alike, so it still reaches the media stack before Home Assistant stops it; past that, such a pull fails after one try. A refused connection to the Docker socket itself is not a busy registry, and fails at once. Any other pull error fails at once. A failed pull changes no container: the next morning tries the same release again.

A pull that failed on a busy or unreachable registry is not mailed the first time, only logged, because the next run that pulls it usually gets it. `state/pull-retry.tsv` keeps the day it first failed, and it is mailed when the app's pull fails that way again, once, however the error is worded. A pull of the app that works clears the line. An app not tried in between, like the media stack on the days it sleeps, keeps it; a line older than 14 days of an app no longer tried is dropped.

Healthy means its healthcheck passes within 6 minutes. A container without one must stay up for three checks 15 seconds apart. A container that restarts while it is checked is not healthy.

A healthcheck that answers `/ping` says the app is up, not that it still works. An app with `health_url` (Radarr, Sonarr and Prowlarr: their health API) is also asked what it finds wrong, with curl in its own container, once before the update and again once it is healthy. The API key comes from `health_key` (their `config.xml`), read in the container, so it never leaves it. An error from a check that listed none before, such as an indexer or download client the new version can't use, makes the update not healthy, and it is rolled back like one that fails its healthcheck; the mail says what the page listed. A new error is asked about three times, 30 seconds apart, since a check can fail while the app is still starting. An error that was there before (qBittorrent stopped) is not the update's, and warnings don't count. A page that answered before and not after is a failure too; one that could not be read before is not compared.

If a recreate fails or the container does not become healthy, the previous image is tagged back and the container is recreated. That failure is mailed that morning. The image that failed is written to `state/rejected.tsv` and is not tried again; the next new image is. Delete its line to try it again.

If restoring the previous image also fails, `state/prune.hold` is written and the weekly prune is skipped, so the previous image stays on disk. Each skipped prune is mailed the next morning as a reminder. Delete the file once the container is fixed.

Immich, a `semver` app without `rollback`, is never rolled back, because the new server may already have migrated its database. A failed or unhealthy Immich update is mailed and left as it is. An unhealthy one still runs the new version, so it is also an **Updated** row in the Sunday mail. A version whose recreate failed is written to `state/rejected.tsv` and not tried again.

AdGuard Home is LAN DNS, so it has `rollback = true`, and `pin_minor = true`, because since v1.0 its minors may break things. Before the update, `rollback_files` (its `AdGuardHome.yaml`) are copied out of the container, with their owner and mode. If the new version fails to start or is not healthy, `:v1` is tagged back to the previous image, the container is created without starting, the saved config is put back over the one the new version may have migrated, and only then does it start. The failure is mailed, and the version goes to `state/rejected.tsv` like a floating image. If the config cannot be copied out, nothing is updated. Its healthcheck asks AdGuard for a name its `*.PUBLIC_ZONE` rewrite answers, on its LAN address, so healthy means DNS answers, and an update that breaks DNS is rolled back within about two minutes.
