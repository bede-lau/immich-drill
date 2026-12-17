# Immich Drill

Can you download your original photos and videos after a restore? This CLI replays a database backup into a disposable PostgreSQL instance, starts the matching Immich server, and compares the bytes delivered by its original-file API with the SHA-1 checksums in the restored database.

Run once or [schedule a daily check](#daily-checks-and-failure-alerts) with stale-backup detection and optional webhook alerts. Immich Drill checks backups you already make.

## Try the demo

Use Python 3.9+ and a local Docker engine running Linux containers. No Python packages, Compose file, Immich account or API key are required. Docker pulls the images on first use.

```sh
python3 demo.py
```

The demo generates a PNG and MP4, uploads them to a temporary Immich v3.4.2 library, and backs it up. It runs the CLI twice, removing the test photo before the second run. The expected results are a 2/2 pass followed by a 1/2 failure with “Missing original”. The demo exits successfully only if both outcomes match.

## Check your snapshot

Point the command at a trusted, unpacked backup of Immich's media directory. Use the files from the same snapshot as the database dump. A typical layout looks like this.

```text
snapshot/
  backups/immich-db-backup-20261212T000000-v3.4.2-pg14.19.sql.gz
  upload/...
  library/...
  encoded-video/...
```

```sh
# Check 10 originals from the newest timestamped dump
./immich-drill /path/to/snapshot

# Verify every managed photo and video and save the report
./immich-drill /path/to/snapshot --all --json > report.json

# Use a separate or renamed dump
./immich-drill /path/to/snapshot --dump /path/to/dump.sql.gz --version v3.4.2 --sample 25
```

You can also run `python3 immich-drill` if your archive utility removed the executable bit. The default sorts routine backup filenames by capture time. It stops on a broken latest dump. Specify `--dump` to test an earlier backup. Use the original server tag for renamed dumps.

## Daily checks and failure alerts

Choose a time after your nightly backup finishes. Point the command at a stable path containing the latest completed snapshot. Keep that snapshot unchanged while a drill is running.

```sh
# Run at 03:00 local time every day. Check 10 random originals by default.
./immich-drill /path/to/snapshot --daily 03:00

# Or verify every managed original daily with a custom age limit and JSON logs.
./immich-drill /path/to/snapshot --daily 04:30 --max-age-hours 26 --all --json

# Test freshness and restore once, immediately.
./immich-drill /path/to/snapshot --max-age-hours 30
```

`--daily HH:MM` keeps the process running in the foreground. It waits for the next occurrence, starting immediately if launched during that minute. It selects the newest dump each time unless you pin one with `--dump`. Checks run serially and continue after failures. A sleeping host catches up once on wake. A stopped process cannot run checks or send alerts. Use a service manager to restart it after reboot. Stop with Ctrl+C or SIGTERM.

**Backup age.** Daily checks reject dumps older than 30 hours by default. One-off checks only enforce freshness when you set `--max-age-hours`. A stale dump skips the restore and reports `STALE`. This measures the database dump's age. Media files are checked during the restore.

The timestamp in an Immich backup filename takes precedence over its modification time. If the Immich server uses a different time zone, supply its zone with `--backup-timezone UTC` or another IANA name. The schedule still follows the machine running Immich Drill. A timestamp more than five minutes in the future raises an error. Renamed dumps without a capture timestamp use file modification time, which can change when copied.

**Notifications.** Set `IMMICH_DRILL_WEBHOOK_URL` in the process environment to a Discord webhook or an HTTP endpoint that accepts the following JSON format. Keep the URL private and use HTTPS for remote endpoints.

```json
{"content":"Immich Drill · FAIL  2/3 verified  ·  3 managed  ·  0 external excluded  ·  1 missing"}
```

Each `FAIL`, `STALE` or `ERROR` triggers one POST. Successful checks and the synthetic demo stay silent. Alerts omit file paths, asset IDs and raw errors. See local logs for details. The receiver must return HTTP 2xx. Delivery uses a 10-second socket timeout and follows no redirects. Delivery failures appear on stderr and leave the original result intact.

With the variable set, you can test delivery by running a one-off check on an empty directory. This intentionally sends one `ERROR` alert and exits with code 2.

```sh
empty_dir=$(mktemp -d)
./immich-drill "$empty_dir" --json
rmdir "$empty_dir"
```

## Read the result

| Exit | Result | Meaning |
| --- | --- | --- |
| 0 | PASS | Every selected original was downloaded and matched. |
| 1 | FAIL | One or more selected originals were missing, unreadable, or failed verification. |
| 1 | STALE | The dump exceeded the age limit. No originals were checked. |
| 2 | ERROR | The drill could not complete. Check the input, Docker connection, version, and available space. |

A sample covers only the selected files. Sampling randomly interleaves images and videos, so a sample of two will include one of each when available. An empty managed library gives an error. External libraries are counted separately and excluded, along with deleted assets, thumbnails, albums, sidecars, and media that have no database row. A pass cannot establish that every expected database record survived.

Exit codes apply to one-off checks. Daily mode emits one result per run. With `--json`, each report occupies one line on stdout and progress goes to stderr. When a webhook is attempted, `notification` is `sent` or `failed`. Reports include asset IDs and paths, which can contain personal information. A failed path under `/data/` maps to the same relative path in your snapshot. Check that the indicated file exists and that the snapshot matches the dump date.

## Scope and isolation

- Tested on Immich v3.4.2 with the standard PostgreSQL 14 VectorChord image, default database owner `postgres`, and plain or gzip-compressed single-database `pg_dump` SQL. Other 2.x and 3.x tags with compatible schemas can be attempted. Custom database roles, cluster dumps, encrypted repositories, and other PostgreSQL versions are outside the tested scope.
- Use your own trusted SQL dumps. Docker runs the database with networking disabled. Valkey and the API share its loopback interface. No ports are published. No host directories are mounted. Only the dump and selected media are sent to the Docker engine, so use a local Docker context.
- The checker creates temporary download keys per asset owner in the restored copy. It stages one original at a time, streams the response through a hash, then removes the staged copy. Allow room for the Docker images, restored database, and largest selected file. A full run reads every managed original and may take a long time.
- The CLI removes its labeled containers and anonymous volumes after each run, including on ordinary failures. Docker keeps downloaded images. After a power loss, use the run name printed on startup with `docker ps -a --filter label=immich-drill=RUN_NAME` to identify any leftover containers.
- The reference for arranging a complete snapshot is the [Immich backup and restore guide](https://docs.immich.app/administration/backup-and-restore/).

Run `python3 -B -m unittest -v` for the scheduler, freshness and local webhook tests. These tests require no Docker engine. The demo above exercises the full Docker restore.

Independent community tool. MIT license for the checker and demo. The Docker images retain their respective licenses.
