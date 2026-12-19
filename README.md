# Homelab Club Patchrack

Patchrack is a small self-hosted web app that keeps the Linux servers in your homelab up to date. It checks your Debian and Ubuntu servers and their Docker containers for updates, and installs them when you press a button. On machines with Veeam Agent for Linux it also runs and watches your backups.

![The server list in Patchrack](docs/screenshots/servers.png)

## What it does

- **System updates (apt):** checks every server on a schedule, lists pending packages and highlights security updates.
- **Your call on reboots:** for each update you choose to not reboot, reboot only if required, or always reboot. Patchrack waits for the server to come back and confirms it's up to date.
- **Live progress:** the apt and Docker output streams into the browser while it works. Close the panel and the job keeps running.
- **Groups:** sort your servers into groups, for example by location or by what they run, and check or update a whole group at once.
- **Automatic updates:** switch a server to automatic updates and it installs them itself, from a cron job at the time you choose, optionally followed by its Docker Compose containers. Patchrack reads the results and tells you what happened.
- **Release upgrades:** spots when a new Ubuntu or Debian release is available, for example Ubuntu 26.04 LTS or Debian 13, and upgrades the server when you choose to, with safety checks first.
- **Docker containers:** shows whether Docker is active, how many containers run and which have a newer image. Update them all or pick them by hand, and clean up unused images to free disk space.
- **Veeam Agent backups:** for machines backed up with Veeam Agent for Linux, manage backup jobs, schedules and network shares (SMB and NFS), start a backup and follow it live, restore files from any restore point, and see your backup history on one dashboard. Patchrack also tells you when the agent has an update.
- **Notifications:** Pushover and Prowl, for new updates, finished or failed updates, new releases, unreachable servers, and failed, warned or missed backups.
- **No agents:** servers are reached over SSH with a key. The only things installed on them are small, readable helper scripts.
- **Secrets encrypted:** SSH keys, passwords and tokens are encrypted at rest with AES-256-GCM.

![The Docker section of a server](docs/screenshots/docker.png)

## Project status

Version 0.4 adds Veeam Agent backups. It's used and tested in a homelab, but it's young. Try it on a server you can afford to experiment with first, and please [open an issue](../../issues) when something doesn't work.

| Area | Tested on |
|---|---|
| Servers | Ubuntu 24.04. Debian 12 uses the same tools but hasn't been tested yet. |
| Release upgrades | Tested against a simulated upgrader only. Try your first real one on a test VM. |
| Docker | Docker Engine 29, Docker Compose v2 stacks and plain `docker run` containers |
| Veeam Agent | Built from Veeam's documentation for Veeam Agent for Linux 13 and tested against a simulated agent only. Try it on one machine first. |
| Patchrack host | Linux, and Windows with Docker Desktop |

## Install

You need Docker with the Compose plugin on the machine that runs Patchrack. It reaches your servers over SSH, so it has to be on the same network or VPN.

### 1. Get the files

Download the newest `Patchrack_vX.Y.Z.zip` from the [Releases page](../../releases/latest) and unpack it. It contains a `patchrack` folder; this is your Patchrack folder from now on.

```bash
unzip Patchrack_v0.3.1.zip
cd patchrack
```

Or clone the repository instead:

```bash
git clone https://github.com/HomelabClub/patchrack.git
cd patchrack
```

### 2. Create the master secret

This secret encrypts everything Patchrack stores. Keep a copy somewhere safe, such as your password manager: without it, the stored keys can't be decrypted.

**Linux or macOS**

```bash
mkdir -p secrets && chmod 700 secrets
openssl rand -base64 48 > secrets/patchrack_secret
sudo chown 10001:10001 secrets/patchrack_secret   # the user inside the container
sudo chmod 400 secrets/patchrack_secret
```

**Windows (PowerShell)**

```powershell
New-Item -ItemType Directory -Force secrets | Out-Null
$b = New-Object byte[] 48
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
[Convert]::ToBase64String($b) | Set-Content -NoNewline -Encoding ascii secrets\patchrack_secret
```

### 3. Start it

```bash
docker compose up -d --build
```

Open `http://<docker-host>:8080` and create your account.

