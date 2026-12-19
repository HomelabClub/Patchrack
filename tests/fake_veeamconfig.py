#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Kevin Villarreal (Homelab Club)
"""A stand-in for Veeam Agent for Linux's `veeamconfig`, for tests only.

It keeps its state in a JSON file (FAKE_VEEAM_STATE, default /tmp/fake-veeam.json) and prints
the output formats shown in Veeam's documentation for Veeam Agent for Linux 13. A backup
started with `job start` runs for FAKE_VEEAM_RUN_SECONDS (default 6) and then succeeds,
unless the job name contains "fail" (Failed) or "warn" (Warning).
"""
import json
import os
import sys
import time
import uuid

STATE = os.environ.get("FAKE_VEEAM_STATE", "/tmp/fake-veeam.json")
RUN = float(os.environ.get("FAKE_VEEAM_RUN_SECONDS", "6"))


def load():
    if os.path.exists(STATE):
        with open(STATE) as f:
            return json.load(f)
    return {"jobs": [], "repos": [], "backups": [], "sessions": [], "points": []}


def save(st):
    with open(STATE, "w") as f:
        json.dump(st, f, indent=1)


def gid():
    return str(uuid.uuid4())


def ts(t, seconds=False):
    return time.strftime("%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M", time.localtime(t))


def table(headers, rows):
    widths = [max([len(h)] + [len(str(r[i])) for r in rows]) for i, h in enumerate(headers)]
    line = lambda vals: "  ".join(str(v).ljust(widths[i]) for i, v in enumerate(vals)).rstrip()
    print(line(headers))
    for r in rows:
        print(line(r))


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 < len(args) and not args[i + 1].startswith("--"):
            return args[i + 1]
        return True
    return default


def fail(msg, code=1):
    print(msg)
    sys.exit(code)


def find_job(st, args):
    jid, name = opt(args, "--id") or opt(args, "--jobid"), opt(args, "--name") or opt(args, "--jobname")
    for j in st["jobs"]:
        if (jid and j["id"] == jid.strip("{}")) or (name and j["name"] == name):
            return j
    fail("Backup job not found.", 2)


def advance(st):
    """Finish backups whose time is up."""
    now = time.time()
    for s in st["sessions"]:
        if s["state"] == "Running" and s["type"] == "Backup" and now - s["started"] >= RUN:
            n = s["job_name"].lower()
            s["state"] = "Failed" if "fail" in n else "Warning" if "warn" in n else "Success"
            s["finished"] = s["started"] + RUN
            if s["state"] != "Failed":
                job = next((j for j in st["jobs"] if j["id"] == s["job_id"]), None)
                if job:
                    b = next((b for b in st["backups"] if b["job_id"] == job["id"]), None)
                    if not b:
                        b = {"id": gid(), "job_id": job["id"], "job": job["name"], "repo": job["repo"], "created": now}
                        st["backups"].append(b)
                    kind = "Full" if not any(p["backup"] == b["id"] for p in st["points"]) or s.get("full") else "Increment"
                    st["points"].append({"id": gid(), "backup": b["id"], "job": job["name"], "type": kind,
                                         "created": s["finished"]})


