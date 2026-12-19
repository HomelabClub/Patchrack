# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Kevin Villarreal (Homelab Club)
"""The Veeam helper script, run against a stand-in veeamconfig in temporary folders."""
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HELPER = ROOT / "app" / "veeam_helper.sh"
FAKE = ROOT / "tests" / "fake_veeamconfig.py"
pytestmark = pytest.mark.skipif(os.geteuid() != 0, reason="the helper checks for root")


@pytest.fixture
def box(tmp_path):
    vc = tmp_path / "veeamconfig"
    vc.write_text(f"#!/bin/bash\nexec {sys.executable} {FAKE} \"$@\"\n")
    vc.chmod(0o755)
    env = {**os.environ, "PATCHRACK_VEEAMCONFIG": str(vc), "PATCHRACK_STATE_DIR": str(tmp_path / "state"),
           "PATCHRACK_MOUNT_DIR": str(tmp_path / "mnt"), "FAKE_VEEAM_STATE": str(tmp_path / "veeam.json"),
           "FAKE_VEEAM_RUN_SECONDS": "0"}
    return tmp_path, env


def helper(env, *args, stdin=None):
    return subprocess.run(["bash", str(HELPER), *args], capture_output=True, text=True, env=env,
                          input=stdin)


def vc(env, *args):
    return helper(env, "vc", stdin="\0".join(args))


def test_snapshot_without_veeam(box):
    _, env = box
    env = {**env, "PATCHRACK_VEEAMCONFIG": "/nonexistent/veeamconfig"}
    r = helper(env, "snapshot")
    assert "installed=0" in r.stdout and "@@@ JOBS" not in r.stdout


def test_snapshot_lists_everything(box):
    _, env = box
    assert vc(env, "repository", "create", "--name", "nas", "--type", "nfs", "--location", "nas:/veeam").returncode == 0
    assert vc(env, "job", "create", "filelevel", "--name", "Docs", "--reponame", "nas", "--includedirs", "/home",
              "--daily", "--at", "22:00").returncode == 0
    r = helper(env, "snapshot")
    out = r.stdout
    for sec in ("@@@ INFO", "@@@ VERSION", "@@@ JOBS", "@@@ JOBINFO ", "@@@ SCHEDULE ", "@@@ REPOS", "@@@ BACKUPS", "@@@ SESSIONS"):
        assert sec in out, sec
    assert "installed=1" in out and "At: 22:00" in out and "nas:/veeam" in out


@pytest.mark.parametrize("args", [("config", "export"), ("job", "info"), ("point", "mount"), ("ui",), ("license", "install")])
def test_only_allowed_commands_run(box, args):
    _, env = box
    r = vc(env, *args)
    assert r.returncode == 2


@pytest.mark.parametrize("args", [("job", "create"), ("job", "edit"), ("job", "delete"), ("job", "start"),
                                  ("schedule", "set"), ("schedule", "enable"), ("schedule", "disable"),
                                  ("repository", "create"), ("repository", "delete"), ("repository", "rescan"),
                                  ("session", "stop"), ("backup", "delete")])
def test_allowed_commands_reach_veeam(box, args):
    _, env = box
    r = vc(env, *args)
    assert "Not allowed" not in r.stdout


def test_prejob_script_must_be_roots_own(box):
    d, env = box
    vc(env, "repository", "create", "--name", "r", "--location", "/srv")
    script = d / "pre.sh"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o777)
    r = vc(env, "job", "create", "filelevel", "--name", "J", "--reponame", "r", "--includedirs", "/etc",
           "--prejob", str(script))
    assert r.returncode == 2 and "writable by other users" in r.stdout
    script.chmod(0o755)
    r = vc(env, "job", "create", "filelevel", "--name", "J", "--reponame", "r", "--includedirs", "/etc",
           "--prejob", f"{script} arg1")
    assert r.returncode == 0, r.stdout
    r = vc(env, "job", "create", "filelevel", "--name", "K", "--reponame", "r", "--includedirs", "/etc",
           "--postjob", "/nonexistent.sh")
    assert r.returncode == 2 and "not found" in r.stdout


def _backup_with_point(env):
    vc(env, "repository", "create", "--name", "r", "--location", "/srv")
    vc(env, "job", "create", "filelevel", "--name", "Docs", "--reponame", "r", "--includedirs", "/home")
    out = vc(env, "job", "start", "--name", "Docs").stdout
    assert "Session ID" in out
    snap = helper(env, "snapshot").stdout                  # finishes the backup (0 s run time)
    bid = snap.split("@@@ BACKUPS")[1].split("{")[1].split("}")[0]
    pts = helper(env, "points", bid).stdout
    return pts.split("{")[1].split("}")[0]


def test_mount_browse_restore_unmount(box):
    d, env = box
    point = _backup_with_point(env)
    r = helper(env, "mount", point)
    assert r.returncode == 0 and "mounted=" in r.stdout, r.stdout
    assert helper(env, "mount", point).returncode == 4                   # only one at a time
    listing = helper(env, "browse", "/FileLevelBackup_0/home/kevin").stdout.splitlines()
    names = {l.split("\t")[3]: l.split("\t")[0] for l in listing}
    assert names == {"docs": "d", "todo.md": "f"}
    assert helper(env, "browse", "/../../etc").returncode == 2           # can't leave the mount
    target = d / "out"
    (target / "docs").mkdir(parents=True)
    (target / "docs" / "notes.txt").write_text("newer local notes\n")
    pairs = ["/FileLevelBackup_0/home/kevin/docs", str(target / "docs"),
             "/FileLevelBackup_0/home/kevin/todo.md", str(target / "todo.md"),
             "/../../../etc/passwd", str(target / "passwd"),
             "/FileLevelBackup_0/home/kevin/todo.md", "relative/path"]
    r = helper(env, "restore", stdin="\0".join(pairs))
    assert r.returncode == 1                                             # two of four refused
    assert (target / "docs" / "notes.txt").read_text() == "restored notes\n"
    assert (target / "docs" / "notes.txt.~1~").read_text() == "newer local notes\n"   # kept, not lost
    assert (target / "todo.md").exists() and not (target / "passwd").exists()
    assert "outside the restore point" in r.stdout and "full path" in r.stdout
    r = helper(env, "unmount")
    assert "unmounted" in r.stdout and not (d / "state" / "veeam-mount.state").exists()
    assert not (d / "mnt" / "FileLevelBackup_0").exists()


def test_invalid_ids_are_refused(box):
    _, env = box
    assert helper(env, "points", "x; rm -rf /").returncode == 2
    assert helper(env, "log", "../../etc").returncode == 2
    assert helper(env, "mount", "$(id)").returncode == 2
