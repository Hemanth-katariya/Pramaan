"use strict";
// Pramaan reviewer workbench. Vanilla JS, no build step.
const HP = new URLSearchParams(location.hash.slice(1));
const S = { user: HP.get("user") || localStorage.getItem("pramaan.user") || "analyst_1", meta: null, cases: [], caseId: null,
  caseInfo: null, version: null, res: null, tab: HP.get("tab") || "overview", fieldFilter: { q: "", group: "", status: "" } };
const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  const headers = { "X-User": S.user, ...(opts.headers || {}) };
  if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.json); }
  const r = await fetch(path, { ...opts, headers });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch (_) { /* not json */ }
    throw new Error(msg);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r;
}
function toast(msg, err = false) {
  const t = $("#toast"); t.textContent = msg; t.className = "toast" + (err ? " err" : "");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), err ? 6000 : 3000);
}
const role = () => S.meta?.user?.role;
const can = (...roles) => roles.includes(role());
const authed = (url) => url + (url.includes("?") ? "&" : "?") + "user=" + encodeURIComponent(S.user);

const STATUS_CLASS = { VERIFIED: "ok", CORRECTED: "ok", RESOLVED: "ok", INPUT: "ok", PASS: "ok", OK: "ok", APPROVED: "ok",
  COMPLETE: "ok", ACKNOWLEDGED: "ok", REVIEWED: "ok",
  CONFLICT: "bad", MISSING: "bad", FAIL: "bad", ERROR: "bad", BLOCKED: "bad", critical: "bad", OPEN: "warn",
  LOW_CONFIDENCE: "warn", CONDITIONAL: "warn", MANUAL_REVIEW: "warn", FLAGGED: "warn", DRAFT: "warn", high: "warn",
  CHANGES_REQUESTED: "bad", IN_REVIEW: "warn", NOT_APPLICABLE: "", PENDING_REVIEW: "" };
const chip = (s, label) => `<span class="chip ${STATUS_CLASS[s] ?? ""}">${esc(label ?? s)}</span>`;

// ------------------------------------------------------------------ boot
async function boot() {
  await loadMeta();
  const us = $("#userSel");
  us.innerHTML = Object.entries(S.meta.users).map(([id, u]) => `<option value="${id}">${esc(u.name)} (${id})</option>`).join("");
  us.value = S.user;
  us.onchange = async () => { S.user = us.value; localStorage.setItem("pramaan.user", S.user); await loadMeta(); await loadVersion(); };
  $("#caseSel").onchange = async (e) => { S.caseId = e.target.value; await loadCase(); };
  $("#verSel").onchange = async (e) => { S.version = +e.target.value; await loadVersion(); };
  $("#runBtn").onclick = regenerate;
  $("#newCaseBtn").onclick = newCaseForm;
  $("#drawerClose").onclick = closeDrawer;
  $("#modal").onclick = (e) => { if (e.target.id === "modal") closeModal(); };
  document.querySelectorAll("#tabs a").forEach((a) => a.onclick = () => { S.tab = a.dataset.tab; history.replaceState(null, "", "#tab=" + S.tab); renderTabs(); render(); });
  renderTabs();
  await loadCases();
  if (HP.get("field")) openField(HP.get("field"));
}
async function loadMeta() {
  S.meta = await api("/api/meta");
  $("#roleChip").textContent = `${S.meta.user.role} · ${S.meta.user.clearance}`;
  const l = S.meta.llm;
  $("#llmChip").innerHTML = l.provider === "bedrock" ? `Claude on Bedrock · $${l.spent_usd}/${l.budget_usd}` : "AI off: deterministic mode";
  $("#llmChip").className = "chip " + (l.provider === "bedrock" ? "ok" : "");
  $("#runBtn").disabled = !can("maker", "checker");
  $("#newCaseBtn").disabled = !can("maker");
}
async function loadCases() {
  S.cases = await api("/api/cases");
  const sel = $("#caseSel");
  sel.innerHTML = S.cases.map((c) => `<option value="${esc(c.case_id)}">${esc(c.case_id)} · ${esc(c.name)}</option>`).join("");
  if (!S.cases.length) { S.caseId = null; render(); return; }
  S.caseId = S.caseId && S.cases.some((c) => c.case_id === S.caseId) ? S.caseId : S.cases[S.cases.length - 1].case_id;
  sel.value = S.caseId;
  await loadCase();
}
async function loadCase(keepVersion = false) {
  S.caseInfo = await api(`/api/cases/${S.caseId}`);
  const vs = S.caseInfo.versions;
  $("#verSel").innerHTML = vs.map((v) => `<option value="${v.version}">v${v.version} · ${esc(v.status)} · ${esc(v.created_at.slice(0, 16).replace("T", " "))}</option>`).join("");
  if (!keepVersion || !vs.some((v) => v.version === S.version)) S.version = vs.length ? vs[vs.length - 1].version : null;
  $("#verSel").value = S.version ?? "";
  await loadVersion();
}
async function loadVersion() {
  S.res = S.version ? await api(`/api/cases/${S.caseId}/versions/${S.version}`) : null;
  const v = S.caseInfo?.versions.find((x) => x.version === S.version);
  $("#verStatus").outerHTML = `<span id="verStatus">${v ? chip(v.status) : ""}</span>`;
  const open = S.res ? S.res.exceptions.filter((x) => x.status === "OPEN").length : 0;
  $("#excCount").textContent = open || "";
  render();
}
function renderTabs() { document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("active", a.dataset.tab === S.tab)); }

function render() {
  const m = $("#main");
  if (!S.caseId) { m.innerHTML = `<div class="empty"><h1>No cases yet</h1><p>Create a case, or run <code>python -m pramaan.cli demo</code> for the synthetic walkthrough.</p></div>`; return; }
  if (!S.res && S.tab !== "documents") {
    m.innerHTML = `<div class="empty"><h1>${esc(S.caseInfo.name)}</h1><p>No version generated yet. Upload documents, then press <b>Regenerate</b>.</p></div>`;
    return;
  }
  const fn = { overview, documents, fields, exceptions, calcs, compliance, note, outputs, audit }[S.tab];
  try { fn(m); } catch (e) { m.innerHTML = `<div class="banner bad">${esc(e.message)}</div>`; console.error(e); }
}