def main(argv):
    st = load()
    advance(st)
    host = os.uname().nodename
    a = argv
    if not a:
        fail("Usage: veeamconfig <command>")
    cmd = a[0]
    sub = a[1] if len(a) > 1 else ""
    if cmd == "version":
        print("13.1.2.11")
    elif cmd == "license" and sub == "show":
        print("License source: Free\nLicense mode: Workstation\nStatus: Valid")
    elif cmd == "mode" and sub == "info":
        print("Mode: Standalone")
    elif cmd == "job" and sub == "list":
        table(["Name", "ID", "Type", "Repository"],
              [[j["name"], "{%s}" % j["id"], j["type"], j["repo"]] for j in st["jobs"]])
    elif cmd == "job" and sub == "info":
        j = find_job(st, a)
        print("Backup job")
        print(f"  ID: {{{j['id']}}}\n  Name: {j['name']}")
        print(f"  Repository name: {j['repo']}\n  Creation time: {ts(j['created'], True)}")
        print(f"  Options:\n     Compression: {['None', 'Rle', 'Lz4', 'Zstd 3', 'Zstd 9'][int(j.get('compression', 2))]}")
        print(f"     Max days: {j.get('maxdays', 7)}")
        if j.get("encrypted"):
            print("     Encryption: enabled")
        print("  Objects for backup:")
        for o in j.get("objects", []):
            print(f"  {o}")
    elif cmd == "job" and sub == "create":
        kind = a[2]
        name, repo = opt(a, "--name"), opt(a, "--reponame")
        if not name or not repo:
            fail("Missing --name or --reponame.", 2)
        if any(j["name"] == name for j in st["jobs"]):
            fail(f"Backup job with name [{name}] already exists.", 2)
        if not any(r["name"] == repo for r in st["repos"]):
            fail(f"Repository [{repo}] not found.", 2)
        if kind == "volumelevel":
            typ = "All System" if "--backupallsystem" in a else "VolumeLevel"
            objs = ["Include: entire machine"] if "--backupallsystem" in a else [f"Include Disk: {o}" for o in str(opt(a, "--objects", "")).split(",") if o]
        else:
            typ = "FileLevel"
            objs = [f"Include Directory: {o}" for o in str(opt(a, "--includedirs", "")).split(",") if o]
        j = {"id": gid(), "name": name, "type": typ, "repo": repo, "created": time.time(), "objects": objs,
             "compression": opt(a, "--compressionlevel", 2), "maxdays": opt(a, "--maxdays", 7),
             "schedule": None}
        if opt(a, "--at") or "--daily" in a or opt(a, "--weekdays") or opt(a, "--every"):
            j["schedule"] = {"weekdays": opt(a, "--weekdays"), "at": opt(a, "--at", "00:00"),
                             "every": opt(a, "--every"), "enabled": True}
        st["jobs"].append(j)
        print("Backup job has been created successfully.")
    elif cmd == "job" and sub == "edit":
        if "for" not in a:
            fail("Missing 'for'.", 2)
        j = find_job(st, a[a.index("for"):])
        opts = a[:a.index("for")]
        if opt(opts, "--maxdays"):
            j["maxdays"] = opt(opts, "--maxdays")
        if opt(opts, "--compressionlevel"):
            j["compression"] = opt(opts, "--compressionlevel")
        if opt(opts, "--name"):
            j["name"] = opt(opts, "--name")
        if opt(opts, "--reponame"):
            j["repo"] = opt(opts, "--reponame")
        if opt(opts, "--includedirs"):
            j["objects"] = [f"Include Directory: {o}" for o in opt(opts, "--includedirs").split(",")]
        print("Backup job has been modified successfully.")
    elif cmd == "job" and sub == "delete":
        j = find_job(st, a)
        st["jobs"].remove(j)
        print("Backup job has been deleted successfully.")
    elif cmd == "job" and sub == "start":
        j = find_job(st, a)
        if any(s["state"] == "Running" and s["type"] == "Backup" for s in st["sessions"]):
            fail("Another backup job is running.", 3)
        sid = gid()
        st["sessions"].append({"id": sid, "job_id": j["id"], "job_name": j["name"], "type": "Backup",
                               "state": "Running", "created": time.time(), "started": time.time(),
                               "finished": None, "full": "--activefull" in a})
        print("Backup job has been started.")
        print(f"Session ID: [{{{sid}}}].")
        print(f"Logs stored in: [/var/log/veeam/Backup/{j['name']}/Session_{time.strftime('%Y%m%d_%H%M%S')}_{{{sid}}}].")
    elif cmd == "schedule" and sub == "show":
        j = find_job(st, a)
        sc = j.get("schedule")
        if not sc:
            print("Run automatically: disabled")
        elif sc.get("every"):
            h = int(str(sc["every"]).split(":")[0])
            print(f"Every {h} hours\nRun automatically: {'enabled' if sc['enabled'] else 'disabled'}")
        else:
            full = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
            short = {d[:3]: d for d in full}
            days = full if not sc.get("weekdays") else [short.get(d[:3], d) for d in sc["weekdays"].split(",")]
            print(f"Days: {', '.join(days)}\nAt: {sc['at']}\nRun automatically: {'enabled' if sc['enabled'] else 'disabled'}")
    elif cmd == "schedule" and sub == "set":
        j = find_job(st, a)
        j["schedule"] = {"weekdays": opt(a, "--weekdays"), "at": opt(a, "--at", "00:00"),
                         "every": opt(a, "--every"), "enabled": True}
        print("Schedule has been set.")
    elif cmd == "schedule" and sub in ("enable", "disable"):
        j = find_job(st, a)
        if not j.get("schedule"):
            fail("Schedule is not configured for the job.", 2)
        j["schedule"]["enabled"] = sub == "enable"
        print(f"Schedule has been {sub}d.")
    elif cmd == "repository" and sub == "list":
        table(["Name", "ID", "Location", "Type", "Backup server"],
              [[r["name"], "{%s}" % r["id"], r["location"], r["type"], ""] for r in st["repos"]])
    elif cmd == "repository" and sub == "create":
        name, loc = opt(a, "--name"), opt(a, "--location")
        if any(r["name"] == name for r in st["repos"]):
            fail(f"Repository with name [{name}] already exists.", 2)
        typ = opt(a, "--type", "local")
        st["repos"].append({"id": gid(), "name": name, "location": loc.lstrip("/") if typ == "smb" else loc,
                            "type": {"smb": "cifs"}.get(typ, typ), "options": opt(a, "--options")})
        print("Repository has been created.")
    elif cmd == "repository" and sub == "delete":
        rid, name = opt(a, "--id"), opt(a, "--name")
        r = next((r for r in st["repos"] if r["id"] == str(rid).strip("{}") or r["name"] == name), None)
        if not r:
            fail("Repository not found.", 2)
        if any(j["repo"] == r["name"] for j in st["jobs"]):
            fail("Repository is used by a backup job.", 2)
        st["repos"].remove(r)
        print("Repository has been deleted.")
    elif cmd == "repository" and sub == "rescan":
        print("Rescan has been completed.")
    elif cmd == "backup" and sub == "list":
        table(["Job name", "Backup ID", "Repository", "Created at"],
              [[f"{host} {b['job']}", "{%s}" % b["id"], b["repo"], ts(b["created"])] for b in st["backups"]])
    elif cmd == "backup" and sub == "delete":
        bid = str(opt(a, "--id")).strip("{}")
        st["backups"] = [b for b in st["backups"] if b["id"] != bid]
        st["points"] = [p for p in st["points"] if p["backup"] != bid]
        print("Backup has been deleted.")
    elif cmd == "point" and sub == "list":
        bid = str(opt(a, "--backupid")).strip("{}")
        table(["Job name", "OIB ID", "Type", "Created at", "Is corrupt", "Retention"],
              [[f"{host} {p['job']}", "{%s}" % p["id"], p["type"], ts(p["created"]), "false", ""]
               for p in st["points"] if p["backup"] == bid])
    elif cmd == "point" and sub == "mount":
        pid, mdir = str(opt(a, "--id")).strip("{}"), opt(a, "--mountdir", "/mnt/backup")
        if not any(p["id"] == pid for p in st["points"]):
            fail("Restore point not found.", 2)
        base = os.path.join(mdir, "FileLevelBackup_0", "home", "kevin", "docs")
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "notes.txt"), "w") as f:
            f.write("restored notes\n")
        with open(os.path.join(mdir, "FileLevelBackup_0", "home", "kevin", "todo.md"), "w") as f:
            f.write("# todo\n")
        sid = gid()
        st["sessions"].append({"id": sid, "job_id": "", "job_name": "", "type": "Mount", "state": "Running",
                               "created": time.time(), "started": time.time(), "finished": None, "dir": mdir})
        print(f"Restore point is mounted.\nSession ID: [{{{sid}}}].")
        print(f"Logs stored in: [/var/log/veeam/Mount/Session_{time.strftime('%Y%m%d_%H%M%S')}_{{{sid}}}].")
    elif cmd == "session" and sub == "list":
        rows = [[s["job_name"], s["type"], "{%s}" % s["id"], s["state"], ts(s["created"]), ts(s["started"]),
                 ts(s["finished"]) if s["finished"] else ""] for s in st["sessions"] if s["type"] == "Backup"]
        table(["Job name", "Type", "ID", "State", "Created at", "Started at", "Finished at"], rows)
    elif cmd == "session" and sub == "info":
        sid = str(opt(a, "--id")).strip("{}")
        s = next((s for s in st["sessions"] if s["id"] == sid), None)
        if not s:
            fail("Session not found.", 2)
        utc = lambda t: time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(t)) if t else ""
        print(f"{s['type']} session\n  ID: {{{s['id']}}}\n  Job name: {s['job_name']}\n  Job ID: {{{s['job_id']}}}")
        print(f"  State: {s['state']}\n  Start time: {utc(s['started'])}\n  End time: {utc(s['finished'])}")
    elif cmd == "session" and sub == "log":
        sid = str(opt(a, "--id")).strip("{}")
        s = next((s for s in st["sessions"] if s["id"] == sid), None)
        if not s:
            fail("Session not found.", 2)
        utc = lambda t: time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(t))
        print(f"{utc(s['started'])} [info] Job started at {ts(s['started'], True)}")
        steps = int(min(time.time() - s["started"], RUN))
        for i in range(steps):
            print(f"{utc(s['started'] + i)} [info] Backing up {100 * (i + 1) // int(RUN)}%")
        if s["state"] == "Failed":
            print(f"{utc(s['finished'])} [error] Failed to create a snapshot")
        if s["state"] == "Warning":
            print(f"{utc(s['finished'])} [warn] Some files were skipped")
        if s["finished"]:
            print(f"{utc(s['finished'])} [info] Backup job finished: {s['state']}")
    elif cmd == "session" and sub == "stop":
        sid = str(opt(a, "--id")).strip("{}")
        s = next((s for s in st["sessions"] if s["id"] == sid), None)
        if not s:
            fail("Session not found.", 2)
        if s["type"] == "Mount":
            import shutil
            shutil.rmtree(os.path.join(s["dir"], "FileLevelBackup_0"), ignore_errors=True)
            s["state"] = "Success"
        else:
            s["state"] = "Failed"
        s["finished"] = time.time()
        print("Session has stopped.")
    else:
        fail(f"Unknown command: {' '.join(a)}", 2)
    save(st)


if __name__ == "__main__":
    main(sys.argv[1:])
