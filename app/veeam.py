# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Kevin Villarreal (Homelab Club)
"""Veeam Agent for Linux: reading its state, building its commands, keeping its history.

Patchrack talks to the agent only through /usr/local/sbin/patchrack-veeam on the server
(installed by the setup command), which wraps Veeam's own `veeamconfig` tool. veeamconfig
prints tables meant for people, so the parsers here go by the column positions in each
table's header line, which also works for names that contain spaces.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from pathlib import Path

from . import db, notify

HELPER_PATH = "/usr/local/sbin/patchrack-veeam"
HELPER_VERSION = 1
HELPER_SOURCE = (Path(__file__).parent / "veeam_helper.sh").read_text()
MOUNT_DIR = "/mnt/patchrack-restore"
MOUNT_MAX_AGE = 2 * 3600                 # an idle restore point is unmounted after this
MISSED_GRACE_H = 3                       # a backup is "missed" this long after it was due

GUID = re.compile(r"\{?([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\}?")
FINAL = {"Success", "Warning", "Failed", "Stopped"}
RESULT = {"Success": "ok", "Warning": "warn", "Failed": "bad", "Stopped": "bad"}
DAY_NUM = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
DAY_ARG = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
COMPRESSION = {"none": 0, "no compression": 0, "rle": 1, "lz4": 2, "zstd 3": 3, "zstd 9": 4,
               "zliblow": 3, "zlibhigh": 4}


# ---- parsing --------------------------------------------------------------------------------
def sections(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    name = None
    buf: list[str] = []
    for line in text.splitlines():
        if line.startswith("@@@ "):
            if name is not None:
                out[name] = "\n".join(buf).strip("\n")
            name, buf = line[4:].strip(), []
        elif name is not None:
            buf.append(line)
    if name is not None:
        out[name] = "\n".join(buf).strip("\n")
    return out


def table(text: str, headers: list[str]) -> list[dict[str, str]]:
    """Rows of a veeamconfig table, as {header: value}. Empty list when there's no table."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        pos, at = [], 0
        for h in headers:
            j = line.find(h, at)
            if j < 0:
                break
            pos.append(j)
            at = j + len(h)
        if len(pos) == len(headers):
            break
    else:
        return []
    rows = []
    for line in lines[i + 1:]:
        if not line.strip() or set(line.strip()) <= {"-", " "}:
            continue
        vals = [line[pos[k]:pos[k + 1] if k + 1 < len(pos) else None].strip() for k in range(len(pos))]
        # fallback when a value didn't line up with its header: split on runs of 2+ spaces
        if any(h.endswith("ID") and vals[k] and not GUID.fullmatch(vals[k]) for k, h in enumerate(headers)):
            parts = re.split(r"\s{2,}", line.strip())
            vals = (parts + [""] * len(headers))[:len(headers)]
        rows.append(dict(zip(headers, vals)))
    return rows


def keyvals(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z][A-Za-z ()/-]*?):\s?(.*)$", line)
        if m and m.group(1).lower() not in out:
            out[m.group(1).strip().lower()] = m.group(2).strip()
    return out


def eqvals(text: str) -> dict[str, str]:
    """key=value lines, as the helper's INFO block writes them."""
    out = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out.setdefault(k.strip(), v.strip())
    return out


def guid(value: str | None) -> str:
    m = GUID.search(value or "")
    return m.group(1).lower() if m else ""


def to_epoch(value: str | None, tz: str = "+0000") -> float | None:
    """'2026-12-19 22:00[:05][ UTC]' in the server's time zone (or UTC) to a timestamp."""
    if not value:
        return None
    m = re.match(r"(\d{4}-\d{2}-\d{2}) (\d{1,2}:\d{2})(?::(\d{2}))?(\s*UTC)?", value.strip())
    if not m:
        return None
    off = "+0000" if m.group(4) else (tz or "+0000")
    sign = -1 if off.startswith("-") else 1
    try:
        delta = dt.timedelta(hours=int(off[1:3]), minutes=int(off[3:5])) * sign
        t = dt.datetime.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3) or '00'}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return t.replace(tzinfo=dt.timezone(delta)).timestamp()