// ------------------------------------------------------------------ overview
async function overview(m) {
  const r = S.res, st = r.stats, c = r.policy.conclusion;
  const masked = r.masked_for ? `<div class="banner warn">Some values are masked for your clearance (${esc(S.meta.user.clearance)}): internal exposure data and dependent results.</div>` : "";
  m.innerHTML = `<h1>${esc(r.case.name)}</h1>
    <p class="muted">Version v${r.version} · generated ${esc(r.generated_at.replace("T", " ").slice(0, 19))} by ${esc(r.generated_by)} ·
      as-of ${esc(r.case.as_of || "n/a")} · ${esc(r.llm.provider === "bedrock" ? "Claude on Bedrock" : "deterministic mode")} · ${r.timings.total_seconds}s</p>
    ${masked}
    <div class="banner ${c.state === "COMPLETE" ? "ok" : "bad"}"><b>Policy conclusion: ${esc(c.state)}</b>. ${esc(c.text)}</div>
    <div class="tiles">
      ${tile(st.verified + "/" + st.field_instances, "fields verified from source")}
      ${tile(st.traced_pct + "%", "values traced to file + page + quote")}
      ${tile(st.conflicts_open, "open conflicts")}
      ${tile(st.missing_critical, "missing critical fields")}
      ${tile(st.metric_results, "calculation results")}
      ${tile(st.excel_formula_cells, "live Excel formulas")}
      ${tile(st.exceptions_open, "open exceptions")}
      ${tile(r.policy.counts.PASS + " / " + r.policy.rules.length, "policy rules passing")}
    </div>
    <h2>Evaluation scorecard (UC2 criteria)</h2><div id="score" class="panel muted">Loading…</div>
    <details class="panel"><summary>Productivity method</summary><div id="prod" class="muted small">Loading…</div></details>
    <h2>Changes from previous version</h2>
    ${r.diff_from_parent?.length ? table(["Item", "Before", "After"], r.diff_from_parent.map((d) =>
      [esc(d.label || d.id), esc(d.before ?? ""), esc(d.after ?? "")])) : `<p class="muted">${r.parent ? "No value changes." : "First version."}</p>`}
    <h2>Pipeline timings</h2>
    <p class="muted small">${Object.entries(r.timings).map(([k, v]) => `${esc(k)} ${v}s`).join(" · ")}</p>`;
  try {
    const s = await api(`/api/cases/${S.caseId}/scorecard?v=${S.version}`);
    $("#score").outerHTML = table(["Criterion", "Weight", "Target", "Result", "Detail"], s.criteria.map((x) => [
      esc(x.area), x.weight + "%", esc(x.target),
      x.score == null ? chip("", "n/a") : chip(x.met ? "PASS" : "FAIL", (typeof x.score === "number" ? x.score + "%" : x.score) + (x.estimated ? " est." : "")),
      esc(x.detail) + (x.misses?.length ? `<div class="small muted">Misses: ${x.misses.map((y) => `${esc(y.id)} expected ${esc(y.expected)} got ${esc(y.actual)} (${esc(y.status)})`).join("; ")}</div>` : "")]));
    if (s.productivity) {
      const p = s.productivity;
      $("#prod").innerHTML = `<p class="muted small">Manual baseline: <b>${p.baseline_minutes} min</b> (${esc(p.baseline_basis)}).
        Assisted: <b>${p.assisted_minutes} min</b> = machine ${p.machine_minutes} min + reviewer ${p.reviewer_minutes} min (${esc(p.reviewer_basis)}).</p>` +
        table(["Manual task (model)", "Units", "Min / unit", "Minutes"], p.tasks.map((t) => [esc(t.task), t.units, t.minutes_per_unit, t.minutes]));
    }
  } catch (e) { $("#score").textContent = e.message; }
}
const tile = (v, l) => `<div class="tile"><div class="v">${esc(v)}</div><div class="l">${esc(l)}</div></div>`;
function table(head, rows, opts = {}) {
  return `<div class="tablewrap" ${opts.max === false ? 'style="max-height:none"' : ""}><table><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

// ------------------------------------------------------------------ documents
function documents(m) {
  const docs = S.caseInfo.documents;
  m.innerHTML = `<h1>Documents</h1><p class="muted">Source hierarchy (UC2): RHP → exchange filings / issuer ads / lead-manager material → anchor filing → policy / CME → rating rationale / public snapshot. Previous notes are style reference only.</p>
    ${table(["ID", "File", "Type", "Rank", "Confidentiality", "Pages", "Retrieved", "OCR", ""], docs.map((d) => {
      const res = S.res?.documents.find((x) => x.doc_id === d.doc_id);
      return [esc(d.doc_id), esc(d.file_name), esc(d.doc_type), res?.rank ?? "", chip(d.confidentiality === "PUBLIC" ? "OK" : "DRAFT", d.confidentiality),
        d.page_count, esc(d.retrieved_at || "") + (res?.stale ? " " + chip("FAIL", "STALE") : ""),
        d.ocr_pages.length ? chip(res?.ocr_pending?.length ? "OPEN" : "OK", (res?.ocr_pending?.length ? "pending p." : "done p.") + d.ocr_pages.join(",")) : "",
        d.visible ? `<a class="link" onclick="openDoc('${d.doc_id}',1)">view</a>` : chip("", "restricted")];
    }))}
    <h2>Add a document</h2>
    <div class="panel">${can("maker") ? `<form id="up" class="form" style="grid-template-columns:repeat(3,1fr)">
      <label>File <input type="file" name="file" required></label>
      <label>Document type <select name="doc_type">${S.meta.doc_types.map((t) => `<option>${t}</option>`).join("")}</select></label>
      <label>Confidentiality <select name="confidentiality">${S.meta.confidentiality_levels.map((t) => `<option>${t}</option>`).join("")}</select></label>
      <label>Version / filing date <input name="version_date" placeholder="2026-10-08"></label>
      <label>Source owner <input name="source_owner" placeholder="Issuer / NSE / Policy team"></label>
      <label>Retrieved at (snapshots) <input name="retrieved_at" placeholder="2026-10-14T19:30:00+05:30"></label>
      <label style="grid-column:span 2">Source URL <input name="source_url"></label>
      <div style="align-self:end"><button class="primary">Upload &amp; ingest</button></div></form>`
      : `<p class="muted">Only a maker can add documents.</p>`}</div>`;
  const f = $("#up");
  if (f) f.onsubmit = async (e) => {
    e.preventDefault();
    try {
      const d = await api(`/api/cases/${S.caseId}/documents`, { method: "POST", body: new FormData(f) });
      toast(`Ingested ${d.doc_id}: ${d.page_count} page(s)${d.ocr_pages?.length ? ", OCR needed on " + d.ocr_pages.join(",") : ""}. Regenerate to use it.`);
      await loadCase(true);
    } catch (err) { toast(err.message, true); }
  };
}

// ------------------------------------------------------------------ fields
function fields(m) {
  const f = S.fieldFilter, L = Object.values(S.res.ledger);
  const groups = [...new Set(L.map((e) => e.group))], statuses = [...new Set(L.map((e) => e.status))];
  const rows = L.filter((e) => (!f.group || e.group === f.group) && (!f.status || e.status === f.status) &&
    (!f.q || (e.label + " " + e.id + " " + e.display).toLowerCase().includes(f.q.toLowerCase())));
  m.innerHTML = `<h1>Fields &amp; evidence</h1>
    <p class="muted">Each value is located on the page by a locator and then verified and parsed by code. Click a row to see the highlighted page.</p>
    <div class="filters"><input id="fq" placeholder="Search…" value="${esc(f.q)}">
      <select id="fg"><option value="">All groups</option>${groups.map((g) => `<option ${g === f.group ? "selected" : ""}>${esc(g)}</option>`).join("")}</select>
      <select id="fs"><option value="">All statuses</option>${statuses.map((g) => `<option ${g === f.status ? "selected" : ""}>${esc(g)}</option>`).join("")}</select>
      <span class="muted small">${rows.length} of ${L.length}</span></div>
    <div class="tablewrap"><table><thead><tr><th>Field</th><th>Period</th><th class="num">Value</th><th>Status</th><th class="num">Conf.</th><th>Source</th><th>Method</th></tr></thead><tbody>
    ${rows.map((e) => `<tr class="click" data-id="${esc(e.id)}"><td>${esc(e.label)}${e.criticality === "critical" ? ' <span class="muted small">●</span>' : ""}</td>
      <td>${esc(e.period || "")}</td><td class="${e.kind === "number" ? "num" : "txt"}" title="${esc(e.display)}">${esc(e.display)}</td><td>${chip(e.status)}</td>
      <td class="num">${e.confidence != null ? Math.round(e.confidence * 100) + "%" : ""}</td>
      <td class="small">${e.source ? esc(e.source.file_name) + (e.source.page ? " p." + e.source.page : "") : ""}${e.corroborations?.length ? ` <span class="muted">+${e.corroborations.length}</span>` : ""}</td>
      <td class="small muted">${esc(e.source?.method || "")}</td></tr>`).join("")}</tbody></table></div>`;
  $("#fq").oninput = (e) => { f.q = e.target.value; const p = e.target.selectionStart; fields(m); const n = $("#fq"); n.focus(); n.setSelectionRange(p, p); };
  $("#fg").onchange = (e) => { f.group = e.target.value; fields(m); };
  $("#fs").onchange = (e) => { f.status = e.target.value; fields(m); };
  m.querySelectorAll("tr.click").forEach((tr) => tr.onclick = () => openField(tr.dataset.id));
}

function evidenceImg(src) {
  if (!src?.doc_id || !src.page) return `<p class="muted">No page evidence (${esc(src?.file_name || "n/a")}).</p>`;
  const q = new URLSearchParams({ quote: src.quote || "", token: src.value_as_written || "" });
  return `<img class="pageimg" src="${authed(`/api/documents/${src.doc_id}/pages/${src.page}.png?${q}`)}" alt="page ${src.page}"
     onerror="this.outerHTML='<p class=muted>Page image not available at your clearance.</p>'">`;
}
function openField(id) {
  const e = S.res.ledger[id];
  if (!e) { toast("Field not in this version: " + id, true); return; }
  const s = e.source || {};
  const others = (e.candidates || []).filter((c) => c.doc_id !== s.doc_id || String(c.page) !== String(s.page));
  const conflict = e.status === "CONFLICT";
  openDrawer(e.label + (e.period ? " · " + e.period : ""), `
    <div class="kv">
      <div>Value</div><div><b>${esc(e.display)}</b> ${chip(e.status)}</div>
      <div>Confidence</div><div>${e.confidence != null ? Math.round(e.confidence * 100) + "%" : "n/a"} ${e.criticality === "critical" ? chip("", "critical") : ""}</div>
      <div>Source</div><div>${esc(s.file_name || "")} ${s.page ? "p." + s.page : ""} ${s.section ? "· " + esc(s.section) : ""} ${s.doc_type ? chip("", s.doc_type) : ""}</div>
      <div>As written</div><div>${esc(s.value_as_written || "")} <span class="muted">${esc(s.unit_as_written || "")}</span></div>
      <div>Method</div><div>${esc(s.method || "")}${s.retrieved_at ? " · retrieved " + esc(s.retrieved_at) : ""}${s.stale ? " " + chip("FAIL", "STALE") : ""}</div>
      <div>Field id</div><div class="hash">${esc(e.id)}</div>
    </div>
    ${s.quote ? `<h3>Verbatim quote</h3><div class="quote">${esc(s.quote)}</div>` : ""}
    ${e.notes?.length ? `<h3>Notes</h3><ul>${e.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
    ${e.decision ? `<div class="banner ok small"><b>${esc(e.decision.kind)}</b> by ${esc(e.decision.user)} · ${esc(e.decision.ts)}<br>${esc(e.decision.rationale)}<br>Original: ${esc(e.decision.original_value ?? "")} (${esc(e.decision.original_status)})</div>` : ""}
    ${conflict || (e.groups?.length > 1) ? `<h3>Competing sources</h3>${(e.candidates || []).map((c) => `<div class="cand"><div class="row">
        <div><b>${esc(c.value_as_written)}</b> <span class="muted small">${esc(c.file_name)} p.${c.page} · ${esc(c.doc_type)} (rank ${c.rank})${c.stale ? " · STALE" : ""}</span></div>
        <div><a class="link" onclick='showCand(${JSON.stringify(JSON.stringify(c))})'>view</a>
        ${can("maker", "checker") ? ` · <a class="link" onclick="resolveConflict('${esc(e.id)}','${esc(c.doc_id)}')">use this</a>` : ""}</div></div>
        <div class="small quote">${esc(c.quote)}</div></div>`).join("")}` : ""}
    <div class="actions">
      ${can("maker", "checker") ? `<button onclick="correctField('${esc(e.id)}')">Correct value</button><button onclick="markNA('${esc(e.id)}')">Mark not applicable</button>` : ""}
      ${can("maker", "checker", "policy") ? `<button onclick="addComment('${esc(e.id)}')">Comment</button>` : ""}
    </div>
    <div id="evi">${evidenceImg(s)}</div>
    ${others.length && !conflict ? `<h3>Corroborating / other occurrences</h3>${others.map((c) => `<div class="cand"><div class="row"><span>${esc(c.value_as_written)} <span class="muted small">${esc(c.file_name)} p.${c.page}</span></span>
      <a class="link" onclick='showCand(${JSON.stringify(JSON.stringify(c))})'>view</a></div></div>`).join("")}` : ""}`);
  document.querySelectorAll("tr.click").forEach((tr) => tr.classList.toggle("sel", tr.dataset.id === id));
}
window.showCand = (j) => { $("#evi").innerHTML = evidenceImg(JSON.parse(j)); $("#evi").scrollIntoView({ behavior: "smooth" }); };
window.openDoc = (docId, page) => {
  const d = S.caseInfo.documents.find((x) => x.doc_id === docId);
  const nav = (p) => `<button class="small" ${p < 1 || p > d.page_count ? "disabled" : ""} onclick="openDoc('${docId}',${p})">${p < page ? "‹ prev" : "next ›"}</button>`;
  openDrawer(`${d.file_name} · page ${page}/${d.page_count}`, `<div class="actions">${nav(page - 1)}${nav(page + 1)}
     <a class="link" href="${authed(`/api/documents/${docId}/file`)}" target="_blank">open original</a></div>${evidenceImg({ doc_id: docId, page })}`);
};

