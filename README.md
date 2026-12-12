# Immich Drill

Can you download your original photos and videos after a restore? This CLI replays a database backup into a disposable PostgreSQL instance, starts the matching Immich server, and compares the bytes delivered by its original-file API with the SHA-1 checksums in the restored database.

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

## Read the result

| Exit | Result | Meaning |
| --- | --- | --- |
| 0 | PASS | Every selected original was downloaded and matched. |
| 1 | FAIL | One or more selected originals were missing, unreadable, or failed verification. |
| 2 | ERROR | The drill could not complete. Check the input, Docker connection, version, and available space. |

A sample covers only the selected files. Sampling randomly interleaves images and videos, so a sample of two will include one of each when available. An empty managed library gives an error. External libraries are counted separately and excluded, along with deleted assets, thumbnails, albums, sidecars, and media that have no database row. A pass cannot establish that every expected database record survived.

JSON goes to standard output and progress goes to standard error. Reports include asset IDs and paths, which can contain personal information. A failed path under `/data/` maps to the same relative path in your snapshot. Check that the indicated file exists and that the snapshot matches the dump date.

## Scope and isolation

- Tested on Immich v3.4.2 with the standard PostgreSQL 14 VectorChord image, default database owner `postgres`, and plain or gzip-compressed single-database `pg_dump` SQL. Other 2.x and 3.x tags with compatible schemas can be attempted. Custom database roles, cluster dumps, encrypted repositories, and other PostgreSQL versions are outside the tested scope.
- Use your own trusted SQL dumps. Docker runs the database with networking disabled. Valkey and the API share its loopback interface. No ports are published. No host directories are mounted. Only the dump and selected media are sent to the Docker engine, so use a local Docker context.
- The checker creates temporary download keys per asset owner in the restored copy. It stages one original at a time, streams the response through a hash, then removes the staged copy. Allow room for the Docker images, restored database, and largest selected file. A full run reads every managed original and may take a long time.
- The CLI removes its labeled containers and anonymous volumes after each run, including on ordinary failures. Docker keeps downloaded images. After a power loss, use the run name printed on startup with `docker ps -a --filter label=immich-drill=RUN_NAME` to identify any leftover containers.
- The reference for arranging a complete snapshot is the [Immich backup and restore guide](https://docs.immich.app/administration/backup-and-restore/).

Independent community tool. MIT license for the checker and demo. The Docker images retain their respective licenses.
