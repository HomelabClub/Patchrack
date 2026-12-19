# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Kevin Villarreal (Homelab Club)
"""Reading veeamconfig output, building its commands, and backup history and notifications.

The sample outputs are the examples printed in Veeam's documentation for Veeam Agent for Linux.
"""
import asyncio
import time

import pytest

from app import db, notify, veeam

SESSIONS_13 = """Job name             Type    ID                                      State    Created at        Started at        Finished at
b2nfs                Backup  {b9aa3edc-2caa-4e3e-821a-1562cc614dca}  Success  2023-10-26 16:45  2023-10-26 16:45  2023-10-26 16:47
System Backup Daily  Backup  {e4882e25-50c7-4cbf-96b8-2bb1a6636c09}  Running  2023-10-29 19:00  2023-10-29 19:00
"""
SESSIONS_6 = """Job name             Type    ID                                      State    Started at        Finished at
b2nfs                Backup  {b9aa3edc-2caa-4e3e-821a-1562cc614dca}  Success  2023-10-26 16:45  2023-10-26 16:47
"""
JOBS = """Name                 ID                                      Type         Repository
SystemBackup         {2495911e-58db-4452-b4d1-f53dcfbc600e}  All System   Repository_1
DocumentsBackup      {bcf821e6-b35f-4d57-b1c3-d3a477605cb9}  FileLevel    Repository_1
HomePartitionBackup  {2aaa8c71-2434-4f12-a168-3d8e225fa416}  VolumeLevel  Repository_2
"""
JOB_INFO = """Backup job
  ID: {2495911e-58db-4452-b4d1-f53dcfbc600e}
  Name: SystemBackup
  Repository ID: {4557ef7a-9c44-4f28-b8d0-44d78e5ddd5d}
  Repository name: Repository_1
  Creation time: 2017-04-06 13:29:03
  Options:
     Compression: Lz4
     Max Points: 7
     Index all mounted filesystems on the volumes selected for backup
  Objects for backup:
  Include Disk: sda1
"""
REPOS = """Name          ID                                      Location            Type   Backup server
Repository_1  {818e3a0f-8155-4a51-9430-248a203a43d1}  /home/backups       local
Repository_2  {2155a2e7-a1e9-4347-9d8b-cf8f3a6f3fcb}  172.17.53.47/veeam  cifs
"""
BACKUPS = """Job name            Backup ID                               Repository    Created at
srv01 SystemBackup  {45f074d2-d2d9-423d-84e9-8f1798b08d4c}  Repository_1  2016-11-11 17:37
srv01 DocsBackup    {ea64a7e5-038a-4c86-970a-6d59d4cf3968}  Repository_1  2016-11-11 18:30
"""
POINTS = """Job name            OIB ID                                  Type       Created at        Is corrupt  Retention
srv01 SystemBackup  {83b76b05-d0a6-4c2e-ae73-727c9aa2cee8}  Full       2024-11-29 00:30  false       WM
srv01 SystemBackup  {5b4b7e2b-eab7-401f-8528-5510c4dcc88c}  Increment  2024-11-30 00:30  false
"""


def test_session_tables_of_both_versions():
    new = veeam.parse_sessions(SESSIONS_13, "+0100")
    assert [s["job_name"] for s in new] == ["b2nfs", "System Backup Daily"]
    assert new[0]["state"] == "Success" and new[1]["state"] == "Running" and new[1]["finished_at"] is None
    assert new[0]["finished_at"] - new[0]["started_at"] == 120
    assert new[0]["id"] == "b9aa3edc-2caa-4e3e-821a-1562cc614dca"
    old = veeam.parse_sessions(SESSIONS_6, "+0000")
    assert old[0]["state"] == "Success" and old[0]["finished_at"] - old[0]["started_at"] == 120