def parse_schedule(text: str) -> dict:
    kv = keyvals(text)
    sched: dict = {"text": text.strip(), "enabled": None, "days": None, "at": None, "every_hours": None}
    ra = kv.get("run automatically", "").lower()
    if ra:
        sched["enabled"] = ra.startswith("enable")
    m = re.search(r"Every (\d+) hour", text)
    if m:
        sched["every_hours"] = int(m.group(1))
    if kv.get("at"):
        sched["at"] = kv["at"][:5]
    if kv.get("days"):
        days = sorted({DAY_NUM[d.strip()[:3].lower()] for d in kv["days"].split(",") if d.strip()[:3].lower() in DAY_NUM})
        sched["days"] = days or None
    if sched["enabled"] is None and (sched["at"] or sched["every_hours"]):
        sched["enabled"] = True
    if not (sched["at"] or sched["every_hours"]):
        sched["enabled"] = False if sched["enabled"] is None else sched["enabled"] and bool(sched["days"])
    return sched


def describe_schedule(s: dict | None) -> str:
    if not s or not s.get("enabled"):
        return "Not scheduled" if not s or not (s.get("at") or s.get("every_hours")) else "Schedule off"
    if s.get("every_hours"):
        return f"Every {s['every_hours']} hours"
    days = s.get("days")
    if not days or len(days) == 7:
        when = "Daily"
    else:
        when = ", ".join(DAY_ARG[d] for d in sorted(days, key=lambda d: (d + 6) % 7))
    return f"{when} at {s['at']}" if s.get("at") else when


def expected_gap_hours(s: dict | None) -> float | None:
    """How long it may normally take between two backups of a job, from its schedule."""
    if not s or not s.get("enabled"):
        return None
    if s.get("every_hours"):
        return float(s["every_hours"])
    days = s.get("days")
    if s.get("at") and (not days or len(days) == 7):
        return 24.0
    if s.get("at") and days:
        ds = sorted(days)
        gaps = [((ds[(i + 1) % len(ds)] - d) % 7) or 7 for i, d in enumerate(ds)]
        return 24.0 * max(gaps)
    return 24.0 * 31     # a monthly or other schedule Patchrack doesn't read: at most once a month


def parse_job_info(text: str) -> dict:
    kv = keyvals(text)
    opts, objects, flags = {}, [], []
    mode = None
    for line in text.splitlines():
        s = line.strip()
        if s.lower().startswith("options:"):
            mode = "opts"
            continue
        if s.lower().startswith("objects for backup"):
            mode = "objs"
            continue
        if not s:
            continue
        if mode == "objs":
            objects.append(s)
        elif mode == "opts":
            m = re.match(r"^([A-Za-z][A-Za-z ]*?):\s*(.*)$", s)
            if m:
                opts[m.group(1).lower()] = m.group(2)
            else:
                flags.append(s)
    comp = COMPRESSION.get(opts.get("compression", "").lower())
    keep = opts.get("max days") or opts.get("retention") or opts.get("max points")
    return {"created": kv.get("creation time"), "repo_name": kv.get("repository name"),
            "compression": comp, "compression_text": opts.get("compression"),
            "keep": keep, "keep_unit": "days" if ("max days" in opts or "retention" in opts) else "points" if keep else None,
            "encrypted": any("encrypt" in k and v.lower() not in ("", "disabled", "false", "no") for k, v in opts.items())
            or any("encrypt" in f.lower() for f in flags),
            "options": opts, "flags": flags, "objects": objects, "text": text.strip()}


