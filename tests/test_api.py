# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Kevin Villarreal (Homelab Club)
"""API tests against the real app with a throwaway database (no servers are contacted)."""
import subprocess
import time

import asyncssh
import pytest
from fastapi.testclient import TestClient

from app import db, main

H = {"x-patchrack": "1"}
PASSWORD = "a-long-test-password"


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as c:
        yield c


def test_first_run_requires_setup(client):
    assert client.get("/api/session").json()["setup_required"] is True
    assert client.get("/api/servers").status_code == 401


def test_state_changes_need_the_csrf_header(client):
    r = client.post("/api/setup", json={"username": "admin", "password": PASSWORD})
    assert r.status_code == 403


def test_setup_rejects_short_password(client):
    r = client.post("/api/setup", json={"username": "admin", "password": "short"}, headers=H)
    assert r.status_code == 400


def test_setup_creates_account_and_signs_in(client):
    r = client.post("/api/setup", json={"username": "admin", "password": PASSWORD}, headers=H)
    assert r.status_code == 200
    s = client.get("/api/session").json()
    assert s["user"] == "admin" and s["license"] == "AGPL-3.0-or-later"
    assert client.post("/api/setup", json={"username": "x", "password": PASSWORD}, headers=H).status_code == 409


def test_server_validation(client):
    bad = {"name": "x", "host": "bad host; rm -rf /", "username": "patchrack"}
    assert client.post("/api/servers", json=bad, headers=H).status_code == 400
    bad_user = {"name": "x", "host": "10.0.0.5", "username": "Root Admin"}
    assert client.post("/api/servers", json=bad_user, headers=H).status_code == 400
    bad_key = {"name": "x", "host": "10.0.0.5", "key_source": "custom", "private_key": "not a key"}
    assert client.post("/api/servers", json=bad_key, headers=H).status_code == 400


def test_secrets_are_never_returned(client):
    key = asyncssh.generate_private_key("ssh-ed25519").export_private_key().decode()
    body = {"name": "nas", "host": "10.0.0.40", "username": "patchrack", "key_source": "custom",
            "private_key": key, "become": "sudo_password", "sudo_password": "hunter2-sudo"}
    r = client.post("/api/servers", json=body, headers=H)
    assert r.status_code == 200
    text = client.get("/api/servers").text
    assert "PRIVATE KEY" not in text and "hunter2-sudo" not in text and "_enc" not in text
    srv = r.json()
    assert srv["has_custom_key"] and srv["has_sudo_password"]
    row = db.q1("SELECT private_key_enc, sudo_password_enc FROM servers WHERE id=?", (srv["id"],))
    assert row["private_key_enc"].startswith("v1:") and "PRIVATE" not in row["private_key_enc"]


def test_editing_keeps_stored_secrets_when_fields_are_empty(client):
    sid = client.get("/api/servers").json()[0]["id"]
    body = {"name": "nas-renamed", "host": "10.0.0.40", "username": "patchrack", "key_source": "custom",
            "become": "sudo_password"}
    r = client.put(f"/api/servers/{sid}", json=body, headers=H)
    assert r.status_code == 200
    assert r.json()["has_custom_key"] and r.json()["has_sudo_password"]


def test_notification_tokens_are_masked(client):
    s = client.get("/api/settings").json()
    s.update(pushover_enabled=True, pushover_token="tok-123456", pushover_user="usr-abcdef")
    r = client.put("/api/settings", json=s, headers=H)
    assert r.status_code == 200
    text = client.get("/api/settings").text
    assert "tok-123456" not in text and "usr-abcdef" not in text
    assert r.json()["has_pushover_token"] is True


def test_send_test_warns_when_the_service_is_switched_off(client, monkeypatch):
    from app import notify

    async def ok(title, message, priority):
        return True, "Sent"

    monkeypatch.setitem(notify.CHANNELS, "prowl", ok)
    s = client.get("/api/settings").json()
    s.update(prowl_enabled=False, prowl_apikey="key-123")
    client.put("/api/settings", json=s, headers=H)
    r = client.post("/api/notify/test", json={"channel": "prowl"}, headers=H).json()
    assert r["ok"] is True and r["enabled"] is False
    log = client.get("/api/notifications").json()
    assert log[0]["title"] == "Patchrack test" and log[0]["results"]["prowl"][0] is True


def test_settings_show_next_check_and_reminder(client):
    s = client.get("/api/settings").json()
    assert s["notify_reminder"] == "daily"
    assert s["next_scheduled_check"] >= time.time() - 5
    s["notify_reminder"] = "sometimes"
    assert client.put("/api/settings", json=s, headers=H).status_code == 422


def test_setup_script_is_valid_and_restricted(client):
    k = client.get("/api/ssh-key?username=patchrack").json()
    script = k["setup_script"]
    assert k["public_key"].startswith("ssh-ed25519 ")
    assert k["public_key"] in script
    assert "visudo -cf" in script and "NOPASSWD: $APT, $DPKG --configure -a, $SCTL reboot" in script
    # the heredoc body must be valid bash
    assert script.startswith("bash -s <<'PATCHRACK'\n") and script.endswith("\nPATCHRACK")
    body = script.split("\n", 1)[1].rsplit("\n", 1)[0]
    assert subprocess.run(["bash", "-n"], input=body, text=True).returncode == 0
    assert client.get("/api/ssh-key?username=bad;user").status_code == 400