def test_time_zone_is_applied():
    assert veeam.to_epoch("2026-12-19 22:00", "+0100") == veeam.to_epoch("2026-12-19 21:00", "+0000")
    assert veeam.to_epoch("2026-12-19 21:00:00 UTC", "+0100") == veeam.to_epoch("2026-12-19 21:00", "+0000")
    assert veeam.to_epoch("", "+0100") is None and veeam.to_epoch("soon", "+0100") is None


def test_snapshot_with_documented_outputs():
    jid = "2495911e-58db-4452-b4d1-f53dcfbc600e"
    text = (f"@@@ INFO\nhelper=1\ntz=+0100\ninstalled=1\nservice=active\npkg=veeam 13.1.0.252 13.1.2.11\n"
            f"pkg=blksnap 13.1.0.252 13.1.2.11\naptrepo=1\n@@@ VERSION\n13.1.0.252\n@@@ LICENSE\nLicense source: Free\n"
            f"@@@ MODE\nMode: Standalone\n@@@ JOBS\n{JOBS}@@@ JOBINFO {jid}\n{JOB_INFO}"
            f"@@@ SCHEDULE {jid}\nDays: Sunday, Monday, Tuesday, Wednesday, Thursday, Friday, Saturday\nAt: 20:00\n"
            f"Run automatically: enabled\n@@@ REPOS\n{REPOS}@@@ BACKUPS\n{BACKUPS}@@@ SESSIONS\n{SESSIONS_13}")
    s = veeam.parse_snapshot(text)
    assert s["installed"] and s["version"] == "13.1.0.252" and not s["managed"] and not s["light"]
    assert s["update"] == {"from": "13.1.0.252", "to": "13.1.2.11", "packages": ["veeam", "blksnap"]}
    assert [j["kind"] for j in s["jobs"]] == ["machine", "files", "volumes"]
    sysjob = s["jobs"][0]
    assert sysjob["info"]["compression"] == 2 and sysjob["info"]["keep"] == "7" and sysjob["info"]["keep_unit"] == "points"
    assert sysjob["info"]["objects"] == ["Include Disk: sda1"]
    assert sysjob["schedule"]["enabled"] and sysjob["schedule"]["at"] == "20:00" and len(sysjob["schedule"]["days"]) == 7
    assert veeam.describe_schedule(sysjob["schedule"]) == "Daily at 20:00"
    assert s["jobs"][1]["schedule"]["enabled"] is False                 # no schedule section: not scheduled
    assert [r["type"] for r in s["repos"]] == ["local", "cifs"] and s["repos"][1]["location"] == "172.17.53.47/veeam"
    assert s["backups"][1]["job"] == "srv01 DocsBackup"
    assert len(s["sessions"]) == 2


def test_light_poll_and_not_installed():
    s = veeam.parse_snapshot("@@@ INFO\nhelper=1\ninstalled=0\n")
    assert s["installed"] is False
    s = veeam.parse_snapshot(f"@@@ INFO\nhelper=1\ntz=+0000\ninstalled=1\n@@@ SESSIONS\n{SESSIONS_13}")
    assert s["light"] and len(s["sessions"]) == 2


def test_service_down_is_reported():
    s = veeam.parse_snapshot("@@@ INFO\ninstalled=1\n@@@ JOBS\nFailed to connect to veeamservice daemon.\n")
    assert s["errors"] == ["Failed to connect to veeamservice daemon."]


@pytest.mark.parametrize("text,gap,desc", [
    ("Days: Monday, Thursday\nAt: 22:30\nRun automatically: enabled", 96, "Mon, Thu at 22:30"),
    ("Every 12 hours\nRun automatically: enabled", 12, "Every 12 hours"),
    ("Days: Sunday, Monday, Tuesday, Wednesday, Thursday, Friday, Saturday\nAt: 20:00\nRun automatically: disabled",
     None, "Schedule off"),
    ("", None, "Not scheduled"),
])
def test_schedules(text, gap, desc):
    s = veeam.parse_schedule(text)
    assert veeam.expected_gap_hours(s) == gap
    assert veeam.describe_schedule(s) == desc