// decisions
function ask(title, bodyHtml, onOk) {
  $("#modalBody").innerHTML = `<h3>${esc(title)}</h3><form class="form" id="mf">${bodyHtml}
    <label>Rationale (recorded in the audit trail) <textarea name="rationale" required minlength="5"></textarea></label>
    <div class="actions"><button class="primary">Save</button><button type="button" onclick="closeModal()">Cancel</button></div></form>`;
  $("#modal").classList.remove("hidden");
  $("#mf").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    try { await onOk(fd); closeModal(); } catch (err) { toast(err.message, true); }
  };
}
window.closeModal = () => $("#modal").classList.add("hidden");
async function decide(kind, target, payload, rationale) {
  const r = await api(`/api/cases/${S.caseId}/decisions`, { method: "POST", json: { kind, target, payload, rationale } });
  toast(r.note || "Recorded");
}
const UNIT_HINT = { inr: "in rupees (e.g. 40000000000 for ₹4,000 crore)", inr_per_share: "rupees per share", shares: "number of shares",
  pct: "as a fraction (0.2516 for 25.16%)", count: "count", ratio: "ratio", none: "" };
window.correctField = (id) => {
  const e = S.res.ledger[id];
  ask(`Correct: ${e.label}${e.period ? " · " + e.period : ""}`, `<p class="muted small">Current: ${esc(e.display)}. The source value is kept; your correction is an overlay.</p>
    <label>Corrected value <input name="value" required> <span class="muted small">${esc(UNIT_HINT[e.unit] || "")}</span></label>
    <label>Source of the correction (file / page, optional) <input name="quote"></label>`,
    (fd) => decide("FIELD_CORRECTION", id, { value: fd.value, quote: fd.quote || undefined }, fd.rationale));
};
window.markNA = (id) => ask(`Mark not applicable: ${S.res.ledger[id].label}`, "", (fd) => decide("MARK_NA", id, {}, fd.rationale));
window.resolveConflict = (id, docId) => {
  const c = S.res.ledger[id].candidates.find((x) => x.doc_id === docId);
  ask(`Resolve conflict: ${S.res.ledger[id].label}`, `<p>Use <b>${esc(c.value_as_written)}</b> from ${esc(c.file_name)} p.${c.page} (${esc(c.doc_type)}).</p>`,
    (fd) => decide("CONFLICT_RESOLUTION", id, { doc_id: docId }, fd.rationale));
};
window.addComment = (target) => ask(`Comment on ${target}`, `<p class="muted small">Comments are attached to version v${S.version}.</p>`, async (fd) => {
  await api(`/api/cases/${S.caseId}/comments`, { method: "POST", json: { target, text: fd.rationale, version: S.version } }); toast("Comment added");
});
window.ackException = (id) => ask(`Acknowledge exception`, `<p class="hash">${esc(id)}</p>`, (fd) => decide("EXCEPTION_ACK", id, {}, fd.rationale));