def parse_snapshot(text: str) -> dict:
    sec = sections(text)
    info = eqvals(sec.get("INFO", ""))
    tz = info.get("tz", "+0000")
    snap: dict = {"installed": info.get("installed") == "1", "helper": info.get("helper"), "tz": tz,
                  "hostname": info.get("hostname", ""), "service": info.get("service", ""),
                  "aptrepo": info.get("aptrepo") == "1", "read_at": time.time()}
    pkgs = []
    for line in sec.get("INFO", "").splitlines():
        if line.startswith("pkg="):
            parts = line[4:].split()
            if len(parts) >= 3:
                pkgs.append({"name": parts[0], "installed": parts[1], "candidate": parts[2]})
    snap["packages"] = pkgs
    upd = [p for p in pkgs if p["candidate"] and p["candidate"] != p["installed"]]
    main = next((p for p in pkgs if p["name"] in ("veeam", "veeam-nosnap")), None)
    snap["update"] = ({"from": main["installed"], "to": main["candidate"], "packages": [p["name"] for p in upd]}
                      if main and upd else ({"from": upd[0]["installed"], "to": upd[0]["candidate"],
                                             "packages": [p["name"] for p in upd]} if upd else None))
    m = info.get("mount_session")
    snap["mount"] = ({"session": info.get("mount_session"), "point": info.get("mount_point"),
                      "dir": info.get("mount_dir"), "started": float(info.get("mount_started") or 0)} if m else None)
    snap["light"] = "JOBS" not in sec          # a quick poll reads only the sessions
    if not snap["installed"]:
        return snap
    ver = re.search(r"\d+\.\d+\.\d+(?:\.\d+)?", sec.get("VERSION", ""))
    snap["version"] = ver.group(0) if ver else (main["installed"].split("-")[0] if main else "")
    snap["license"] = keyvals(sec.get("LICENSE", ""))
    snap["license_text"] = sec.get("LICENSE", "")
    snap["mode"] = sec.get("MODE", "").strip()
    snap["managed"] = bool(re.search(r"managed|backup server", snap["mode"], re.I)) and not re.search(r"standalone", snap["mode"], re.I)
    errors = []
    for name in ("JOBS", "REPOS", "SESSIONS", "BACKUPS"):
        body = sec.get(name, "")
        if body and re.search(r"failed to connect|is not running|unable to connect|error:", body, re.I) \
                and not GUID.search(body):
            errors.append(body.splitlines()[0][:300])
    snap["errors"] = errors
    jobs = []
    for r in table(sec.get("JOBS", ""), ["Name", "ID", "Type", "Repository"]) or \
            table(sec.get("JOBS", ""), ["Name", "ID", "Repository"]):
        jid = guid(r.get("ID"))
        if not jid:
            continue
        ji = parse_job_info(sec.get(f"JOBINFO {jid}", "") or sec.get(f"JOBINFO {jid.upper()}", ""))
        typ = r.get("Type", "")
        kind = "machine" if typ.lower().startswith("all") or "entire" in typ.lower() else \
            "files" if "file" in typ.lower() else "volumes" if typ else ""
        jobs.append({"id": jid, "name": r["Name"], "type": typ, "kind": kind, "repo": r.get("Repository", ""),
                     "info": ji, "created_at": to_epoch(ji.get("created"), tz),
                     "schedule": parse_schedule(sec.get(f"SCHEDULE {jid}", ""))})
    snap["jobs"] = jobs
    snap["repos"] = [{"id": guid(r["ID"]), "name": r["Name"], "location": r.get("Location", ""),
                      "type": r.get("Type", ""), "server": r.get("Backup server", "")}
                     for r in table(sec.get("REPOS", ""), ["Name", "ID", "Location", "Type"]) if guid(r.get("ID"))]
    host = snap["hostname"]
    strip = lambda name: name[len(host) + 1:] if host and name.startswith(host + " ") else name
    snap["backups"] = [{"id": guid(r["Backup ID"]), "job": strip(r["Job name"]), "repo": r.get("Repository", ""),
                        "created_at": to_epoch(r.get("Created at"), tz)}
                       for r in table(sec.get("BACKUPS", ""), ["Job name", "Backup ID", "Repository", "Created at"])
                       if guid(r.get("Backup ID"))]
    snap["sessions"] = parse_sessions(sec.get("SESSIONS", ""), tz)
    return snap


def parse_sessions(text: str, tz: str) -> list[dict]:
    rows = table(text, ["Job name", "Type", "ID", "State", "Created at", "Started at", "Finished at"]) or \
        table(text, ["Job name", "Type", "ID", "State", "Started at", "Finished at"])
    out = []
    for r in rows:
        sid = guid(r.get("ID"))
        if not sid:
            continue
        out.append({"id": sid, "job_name": r.get("Job name", ""), "type": r.get("Type", ""),
                    "state": r.get("State", ""), "created_at": to_epoch(r.get("Created at"), tz),
                    "started_at": to_epoch(r.get("Started at") or r.get("Created at"), tz),
                    "finished_at": to_epoch(r.get("Finished at"), tz)})
    return out


