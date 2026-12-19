// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Kevin Villarreal (Homelab Club)
/* Patchrack frontend: Veeam Agent for Linux (server rows, management panel, Backups dashboard).
   Loaded after app.js and uses its helpers. */
"use strict";

const VLED = { Success: "ok", Warning: "warn", Failed: "bad", Stopped: "bad" };
const VKIND = { machine: "Entire machine", volumes: "Volumes", files: "Files and folders" };
const vLed = (state) => VLED[state] || (state ? "busy" : "");
const vTime = (x) => (x ? x.finished_at || x.started_at : null);
function vDur(x) {
  if (!x || !x.finished_at || !x.started_at) return "";
  const m = Math.round((x.finished_at - x.started_at) / 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : m ? `${m} min` : "under a minute";
}

function vJobState(j) {
  if (j.running) return { led: "busy", text: "Backing up now" };
  if (j.overdue) return { led: "bad", text: j.last_success ? `No good backup since ${ago(j.last_success)}` : "No backup yet, but one was due" };
  if (!j.last) return { led: "", text: "No backup yet" };
  const st = j.last.state;
  return { led: vLed(st), text: `${st === "Success" ? "Succeeded" : st === "Warning" ? "Finished with warnings" : st} ${ago(vTime(j.last))}` };
}

function vNeedsSetup(v) { return v && (v.status === "no_helper" || v.status === "no_access"); }

/* one line in every server row */
function veeamStripHTML(s) {
  const v = s.veeam;
  if (!v) return "";
  let led, text, right = "";
  if (vNeedsSetup(v)) {
    led = "warn"; text = "<b>Veeam Agent installed</b><span>Run this server's setup command again so Patchrack can manage it.</span>";
  } else if (v.status === "error" && !v.version) {
    led = "bad"; text = "<b>Veeam Agent check failed</b><span>Open the server for details.</span>";
  } else {
    const states = v.jobs.map(vJobState);
    const running = v.jobs.find((j) => j.running);
    const bad = v.jobs.filter((j, i) => states[i].led === "bad").map((j) => j.name);
    const warn = v.jobs.filter((j, i) => states[i].led === "warn").map((j) => j.name);
    led = running ? "busy" : bad.length ? "bad" : warn.length ? "warn" : v.jobs.some((j) => j.last) ? "ok" : "";
    text = `<b>Veeam Agent${v.version ? " " + esc(v.version) : ""}</b><span>${v.jobs.length ? plural(v.jobs.length, "backup job") : "no backup jobs yet"}</span>`;
    const last = v.jobs.map((j) => j.last_success).filter(Boolean).sort().pop();
    if (running) right = `<span class="vm-run">Backing up ${esc(running.name)}…</span>`;
    else if (bad.length) right = `<span class="vm-bad">Needs attention: <span class="names">${bad.map(esc).join(", ")}</span></span>`;
    else if (warn.length) right = `<span class="dk-ups">Warnings: <span class="names">${warn.map(esc).join(", ")}</span></span>`;
    else if (last) right = `<span class="dk-ok">Last good backup ${ago(last)}</span>`;
    if (v.update) right += ` <span class="tag reb">update ${esc(v.update.to)}</span>`;
  }
  return `<button class="dk-strip vm-strip" data-act="veeam" aria-label="Veeam Agent status for ${esc(s.name)}">
    <span class="led ${led}"></span><span class="dk-what">${text}</span>${right}</button>`;
}

/* section in the server details */
function veeamHTML(s) {
  const v = s.veeam;
  if (!v) return "";
  let html = `<section class="docker veeam" id="veeam-${s.id}"><div class="docker-head"><div><h3>Veeam Agent</h3>
    <p class="muted">${v.version ? `Version ${esc(v.version)}. ` : ""}${v.checked_at ? `Read ${ago(v.checked_at)}.` : ""}</p></div>
    ${vNeedsSetup(v) ? "" : `<button class="btn small" data-act="veeam">Manage backups…</button>`}</div>`;
  if (vNeedsSetup(v)) return html + `<div class="notice warn">${esc(v.error || "")} Choose <b>Setup command</b> below, run it on the server as root, then press Check.</div></section>`;
  if (v.status === "error") html += `<div class="notice bad">${esc(v.error || "Reading Veeam Agent failed.")}</div>`;
  for (const e of v.errors || []) html += `<div class="notice bad">Veeam Agent: ${esc(e)}</div>`;
  if (v.service && !["active", "unknown", ""].includes(v.service)) html += `<div class="notice bad">The Veeam service (veeamservice) is ${esc(v.service)}. Backups don't run until it's started: <span class="mono">sudo systemctl start veeamservice</span></div>`;
  if (v.managed) html += `<div class="notice">This agent is managed by a Veeam Backup &amp; Replication server. Patchrack shows its backups, but jobs are changed on that server.</div>`;
  if (v.update) {
    html += `<div class="dk-clean"><div><b>Veeam Agent ${esc(v.update.to)} is available</b><span class="muted">This server runs ${esc(v.update.from)}. Updating doesn't touch your jobs or backups.</span></div>
      <button class="btn small primary" data-act="vm-update" ${s.busy ? "disabled" : ""}>Update Veeam Agent</button></div>`;
  }
  if (v.jobs.length) {
    html += `<div class="pkg-scroll"><table class="pkg-table vm-jobs"><thead><tr><th>Job</th><th>Schedule</th><th>Last backup</th><th></th></tr></thead><tbody>
      ${v.jobs.map((j) => {
        const st = vJobState(j);
        return `<tr><td class="name">${esc(j.name)}<span class="muted vm-kind">${esc(VKIND[j.kind] || j.type)}</span></td>
          <td>${esc(j.schedule)}</td>
          <td><span class="vm-st"><span class="led ${st.led}"></span>${esc(st.text)}</span></td>
          <td class="vm-act">${j.running ? `<button class="btn small" data-act="vm-follow" data-job="${esc(j.id)}">Follow</button>`
            : `<button class="btn small" data-act="vm-backup" data-job="${esc(j.id)}" ${s.busy ? "disabled" : ""}>Back up now</button>`}</td></tr>`;
      }).join("")}</tbody></table></div>`;
  } else if (!v.managed) {
    html += `<div class="notice">No backup jobs yet. Choose <b>Manage backups…</b> to add a network share and a job.</div>`;
  }
  return html + "</section>";
}

async function veeamAction(act, s, el) {
  if (act === "veeam") return openVeeam(s.id);
  if (act === "vm-update") return vUpdateAgent(s);
  if (act === "vm-backup") return vStart(s.id, el.dataset.job, false);
  if (act === "vm-follow") {
    const j = (s.veeam?.jobs || []).find((x) => x.id === el.dataset.job);
    if (!j?.running) return;
    if (s.busy) return openJob(s.busy);
    const d = await api("GET", `/api/servers/${s.id}/veeam`);
    const ses = d.sessions.find((x) => x.job_name === j.name && !VLED[x.state]);
    if (ses) { const job = await api("POST", `/api/servers/${s.id}/veeam/sessions/${ses.sid}/follow`); S.jobs.set(job.id, job); openJob(job.id); }
  }
}

async function vStart(sid, jobId, full) {
  try {
    const j = await api("POST", `/api/servers/${sid}/veeam/jobs/${jobId}/start`, { activefull: full });
    S.jobs.set(j.id, j); openJob(j.id);
  } catch (err) { toast(err.message, "bad"); }
}

async function vUpdateAgent(s) {
  const v = s.veeam;
  if (!(await confirmBox(`Update Veeam Agent on ${s.name}?`, `Patchrack installs Veeam Agent ${v.update.to} with apt. Backup jobs, settings and backups stay as they are. Don't start it while a backup runs.`, "Update Veeam Agent"))) return;
  try { const j = await api("POST", `/api/servers/${s.id}/veeam/update`); S.jobs.set(j.id, j); openJob(j.id); }
  catch (err) { toast(err.message, "bad"); }
}

/* ---------- management panel ---------- */
const V = { sid: null, tab: "jobs", data: null, form: null, restore: null };

async function openVeeam(sid, tab = "jobs") {
  Object.assign(V, { sid, tab, data: null, form: null, restore: null });
  const s = S.servers.get(sid);
  const sheet = openSheet(`
    <div class="sheet-head"><span class="led" id="vmLed"></span><div><h2>Backups on ${esc(s.name)}</h2><p id="vmSub">Loading…</p></div>
      <button class="btn ghost small" id="vmRefresh">${ICON.refresh}Refresh</button><button class="btn ghost small" data-close>Close</button></div>
    <div class="vm-tabs" role="tablist">
      ${[["jobs", "Jobs"], ["repos", "Repositories"], ["restore", "Restore files"], ["agent", "Agent"]].map(([k, t]) =>
        `<button role="tab" data-tab="${k}" aria-selected="${k === tab}">${t}</button>`).join("")}
    </div>
    <div class="sheet-body" id="vmBody"><p class="muted">Loading…</p></div>
    <div class="sheet-foot" id="vmFoot"><button class="btn" data-close>Close</button></div>`,
  { onClose: () => { document.removeEventListener("pd:server", onServer); V.sid = null; } });
  sheet.classList.add("wide");
  $$("[data-tab]", sheet).forEach((b) => (b.onclick = () => { V.tab = b.dataset.tab; V.form = null; vRender(); }));
  $("#vmRefresh", sheet).onclick = async () => {
    $("#vmRefresh", sheet).disabled = true;
    try { V.data = await api("POST", `/api/servers/${sid}/veeam/refresh`); vRender(); toast("Read Veeam Agent again"); }
    catch (err) { toast(err.message, "bad"); }
    $("#vmRefresh", sheet).disabled = false;
  };
  let timer;
  const onServer = (e) => {
    if (e.detail.id !== sid || V.form || V.tab === "restore") return;
    clearTimeout(timer);
    timer = setTimeout(async () => { if (V.sid === sid) { V.data = await api("GET", `/api/servers/${sid}/veeam`); vRender(); } }, 800);
  };
  document.addEventListener("pd:server", onServer);
  try { V.data = await api("GET", `/api/servers/${sid}/veeam`); }
  catch (err) { $("#vmBody").innerHTML = `<p class="error-text">${esc(err.message)}</p>`; return; }
  const autoTab = !!(V.data.snapshot.mount && tab === "jobs");
  if (autoTab) V.tab = "restore";
  vRender();
  // what Patchrack has stored may be a few minutes old: read Veeam Agent again in the background
  try {
    const fresh = await api("POST", `/api/servers/${sid}/veeam/refresh`);
    if (V.sid !== sid) return;
    const wasMounted = !!V.data.snapshot.mount;
    V.data = fresh;
    if (wasMounted && !fresh.snapshot.mount && V.tab === "restore") { V.restore = null; if (autoTab) V.tab = "jobs"; }
    if (!V.form && !(V.tab === "restore" && fresh.snapshot.mount)) vRender();
  } catch { /* the stored state stays shown */ }
}

function vRender() {
  const body = $("#vmBody"), foot = $("#vmFoot");
  if (!body || !V.data) return;
  const d = V.data, snap = d.snapshot, pub = d.server.veeam;
  $$(".vm-tabs [data-tab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === V.tab)));
  $("#vmSub").textContent = pub ? `Veeam Agent ${pub.version || ""}${snap.license?.["license mode"] ? `, ${snap.license["license mode"]} edition` : ""}. Read ${ago(pub.checked_at)}.` : "Veeam Agent wasn't found.";
  const states = (pub?.jobs || []).map(vJobState);
  $("#vmLed").className = `led ${states.some((x) => x.led === "busy") ? "busy" : states.some((x) => x.led === "bad") ? "bad" : states.some((x) => x.led === "warn") ? "warn" : states.some((x) => x.led === "ok") ? "ok" : ""}`;
  body.onchange = null;          // forms set their own
  foot.innerHTML = `<button class="btn" data-close>Close</button>`;
  $("[data-close]", foot).onclick = closeSheet;
  if (!pub || vNeedsSetup(pub)) { body.innerHTML = `<div class="notice warn">${esc(pub?.error || "Veeam Agent wasn't found on this server. Install it, then press Check.")}</div>`; return; }
  if (V.form) return V.form();
  ({ jobs: vJobs, repos: vRepos, restore: vRestore, agent: vAgent })[V.tab]();
}

async function vDo(promise, okMsg) {
  try {
    const r = await promise;
    if (r?.server) S.servers.set(r.server.id, r.server);
    V.data = await api("GET", `/api/servers/${V.sid}/veeam`);
    V.form = null; vRender();
    if (okMsg) toast(okMsg);
    return true;
  } catch (err) { toast(err.message, "bad"); return false; }
}

/* jobs */
function vJobs() {
  const body = $("#vmBody"), d = V.data, pub = d.server.veeam, s = d.server;
  const managed = pub.managed;
  const sessions = d.sessions.filter((x) => (x.type || "").toLowerCase() === "backup").slice(0, 25);
  body.innerHTML = `
    ${managed ? `<div class="notice">Managed by a Veeam Backup &amp; Replication server: jobs can be started here but are changed on that server.</div>` : ""}
    <div class="vm-bar"><div class="section-title" style="margin:0">${plural(pub.jobs.length, "backup job")}</div>
      ${managed ? "" : `<button class="btn small" id="vmNewJob" ${d.snapshot.repos?.length ? "" : "disabled"}>${ICON.plus}New backup job</button>`}</div>
    ${!d.snapshot.repos?.length && !managed ? `<div class="notice">Add a repository first (the network share the backups go to), under <b>Repositories</b>.</div>` : ""}
    <div class="vm-cards">${pub.jobs.map((j) => {
      const st = vJobState(j);
      const full = (d.snapshot.jobs || []).find((x) => x.id === j.id) || {};
      const sch = full.schedule || {};
      const hasSched = !!(sch.at || sch.every_hours);
      return `<div class="vm-card" data-job="${esc(j.id)}">
        <div class="vm-card-head"><div><b>${esc(j.name)}</b>${j.encrypted ? '<span class="tag reb">encrypted</span>' : ""}
          <span class="muted vm-meta">${esc(VKIND[j.kind] || j.type)} to ${esc(j.repo)}</span></div>
          <span class="vm-st"><span class="led ${st.led}"></span>${esc(st.text)}</span></div>
        <div class="vm-card-row">
          ${hasSched ? `<label class="switch mini" title="Run on schedule"><input type="checkbox" data-sched ${sch.enabled ? "checked" : ""} ${managed ? "disabled" : ""}><span class="track"></span><span>${esc(veeamSchedText(sch))}</span></label>`
            : `<span class="muted">Not scheduled</span>`}
          <span class="muted">${j.last_success ? `Last good backup ${ago(j.last_success)}` : ""}</span>
        </div>
        <div class="vm-card-acts">
          ${j.running ? `<button class="btn small" data-follow>Follow</button>`
            : `<button class="btn small primary" data-run ${s.busy ? "disabled" : ""}>Back up now</button>
               <button class="btn small" data-full ${s.busy ? "disabled" : ""} title="A new full backup instead of an incremental one">Active full</button>`}
          ${managed ? "" : `<button class="btn small" data-edit>Edit</button><button class="btn small ghost danger" data-del>Delete</button>`}
        </div></div>`;
    }).join("") || `<div class="empty" style="padding:28px"><h2>No backup jobs</h2><p class="muted">A job says what to back up, where to and when.</p></div>`}</div>
    <div><div class="section-title">Recent backups</div>${sessions.length ? `<div class="pkg-scroll"><table class="pkg-table vm-table"><thead><tr><th></th><th>Job</th><th>Started</th><th>Took</th><th>Result</th><th></th></tr></thead><tbody>
      ${sessions.map((x) => `<tr><td style="width:18px"><span class="led ${vLed(x.state)}"></span></td><td class="name">${esc(x.job_name)}</td>
        <td>${x.started_at ? fmtTime(x.started_at) : "—"}</td><td>${esc(vDur(x))}</td><td>${esc(x.state)}</td>
        <td class="vm-act"><button class="btn small ghost" data-log="${esc(x.sid)}">Log</button>${VLED[x.state] ? "" : `<button class="btn small ghost danger" data-stop="${esc(x.sid)}">Stop</button>`}</td></tr>`).join("")}
      </tbody></table></div>` : `<p class="muted">No backups recorded yet.</p>`}</div>`;
  $("#vmNewJob")?.addEventListener("click", () => vJobForm(null));
  $$(".vm-card", body).forEach((card) => {
    const j = pub.jobs.find((x) => x.id === card.dataset.job);
    const full = (d.snapshot.jobs || []).find((x) => x.id === j.id);
    card.querySelector("[data-run]")?.addEventListener("click", () => vStart(V.sid, j.id, false));
    card.querySelector("[data-full]")?.addEventListener("click", async () => {
      if (await confirmBox(`Active full backup of ${j.name}?`, "Veeam makes a new full backup instead of an incremental one. It takes longer and uses more space on the share.", "Start active full")) vStart(V.sid, j.id, true);
    });
    card.querySelector("[data-follow]")?.addEventListener("click", () => veeamAction("vm-follow", s, { dataset: { job: j.id } }));
    card.querySelector("[data-edit]")?.addEventListener("click", () => vJobForm(full));
    card.querySelector("[data-del]")?.addEventListener("click", async () => {
      if (!(await confirmBox(`Delete the job ${j.name}?`, "Veeam stops running it. Backups it already made stay on the share and remain available under Restore files.", "Delete job", true))) return;
      vDo(api("DELETE", `/api/servers/${V.sid}/veeam/jobs/${j.id}`), `Job ${j.name} deleted`);
    });
    card.querySelector("[data-sched]")?.addEventListener("change", (e) =>
      vDo(api("PUT", `/api/servers/${V.sid}/veeam/jobs/${j.id}/schedule`, { enabled: e.target.checked }), e.target.checked ? "Schedule on" : "Schedule off"));
  });
  $$("[data-log]", body).forEach((b) => (b.onclick = () => vLog(V.sid, b.dataset.log, sessions.find((x) => x.sid === b.dataset.log))));
  $$("[data-stop]", body).forEach((b) => (b.onclick = async () => {
    if (await confirmBox("Stop this backup?", "Veeam stops the running session. Nothing is lost; the next backup continues the chain.", "Stop backup", true))
      vDo(api("POST", `/api/servers/${V.sid}/veeam/sessions/${b.dataset.stop}/stop`), "Backup stopped");
  }));
}

function veeamSchedText(s) {
  if (s.every_hours) return `Every ${s.every_hours} hours`;
  const names = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const days = !s.days || s.days.length === 7 ? "Daily" : [...s.days].sort((a, b) => ((a + 6) % 7) - ((b + 6) % 7)).map((x) => names[x]).join(", ");
  return s.at ? `${days} at ${s.at}` : days;
}

async function vLog(sid, sessionId, row) {
  const sheet = document.createElement("div");
  sheet.className = "modal vm-logmodal"; sheet.style.zIndex = 51;
  const scrim = document.createElement("div"); scrim.className = "scrim"; scrim.style.zIndex = 50;
  sheet.innerHTML = `<h2>${esc(row?.job_name || "Session")} ${row?.started_at ? `<span class="muted" style="font-size:14px;font-weight:400">${fmtTime(row.started_at)}</span>` : ""}</h2>
    <pre class="log-pre" id="vmLogText">Loading…</pre><div class="acts"><button class="btn" data-copy>${ICON.copy}Copy</button><button class="btn" data-x>Close</button></div>`;
  document.body.append(scrim, sheet);
  const close = () => { scrim.remove(); sheet.remove(); document.removeEventListener("keydown", key); };
  const key = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  document.addEventListener("keydown", key, true);
  scrim.onclick = close; $("[data-x]", sheet).onclick = close; $("[data-x]", sheet).focus();
  try {
    const res = await fetch(`/api/servers/${sid}/veeam/sessions/${sessionId}/log`, { credentials: "same-origin" });
    const text = await res.text();
    $("#vmLogText", sheet).textContent = res.ok ? text || "(empty)" : text;
    $("[data-copy]", sheet).onclick = () => copyText(text);
  } catch (err) { $("#vmLogText", sheet).textContent = err.message; }
}

function vLines(v) { return (v || "").split(/\n/).map((x) => x.trim()).filter(Boolean); }

function vJobForm(job) {
  const snap = V.data.snapshot;
  const editing = !!job;
  const info = job?.info || {};
  const objs = (info.objects || []).map((o) => o.replace(/^Include[^:]*:\s*/i, "")).filter((o) => o.startsWith("/") || /^[a-z]+\d*$/i.test(o));
  const sch = job?.schedule || {};
  const kind = job?.kind || "files";
  const mode = !job ? "daily" : sch.every_hours ? "every" : sch.at ? (!sch.days || sch.days.length === 7 ? "daily" : "weekdays") : "off";
  V.form = () => {
    const body = $("#vmBody"), foot = $("#vmFoot");
    const day = (n, label, checked, grp) => `<label class="day"><input type="checkbox" data-${grp} value="${n}" ${checked ? "checked" : ""}><span>${label}</span></label>`;
    body.innerHTML = `
      <div><button class="btn small ghost" id="vfBack">← Back to jobs</button></div>
      <h3>${editing ? `Edit ${esc(job.name)}` : "New backup job"}</h3>
      <div class="row-even">
        <div class="field"><label for="vf-name">Name</label><input id="vf-name" type="text" maxlength="64" value="${esc(job?.name || "")}" placeholder="Nightly system backup" required></div>
        <div class="field"><label for="vf-repo">Back up to</label><select id="vf-repo">${(snap.repos || []).map((r) => `<option ${r.name === (job?.repo) ? "selected" : ""}>${esc(r.name)}</option>`).join("")}</select></div>
      </div>
      <div class="field"><span class="label">What to back up</span><div class="seg vm-kinds" role="radiogroup">
        ${[["machine", "Entire machine", "All disks and volumes. You can restore the whole machine with Veeam's recovery media."],
           ["volumes", "Specific volumes", "For example /dev/sda1 or a mount point such as /home."],
           ["files", "Files and folders", "Only the folders you choose."]].map(([k, t, x]) =>
          `<label class="choice"><input type="radio" name="vf-kind" value="${k}" ${kind === k ? "checked" : ""} ${editing ? "disabled" : ""}><span><b>${t}</b><span>${x}</span></span></label>`).join("")}
      </div>${editing ? `<span class="hint">Veeam can't change what kind of backup a job makes. Make a new job for that.</span>` : ""}</div>
      <div class="field" data-for="volumes"><label for="vf-objects">Volumes, one per line</label><textarea id="vf-objects" rows="3" placeholder="/dev/sda1&#10;/home">${esc(kind === "volumes" ? objs.join("\n") : "")}</textarea></div>
      <div data-for="files" class="vm-grid2">
        <div class="field"><label for="vf-inc">Folders to back up, one per line</label><textarea id="vf-inc" rows="4" placeholder="/home&#10;/etc">${esc(kind === "files" ? objs.join("\n") : "")}</textarea>
          ${editing && kind === "files" && !objs.length ? `<span class="hint">Patchrack couldn't read the current folders. Enter them again.</span>` : ""}</div>
        <div class="field"><label for="vf-exc">Folders to skip, one per line</label><textarea id="vf-exc" rows="4" placeholder="/home/kevin/Downloads"></textarea></div>
        <div class="field"><label for="vf-masks">Skip files matching</label><input id="vf-masks" type="text" placeholder="*.iso, *.tmp"></div>
      </div>
      <div class="row-even">
        <div class="field"><label for="vf-days">Keep backups for (days)</label><input id="vf-days" type="number" min="1" max="9999" value="${info.keep_unit === "days" && +info.keep ? +info.keep : 7}"></div>
        <div class="field"><label for="vf-comp">Compression</label><select id="vf-comp">
          ${[["", "Veeam's default"], ["0", "None"], ["1", "RLE (fastest)"], ["2", "LZ4"], ["3", "Zstandard 3"], ["4", "Zstandard 9 (smallest)"]].map(([v, t]) =>
            `<option value="${v}" ${String(info.compression ?? "") === v ? "selected" : ""}>${t}</option>`).join("")}</select></div>
      </div>
      <div class="field"><span class="label">When</span><div class="vm-modes" role="radiogroup">
        ${[["off", "Only when I start it"], ["daily", "Every day"], ["weekdays", "On certain days"], ["every", "Every few hours"]].map(([k, t]) =>
          `<label class="check"><input type="radio" name="vf-mode" value="${k}" ${mode === k ? "checked" : ""}> ${t}</label>`).join("")}</div></div>
      <div class="vm-when">
        <div class="field" data-mode="daily weekdays"><label for="vf-at">Start at</label><input id="vf-at" type="time" value="${esc(sch.at || "01:00")}"><span class="hint">The server's own time.</span></div>
        <div class="field" data-mode="weekdays"><span class="label">Days</span><div class="day-picks">${DAYS.map(([n, l]) => day(n, l, (sch.days || [1, 2, 3, 4, 5]).includes(n), "wd")).join("")}</div></div>
        <div class="field" data-mode="every"><label for="vf-every">Every (hours)</label><input id="vf-every" type="number" min="1" max="24" value="${sch.every_hours || 6}"></div>
      </div>
      <details class="disclose"><summary>More settings</summary><div class="vm-adv">
        ${editing ? "" : `<div class="field"><span class="label">Active full backup on</span><div class="day-picks">${DAYS.map(([n, l]) => day(n, l, false, "full")).join("")}</div>
          <span class="hint">Leave empty to let Veeam make incremental backups after the first full one.</span></div>`}
        <div class="row-even">
          <div class="field"><label for="vf-pre">Script before the job</label><input id="vf-pre" type="text" placeholder="/usr/local/bin/before-backup.sh" value="${esc(info.options?.["pre-job script"] || "")}"></div>
          <div class="field"><label for="vf-post">Script after the job</label><input id="vf-post" type="text" placeholder="/usr/local/bin/after-backup.sh" value="${esc(info.options?.["post-job script"] || "")}"></div>
        </div>
        <span class="hint">Scripts run as root, so they must belong to root and not be writable by others. Patchrack checks that before saving.</span>
        <div class="field" style="max-width:calc(50% - 6px)"><label for="vf-old">Remove the whole backup after (days without new backups)</label><input id="vf-old" type="number" min="1" max="999" placeholder="Never"></div>
        <label class="check"><input type="checkbox" id="vf-index"> Index files, so they're easier to find when restoring</label>
        ${editing ? "" : `<label class="check" data-for="files"><input type="checkbox" id="vf-nosnap"> Without a snapshot (for file systems Veeam can't snapshot; the backup may be less consistent)</label>`}
        <div class="notice">Encryption is set on the server itself, because Veeam asks for the password there: <span class="mono">sudo veeamconfig job edit ${editing ? `filelevel --setencryption for --name "${esc(job.name)}"` : "… --setencryption"}</span></div>
      </div></details>
      <div class="error-text" id="vfErr"></div>`;
    foot.innerHTML = `<button class="btn" id="vfCancel">Cancel</button><button class="btn primary" id="vfSave">${editing ? "Save changes" : "Create job"}</button>`;
    const sync = () => {
      const k = $('input[name="vf-kind"]:checked', body).value, m = $('input[name="vf-mode"]:checked', body).value;
      $$("[data-for]", body).forEach((el) => el.classList.toggle("hidden", el.dataset.for !== k));
      $$("[data-mode]", body).forEach((el) => el.classList.toggle("hidden", !el.dataset.mode.split(" ").includes(m)));
    };
    body.onchange = sync; sync();
    const back = () => { V.form = null; vRender(); };
    $("#vfBack").onclick = back; $("#vfCancel").onclick = back;
    $("#vfSave").onclick = async () => {
      const k = $('input[name="vf-kind"]:checked', body).value, m = $('input[name="vf-mode"]:checked', body).value;
      const spec = {
        name: $("#vf-name").value.trim(), kind: k, repo: $("#vf-repo").value,
        objects: vLines($("#vf-objects").value), includedirs: vLines($("#vf-inc").value), excludedirs: vLines($("#vf-exc").value),
        excludemasks: $("#vf-masks").value.split(",").map((x) => x.trim()).filter(Boolean),
        maxdays: +$("#vf-days").value || 7, compression: $("#vf-comp").value === "" ? null : +$("#vf-comp").value,
        prejob: $("#vf-pre").value.trim() || null, postjob: $("#vf-post").value.trim() || null,
        deleteold: +$("#vf-old").value || null, indexall: $("#vf-index").checked, nosnap: !!$("#vf-nosnap")?.checked,
        activefull_days: $$("[data-full]:checked", body).map((x) => +x.value),
        schedule: { mode: m, at: $("#vf-at").value, days: $$("[data-wd]:checked", body).map((x) => +x.value), every_hours: +$("#vf-every").value || null },
      };
      if (m === "weekdays" && !spec.schedule.days.length) { $("#vfErr").textContent = "Choose at least one day."; return; }
      $("#vfSave").disabled = true; $("#vfErr").textContent = "";
      try {
        const r = await api(editing ? "PUT" : "POST", `/api/servers/${V.sid}/veeam/jobs${editing ? "/" + job.id : ""}`, spec);
        if (r.server) S.servers.set(r.server.id, r.server);
        V.data = await api("GET", `/api/servers/${V.sid}/veeam`);
        V.form = null; vRender(); toast(editing ? "Job saved" : `Job ${spec.name} created`);
      } catch (err) { $("#vfErr").textContent = err.message; $("#vfSave").disabled = false; }
    };
  };
  vRender();
}

/* repositories */
function vRepos() {
  const body = $("#vmBody"), snap = V.data.snapshot, managed = V.data.server.veeam.managed;
  const used = new Set((snap.jobs || []).map((j) => j.repo));
  body.innerHTML = `
    <div class="vm-bar"><div class="section-title" style="margin:0">${plural((snap.repos || []).length, "repository", "repositories")}</div>
      ${managed ? "" : `<button class="btn small" id="vmNewRepo">${ICON.plus}Add network share</button>`}</div>
    ${(snap.repos || []).length ? `<div class="pkg-scroll"><table class="pkg-table vm-table"><thead><tr><th>Name</th><th>Type</th><th>Location</th><th></th></tr></thead><tbody>
      ${snap.repos.map((r) => `<tr><td class="name">${esc(r.name)}</td><td>${esc({ cifs: "SMB", smb: "SMB", nfs: "NFS", local: "Local folder" }[r.type] || r.type)}</td>
        <td class="mono">${esc(r.location)}</td><td class="vm-act"><button class="btn small ghost" data-rescan="${esc(r.id)}">Rescan</button>
        ${managed ? "" : `<button class="btn small ghost danger" data-rdel="${esc(r.id)}" ${used.has(r.name) ? `disabled title="Used by a backup job"` : ""}>Delete</button>`}</td></tr>`).join("")}
      </tbody></table></div>` : `<div class="notice">No repositories yet. Add the network share where this machine's backups should go.</div>`}
    <p class="hint vm-hint">Rescan makes Veeam look again at the backups on a share, for example after you copied or removed backup files yourself.</p>`;
  $("#vmNewRepo")?.addEventListener("click", vRepoForm);
  $$("[data-rescan]", body).forEach((b) => (b.onclick = () => vDo(api("POST", `/api/servers/${V.sid}/veeam/repos/${b.dataset.rescan}/rescan`), "Rescan finished")));
  $$("[data-rdel]", body).forEach((b) => (b.onclick = async () => {
    const r = snap.repos.find((x) => x.id === b.dataset.rdel);
    if (await confirmBox(`Remove ${r.name}?`, "Veeam forgets this repository. The backup files on the share stay where they are.", "Remove repository", true))
      vDo(api("DELETE", `/api/servers/${V.sid}/veeam/repos/${r.id}`), `${r.name} removed`);
  }));
}

function vRepoForm() {
  V.form = () => {
    const body = $("#vmBody"), foot = $("#vmFoot");
    body.innerHTML = `
      <div><button class="btn small ghost" id="vrBack">← Back to repositories</button></div>
      <h3>Add a network share</h3>
      <div class="field"><label for="vr-name">Name</label><input id="vr-name" type="text" maxlength="64" placeholder="NAS" required></div>
      <div class="field"><span class="label">Type</span><div class="vm-modes">
        <label class="check"><input type="radio" name="vr-kind" value="smb" checked> SMB (Windows share, most NAS boxes)</label>
        <label class="check"><input type="radio" name="vr-kind" value="nfs"> NFS</label></div></div>
      <div class="field"><label for="vr-loc">Share</label><input id="vr-loc" type="text" placeholder="//nas/veeam" spellcheck="false">
        <span class="hint" id="vr-loc-hint">As //server/share, for example //192.168.1.20/veeam.</span></div>
      <div data-smb class="vm-grid2">
        <div class="field"><label for="vr-user">User name</label><input id="vr-user" type="text" autocomplete="off"></div>
        <div class="field"><label for="vr-pass">Password</label><input id="vr-pass" type="password" autocomplete="new-password"></div>
        <div class="field"><label for="vr-dom">Domain or workgroup (optional)</label><input id="vr-dom" type="text" placeholder="WORKGROUP"></div>
      </div>
      <details class="disclose"><summary>Mount options</summary><div><div class="field"><label for="vr-opt">Extra mount options, comma-separated</label>
        <input id="vr-opt" type="text" placeholder="vers=3.0" spellcheck="false"><span class="hint">Passed to the Linux mount command, for example vers=3.0 for SMB 3.</span></div></div></details>
      <div class="notice" data-smb>Patchrack doesn't keep the password. It sends it once to Veeam Agent, which stores it on the server to connect to the share at every backup.</div>
      <div class="error-text" id="vrErr"></div>`;
    foot.innerHTML = `<button class="btn" id="vrCancel">Cancel</button><button class="btn primary" id="vrSave">Add share</button>`;
    const sync = () => {
      const smb = $('input[name="vr-kind"]:checked', body).value === "smb";
      $$("[data-smb]", body).forEach((el) => el.classList.toggle("hidden", !smb));
      $("#vr-loc").placeholder = smb ? "//nas/veeam" : "nas:/volume1/veeam";
      $("#vr-loc-hint").textContent = smb ? "As //server/share, for example //192.168.1.20/veeam." : "As server:/path, for example 192.168.1.20:/volume1/veeam.";
    };
    body.onchange = sync; sync();
    const back = () => { V.form = null; vRender(); };
    $("#vrBack").onclick = back; $("#vrCancel").onclick = back;
    $("#vrSave").onclick = async () => {
      const kind = $('input[name="vr-kind"]:checked', body).value;
      const spec = { name: $("#vr-name").value.trim(), kind, location: $("#vr-loc").value.trim(), options: $("#vr-opt").value.trim() || null };
      if (kind === "smb") Object.assign(spec, { username: $("#vr-user").value.trim(), password: $("#vr-pass").value, domain: $("#vr-dom").value.trim() || null });
      $("#vrSave").disabled = true; $("#vrErr").textContent = "";
      try {
        await api("POST", `/api/servers/${V.sid}/veeam/repos`, spec);
        V.data = await api("GET", `/api/servers/${V.sid}/veeam`);
        V.form = null; V.tab = "repos"; vRender(); toast(`${spec.name} added`);
      } catch (err) { $("#vrErr").textContent = err.message; $("#vrSave").disabled = false; }
    };
  };
  vRender();
}

/* restore */
function vRestore() {
  const body = $("#vmBody"), snap = V.data.snapshot;
  if (snap.mount) return vBrowse(V.restore?.path || "/");
  const R = V.restore || (V.restore = {});
  const backups = [...(snap.backups || [])].sort((a, b) => (b.created_at || 0) - (a.created_at || 0));
  body.innerHTML = `
    <p class="muted" style="margin:0">Choose a backup and a restore point. Patchrack mounts it read-only on the server, so you can pick files and folders to copy back.</p>
    ${backups.length ? `<div class="pkg-scroll"><table class="pkg-table vm-table"><thead><tr><th>Backup</th><th>Repository</th><th>Started</th><th></th></tr></thead><tbody>
      ${backups.map((b) => `<tr class="${R.backup === b.id ? "vm-sel" : ""}"><td class="name">${esc(b.job)}</td><td>${esc(b.repo)}</td><td>${b.created_at ? fmtTime(b.created_at) : "—"}</td>
        <td class="vm-act"><button class="btn small" data-points="${esc(b.id)}">Restore points</button><button class="btn small ghost danger" data-bdel="${esc(b.id)}">Delete</button></td></tr>`).join("")}
      </tbody></table></div>` : `<div class="notice">No backups yet. Once a job has run, its backups show up here.</div>`}
    <div id="vmPoints"></div>`;
  const showPoints = async (bid) => {
    R.backup = bid;
    $$("tr.vm-sel", body).forEach((tr) => tr.classList.remove("vm-sel"));
    body.querySelector(`[data-points="${bid}"]`)?.closest("tr").classList.add("vm-sel");
    const box = $("#vmPoints");
    box.innerHTML = `<p class="muted">Loading restore points…</p>`;
    try {
      const pts = await api("GET", `/api/servers/${V.sid}/veeam/backups/${bid}/points`);
      box.innerHTML = `<div class="section-title">Restore points</div>${pts.length ? `<div class="pkg-scroll"><table class="pkg-table vm-table"><thead><tr><th>Made</th><th>Type</th><th></th><th></th></tr></thead><tbody>
        ${pts.map((p) => `<tr><td>${p.created_at ? fmtTime(p.created_at) : "—"}</td><td>${esc(p.type)}${p.retention ? ` <span class="muted">(kept ${esc(p.retention.split("").map((c) => ({ W: "weekly", M: "monthly", Y: "yearly" }[c] || c)).join(", "))})</span>` : ""}</td>
          <td>${p.corrupt ? '<span class="bad-text">damaged</span>' : ""}</td><td class="vm-act"><button class="btn small primary" data-mount="${esc(p.id)}" ${p.corrupt ? "disabled" : ""}>Browse files</button></td></tr>`).join("")}
        </tbody></table></div>` : `<p class="muted">No restore points in this backup.</p>`}`;
      $$("[data-mount]", box).forEach((b) => (b.onclick = async () => {
        b.disabled = true; b.textContent = "Mounting…";
        try {
          await api("POST", `/api/servers/${V.sid}/veeam/mount`, { point: b.dataset.mount });
          V.data = await api("GET", `/api/servers/${V.sid}/veeam`); V.restore = { path: "/", sel: new Set() }; vRender();
        } catch (err) { toast(err.message, "bad"); b.disabled = false; b.textContent = "Browse files"; }
      }));
    } catch (err) { box.innerHTML = `<p class="error-text">${esc(err.message)}</p>`; }
  };
  $$("[data-points]", body).forEach((b) => (b.onclick = () => showPoints(b.dataset.points)));
  $$("[data-bdel]", body).forEach((b) => (b.onclick = async () => {
    const bk = backups.find((x) => x.id === b.dataset.bdel);
    if (await confirmBox(`Delete the backup ${bk.job}?`, "All its restore points are removed from the share for good. You can't restore from it afterwards.", "Delete backup", true))
      vDo(api("DELETE", `/api/servers/${V.sid}/veeam/backups/${bk.id}`), "Backup deleted");
  }));
  if (R.backup && backups.some((b) => b.id === R.backup)) showPoints(R.backup);
}

const vOriginal = (p) => { const parts = p.split("/").filter(Boolean); return "/" + parts.slice(1).join("/"); };
const vBase = (p) => p.split("/").filter(Boolean).pop() || "";
function vStamp() { const d = new Date(); return `${d.getFullYear()}${pad2(d.getMonth() + 1)}${pad2(d.getDate())}-${pad2(d.getHours())}${pad2(d.getMinutes())}`; }

async function vBrowse(path) {
  const body = $("#vmBody"), foot = $("#vmFoot"), snap = V.data.snapshot;
  const R = V.restore || (V.restore = { sel: new Set() });
  R.sel = R.sel || new Set(); R.path = path;
  const m = snap.mount;
  body.innerHTML = `<div class="notice ok vm-mounted"><span>A restore point${m.started ? ` mounted ${ago(m.started)}` : ""} is open read-only at <span class="mono">${esc(m.dir)}</span>. It's unmounted after 2 hours without use.</span></div>
    <nav class="vm-crumbs" aria-label="Folder"></nav><div id="vmList"><p class="muted">Loading…</p></div>`;
  const parts = path.split("/").filter(Boolean);
  $(".vm-crumbs", body).innerHTML = [`<button class="btn small ghost" data-go="/">Restore point</button>`].concat(parts.map((p, i) =>
    `<span class="muted">/</span><button class="btn small ghost" data-go="/${parts.slice(0, i + 1).map(encodeURIComponent).join("/")}">${esc(p)}</button>`)).join("");
  $$("[data-go]", body).forEach((b) => (b.onclick = () => vBrowse(decodeURIComponent(b.dataset.go))));
  const drawFoot = () => {
    const n = R.sel.size;
    const def = R.folder || `/var/tmp/patchrack-restore/${vStamp()}`;
    foot.innerHTML = `<div class="vm-restore-foot">
      <div class="vm-target">
        <label class="check"><input type="radio" name="vr-to" value="original" ${R.to !== "folder" ? "checked" : ""}> Back to where it was</label>
        <label class="check"><input type="radio" name="vr-to" value="folder" ${R.to === "folder" ? "checked" : ""}> To a folder:</label>
        <input id="vrFolder" type="text" value="${esc(def)}" spellcheck="false" ${R.to === "folder" ? "" : "disabled"}>
      </div>
      <div class="vm-restore-acts"><button class="btn" id="vrUnmount">Unmount</button>
        <button class="btn primary" id="vrGo" ${n ? "" : "disabled"}>${n ? `Restore ${plural(n, "item")}` : "Select files or folders"}</button></div></div>`;
    $$('input[name="vr-to"]', foot).forEach((r) => (r.onchange = () => { R.to = r.value; R.folder = $("#vrFolder").value; drawFoot(); }));
    $("#vrFolder").oninput = (e) => (R.folder = e.target.value);
    $("#vrUnmount").onclick = async () => {
      try { await api("POST", `/api/servers/${V.sid}/veeam/unmount`); V.data = await api("GET", `/api/servers/${V.sid}/veeam`); V.restore = null; vRender(); toast("Restore point unmounted"); }
      catch (err) { toast(err.message, "bad"); }
    };
    $("#vrGo").onclick = async () => {
      const folder = (R.folder || def).replace(/\/+$/, "");
      if (R.to === "folder" && !folder.startsWith("/")) { toast("The folder must be a full path, starting with /", "bad"); return; }
      const items = [...R.sel].map((p) => ({ path: p, target: R.to === "folder" ? `${folder}/${vBase(p)}` : vOriginal(p) }));
      if (items.some((x) => x.target === "/")) { toast("Choose files or folders inside the backup, not its top folder.", "bad"); return; }
      const list = items.slice(0, 6).map((x) => x.target).join(", ") + (items.length > 6 ? ` and ${items.length - 6} more` : "");
      const where = R.to === "folder" ? `into ${folder}` : "back to their original place";
      if (!(await confirmBox(`Restore ${plural(items.length, "item")}?`, `Copies ${where}: ${list}. Files that already exist there are kept, renamed with a ~1~ ending; nothing is deleted.`, "Restore"))) return;
      try { const j = await api("POST", `/api/servers/${V.sid}/veeam/restore`, { items }); S.jobs.set(j.id, j); R.sel.clear(); openJob(j.id); }
      catch (err) { toast(err.message, "bad"); }
    };
  };
  drawFoot();
  try {
    const r = await api("GET", `/api/servers/${V.sid}/veeam/browse?path=${encodeURIComponent(path)}`);
    const list = $("#vmList");
    if (!list) return;
    const full = (name) => (path.replace(/\/$/, "") + "/" + name);
    list.innerHTML = r.items.length ? `<div class="pkg-scroll vm-files"><table class="pkg-table ctable vm-table"><thead><tr><th class="cb"></th><th>Name</th><th>Size</th><th>Changed</th></tr></thead><tbody>
      ${r.items.map((it) => `<tr><td class="cb">${parts.length ? `<input type="checkbox" value="${esc(full(it.name))}" ${R.sel.has(full(it.name)) ? "checked" : ""} aria-label="Select ${esc(it.name)}">` : ""}</td>
        <td class="name">${it.dir ? `<button class="vm-dir" data-dir="${esc(full(it.name))}">${esc(it.name)}/</button>` : esc(it.name)}</td>
        <td>${it.dir ? "" : fmtBytes(it.size)}</td><td>${it.mtime ? fmtTime(it.mtime) : ""}</td></tr>`).join("")}
      </tbody></table></div>${parts.length ? `<p class="hint vm-hint">Restores to <span class="mono">${esc(r.original)}</span> when you choose "Back to where it was".</p>`
        : `<p class="hint vm-hint">Veeam puts each backed-up volume or file set in its own top folder. Open one to choose files.</p>`}`
      : `<p class="muted">This folder is empty.</p>`;
    $$("[data-dir]", list).forEach((b) => (b.onclick = () => vBrowse(b.dataset.dir)));
    $$('input[type="checkbox"]', list).forEach((c) => (c.onchange = () => { c.checked ? R.sel.add(c.value) : R.sel.delete(c.value); drawFoot(); }));
  } catch (err) {
    if (/Nothing is mounted/.test(err.message)) {     // unmounted meanwhile (after 2 idle hours, say)
      V.data = await api("POST", `/api/servers/${V.sid}/veeam/refresh`); V.restore = null; vRender(); return;
    }
    const l = $("#vmList"); if (l) l.innerHTML = `<p class="error-text">${esc(err.message)}</p>`;
  }
}

/* agent */
function vAgent() {
  const body = $("#vmBody"), snap = V.data.snapshot, pub = V.data.server.veeam, s = V.data.server;
  const lic = Object.entries(snap.license || {});
  body.innerHTML = `
    <div class="detail-meta"><span>Version <b>${esc(snap.version || "?")}</b></span><span>Service <b>${esc(snap.service || "?")}</b></span>
      <span>Mode <b>${esc((snap.mode || "").replace(/^Mode:\s*/i, "") || "?")}</b></span></div>
    ${pub.update ? `<div class="dk-clean"><div><b>Veeam Agent ${esc(pub.update.to)} is available</b><span class="muted">Installed: ${esc(pub.update.from)}. Packages: ${esc(pub.update.packages.join(", "))}.</span></div>
      <button class="btn small primary" id="vaUpd" ${s.busy ? "disabled" : ""}>Update Veeam Agent</button></div>`
      : `<div class="notice ok">Veeam Agent is up to date${snap.aptrepo ? "" : " as far as apt knows"}.</div>`}
    ${snap.aptrepo ? "" : `<div class="notice warn">Veeam's package repository (repository.veeam.com) isn't set up on this server, so apt can't see newer Veeam Agent versions. Install the <span class="mono">veeam-release</span> package from Veeam's download page to add it.</div>`}
    ${(snap.packages || []).length ? `<div><div class="section-title">Packages</div><table class="pkg-table"><thead><tr><th>Package</th><th>Installed</th><th>Available</th></tr></thead><tbody>
      ${snap.packages.map((p) => `<tr><td class="name">${esc(p.name)}</td><td class="mono">${esc(p.installed)}</td><td class="mono">${esc(p.candidate)}</td></tr>`).join("")}</tbody></table></div>` : ""}
    ${lic.length ? `<div><div class="section-title">License</div><div class="detail-meta">${lic.map(([k, v]) => `<span>${esc(k[0].toUpperCase() + k.slice(1))} <b>${esc(v)}</b></span>`).join("")}</div></div>` : ""}
    <div><div class="section-title">Troubleshooting</div><p class="muted" style="margin:0 0 10px">If something here looks wrong, copy what Veeam Agent reported and include it when you ask for help.</p>
      <button class="btn small" id="vaRaw">${ICON.copy}Copy Veeam Agent output</button></div>`;
  $("#vaUpd")?.addEventListener("click", () => vUpdateAgent(s));
  $("#vaRaw").onclick = async () => {
    const res = await fetch(`/api/servers/${V.sid}/veeam/raw`, { credentials: "same-origin" });
    copyText(await res.text());
  };
}

/* ---------- Backups dashboard ---------- */
const VB = { days: 30 };
let vbTimer = null;
document.addEventListener("pd:server", () => {
  if (view() !== "backups" || $(".sheet") || $(".modal")) return;
  clearTimeout(vbTimer); vbTimer = setTimeout(() => renderBackups(true), 1500);
});

async function renderBackups(quiet) {
  const main = $("#main");
  if (!quiet) main.innerHTML = `<div class="page-head"><div><h1>Backups</h1><p class="muted">Loading…</p></div></div>`;
  let o;
  try { o = await api("GET", `/api/veeam/overview?days=${VB.days}`); }
  catch (err) { main.innerHTML = `<div class="empty"><p class="error-text">${esc(err.message)}</p></div>`; return; }
  if (view() !== "backups") return;
  const servers = o.servers;
  const head = `<div class="page-head"><div><h1>Backups</h1><p class="muted">${servers.length ? `Veeam Agent on ${plural(servers.length, "machine")}.` : ""}</p></div>
    <div class="fleet-actions"><select id="vbDays" aria-label="Period" style="width:150px">
      ${[7, 30, 90].map((d) => `<option value="${d}" ${VB.days === d ? "selected" : ""}>Last ${d} days</option>`).join("")}</select></div></div>`;
  if (!servers.length) {
    main.innerHTML = head + `<div class="rack"><div class="empty"><h2>No Veeam Agent found yet</h2>
      <p class="muted">Install Veeam Agent for Linux on a machine and run its setup command again (open the server, <b>Setup command</b>). After the next check, its backups show up here.</p></div></div>`;
    $("#vbDays").onchange = (e) => { VB.days = +e.target.value; renderBackups(); };
    return;
  }
  const now = o.now, day = 86400;
  const all = servers.flatMap((s) => s.sessions.map((x) => ({ ...x, server: s.name, server_id: s.id })));
  const recent = all.slice().sort((a, b) => (b.started_at || 0) - (a.started_at || 0));
  const last24 = all.filter((x) => VLED[x.state] && (x.finished_at || x.started_at) > now - day);
  const count = (st) => last24.filter((x) => x.state === st).length;
  const jobs = servers.flatMap((s) => s.veeam.jobs.map((j) => ({ ...j, server: s.name, server_id: s.id })));
  const attention = jobs.filter((j) => { const st = vJobState(j).led; return st === "bad" || st === "warn"; });
  const oldest = jobs.filter((j) => j.scheduled).sort((a, b) => (a.last_success || 0) - (b.last_success || 0))[0];
  const updates = servers.filter((s) => s.veeam.update);
  const tile = (title, big, small, led) => `<div class="vb-tile"><span class="vb-t">${led ? `<span class="led ${led}"></span>` : ""}${esc(title)}</span><b>${big}</b><span class="muted">${esc(small)}</span></div>`;
  const failed = count("Failed") + count("Stopped");
  main.innerHTML = head + `
    <div class="vb-tiles">
      ${tile("Last 24 hours", `${count("Success")} <small>good</small>`, `${count("Warning")} with warnings, ${failed} failed`, failed ? "bad" : count("Warning") ? "warn" : last24.length ? "ok" : "")}
      ${tile("Needs attention", attention.length ? plural(attention.length, "job") : "Nothing", attention.length ? attention.slice(0, 3).map((j) => `${j.server}: ${j.name}`).join(", ") + (attention.length > 3 ? "…" : "") : "All jobs look fine", attention.length ? "bad" : "ok")}
      ${tile("Oldest good backup", esc(oldest ? (oldest.last_success ? ago(oldest.last_success).replace(" ago", "") : "None yet") : "—"), oldest ? `${oldest.server}: ${oldest.name}` : "No scheduled jobs", "")}
      ${tile("Veeam Agent", updates.length ? plural(updates.length, "update") : "Up to date", updates.length ? updates.map((s) => `${s.name}: ${s.veeam.update.to}`).join(", ") : [...new Set(servers.map((s) => s.veeam.version).filter(Boolean))].join(", "), updates.length ? "warn" : "")}
    </div>
    <div class="vb-legend muted"><span><i class="vb-c ok"></i>Good</span><span><i class="vb-c warn"></i>Warnings</span><span><i class="vb-c bad"></i>Failed</span><span><i class="vb-c"></i>No backup that day</span></div>
    ${servers.map((s) => vbServer(s, now)).join("")}
    <section class="card vb-recent"><header><h2>Recent backups</h2></header>
      ${all.length ? `<div class="list">${recent.slice(0, VB.all ? 200 : 12).map((x, i) => `
        <div class="hist vb-row" data-i="${i}" tabindex="0"><span class="led ${vLed(x.state)}"></span><span><b>${esc(x.server)}</b></span>
          <span>${esc(x.job_name)} <span class="muted">${esc(x.state.toLowerCase())}${vDur(x) ? `, ${esc(vDur(x))}` : ""}</span></span>
          <span class="kind">Veeam</span><span class="when" title="${x.started_at ? fmtTime(x.started_at) : ""}">${ago(x.started_at)}</span></div>`).join("")}</div>
        ${recent.length > 12 && !VB.all ? `<button class="btn small ghost vb-more" id="vbAll">Show all ${recent.length}</button>` : ""}`
        : `<p class="muted">No backups in this period.</p>`}</section>`;
  $("#vbDays").onchange = (e) => { VB.days = +e.target.value; renderBackups(); };
  $("#vbAll")?.addEventListener("click", () => { VB.all = true; renderBackups(); });
  $$(".vb-row").forEach((el) => {
    const x = recent[+el.dataset.i];
    const open = () => vLog(x.server_id, x.sid, x);
    el.onclick = open; el.onkeydown = (e) => { if (e.key === "Enter") open(); };
  });
  $$("[data-vbmanage]").forEach((b) => (b.onclick = () => openVeeam(+b.dataset.vbmanage)));
  $$("[data-vbcell]").forEach((c) => (c.onclick = () => {
    const [sid, sessionId] = c.dataset.vbcell.split("|");
    const s = servers.find((x) => x.id === +sid);
    const ses = s.sessions.find((x) => x.sid === sessionId);
    if (ses) vLog(+sid, sessionId, ses);
  }));
}

function vbServer(s, now) {
  const v = s.veeam, days = VB.days;
  const start = new Date(); start.setHours(0, 0, 0, 0);
  const t0 = start.getTime() / 1000 - (days - 1) * 86400;
  const worst = (list) => list.some((x) => x.state === "Failed" || x.state === "Stopped") ? "bad" : list.some((x) => x.state === "Warning") ? "warn" : list.some((x) => x.state === "Success") ? "ok" : list.length ? "busy" : "";
  const fmtDay = (t) => new Date(t * 1000).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
  const rows = v.jobs.map((j) => {
    const ses = s.sessions.filter((x) => x.job_name === j.name);
    const cells = [];
    for (let i = 0; i < days; i++) {
      const a = t0 + i * 86400, b = a + 86400;
      const inDay = ses.filter((x) => (x.started_at || 0) >= a && (x.started_at || 0) < b);
      const w = worst(inDay);
      const tip = `${fmtDay(a)}: ${inDay.length ? inDay.map((x) => `${x.state}${x.started_at ? " at " + new Date(x.started_at * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : ""}`).join(", ") : "no backup"}`;
      const worstSes = inDay.find((x) => vLed(x.state) === w) || inDay[0];
      cells.push(`<span class="vb-c ${w}" title="${esc(tip)}" ${worstSes ? `data-vbcell="${s.id}|${esc(worstSes.sid)}" role="button" tabindex="-1"` : ""}></span>`);
    }
    const st = vJobState(j);
    return `<div class="vb-job"><div class="vb-name"><b>${esc(j.name)}</b><span class="muted">${esc(j.schedule)}</span></div>
      <div class="vb-strip" style="--n:${days}" aria-label="${esc(j.name)}: one square per day, oldest first">${cells.join("")}</div>
      <div class="vb-last"><span class="vm-st"><span class="led ${st.led}"></span>${esc(st.text)}</span></div></div>`;
  }).join("");
  return `<section class="vb-server"><div class="group-head"><div class="vb-sh"><h2>${esc(s.name)}</h2><span class="muted">Veeam Agent ${esc(v.version || "")}${v.update ? ` <span class="tag reb">update ${esc(v.update.to)}</span>` : ""}</span></div>
      <button class="btn small" data-vbmanage="${s.id}">Manage…</button></div>
    <div class="rack vb-rack">${rows || `<div class="group-empty" style="border:0">No backup jobs on this machine.</div>`}</div></section>`;
}