// ------------------------------------------------------------------ exceptions
function exceptions(m) {
  const X = S.res.exceptions, open = X.filter((x) => x.status === "OPEN");
  m.innerHTML = `<h1>Exceptions queue</h1><p class="muted">${open.length} open of ${X.length}. Nothing is silently picked: a conflict, gap or uncertainty stays here until a reviewer decides it, and the decision is logged.</p>
    ${X.map((x) => `<div class="panel"><div style="display:flex;justify-content:space-between;gap:10px">
      <div>${chip(x.severity)} ${chip("", x.type)} ${chip(x.status)}</div><span class="hash">${esc(x.id)}</span></div>
      <p>${esc(x.message)}</p>
      ${x.options ? x.options.map((o) => `<div class="cand"><div class="row"><div><b>${esc(o.display)}</b> <span class="muted small">${esc(o.file_name)} p.${o.page} · ${esc(o.doc_type)} rank ${o.rank}${o.retrieved_at ? " · retrieved " + esc(o.retrieved_at) : ""}</span></div>
        <div><a class="link" onclick='showCandX(${JSON.stringify(JSON.stringify(o))})'>view</a>${x.status === "OPEN" && can("maker", "checker") ? ` · <a class="link" onclick="resolveConflict('${esc(x.field_id)}','${esc(o.doc_id)}')">use this</a>` : ""}</div></div></div>`).join("") : ""}
      ${x.resolution ? `<div class="small muted">${esc(x.resolution.kind)} by ${esc(x.resolution.user)} · ${esc(x.resolution.ts)} — ${esc(x.resolution.rationale)}</div>` : ""}
      <div class="actions">${x.field_id && S.res.ledger[x.field_id] ? `<button class="small" onclick="openField('${esc(x.field_id)}')">Open field</button>` : ""}
        ${x.status === "OPEN" && can("checker") && x.type !== "CONFLICT" ? `<button class="small" onclick="ackException('${esc(x.id)}')">Acknowledge</button>` : ""}
        ${x.type.startsWith("POLICY_UNAPPROVED") && can("policy", "checker") ? `<button class="small" onclick="approvePolicy()">Approve policy version</button>` : ""}
        ${x.type === "OCR_REQUIRED" ? `<button class="small" onclick="openDoc('${esc(x.subject)}',1)">View page</button>` : ""}</div></div>`).join("")}`;
}
window.openField = openField;
window.showCandX = (j) => { const c = JSON.parse(j); openDrawer(`${c.file_name} p.${c.page}`, `<div class="quote">${esc(c.quote)}</div><br>` + evidenceImg({ ...c, value_as_written: c.display })); };