def parse_points(text: str, tz: str) -> list[dict]:
    rows = table(text, ["Job name", "OIB ID", "Type", "Created at", "Is corrupt", "Retention"]) or \
        table(text, ["Job name", "OIB ID", "Type", "Created at", "Is corrupt"])
    return [{"id": guid(r["OIB ID"]), "job": r["Job name"], "type": r.get("Type", ""),
             "created_at": to_epoch(r.get("Created at"), tz),
             "corrupt": r.get("Is corrupt", "").lower() == "true", "retention": r.get("Retention", "")}
            for r in rows if guid(r.get("OIB ID"))]


def parse_browse(text: str) -> list[dict]:
    items = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) == 4:
            t, size, mtime, name = parts
            items.append({"name": name, "dir": t == "d", "link": t == "l", "size": int(size or 0),
                          "mtime": float(mtime or 0)})
    return items


def original_path(path_in_mount: str) -> str:
    """Where a file in the mounted restore point came from: Veeam puts each backed-up volume or
    file set in its own top folder (for example FileLevelBackup_0), so drop that folder."""
    parts = [p for p in path_in_mount.split("/") if p]
    return "/" + "/".join(parts[1:]) if len(parts) > 1 else "/"


# ---- building commands ----------------------------------------------------------------------
class SpecError(ValueError):
    """A setting that can't be sent to Veeam, with a message for the GUI."""


NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,63}$")


def _name(value: str, what: str) -> str:
    value = (value or "").strip()
    if not NAME_RE.match(value):
        raise SpecError(f"{what} can use letters, digits, spaces, dots, dashes and underscores, up to 64 characters")
    return value


def _paths(values: list[str], what: str) -> str:
    clean = []
    for v in values or []:
        v = v.strip()
        if not v:
            continue
        if not v.startswith("/") or any(c in v for c in ",\n\r\0"):
            raise SpecError(f"{what}: '{v}' must be a full path starting with / and without commas")
        clean.append(v)
    return ",".join(clean)


def _masks(values: list[str]) -> str:
    clean = [v.strip() for v in values or [] if v.strip()]
    if any(any(c in v for c in ",\n\r\0") for v in clean):
        raise SpecError("Masks can't contain commas")
    return ",".join(clean)


def _devices(values: list[str]) -> str:
    clean = [v.strip() for v in values or [] if v.strip()]
    for v in clean:
        if not re.match(r"^/dev/[A-Za-z0-9/_.\-]+$", v) and not re.match(r"^/[A-Za-z0-9/_.\-]*$", v):
            raise SpecError(f"'{v}' isn't a device such as /dev/sda1 or a mount point such as /home")
    if not clean:
        raise SpecError("Choose at least one volume")
    return ",".join(clean)


def _script(value: str | None, what: str) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    if not v.startswith("/") or any(c in v for c in "\n\r\0;&|`$<>"):
        raise SpecError(f"{what} must be a full path to a script, optionally followed by arguments")
    return v


def schedule_args(sched: dict) -> list[str]:
    mode = sched.get("mode", "off")
    if mode == "off":
        return []
    if mode == "every":
        h = int(sched.get("every_hours") or 0)
        if not 1 <= h <= 24:
            raise SpecError("Run every 1 to 24 hours")
        return ["--every", f"{h:02d}:00"]
    at = sched.get("at") or ""
    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", at):
        raise SpecError("Give the start time as HH:MM, for example 22:00")
    days = sorted({int(d) for d in sched.get("days") or [] if 0 <= int(d) <= 6})
    if mode == "daily" or len(days) == 7:
        return ["--daily", "--at", at]
    if not days:
        raise SpecError("Choose at least one day")
    return ["--weekdays", ",".join(DAY_ARG[d] for d in days), "--at", at]


