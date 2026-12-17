#!/usr/bin/env python3
"""End-to-end exercise using only synthetic media and a disposable Immich server."""
import gzip
import json
import os
from pathlib import Path
import runpy
import secrets
import signal
import subprocess
import sys
import tempfile

CLI = Path(__file__).resolve().with_name("immich-drill")
app = runpy.run_path(str(CLI))
VERSION = "v3.4.2"

# Ask the real API to ingest a generated PNG and MP4. No external requests.
UPLOAD = """
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
async function post(path, body, headers) {
  const r = await fetch('http://127.0.0.1:2283/api' + path, {method:'POST', headers, body});
  if (!r.ok) throw Error(path + ' returned HTTP ' + r.status);
  return await r.json();
}
(async () => {
  const json = {'Content-Type':'application/json'};
  const user = {email:'demo@example.org', password:fs.readFileSync(0, 'utf8')};
  await post('/auth/admin-sign-up', JSON.stringify({...user,name:'Demo'}), json);
  const login = await post('/auth/login', JSON.stringify(user), json);
  for (const [name, type, args] of [
      ['photo.png','image/png',['-frames:v','1']],
      ['movie.mp4','video/mp4',['-c:v','libx264']]
  ]) {
    const file = '/tmp/' + name;
    execFileSync('ffmpeg', ['-loglevel','error','-f','lavfi','-i','color=blue:s=64x64:d=0.2', ...args, file]);
    const form = new FormData();
    for (const field of ['fileCreatedAt','fileModifiedAt']) form.set(field,new Date().toISOString());
    form.set('deviceAssetId',name);
    form.set('deviceId','demo');
    form.set('assetData',new Blob([fs.readFileSync(file)],{type}),name);
    await post('/assets', form, {Authorization:'Bearer '+login.accessToken});
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
"""


def make_backup(root):
    drill = app["Drill"]()
    try:
        drill.start_database()
        drill.start_server(VERSION)
        app["docker"]("exec", "-i", drill.app, "node", "-e", UPLOAD,
                      data=secrets.token_hex(24).encode())
        _, assets = drill.select(None)
        for asset in assets:
            source = asset["path"]
            target = root / Path(source).relative_to("/data")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(subprocess.check_output(
                ["docker", "exec", drill.app, "cat", source], timeout=30))
        dump = root / "backups" / f"immich-db-backup-20261212T000000-{VERSION}-pg14.sql.gz"
        dump.parent.mkdir()
        raw = subprocess.check_output(["docker", "exec", drill.db, "pg_dump", "-U", "postgres",
                                       "-d", "immich", "--clean", "--if-exists"], timeout=90)
        dump.write_bytes(gzip.compress(raw))
    finally:
        drill.cleanup()


def check(root, expected, reason=None):
    # The intentional failure in the demo must never page a real operator.
    env = os.environ.copy()
    env.pop("IMMICH_DRILL_WEBHOOK_URL", None)
    run = subprocess.run([sys.executable, str(CLI), str(root), "--all", "--json"],
                         stdout=subprocess.PIPE, text=True, env=env)
    report = json.loads(run.stdout)
    errors = [row["error"] for row in report.get("results", []) if "error" in row]
    if (run.returncode != (1 if reason else 0) or report.get("checked") != 2
            or report.get("passed") != expected or (reason and errors != [reason])):
        raise RuntimeError(f"Unexpected result: {report}")
    print(f"{report['status']}  {expected}/2 originals verified", *errors, flush=True)


def main():
    with tempfile.TemporaryDirectory(prefix="immich-demo-") as folder:
        root = Path(folder)
        print("Creating a disposable Immich library with one photo and one video…", flush=True)
        make_backup(root)
        print("1. Restoring the complete backup", flush=True)
        check(root, 2)
        print("2. Removing the photo from the test copy and repeating the drill", flush=True)
        next(root.rglob("*.png")).unlink()
        check(root, 1, "Missing original")
    print("Demo passed. The intact backup worked and the missing photo was detected.")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except (OSError, RuntimeError, app["DrillError"], subprocess.SubprocessError, ValueError) as exc:
        sys.exit(f"Demo error: {exc}")