// ------------------------------------------------------------------ calculations
function calcs(m) {
  const M = Object.values(S.res.metrics), groups = [...new Set(M.map((x) => x.group))];
  m.innerHTML = `<h1>Calculations</h1><p class="muted">Each formula is evaluated by the engine in Decimal and written to Excel as a live formula next to the engine value with a ✓ check. Click a result for its lineage.</p>
    ${groups.map((g) => `<h2>${esc(g)}</h2><div class="tablewrap" style="max-height:none"><table><thead><tr><th>Metric</th><th>Formula</th><th>Results</th></tr></thead><tbody>
    ${M.filter((x) => x.group === g).map((x) => `<tr><td><b>${esc(x.label)}</b><div class="hash">${esc(x.id)}</div>${x.note ? `<div class="small muted">${esc(x.note)}</div>` : ""}</td>
      <td class="formula">${esc(x.expr)}${x.check_against ? `<div class="small muted">checks against ${esc(x.check_against)}</div>` : ""}</td>
      <td>${x.results.map((r, i) => `<div><a class="link" onclick="lineage('${esc(x.id)}',${i})">${esc(r.key === "value" ? "" : r.key)}</a> <b>${esc(r.display)}</b>
        ${r.status !== "OK" ? chip(r.status, r.error_code || r.status) : ""}${r.check ? " " + chip(r.check.ok ? "OK" : "FAIL", r.check.ok ? "✓ matches reported" : "✗ differs from reported") : ""}</div>`).join("")}</td></tr>`).join("")}
    </tbody></table></div>`).join("")}`;
}
window.lineage = (mid, i) => {
  const x = S.res.metrics[mid], r = x.results[i];
  openDrawer(`${x.label} ${r.key === "value" ? "" : "· " + r.key}`, `<div class="kv"><div>Result</div><div><b>${esc(r.display)}</b> ${chip(r.status)}</div>
    <div>Formula</div><div class="formula">${esc(x.expr)}</div><div>Exact value</div><div class="hash">${esc(r.value ?? "")}</div>
    ${r.error ? `<div>Error</div><div>${esc(r.error_code)}: ${esc(r.error)}</div>` : ""}
    ${r.flags?.length ? `<div>Flags</div><div>${r.flags.map((f) => chip("FLAGGED", f)).join(" ")}</div>` : ""}
    ${r.check ? `<div>Check</div><div>${esc(JSON.stringify(r.check))}</div>` : ""}</div>
    <h3>Inputs</h3>${table(["Name", "Value", "Status", "Source"], (r.inputs || []).map((p) => [esc(p.name) + `<div class="hash">${esc(p.id)}</div>`, esc(p.display),
      chip(p.status), p.kind === "field" && S.res.ledger[p.id] ? `<a class="link" onclick="openField('${esc(p.id)}')">${esc(p.file_name || "")} p.${esc(p.page ?? "")}</a>` : esc(p.kind)]), { max: false })}
    ${r.uncertain_inputs?.length ? `<div class="banner warn small">Uncertain inputs: ${esc(r.uncertain_inputs.join(", "))}</div>` : ""}`);
};