def job_args(spec: dict, edit_id: str | None = None) -> list[str]:
    """veeamconfig arguments to create a job, or to edit one (edit_id set)."""
    kind = spec.get("kind")
    if kind not in ("machine", "volumes", "files"):
        raise SpecError("Choose what to back up")
    level = "filelevel" if kind == "files" else "volumelevel"
    opts = ["--name", _name(spec.get("name"), "The job name"),
            "--reponame", _name(spec.get("repo"), "The repository name")]
    if kind == "machine":
        if not edit_id:
            opts.append("--backupallsystem")
    elif kind == "volumes":
        opts += ["--objects", _devices(spec.get("objects"))]
    else:
        inc = _paths(spec.get("includedirs"), "Folders to back up")
        if not inc:
            raise SpecError("Add at least one folder to back up")
        opts += ["--includedirs", inc]
        exc = _paths(spec.get("excludedirs"), "Folders to skip")
        if exc:
            opts += ["--excludedirs", exc]
        masks = _masks(spec.get("excludemasks"))
        if masks:
            opts += ["--excludemasks", masks]
    keep = int(spec.get("maxdays") or 7)
    if not 1 <= keep <= 9999:
        raise SpecError("Keep backups for 1 to 9999 days")
    opts += ["--maxdays", str(keep)]
    comp = spec.get("compression")
    if comp is not None and comp != "":
        if int(comp) not in range(5):
            raise SpecError("Unknown compression level")
        opts += ["--compressionlevel", str(int(comp))]
    for key, flag, what in (("prejob", "--prejob", "The script before the job"),
                            ("postjob", "--postjob", "The script after the job")):
        v = _script(spec.get(key), what)
        if v:
            opts += [flag, v]
    if spec.get("deleteold"):
        d = int(spec["deleteold"])
        if not 1 <= d <= 999:
            raise SpecError("Remove old backups after 1 to 999 days")
        opts += ["--deleteold", str(d)]
    if spec.get("indexall"):
        opts.append("--indexall")
    if edit_id:
        return ["job", "edit", level, *opts, "for", "--id", edit_id]
    if kind == "files" and spec.get("nosnap"):
        opts.append("--nosnap")
    full = sorted({int(d) for d in spec.get("activefull_days") or [] if 0 <= int(d) <= 6})
    if full:
        opts += ["--weekdays-full", ",".join(DAY_ARG[d] for d in full)]
    return ["job", "create", level, *opts, *schedule_args(spec.get("schedule") or {})]


def repo_args(spec: dict) -> list[str]:
    name = _name(spec.get("name"), "The repository name")
    kind = spec.get("kind")
    loc = (spec.get("location") or "").strip()
    extra = (spec.get("options") or "").strip()
    if any(c in extra for c in "\n\r\0 "):
        raise SpecError("Mount options are comma-separated, without spaces")
    if kind == "smb":
        loc = loc.replace("\\", "/")
        if not re.match(r"^//[^/\s]+/[^\s]+$", loc):
            raise SpecError("Give the share as //server/share, for example //nas/veeam")
        cred = []
        for key in ("username", "password", "domain"):
            v = spec.get(key) or ""
            if any(c in v for c in ",\n\r\0"):
                raise SpecError(f"The {key} can't contain commas (Veeam passes it as a mount option)")
            if v:
                cred.append(f"{key}={v}")
        if not spec.get("username"):
            raise SpecError("Give the user name for the share")
        options = ",".join(cred + ([extra] if extra else []))
        return ["repository", "create", "--name", name, "--type", "smb", "--location", loc, "--options", options]
    if kind == "nfs":
        if not re.match(r"^[^\s:/]+:/\S*$", loc):
            raise SpecError("Give the export as server:/path, for example nas:/volume1/veeam")
        args = ["repository", "create", "--name", name, "--type", "nfs", "--location", loc]
        return args + (["--options", extra] if extra else [])
    if kind == "local":
        if not loc.startswith("/") or any(c in loc for c in "\n\r\0"):
            raise SpecError("Give a full path, for example /mnt/backup")
        return ["repository", "create", "--name", name, "--location", loc]
    raise SpecError("Choose SMB or NFS")


def redact(args: list[str]) -> str:
    """The command as it may appear in a log: passwords hidden."""
    return "veeamconfig " + " ".join(re.sub(r"password=[^,]*", "password=••••", a) if "password=" in a
                                     else (a if re.match(r"^[\w./:{}@=,-]+$", a) else repr(a)) for a in args)