def test_docker_actions_need_a_checked_docker_host(client):
    sid = client.get("/api/servers").json()[0]["id"]
    r = client.post(f"/api/servers/{sid}/docker/update", json={"container_ids": ["a" * 64]}, headers=H)
    assert r.status_code == 409


def test_groups_create_rename_assign_delete(client):
    g = client.post("/api/groups", json={"name": "  Media   boxes "}, headers=H).json()
    assert g["name"] == "Media boxes"
    assert client.post("/api/groups", json={"name": "media BOXES"}, headers=H).status_code == 409
    other = client.post("/api/groups", json={"name": "Network"}, headers=H).json()
    assert client.put(f"/api/groups/{other['id']}", json={"name": "Media boxes"}, headers=H).status_code == 409
    assert client.put(f"/api/groups/{g['id']}", json={"name": "Media"}, headers=H).status_code == 200
    sid = client.get("/api/servers").json()[0]["id"]
    assert client.put(f"/api/servers/{sid}/group", json={"group_id": 99999}, headers=H).status_code == 400
    s = client.put(f"/api/servers/{sid}/group", json={"group_id": g["id"]}, headers=H).json()
    assert s["group_id"] == g["id"]
    groups = {x["name"]: x for x in client.get("/api/groups").json()}
    assert groups["Media"]["servers"] == 1 and groups["Network"]["servers"] == 0
    # a new server can be created straight into a group; an unknown group is refused
    body = {"name": "pi", "host": "10.0.0.9", "username": "patchrack", "group_id": other["id"]}
    assert client.post("/api/servers", json=body, headers=H).json()["group_id"] == other["id"]
    assert client.post("/api/servers", json={**body, "name": "pi2", "group_id": 4242}, headers=H).status_code == 400
    assert client.post(f"/api/groups/{g['id']}/check", headers=H).json()["servers"] == 1
    assert client.post("/api/groups/0/check", headers=H).json()["servers"] == 0      # every server has a group
    # deleting a group keeps its servers, without a group
    assert client.delete(f"/api/groups/{g['id']}", headers=H).status_code == 200
    assert next(x for x in client.get("/api/servers").json() if x["id"] == sid)["group_id"] is None
    assert client.post("/api/groups/0/check", headers=H).json()["servers"] == 1      # now without a group


def test_release_upgrade_needs_confirmation_and_passing_checks(client):
    import json as _json
    sid = client.get("/api/servers").json()[0]["id"]
    name = client.get("/api/servers").json()[0]["name"]
    url = f"/api/servers/{sid}/release-upgrade"
    ok = {"reboot": False, "backup_confirmed": True, "confirm_name": name}
    assert client.post(url, json={**ok, "confirm_name": "wrong"}, headers=H).status_code == 400
    assert client.post(url, json={**ok, "backup_confirmed": False}, headers=H).status_code == 400
    assert client.post(url, json=ok, headers=H).status_code == 409          # never checked: nothing available
    rel = {"family": "ubuntu", "available": True, "target_name": "Ubuntu 26.04.1 LTS", "helper": None,
           "free_bytes": 2 * 1024 ** 3, "last": None}
    db.ex("UPDATE servers SET release_json=?, status='ok', pending_count=0, reboot_required=0 WHERE id=?",
          (_json.dumps(rel), sid))
    srv = next(x for x in client.get("/api/servers").json() if x["id"] == sid)
    assert srv["release"]["ready"] is False
    failed = [c["text"] for c in srv["release"]["checks"] if not c["ok"]]
    assert any("5 GB" in t for t in failed) and any("helper" in t for t in failed)
    r = client.post(url, json=ok, headers=H)
    assert r.status_code == 409 and "GB" in r.json()["detail"]
    assert client.post(f"{url}/follow", headers=H).status_code == 409    # nothing running
    rel.update(free_bytes=20 * 1024 ** 3, helper="1", unsupported="This is a Proxmox VE host.")
    db.ex("UPDATE servers SET release_json=? WHERE id=?", (_json.dumps(rel), sid))
    assert "Proxmox" in client.post(url, json=ok, headers=H).json()["detail"]


def test_setup_script_installs_the_release_helper(client):
    script = client.get("/api/ssh-key?username=patchrack").json()["setup_script"]
    assert "/usr/local/sbin/patchrack-release-upgrade" in script and "$SCTL reboot, $HELPER" in script
    assert "HELPER_VERSION=1" in script and "\nPRHELPER\n" in script