// ------------------------------------------------------------------ compliance
function compliance(m) {
  const P = S.res.policy, pol = S.meta.policy, h = P.headroom;
  m.innerHTML = `<h1>Policy compliance</h1>
    <div class="banner ${P.conclusion.state === "COMPLETE" ? "ok" : "bad"}"><b>${esc(P.conclusion.state)}</b>. ${esc(P.conclusion.text)}</div>
    <div class="panel"><b>${esc(pol.title)}</b> · ${esc(pol.id)} version ${esc(pol.version)} ${chip(pol.status)}
      ${pol.approved_by ? `<span class="muted small"> by ${esc(pol.approved_by)} · ${esc(pol.approved_at)}</span>` : ""}
      ${can("policy", "checker") ? `<button class="small" style="margin-left:10px" onclick="approvePolicy('${pol.status === "APPROVED" ? "DRAFT" : "APPROVED"}')">${pol.status === "APPROVED" ? "Revert to draft" : "Approve rule-set"}</button>` : ""}
      <div class="small muted">Approval state of the live rule-set. A new version must be generated to apply it.</div></div>
    <div class="tiles">${["PASS", "FAIL", "CONDITIONAL", "MANUAL_REVIEW"].map((k) => tile(P.counts[k] || 0, k)).join("")}</div>
    <h2>Rules (tested at every price in the band × allotment scenario)</h2>
    ${P.rules.map((r) => `<div class="panel"><div style="display:flex;justify-content:space-between;gap:10px"><div><b>${esc(r.title)}</b>
       <div class="small muted">Clause ${esc(r.clause)} · threshold ${esc(r.threshold_display)}${r.clause_ref ? ` · <a class="link" onclick='showCandX(${JSON.stringify(JSON.stringify(r.clause_ref))})'>${esc(r.clause_ref.file_name)} p.${r.clause_ref.page}</a>` : ""}</div></div>
       <div>${chip(r.status)}</div></div>
       <table class="scen" style="margin-top:8px"><tr>${r.scenarios.map((s) => `<th>${esc(s.label)}</th>`).join("")}</tr>
       <tr>${r.scenarios.map((s) => `<td class="r-${esc(s.result)}">${esc(s.actual_display)}<br>${esc(s.result)}${s.headroom_display ? `<div class="small muted">headroom ${esc(s.headroom_display)}</div>` : ""}</td>`).join("")}</tr></table>
       <p class="small">${esc(r.summary)}</p>
       ${r.interpretation ? `<div class="banner warn small"><b>Interpretation:</b> ${esc(r.interpretation)}</div>` : ""}
       ${r.ambiguity ? `<div class="banner warn small"><b>Ambiguity:</b> ${esc(r.ambiguity)}</div>` : ""}
       ${r.uncertain_inputs?.length ? `<div class="banner warn small">Uncertain inputs: ${esc(r.uncertain_inputs.join(", "))}</div>` : ""}
       ${r.reviewer_note ? `<div class="small muted">Reviewer note (${esc(r.reviewer_note.user)}): ${esc(r.reviewer_note.text)}</div>` : ""}
       ${can("checker", "policy") ? `<button class="small" onclick="ruleNote('${esc(r.id)}')">Add reviewer note</button>` : ""}</div>`).join("")}
    <h2>Application headroom</h2>
    <div class="panel">${h.available ? `<div class="tiles">${tile(h.max_amount_display, "largest compliant application")}${tile(h.max_lots.toLocaleString("en-IN"), "lots")}${tile(Number(h.max_shares).toLocaleString("en-IN"), "shares")}</div>
      <p>Binding rule: <b>${esc(h.binding.map((b) => `${b.title} (${b.clause})`).join(", "))}</b>. Basis: ${esc(h.basis)}.</p>
      ${table(["Rule", "Clause", "Max lots", "Max amount"], h.per_rule.map((p) => [esc(p.title), esc(p.clause), p.max_lots.toLocaleString("en-IN"), esc(p.max_amount_display)]), { max: false })}
      <p class="small muted">${esc(h.disclaimer)}</p>` : `<p class="muted">${esc(h.reason || "Not available")}</p>`}</div>`;
}
window.approvePolicy = (status = "APPROVED") => ask(`${status === "APPROVED" ? "Approve" : "Revert"} policy rule-set ${S.meta.policy.version}`,
  `<p class="muted small">Policy owner / checker sign-off that the encoded rules match the approved policy text.</p>`, async (fd) => {
    await api("/api/policy/approve", { method: "POST", json: { status, note: fd.rationale } });
    await loadMeta(); toast("Policy status updated. Regenerate to apply."); render();
  });
window.ruleNote = (id) => ask(`Reviewer note on ${id}`, `<label>Note <textarea name="text" required></textarea></label>`,
  (fd) => decide("RULE_NOTE", id, { text: fd.text }, fd.rationale));