To use the ready-made image instead of building it yourself, replace `build: .` in `docker-compose.yml` with `image: ghcr.io/homelabclub/patchrack:latest`. Images are published for `amd64` and `arm64` (Raspberry Pi 4 and 5).

## Add your servers

1. Choose **Add server**, fill in the name and IP address, and keep **Use the Patchrack key** selected.
2. Copy the **setup command** from that panel. It's made for the SSH user you entered. Later you can get it again with the **Setup command** button on the server, or under Settings for any user name.
3. On the server, become root (`sudo -i`) and paste the command.
4. Back in Patchrack, choose **Add and test connection**. All three checks should be green.

The setup command:

- creates a `patchrack` user and adds Patchrack's public key to it
- installs `/usr/local/sbin/patchrack-release-upgrade`, the script that runs release upgrades (see [Release upgrades](#release-upgrades))
- installs `/usr/local/sbin/patchrack-auto-update`, the script for automatic updates (see [Automatic updates](#automatic-updates)). It does nothing until you turn automatic updates on.
- installs `/usr/local/sbin/patchrack-veeam`, the script Patchrack uses to talk to Veeam Agent (see [Veeam Agent backups](#veeam-agent-backups)). On a machine without Veeam Agent it only reports that the agent isn't there.
- adds `/etc/sudoers.d/patchrack`, which lets that user run only `apt-get`, `dpkg --configure -a`, `systemctl reboot`, the release upgrade, automatic update and Veeam scripts and, when Docker is installed, `docker`, without a password. The file is checked with `visudo` before it's installed.

It doesn't change existing users, passwords, SSH settings or anything else. If you install Docker later, or after updating Patchrack to a version that adds a script (0.2.0, 0.3.0, 0.4.0), run the command again. Running it twice is safe.

To remove Patchrack's access from a server:

```bash
patchrack-auto-update disable 2>/dev/null
userdel -r patchrack
rm /etc/sudoers.d/patchrack /usr/local/sbin/patchrack-release-upgrade /usr/local/sbin/patchrack-auto-update /usr/local/sbin/patchrack-veeam
```

If you'd rather use your own user and key, choose **Use my own private key** and pick how sudo works for that user.

## Groups

Choose **Groups…** above the server list to create, rename and delete groups and to move servers between them. You can also pick a group in a server's settings, or create a new one there.

- Each group has its own section with a summary, **Check group** and **Update group…**. Click a group's name to fold it away; Patchrack remembers this in your browser.
- Servers without a group are listed last, under **No group**. Deleting a group keeps its servers.
- In **Update…** at the top of the page, tick a group's name to select all its servers.

## Updating servers

- **Check** refreshes the package lists and shows what's pending. Click a server to see the packages.
- **Update…** asks how to handle a reboot, then installs and streams the output.
- **Update…** at the top of the page updates several servers at once.
- **History** keeps every check and update with its full log.

![Updating a server](docs/screenshots/update.png)

## Automatic updates

Each server in the list has an **Auto-update** switch. Turn it on, choose a time and the days, and the server installs its updates by itself from then on, even when Patchrack isn't running.

- **How:** Patchrack writes a cron job to `/etc/cron.d/patchrack-auto-update` (and the settings to `/etc/patchrack/auto-update.conf`) through `/usr/local/sbin/patchrack-auto-update`. If cron isn't installed, it's installed. The time is in the server's system time zone (`timedatectl`), which is the one cron uses; Patchrack shows it next to the schedule.
- **A run:** `apt-get update`, then `apt-get dist-upgrade` or `upgrade` and `autoremove`, as set in the server's settings. Changed configuration files you edited are kept. If you change the upgrade mode or autoremove later, Patchrack updates the server's settings for you.
- **Reboots:** when an update needs one (`/var/run/reboot-required`), the server reboots right after the run. It never reboots after a failed update.
- **Docker containers (optional):** after a successful system update, the server pulls new images for the services that are running in its Docker Compose projects (`docker compose pull`) and recreates only the services that got a new image (`docker compose up -d --no-deps`), plus containers that share their network (`network_mode: service:...`). Edits to a Compose file you haven't applied yet stay unapplied, and services you stopped stay stopped. Containers not started with Compose are left alone; update those from Patchrack's Docker section. Unused old images are removed with `docker image prune`. There's no automatic rollback here, unlike updates from Patchrack, so pin image tags for containers that must not change by surprise.
- **Patchrack's own checks:** for a server with automatic updates on, scheduled checks, **Check all** and **Check group** only read the result of the last run (and what's still pending, without refreshing the package lists). They don't look for container or release updates and don't remind you of waiting updates for that server. **Check** on the server itself still does a full check.
- **Notifications:** a run that installed something, updated containers or rebooted is reported as finished; a failed, partly failed or skipped run as failed. Patchrack sees a run at its next check of that server; if several runs happen between two checks, it reports the last one.
- **Logs:** open the server and choose **Show log**. On the server: `/var/log/patchrack-auto-update.log` (the run before is `.log.1`) and the result in `/var/lib/patchrack/auto-update.state`.
- **Turning it off** removes the cron job and the settings from the server. The script itself stays, like the release upgrade script, so you can turn it on again without running the setup command. If you delete a server while automatic updates are on, remove the cron job yourself with `sudo patchrack-auto-update disable`.
- **Not included:** release upgrades are never installed automatically. A run is skipped while a release upgrade is running.

Servers set up before 0.3.0 need their setup command run again (open the server, **Setup command**) to install the script.

## Release upgrades

When a check finds a new release, the server shows a blue tag such as *26.04.1 LTS available*. Open the server to see the **Release upgrade** section.

- **Ubuntu:** found with `do-release-upgrade -c`, so the server's own setting in `/etc/update-manager/release-upgrades` decides. LTS servers are offered the next LTS once its first point release is out, for example 24.04 to 26.04.1.
- **Debian:** Patchrack reads the current stable release from deb.debian.org and offers the next release only, for example 12 (bookworm) to 13 (trixie). Debian supports upgrading one release at a time.
- **Not offered:** Proxmox VE hosts and Raspberry Pi OS. Use Proxmox's upgrade guide, and a fresh install for Raspberry Pi OS.

Before **Upgrade to…** is available, Patchrack checks that all updates are installed, no reboot is waiting, at least 5 GB is free on `/` and the upgrade script is installed. To start, you confirm that you have a backup or VM snapshot and type the server's name. Then:

- The upgrade runs on the server as a background service, so it continues if Patchrack restarts or the connection drops. Patchrack follows the log live; if you lose it, open the server and choose **Follow its progress**.
- On Ubuntu, Ubuntu's own upgrader does the work. It switches off package sources from other providers, such as Docker's, during the upgrade. Patchrack lists them afterwards so you can turn them back on once they support the new release.
- On Debian, Patchrack saves your package sources to `/var/backups/`, switches only Debian's own sources (`debian.org`) to the new release, and runs `apt-get upgrade --without-new-pkgs` and then `apt-get full-upgrade`, as Debian's release notes describe. Sources from other providers are left as they are and listed in the log. If reading the new package lists fails, the old sources are restored and nothing else changes.
- Configuration files you changed are kept. When it's done, Patchrack reboots the server if you chose that and checks the new release.
- The full log is in History and on the server in `/var/log/patchrack-release-upgrade.log`.

A release upgrade can't be undone automatically. Make a backup or snapshot first, read the release notes ([Ubuntu](https://discourse.ubuntu.com/c/project/release/38), [Debian](https://www.debian.org/releases/trixie/release-notes/)), and try it on a test server before your important ones. Servers set up before 0.2.0 need the setup command run again to install the upgrade script.

## Docker containers

Each server with Docker shows a status line with whether Docker is active, the number of containers and the containers that need an update. Click it to open the Docker section.

- Only containers with a newer image in their registry are listed. Tick the ones you want and choose **Update**, or choose **Update all**.
- For each container, Patchrack downloads the new image, stops the container, starts a new one with the same settings (ports, volumes, networks, environment, labels and restart policy) and waits until it runs steadily. If it doesn't, the previous container is restored.
- Containers that share another container's network, such as a VPN container in an *arr stack, are reconnected automatically.
- Docker Compose stacks keep working as before. The next `docker compose up` sees the updated containers as current.
- **Clean up…** removes unused images, build cache and unused networks, and optionally stopped containers, and reports how much space was freed. Volumes are never removed.

Not checked or updated:

- containers with the label `patchrack.enable=false`, for example a database you want to update by hand
- images pinned to an exact version (`image@sha256:…`)
- images from registries that need a login
- Patchrack's own container, when it runs on a managed server

Patchrack doesn't change your compose files. Rootless Docker and Podman aren't supported yet.

## Veeam Agent backups

For physical machines backed up with [Veeam Agent for Linux](https://www.veeam.com/linux-backup-free.html) in standalone mode. You install the agent yourself; Patchrack finds it at the next check and shows a **Veeam Agent** line on the server. Click it, or choose **Manage backups**, to open the Veeam panel.

- **Jobs:** create, edit and delete backup jobs: the entire machine, specific volumes, or files and folders, with folders and file masks to skip, how many days to keep, compression and pre- and post-job scripts. Turn a job's schedule on or off, start a backup or an active full backup, and follow its log live. A running backup can be stopped.
- **Repositories:** add SMB and NFS shares as backup targets, rescan them or remove them. Veeam refuses to remove a share a job still uses.
- **Restore files:** pick a restore point, browse its files, tick what you want and restore it to where it was or to a new folder. A file that already exists is kept with a `~1~` ending next to the restored one. Volume and bare-metal restores still go through Veeam's recovery media.
- **Agent:** the installed version and packages, the license and whether apt has a newer Veeam Agent. **Update Veeam Agent** installs it, but never while a backup runs.

The **Backups** page shows every machine's jobs as one square per day (good, warnings, failed, no backup), the last result and a list of recent backups. Click a square or a row for its log.

Good to know:

- **Run the setup command again** on each machine after updating to 0.4.0, so the Veeam script and its sudo rule are installed.
- **Share passwords:** Patchrack doesn't keep the SMB password. It passes it once to Veeam Agent, which stores it on the machine to connect at every backup.
- **Encryption** asks for its password interactively, so Patchrack can't set it. The job form shows the command to run on the machine.
- **Pre- and post-job scripts** must be files owned by root that only root can change.
- **Restore points** are mounted read-only at `/mnt/patchrack-restore`, one at a time. Patchrack unmounts them after 2 hours without use.
- **Agent updates:** apt only sees new versions when Veeam's package repository is set up on the machine (the `veeam-release` package from Veeam's download page). The Agent tab tells you when it isn't.
- **How often:** Patchrack looks for finished backups every 15 minutes (Settings, **Veeam backups**), and also at every check of the server. A backup is "missed" when a scheduled job has had no good backup for longer than its schedule allows plus 3 hours.
- **Not tested against a real agent yet.** If something looks wrong, open the Agent tab, choose **Copy Veeam Agent output** and include it in an issue.

## Notifications

**Pushover:** create an application at pushover.net to get an API token, and copy your user key from the dashboard. Paste both under Settings, turn Pushover on and press **Send test**.

**Prowl:** create an API key at prowlapp.com under API Keys, paste it, turn Prowl on and press **Send test**.

Scheduled checks send one summary message when new updates appear, not one per server. Container updates and new releases get their own messages, which you can turn off separately. So do backups: failed backups (high priority), backups with warnings, missed backups and Veeam Agent updates are on by default; a message for every good backup is off.

## Updating Patchrack

Updates don't touch your data. Your account, servers, settings and Patchrack's SSH key live in the Docker volume, and the master secret stays in `secrets/`. The version you run is shown at the bottom of the Settings page, and [CHANGELOG.md](CHANGELOG.md) lists what changed.

### Linux: the update script (recommended)

1. Download the new `Patchrack_vX.Y.Z.zip` from the [Releases page](../../releases/latest) to the server. From Windows you can copy it over with `scp Patchrack_v0.3.1.zip you@server:~`.
2. Unpack it into a separate folder, next to your installation:

   ```bash
   cd ~
   rm -rf patchrack-update
   unzip -q Patchrack_v0.3.1.zip -d patchrack-update
   ```

3. Run the update script from the new release, and give it your Patchrack folder:

   ```bash
   bash patchrack-update/patchrack/scripts/update.sh ~/patchrack
   ```

   It shows which version you have and which you'll get, and asks before it changes anything. If Docker needs `sudo` on your server, put `sudo` in front of the command.

4. When it says `Done: Patchrack 0.3.0 is running`, clean up:

   ```bash
   rm -rf ~/patchrack-update ~/Patchrack_v0.3.0.zip
   ```

What the script does:

1. Saves your current Patchrack files and a copy of the data in `backups/` in your Patchrack folder. It keeps the five most recent backups.
2. Copies the new files over. It never touches `secrets/`, `backups/` or `docker-compose.override.yml`.
3. Builds the new version while the current one keeps running, so Patchrack is only offline for a minute.
4. Starts the new version and checks that it answers.

If anything fails along the way, the script puts everything back as it was, including the data, and starts the previous version again. If the build itself fails, the running version isn't stopped at all.

Always run the script from the **new** release, not the copy inside your installation, so the newest update logic is used.

### Keep your own changes in docker-compose.override.yml

If you change settings such as the port or the time zone, put them in a file called `docker-compose.override.yml` next to `docker-compose.yml`. Docker Compose reads both, and updates never overwrite the override file. For example:

```yaml
services:
  patchrack:
    ports: !override
      - "9090:8080"
    environment:
      TZ: Europe/London
```

`!override` replaces the port list instead of adding to it (Docker Compose 2.24.4 or newer).

If you edited `docker-compose.yml` itself, the update script keeps your file and saves the new one as `docker-compose.yml.new`. Move your changes into the override file and replace `docker-compose.yml` with the new one.

### Windows (Docker Desktop)

In PowerShell, in your Patchrack folder:

```powershell
# 1. Back up the data
docker run --rm --user 0 -v patchrack_patchrack-data:/data -v "${PWD}\backups:/backup" patchrack:latest tar czf /backup/data-before-update.tgz -C /data .

# 2. Unpack the new release over your installation
Expand-Archive "$env:USERPROFILE\Downloads\Patchrack_v0.3.0.zip" -DestinationPath "$env:TEMP\patchrack-update" -Force
Copy-Item "$env:TEMP\patchrack-update\patchrack\*" . -Recurse -Force

# 3. Build and start the new version
docker compose up -d --build
```

The volume name starts with your folder's name: `docker volume ls` shows it.

### Other ways to update

- **You installed with git clone:** `git pull`, then `docker compose up -d --build`.
- **You use the ready-made image:** `docker compose pull`, then `docker compose up -d`.

### Restore a backup by hand

The update script restores backups by itself when an update fails. To go back later, run the update script from the older release's zip, or restore a backup from `backups/` by hand:

```bash
cd ~/patchrack
docker compose stop
tar -xzf backups/patchrack-0.1.1-<date>-files.tgz -C .
docker run --rm --user 0 -v patchrack_patchrack-data:/data -v "$PWD/backups:/backup:ro" patchrack:latest \
  sh -c 'find /data -mindepth 1 -delete && tar -xzf /backup/patchrack-0.1.1-<date>-data.tgz -C /data'
docker compose up -d --build
```

## Security

- **Secrets at rest:** SSH private keys, key passphrases, sudo passwords and notification tokens are encrypted with AES-256-GCM. The key comes from the master secret, which is kept outside the database. Each value is bound to its record, so encrypted values can't be swapped between servers.
- **Host keys:** the first connection to a server records its host key. If it changes later, Patchrack refuses to connect until you clear the trusted key in that server's settings.
- **Web login:** passwords are hashed with scrypt. Five failed sign-ins lock that address out for five minutes. Sessions expire after 12 hours.
- **Access on your servers:** allowing `apt-get` or `docker` through sudo is effectively root access, so treat the Patchrack key like a root key. The sudo rule limits mistakes, not a determined attacker who has the key.
- **Docker access:** Patchrack reaches the Docker API through `docker system dial-stdio` over SSH. No Docker port is opened.
- **Network:** keep Patchrack on your LAN or behind a VPN, not on the internet. For HTTPS, put it behind a reverse proxy (Caddy, Traefik, Nginx Proxy Manager) and set `COOKIE_SECURE: "true"`.

To report a security problem, see [SECURITY.md](SECURITY.md).

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `PATCHRACK_SECRET_FILE` | — | Path to the master secret file (recommended) |
| `PATCHRACK_SECRET` | — | Master secret as a value, if you don't use a file |
| `PATCHRACK_DATA` | `/data` | Where the database lives |
| `COOKIE_SECURE` | `false` | Set to `true` when served over HTTPS |
| `PATCHRACK_SOURCE_URL` | set by the release image | The "Source code" link in the app |
| `LOG_LEVEL` | `INFO` | Python log level |

If neither secret variable is set, Patchrack generates `/data/.master.key` and logs a warning. That works, but it keeps the key next to the data it protects.

## Backups

Back up the `patchrack-data` volume and `secrets/patchrack_secret`, and store them separately. The update script also saves a backup in `backups/` before every update, but that folder sits on the same machine.

```bash
docker run --rm -v patchrack_patchrack-data:/data -v "$PWD":/backup busybox \
  tar czf /backup/patchrack-data.tgz -C /data .
```

## Troubleshooting

| Message | What to do |
|---|---|
| Login refused | The public key isn't in `~patchrack/.ssh/authorized_keys`. Run the setup command again. |
| sudo refused the command | `/etc/sudoers.d/patchrack` is missing or was changed. Run the setup command again. |
| Host key changed | Expected after a reinstall: clear the trusted key in the server's settings. Otherwise, investigate first. |
| Could not reach the server | Check the IP address, port and firewall from the Patchrack host, for example with `nc -vz <ip> 22`. |
| apt-get update failed | Often a repository that needs a subscription, such as the Proxmox enterprise repository. Fix the repository on the server. |
| Docker installed, no access | Docker was installed after setup. Run the setup command again, then press Check. |
| Docker not running | Start it on the server with `sudo systemctl start docker`, then press Check. |
| A container shows "Can't check" | Its registry needs a login, or the tag no longer exists. Update it by hand. |
| The update script can't reach Docker | Run it with `sudo`, or add your user to the `docker` group. |
| Packages stay "held back" | apt keeps them back (phased updates on Ubuntu, or a held package). Patchrack shows them but doesn't count them as pending. |

## Alternatives

Other projects in this space, in case one fits you better:

- [Linux Update Dashboard](https://github.com/theduffman85/linux-update-dashboard): a similar SSH-based dashboard with support for more package managers (dnf, pacman, apk, Flatpak, Snap).
- [PatchMon](https://patchmon.net): agent-based patch monitoring for larger fleets.
- [Cockpit](https://cockpit-project.org): a web console installed on each server.
- [Semaphore UI](https://semaphoreui.com): a web interface for Ansible playbooks.

Patchrack focuses on Debian and Ubuntu, a choice about rebooting on every run, Docker container updates with automatic rollback, and Pushover/Prowl notifications.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest -q
PATCHRACK_DATA=./data PATCHRACK_SECRET=dev-only-secret-not-for-real-use-0123456789 \
  uvicorn app.main:app --reload --port 8080
```

The backend is Python (FastAPI, asyncssh). The frontend is plain HTML, CSS and JavaScript in `app/static`, with no build step.

### Releasing

A release happens by itself: when a push to `main` contains a `VERSION` in `app/main.py` that has no release yet, the Release workflow runs the tests, publishes the image to `ghcr.io/homelabclub/patchrack`, and creates the tag `vX.Y.Z` and the GitHub release with `Patchrack_vX.Y.Z.zip` and the newest `CHANGELOG.md` section as notes. Pushes that keep the version only run CI.

To publish a new version from a `Patchrack_vX.Y.Z.zip` on Windows, run in your repository folder:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\publish.ps1
```

It takes the newest `Patchrack_v*.zip` from Downloads (or `-Zip <file>`), makes the repository match it, shows what changed, and commits and pushes after you confirm. It stops without changing anything when the repository has uncommitted changes, the version is already released, or a secret would be uploaded.

## License

Patchrack is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License, version 3 or (at your option) any later version. See [LICENSE](LICENSE).

If you run a modified version of Patchrack for other people over a network, the AGPL asks you to offer them the source code of your version. The app links to its source code on the sign-in screen and in Settings for this reason.

The names "Homelab Club" and "Patchrack" and the Homelab Club logo are trademarks of Kevin Villarreal (Homelab Club). They are not covered by the AGPL. If you distribute a modified version, please give it a different name and logo.

### Third-party components

- Instrument Sans and JetBrains Mono fonts, SIL Open Font License 1.1 (license texts in `app/static/fonts`)
- Python libraries listed in `requirements.txt`, each under its own license