# ---- history and notifications ----------------------------------------------------------------
def ingest(sid: int, server_name: str, sessions: list[dict]) -> list[dict]:
    """Store sessions; return the backup sessions that finished since Patchrack last looked."""
    # the first read of a server finds its history: that's not news
    first = not db.get_setting(f"veeam_read:{sid}")
    if first:
        db.set_setting(f"veeam_read:{sid}", time.time())
    done = []
    for s in sessions:
        row = db.q1("SELECT state, notified FROM veeam_sessions WHERE server_id=? AND sid=?", (sid, s["id"]))
        final = s["state"] in FINAL
        if row is None:
            # finished sessions are reported once; those already there the first time Patchrack
            # reads a server are history, not news. A running one is reported when it finishes.
            db.ex("INSERT INTO veeam_sessions(server_id, sid, job_name, type, state, created_at, started_at,"
                  " finished_at, notified) VALUES(?,?,?,?,?,?,?,?,?)",
                  (sid, s["id"], s["job_name"], s["type"], s["state"], s.get("created_at"), s.get("started_at"),
                   s.get("finished_at"), 1 if final else 0))
            if final and not first and s["type"].lower() == "backup":
                done.append(s)
        else:
            db.ex("UPDATE veeam_sessions SET state=?, job_name=?, started_at=COALESCE(?, started_at),"
                  " finished_at=COALESCE(?, finished_at) WHERE server_id=? AND sid=?",
                  (s["state"], s["job_name"], s.get("started_at"), s.get("finished_at"), sid, s["id"]))
            if final and not row["notified"] and s["type"].lower() == "backup":
                done.append(s)
                db.ex("UPDATE veeam_sessions SET notified=1 WHERE server_id=? AND sid=?", (sid, s["id"]))
    return done


def refine(sid: int, session_id: str, info_text: str, tz: str) -> dict:
    """Exact start and end times (veeamconfig's session list shows minutes only)."""
    kv = keyvals(info_text)
    start, end = to_epoch(kv.get("start time"), tz), to_epoch(kv.get("end time"), tz)
    if start or end:
        db.ex("UPDATE veeam_sessions SET started_at=COALESCE(?, started_at), finished_at=COALESCE(?, finished_at) "
              "WHERE server_id=? AND sid=?", (start, end, sid, session_id))
    return {"started_at": start, "finished_at": end}