def test_points():
    pts = veeam.parse_points(POINTS, "+0000")
    assert [p["type"] for p in pts] == ["Full", "Increment"] and pts[0]["retention"] == "WM" and not pts[0]["corrupt"]


def test_browse_and_original_path():
    items = veeam.parse_browse("d\t4096\t1700000000.5\tdocs\nf\t12\t1700000001.0\ttodo list.md\n")
    assert items[0]["dir"] and items[1]["name"] == "todo list.md" and items[1]["size"] == 12
    assert veeam.original_path("/FileLevelBackup_0/home/kevin/docs") == "/home/kevin/docs"
    assert veeam.original_path("/sda1") == "/"


# ---- building commands --------------------------------------------------------------------
def test_create_file_level_job():
    args = veeam.job_args({"name": "Docs", "kind": "files", "repo": "nas", "includedirs": ["/home", "/etc"],
                           "excludedirs": ["/home/tmp"], "excludemasks": ["*.iso"], "maxdays": 14,
                           "compression": 3, "indexall": True, "nosnap": False, "activefull_days": [0],
                           "schedule": {"mode": "weekdays", "days": [1, 4], "at": "22:30"}})
    assert args == ["job", "create", "filelevel", "--name", "Docs", "--reponame", "nas", "--includedirs", "/home,/etc",
                    "--excludedirs", "/home/tmp", "--excludemasks", "*.iso", "--maxdays", "14",
                    "--compressionlevel", "3", "--indexall", "--weekdays-full", "Sun",
                    "--weekdays", "Mon,Thu", "--at", "22:30"]


def test_create_entire_machine_and_edit():
    args = veeam.job_args({"name": "System", "kind": "machine", "repo": "nas", "maxdays": 7,
                           "schedule": {"mode": "daily", "at": "01:00"}})
    assert args[:3] == ["job", "create", "volumelevel"] and "--backupallsystem" in args
    assert args[-3:] == ["--daily", "--at", "01:00"]
    edit = veeam.job_args({"name": "System", "kind": "machine", "repo": "nas", "maxdays": 30}, edit_id="abc")
    assert edit[:3] == ["job", "edit", "volumelevel"] and edit[-3:] == ["for", "--id", "abc"]
    assert "--backupallsystem" not in edit


@pytest.mark.parametrize("spec,msg", [
    ({"name": "x;rm", "kind": "files", "repo": "r", "includedirs": ["/"]}, "letters"),
    ({"name": "x", "kind": "files", "repo": "r", "includedirs": []}, "at least one folder"),
    ({"name": "x", "kind": "files", "repo": "r", "includedirs": ["home"]}, "full path"),
    ({"name": "x", "kind": "files", "repo": "r", "includedirs": ["/a,b"]}, "without commas"),
    ({"name": "x", "kind": "volumes", "repo": "r", "objects": []}, "at least one volume"),
    ({"name": "x", "kind": "files", "repo": "r", "includedirs": ["/"], "prejob": "/s.sh; reboot"}, "full path to a script"),
    ({"name": "x", "kind": "files", "repo": "r", "includedirs": ["/"], "schedule": {"mode": "daily", "at": "25:00"}}, "HH:MM"),
    ({"name": "x", "kind": "files", "repo": "r", "includedirs": ["/"], "schedule": {"mode": "weekdays", "at": "01:00", "days": []}}, "at least one day"),
])
def test_bad_job_settings_are_refused(spec, msg):
    with pytest.raises(veeam.SpecError, match=msg):
        veeam.job_args(spec)