// ------------------------------------------------------------------ IC note
function note(m) {
  const N = S.res.note;
  m.innerHTML = `<h1>${esc(N.title)}</h1><p class="muted">Template ${esc(N.template_id)} v${esc(N.template_version)} · ${esc(N.issue_type)}.
     <span class="seg-FACT">fact</span> and <span class="seg-CALCULATION">calculation</span> values are slot-filled by code. Click one to see its source.
     ${N.narrative_rejections?.length ? chip("FAIL", N.narrative_rejections.length + " AI paragraph(s) rejected by number lock") : ""}</p>
    ${N.sections.map((s) => `<div class="notesec"><div class="head"><h2 style="margin:0">${esc(s.title)}</h2>
      <div>${chip(s.reviewer_status.status)}${can("checker") ? ` <button class="small" onclick="sectionStatus('${s.id}','REVIEWED')">Mark reviewed</button> <button class="small" onclick="sectionStatus('${s.id}','CHANGES_REQUESTED')">Request changes</button>` : ""}
       ${can("maker", "checker", "policy") ? `<button class="small" onclick="addComment('section:${s.id}')">Comment</button>` : ""}</div></div>
      ${s.reviewer_status.note ? `<div class="small muted">${esc(s.reviewer_status.user)}: ${esc(s.reviewer_status.note)}</div>` : ""}
      ${s.narrative ? `<p><span class="tag ${s.narrative.origin === "AI" ? "AI" : "SYSTEM"}">${s.narrative.origin === "AI" ? "AI NARRATIVE" : "SYSTEM NARRATIVE"}</span> ${segs(s.narrative.segments)}</p>
         ${s.narrative.rejected_ai_reason ? `<div class="banner warn small">AI draft rejected: ${esc(s.narrative.rejected_ai_reason)}. Deterministic template used.</div>` : ""}` : ""}
      ${s.facts?.length ? table(["", "Fact", "Value", "Source"], s.facts.map((f) => [`<span class="tag FACT">FACT</span>`, esc(f.label), `<b>${esc(f.display)}</b> ${f.status !== "VERIFIED" ? chip(f.status) : ""}`,
         f.cite ? `<a class="link" onclick="openField('${esc(f.id)}')">${esc(f.cite.file_name)} p.${f.cite.page}</a>` : ""]), { max: false }) : ""}
      ${s.periodic ? `<h3>Financial summary</h3>` + table(["", ...s.periodic.columns], s.periodic.rows.map((r) => [`<span class="tag ${r.label_type}">${r.label_type === "FACT" ? "F" : "C"}</span> ${esc(r.label)}`,
         ...r.cells.map((c) => `<span class="num">${esc(c.display)}</span>`)]), { max: false }) : ""}
      ${s.metrics?.length ? table(["", "Metric", "Formula", "Values"], s.metrics.map((x) => [`<span class="tag CALCULATION">CALC</span>`, esc(x.label), `<span class="formula">${esc(x.formula)}</span>`,
         x.values.map((v) => `${esc(v.key === "value" ? "" : v.key)} <b>${esc(v.display)}</b>`).join("<br>")]), { max: false }) : ""}
      ${s.compliance ? `<p>${esc(s.compliance.conclusion.text)}</p>` + table(["Rule", "Clause", "Status", "Summary"], s.compliance.rules.map((r) => [esc(r.title), esc(r.clause), chip(r.status), esc(r.summary)]), { max: false }) : ""}
      ${s.recommendation_fields?.length ? `<div class="banner warn small">Reserved for DCM judgement and the Investment Committee. Pramaan does not recommend.</div>` + table(["Field", "Entry"], s.recommendation_fields.map((f) => [esc(f), ""]), { max: false }) : ""}
      ${s.sources?.length ? `<p class="small muted">Sources: ${esc(s.sources.join("; "))}</p>` : ""}</div>`).join("")}`;
  m.querySelectorAll("[data-seg]").forEach((el) => el.onclick = () => {
    const id = el.dataset.seg;
    if (S.res.ledger[id]) return openField(id);
    const mm = id.match(/^([^\[]+)\[(.*)\]$/);
    if (mm && S.res.metrics[mm[1]]) { const i = S.res.metrics[mm[1]].results.findIndex((r) => r.key === mm[2]); if (i >= 0) return lineage(mm[1], i); }
    if (S.res.metrics[id]) return lineage(id, 0);
  });
}
function segs(list) {
  return list.map((g) => !g.slot ? esc(g.t)
    : `<span class="seg-${g.slot}${g.uncertain ? " seg-unc" : ""}" ${g.slot === "FACT" || g.slot === "CALCULATION" ? `data-seg="${esc(g.id)}"` : ""}
        title="${esc(g.cite ? (g.cite.file_name ? g.cite.file_name + " p." + g.cite.page : g.cite.formula + " @ " + g.cite.key) : g.slot)}">${esc(g.t)}</span>`).join("");
}
window.sectionStatus = (id, status) => ask(`${status === "REVIEWED" ? "Mark reviewed" : "Request changes"}: ${id}`, "",
  (fd) => decide("SECTION_STATUS", id, { status }, fd.rationale));

// ------------------------------------------------------------------ outputs
function outputs(m) {
  const F = S.res.files, base = `/api/cases/${S.caseId}/versions/${S.version}/files/`;
  const v = S.caseInfo.versions.find((x) => x.version === S.version);
  const names = { working: "IPO Investment Working (Excel, live formulas)", note: "IC Note draft (Word)", exceptions_docx: "Exception report (Word)",
    exceptions_csv: "Exceptions (CSV)", audit_csv: "Audit trail (CSV)", result_json: "Machine-readable result (JSON)" };
  m.innerHTML = `<h1>Outputs &amp; approval</h1>
    <div class="panel"><h3 style="margin-top:0">Version v${S.version} ${chip(v.status)}</h3>
      <p class="muted small">Generated by ${esc(v.created_by)} (${esc(v.trigger)}) · parent ${v.parent ? "v" + v.parent : "none"} · policy ${esc(v.policy_version)}</p>
      ${can("checker") ? `<div class="actions"><button onclick="verStatus('APPROVED')" class="primary">Approve version</button><button onclick="verStatus('CHANGES_REQUESTED')">Request changes</button><button onclick="verStatus('IN_REVIEW')">Mark in review</button></div>
        <p class="small muted">Maker-checker: the user who generated a version cannot approve it.</p>` : `<p class="small muted">Approval requires the checker role.</p>`}
      ${(v.approval.history || []).map((h) => `<div class="small">${chip(h.status)} ${esc(h.user)} · ${esc(h.ts)} — ${esc(h.note)}</div>`).join("")}</div>
    <h2>Downloads</h2>
    ${S.meta.user.clearance === "CONFIDENTIAL" ? table(["Output", "File"], Object.entries(F).map(([k, f]) => [esc(names[k] || k), `<a class="link" href="${authed(base + encodeURIComponent(f))}">${esc(f)}</a>`]), { max: false })
      : `<p class="muted">Outputs include confidential exposure data and are not available at your clearance.</p>`}
    <h2>All versions</h2>
    ${table(["Version", "Created", "By", "Trigger", "Status", "Compare"], S.caseInfo.versions.slice().reverse().map((x) => [`v${x.version}`, esc(x.created_at.replace("T", " ").slice(0, 19)),
      esc(x.created_by), esc(x.trigger), chip(x.status), x.version !== S.version ? `<a class="link" onclick="showDiff(${x.version},${S.version})">diff vs v${S.version}</a>` : ""]), { max: false })}
    <div id="diff"></div>`;
}
window.verStatus = (status) => ask(`Set v${S.version} to ${status}`, "", async (fd) => {
  await api(`/api/cases/${S.caseId}/versions/${S.version}/status`, { method: "POST", json: { status, note: fd.rationale } });
  toast("Version status updated"); await loadCase(true);
});
window.showDiff = async (a, b) => {
  const [lo, hi] = a < b ? [a, b] : [b, a];
  const d = await api(`/api/cases/${S.caseId}/diff?a=${lo}&b=${hi}`);
  $("#diff").innerHTML = `<h2>Changes v${lo} → v${hi}</h2>` + (d.changes.length ? table(["Kind", "Item", "Before", "After"], d.changes.map((c) => [esc(c.kind), esc(c.label),
    esc(c.before) + (c.before_status ? " " + chip(c.before_status) : ""), esc(c.after) + (c.after_status ? " " + chip(c.after_status) : "")]), { max: false }) : `<p class="muted">No differences.</p>`);
};

// ------------------------------------------------------------------ audit
async function audit(m) {
  m.innerHTML = `<h1>Audit trail</h1><p class="muted">Append-only, SHA-256 hash-chained. Every extraction change, override, approval and generated version is logged.</p><div id="aud" class="muted">Loading…</div>`;
  const a = await api(`/api/cases/${S.caseId}/audit`);
  $("#aud").outerHTML = `<div class="banner ${a.verify.ok ? "ok" : "bad"}">${a.verify.ok ? `Chain verified: ${a.verify.events} events, head <span class="hash">${esc(a.verify.head)}</span>` : `Chain broken at event #${esc(a.verify.broken_at_seq)}`}</div>
    <div class="actions"><a class="link" href="${authed(`/api/cases/${S.caseId}/audit.csv`)}">Export CSV</a></div>
    ${table(["#", "Time", "User", "Action", "Target", "Source", "Before → After", "Rationale", "Ver."], a.events.slice().reverse().map((e) => [e.seq, esc(e.ts.replace("T", " ").slice(0, 19)), esc(e.user),
      esc(e.action), `<span class="hash">${esc(e.target)}</span>`, esc(e.source_file) + (e.page ? " p." + esc(e.page) : ""),
      `<span class="small">${esc(short(e.before_json))}${e.after_json ? " → " + esc(short(e.after_json)) : ""}</span>`, esc(e.reason), e.version ?? ""]))}`;
}
const short = (s) => (s && s.length > 140 ? s.slice(0, 140) + "…" : s || "");

// ------------------------------------------------------------------ drawer, run, new case
function openDrawer(title, html) { $("#drawerTitle").textContent = title; $("#drawerBody").innerHTML = html; $("#drawer").classList.remove("hidden"); $("#drawer").scrollTop = 0; }
function closeDrawer() { $("#drawer").classList.add("hidden"); document.querySelectorAll("tr.sel").forEach((t) => t.classList.remove("sel")); }

async function regenerate() {
  try {
    const j = await api(`/api/cases/${S.caseId}/run`, { method: "POST", json: { trigger: "regenerate" } });
    $("#runBtn").disabled = true;
    const poll = async () => {
      const s = await api(`/api/jobs/${j.id}`);
      $("#jobStatus").textContent = s.status === "running" ? `running: ${s.stage}…` : "";
      if (s.status === "running") return setTimeout(poll, 600);
      $("#runBtn").disabled = false;
      if (s.status === "error") return toast(s.error, true);
      toast(`Generated v${s.version}`); S.version = s.version; await loadCase(true);
    };
    poll();
  } catch (e) { toast(e.message, true); }
}
function newCaseForm() {
  $("#modalBody").innerHTML = `<h3>New IPO case</h3><form class="form" id="nc">
    <label>Case ID <input name="case_id" required placeholder="TONBO-2026"></label>
    <label>Issuer name <input name="name" required></label>
    <label>Issue type <select name="issue_type"><option>MAINBOARD</option><option>SME</option></select></label>
    <label>Latest full financial year (FY ending March) <input name="latest_fy" type="number" value="2026"></label>
    <label>Number of full years <input name="years" type="number" value="3"></label>
    <label>Stub period id (optional) <input name="stub_id" placeholder="Q1FY2027"></label>
    <label>Stub months <input name="stub_months" type="number" value="3"></label>
    <label>Stub column headers in the RHP (; separated) <input name="stub_aliases" placeholder="June 30, 2026"></label>
    <label>As-of time (for staleness) <input name="as_of" placeholder="2026-10-14T20:00:00+05:30"></label>
    <label>Proposed application amount, ₹ (confidential) <input name="proposed_application_amount"></label>
    <label>Manual first-draft baseline, minutes (for the productivity score) <input name="baseline_manual_minutes" type="number"></label>
    <div class="actions"><button class="primary">Create</button><button type="button" onclick="closeModal()">Cancel</button></div></form>`;
  $("#modal").classList.remove("hidden");
  $("#nc").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const c = await api("/api/cases", { method: "POST", json: Object.fromEntries(new FormData(e.target)) });
      closeModal(); S.caseId = c.case_id; S.tab = "documents"; renderTabs(); await loadCases();
    } catch (err) { toast(err.message, true); }
  };
}
boot().catch((e) => { $("#main").innerHTML = `<div class="banner bad">${esc(e.message)}</div>`; });