def _dur(s: dict) -> str:
    if not s.get("finished_at") or not s.get("started_at"):
        return ""
    m = max(0, int((s["finished_at"] - s["started_at"]) // 60))
    return f" in {m // 60} h {m % 60} min" if m >= 60 else f" in {m} min" if m else " in under a minute"


async def announce(server_name: str, finished: list[dict]) -> None:
    by_state: dict[str, list[dict]] = {}
    for s in finished:
        by_state.setdefault(s["state"], []).append(s)
    for state, kind, title, prio in (("Failed", "backup_failed", "backup failed", 1),
                                     ("Stopped", "backup_failed", "backup stopped", 0),
                                     ("Warning", "backup_warning", "backup finished with warnings", 0),
                                     ("Success", "backup_success", "backup finished", -1)):
        items = by_state.get(state)
        if not items:
            continue
        lines = [f"{s['job_name'] or 'Backup'}: {state.lower()}{_dur(s)}" for s in items]
        hint = "\nOpen Backups in Patchrack for the log." if state in ("Failed", "Warning") else ""
        await notify.event(kind, f"{server_name}: {title}", "\n".join(lines) + hint, prio)


def last_results(sid: int) -> dict[str, dict]:
    """Per job name: the last finished backup session and the last successful one."""
    out: dict[str, dict] = {}
    for r in db.q("SELECT job_name, state, started_at, finished_at FROM veeam_sessions WHERE server_id=? "
                  "AND lower(type)='backup' ORDER BY COALESCE(started_at, created_at) DESC", (sid,)):
        d = out.setdefault(r["job_name"], {"last": None, "last_success": None, "running": None})
        if r["state"] in FINAL:
            if d["last"] is None:
                d["last"] = dict(r)
            if r["state"] in ("Success", "Warning") and d["last_success"] is None:
                d["last_success"] = r["finished_at"] or r["started_at"]
        elif d["running"] is None and d["last"] is None:
            d["running"] = dict(r)
    return out


def overdue_jobs(sid: int, snap: dict, now: float | None = None) -> list[dict]:
    now = now or time.time()
    res = last_results(sid)
    out = []
    for j in snap.get("jobs") or []:
        gap = expected_gap_hours(j.get("schedule"))
        if gap is None:
            continue
        r = res.get(j["name"], {})
        if r.get("running"):
            continue
        ref = r.get("last_success") or j.get("created_at") or snap.get("first_seen")
        if ref and now - ref > (gap + MISSED_GRACE_H) * 3600:
            out.append({"id": j["id"], "name": j["name"], "since": ref, "gap": gap})
    return out


async def check_alerts(sid: int, name: str, snap: dict) -> None:
    """Missed backups and Veeam Agent updates: each reported once."""
    for j in overdue_jobs(sid, snap):
        key = f"veeam_missed:{sid}:{j['id']}"
        if db.get_setting(key) != j["since"]:
            db.set_setting(key, j["since"])
            hours = int((time.time() - j["since"]) // 3600)
            await notify.event("backup_missed", f"{name}: no recent backup",
                               f"{j['name']}: the last successful backup was {hours} hours ago, "
                               f"but it's scheduled to run at least every {int(j['gap'])} hours.", 1)
    upd = snap.get("update")
    key = f"veeam_update:{sid}"
    if upd and db.get_setting(key) != upd["to"]:
        db.set_setting(key, upd["to"])
        await notify.event("veeam_update", f"{name}: Veeam Agent update available",
                           f"Veeam Agent {upd['from']} can be updated to {upd['to']}.")


def public(row) -> dict | None:
    """What the server list shows about Veeam for one server."""
    status = row["veeam_status"] or "unknown"
    if status in ("unknown", "none"):
        return None
    snap = json.loads(row["veeam_json"]) if row["veeam_json"] else {}
    res = last_results(row["id"]) if snap else {}
    overdue = {j["id"] for j in overdue_jobs(row["id"], snap)} if snap else set()
    jobs = []
    for j in snap.get("jobs") or []:
        r = res.get(j["name"], {})
        jobs.append({"id": j["id"], "name": j["name"], "kind": j["kind"], "type": j["type"], "repo": j["repo"],
                     "schedule": describe_schedule(j.get("schedule")),
                     "scheduled": bool((j.get("schedule") or {}).get("enabled")),
                     "last": r.get("last"), "last_success": r.get("last_success"),
                     "running": r.get("running"), "overdue": j["id"] in overdue,
                     "encrypted": j["info"].get("encrypted")})
    return {"status": status, "error": row["veeam_error"], "checked_at": row["veeam_checked_at"],
            "version": snap.get("version"), "update": snap.get("update"), "aptrepo": snap.get("aptrepo"),
            "service": snap.get("service"), "managed": snap.get("managed"), "jobs": jobs,
            "mount": snap.get("mount"), "errors": snap.get("errors") or [],
            "helper_ok": int(snap.get("helper") or 0) >= HELPER_VERSION if snap else False}


def store(sid: int, snap: dict | None, status: str, error: str | None = None, raw: str | None = None) -> None:
    if snap is None:
        db.ex("UPDATE servers SET veeam_status=?, veeam_error=?, veeam_checked_at=? WHERE id=?",
              (status, error, time.time(), sid))
        return
    old = db.q1("SELECT veeam_json FROM servers WHERE id=?", (sid,))
    prev = json.loads(old["veeam_json"]) if old and old["veeam_json"] else {}
    keep = {k: v for k, v in snap.items() if k != "sessions"}
    keep["first_seen"] = prev.get("first_seen") or time.time()
    if snap.get("light"):
        # a quick poll: keep what the last full read found
        for k in ("jobs", "repos", "backups", "version", "license", "license_text", "mode", "managed", "errors"):
            if k in prev:
                keep[k] = prev[k]
        raw = None
    db.ex("UPDATE servers SET veeam_status=?, veeam_json=?, veeam_error=?, veeam_checked_at=?"
          + (", veeam_raw=?" if raw is not None else "") + " WHERE id=?",
          (status, json.dumps(keep), error, time.time(), *((raw[-200_000:],) if raw is not None else ()), sid))


def overview(days: int = 30) -> dict:
    since = time.time() - days * 86400
    servers = []
    for row in db.q("SELECT * FROM servers WHERE veeam_status NOT IN ('unknown','none') ORDER BY name COLLATE NOCASE"):
        pub = public(row)
        if pub is None:
            continue
        sessions = [dict(r) for r in db.q(
            "SELECT sid, job_name, type, state, started_at, finished_at FROM veeam_sessions WHERE server_id=? "
            "AND lower(type)='backup' AND COALESCE(started_at, created_at) >= ? "
            "ORDER BY COALESCE(started_at, created_at) DESC", (row["id"], since))]
        servers.append({"id": row["id"], "name": row["name"], "group_id": row["group_id"], "veeam": pub,
                        "sessions": sessions})
    return {"days": days, "now": time.time(), "servers": servers}