def test_repositories():
    smb = veeam.repo_args({"name": "NAS", "kind": "smb", "location": r"\\nas\veeam", "username": "kevin",
                           "password": "s3cret!", "domain": "WORKGROUP", "options": "vers=3.0"})
    assert smb == ["repository", "create", "--name", "NAS", "--type", "smb", "--location", "//nas/veeam",
                   "--options", "username=kevin,password=s3cret!,domain=WORKGROUP,vers=3.0"]
    assert "s3cret" not in veeam.redact(smb) and "password=••••" in veeam.redact(smb)
    nfs = veeam.repo_args({"name": "NAS2", "kind": "nfs", "location": "nas:/volume1/veeam"})
    assert nfs == ["repository", "create", "--name", "NAS2", "--type", "nfs", "--location", "nas:/volume1/veeam"]
    with pytest.raises(veeam.SpecError, match="commas"):
        veeam.repo_args({"name": "N", "kind": "smb", "location": "//nas/v", "username": "u", "password": "a,b"})
    with pytest.raises(veeam.SpecError, match="server:/path"):
        veeam.repo_args({"name": "N", "kind": "nfs", "location": "/volume1"})


# ---- history and notifications ------------------------------------------------------------
@pytest.fixture
def sent(monkeypatch):
    db.conn()
    out = []

    async def fake(kind, title, message, priority=0):
        out.append((kind, title, message))
    monkeypatch.setattr(notify, "event", fake)
    return out


def _session(sid, state, job="Docs", started=None, finished=None):
    now = time.time()
    return {"id": sid, "job_name": job, "type": "Backup", "state": state, "created_at": started or now - 600,
            "started_at": started or now - 600, "finished_at": finished}


def test_finished_backups_are_reported_once(sent):
    sid = db.ex("INSERT INTO servers(name,host,username,created_at) VALUES('box1','h','u',?)", (time.time(),))
    old = _session("11111111-1111-1111-1111-111111111111", "Failed", finished=time.time() - 500)
    assert veeam.ingest(sid, "box1", [old]) == []                       # history from before: not news
    running = _session("22222222-2222-2222-2222-222222222222", "Running")
    assert veeam.ingest(sid, "box1", [old, running]) == []
    running_done = {**running, "state": "Warning", "finished_at": time.time()}
    failed = _session("33333333-3333-3333-3333-333333333333", "Failed", job="System", finished=time.time())
    done = veeam.ingest(sid, "box1", [old, running_done, failed])
    assert {s["state"] for s in done} == {"Warning", "Failed"}
    assert veeam.ingest(sid, "box1", [old, running_done, failed]) == []  # once
    asyncio.run(veeam.announce("box1", done))
    kinds = {k for k, _, _ in sent}
    assert kinds == {"backup_failed", "backup_warning"}
    assert any("System: failed" in m for _, _, m in sent)
    res = veeam.last_results(sid)
    assert res["Docs"]["last"]["state"] == "Warning" and res["Docs"]["last_success"]
    db.ex("DELETE FROM veeam_sessions WHERE server_id=?", (sid,))


def test_missed_backup_and_agent_update_are_reported_once(sent):
    sid = db.ex("INSERT INTO servers(name,host,username,created_at) VALUES('box2','h','u',?)", (time.time(),))
    long_ago = time.time() - 3 * 86400
    veeam.ingest(sid, "box2", [])
    veeam.ingest(sid, "box2", [_session("44444444-4444-4444-4444-444444444444", "Success",
                                        started=long_ago, finished=long_ago + 60)])
    snap = {"jobs": [{"id": "j1", "name": "Docs", "created_at": long_ago - 86400,
                      "schedule": {"enabled": True, "at": "01:00", "days": None}}],
            "update": {"from": "13.1.0", "to": "13.1.2", "packages": ["veeam"]}}
    assert [j["name"] for j in veeam.overdue_jobs(sid, snap)] == ["Docs"]
    asyncio.run(veeam.check_alerts(sid, "box2", snap))
    asyncio.run(veeam.check_alerts(sid, "box2", snap))
    assert [k for k, _, _ in sent] == ["backup_missed", "veeam_update"]
    db.ex("DELETE FROM veeam_sessions WHERE server_id=?", (sid,))