def test_automatic_updates_api(client):
    import json as _json
    # a server of its own: other tests start background checks that may still be running
    srv = client.post("/api/servers", json={"name": "autotest", "host": "192.0.2.10", "username": "patchrack"},
                      headers=H).json()
    sid = srv["id"]
    assert srv["auto"]["enabled"] is False and srv["auto"]["config"] is None
    url = f"/api/servers/{sid}/auto"
    assert client.put(url, json={"enabled": True, "hour": 24}, headers=H).status_code == 422
    assert client.put(url, json={"enabled": True, "minute": -1}, headers=H).status_code == 422
    assert client.put(url, json={"enabled": True, "days": [7]}, headers=H).status_code == 400
    # what the server reports is shown, and a server with automatic updates on can't be deleted by accident
    status = {"enabled": True, "conf": {"hour": "3"}, "last": {"state": "partial", "packages": "4",
              "containers": "web db", "reboot": "1", "finished": "1"}, "tz": "CET +0100", "helper": "1"}
    db.ex("UPDATE servers SET auto_enabled=1, auto_config=?, auto_state=? WHERE id=?",
          (_json.dumps({"hour": 3, "minute": 5, "days": [1, 4], "containers": True}), _json.dumps(status), sid))
    a = next(x for x in client.get("/api/servers").json() if x["id"] == sid)["auto"]
    assert a["enabled"] and a["schedule"] == "on Mon, Thu at 03:05" and a["helper_ok"]
    assert a["last_text"] == ("Installed 4 updates; updated containers web, db; "
                              "updating some containers failed; rebooted the server.")
    r = client.delete(f"/api/servers/{sid}", headers=H)
    assert r.status_code == 409 and "Turn them off first" in r.json()["detail"]
    assert client.delete(f"/api/servers/{sid}?force=true", headers=H).status_code == 200


def test_setup_script_installs_the_auto_update_script(client):
    script = client.get("/api/ssh-key?username=patchrack").json()["setup_script"]
    assert "/usr/local/sbin/patchrack-auto-update" in script and "$HELPER, $AUTO" in script
    assert "\nPRAUTO\n" in script and "patchrack-auto-update $HELPER_VERSION" in script
    assert "nothing was changed" in script          # a failing visudo check now stops the script


def test_veeam_endpoints_without_veeam(client):
    sid = client.get("/api/servers").json()[0]["id"]
    assert client.get("/api/servers").json()[0]["veeam"] is None
    assert client.get("/api/veeam/overview").json()["servers"] == []
    r = client.post(f"/api/servers/{sid}/veeam/jobs/0000/start", json={}, headers=H)
    assert r.status_code == 409 and "Veeam Agent wasn't found" in r.json()["detail"]
    d = client.get(f"/api/servers/{sid}/veeam").json()
    assert d["snapshot"] == {} and d["sessions"] == []
    assert client.get(f"/api/servers/{sid}/veeam/browse?path=/x%0Ay").status_code in (400, 409)


def test_veeam_job_settings_are_checked_before_anything_runs(client):
    import json as _json
    sid = client.get("/api/servers").json()[0]["id"]
    db.ex("UPDATE servers SET veeam_status='ok', veeam_json=? WHERE id=?",
          (_json.dumps({"installed": True, "jobs": [], "repos": []}), sid))
    bad = {"name": "Docs", "kind": "files", "repo": "nas", "includedirs": ["relative"]}
    r = client.post(f"/api/servers/{sid}/veeam/jobs", json=bad, headers=H)
    assert r.status_code == 400 and "full path" in r.json()["detail"]
    r = client.post(f"/api/servers/{sid}/veeam/repos",
                    json={"name": "n", "kind": "smb", "location": "nas/share", "username": "u"}, headers=H)
    assert r.status_code == 400 and "//server/share" in r.json()["detail"]
    assert client.post(f"/api/servers/{sid}/veeam/update", headers=H).status_code == 409
    srv = next(x for x in client.get("/api/servers").json() if x["id"] == sid)
    assert srv["veeam"]["status"] == "ok" and srv["veeam"]["jobs"] == []
    db.ex("UPDATE servers SET veeam_status='unknown', veeam_json=NULL WHERE id=?", (sid,))


def test_setup_script_installs_the_veeam_helper(client):
    script = client.get("/api/ssh-key?username=patchrack").json()["setup_script"]
    assert "/usr/local/sbin/patchrack-veeam" in script and "$AUTO, $VEEAM" in script
    assert "\nPRVEEAM\n" in script and "patchrack-veeam $HELPER_VERSION" in script


def test_failed_logins_are_rate_limited(client):
    client.post("/api/logout", headers=H)
    for _ in range(5):
        assert client.post("/api/login", json={"username": "admin", "password": "wrong"}, headers=H).status_code == 401
    r = client.post("/api/login", json={"username": "admin", "password": PASSWORD}, headers=H)
    assert r.status_code == 429


def test_browser_fetches_the_new_interface_after_an_update(client):
    from app.main import VERSION
    page = client.get("/servers")
    assert page.headers["cache-control"] == "no-cache"
    assert f'/static/app.js?v={VERSION}"' in page.text and f'/static/app.css?v={VERSION}"' in page.text
    js = client.get(f"/static/app.js?v={VERSION}")
    assert js.status_code == 200 and js.headers["cache-control"] == "no-cache"
    assert client.get("/healthz").json()["version"] == VERSION

