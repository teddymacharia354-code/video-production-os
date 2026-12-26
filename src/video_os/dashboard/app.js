/* Video OS dashboard — vanilla JS, no build step. All buttons call real API endpoints. */
(function () {
  "use strict";
  const $ = (sel) => document.querySelector(sel);
  const state = { engines: [], capabilities: [], recipes: [], recipeDetailId: null };

  function adminToken() {
    return ($("#adminToken") && $("#adminToken").value) || localStorage.getItem("videoos_admin_token") || "";
  }
  $("#adminToken").value = localStorage.getItem("videoos_admin_token") || "";
  $("#adminToken").addEventListener("change", () => localStorage.setItem("videoos_admin_token", $("#adminToken").value));

  function toast(msg, ms = 3500) {
    const t = $("#toast");
    t.textContent = msg;
    t.hidden = false;
    clearTimeout(t._timer);
    t._timer = setTimeout(() => (t.hidden = true), ms);
  }

  async function api(path, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (options.method && options.method !== "GET") {
      headers["Content-Type"] = "application/json";
      const token = adminToken();
      if (token) headers["X-Admin-Token"] = token;
    }
    const res = await fetch(path, Object.assign({}, options, { headers }));
    let data = null;
    const text = await res.text();
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = { raw: text }; }
    if (!res.ok) {
      const detail = data && (data.detail || data.message) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : res.statusText;
      throw new Error(`${res.status}: ${detail}`);
    }
    return data;
  }

  function esc(v) {
    return String(v === null || v === undefined ? "" : v)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function stateBadges(e) {
    const b = [];
    b.push(e.documented ? '<span class="badge b-documented" title="README/docs reviewed, not executed">documented</span>' : '<span class="badge b-none">not documented</span>');
    b.push(e.verified ? '<span class="badge b-verified" title="Repository identity verified">repo verified</span>' : '<span class="badge b-none">repo unverified</span>');
    b.push(e.licence_verified ? `<span class="badge b-licence" title="Licence source confirmed">licence verified</span>` : '<span class="badge b-none" title="Licence not verified">licence unverified</span>');
    b.push(e.installed ? '<span class="badge b-installed" title="Installed locally">installed</span>' : '<span class="badge b-none" title="Not installed">not installed</span>');
    b.push(e.tested ? '<span class="badge b-tested" title="Implementation/adapter test evidence">tested</span>' : '<span class="badge b-none" title="No test evidence">untested</span>');
    b.push(e.integrated ? '<span class="badge b-integrated" title="Integration test passed">integrated</span>' : '<span class="badge b-none" title="No integration test evidence">not integrated</span>');
    return b.join(" ");
  }

  function licenceBadge(e) {
    const cu = e.commercial_use || "unknown";
    const cls = cu === "allowed" ? "b-verified" : cu === "restricted" ? "b-warn" : cu === "prohibited" ? "b-danger" : "b-none";
    return `<span class="badge ${cls}" title="commercial use: ${esc(cu)}">${esc(e.licence || "unknown")} · ${esc(cu)}</span>`;
  }

  // ---------------------------------------------------------------- tabs
  document.querySelectorAll("#tabs button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#tabs button").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab").forEach((s) => s.classList.remove("active"));
      btn.classList.add("active");
      $("#tab-" + btn.dataset.tab).classList.add("active");
      if (btn.dataset.tab === "capabilities") loadCapabilities();
      if (btn.dataset.tab === "compatibility") loadMatrix();
      if (btn.dataset.tab === "recipes") loadRecipes();
      if (btn.dataset.tab === "verification") loadVerification();
      if (btn.dataset.tab === "benchmarks") loadBenchmarks();
    });
  });

  // ---------------------------------------------------------------- catalogue
  function engineQueryString() {
    const p = new URLSearchParams();
    const q = $("#engineSearch").value.trim();
    if (q) p.set("q", q);
    const map = {
      filterLifecycle: "lifecycle", filterType: "primary_type", filterLicence: "licence",
      filterDocumented: "documented", filterVerified: "repository_verified",
      filterInstalled: "installed", filterTested: "tested", filterIntegrated: "integrated",
    };
    for (const [id, key] of Object.entries(map)) {
      const el = $("#" + id);
      if (!el) continue;
      if (el.type === "checkbox") { if (el.checked) p.set(key, "true"); }
      else if (el.value) p.set(key, el.value);
    }
    if ($("#filterNoMock").checked) p.set("include_mock", "false");
    return p.toString();
  }

  async function loadEngines() {
    try {
      const qs = engineQueryString();
      const data = await api("/api/engines" + (qs ? "?" + qs : ""));
      state.engines = data.engines;
      populateFilterOptions(data.engines);
      $("#catalogueSummary").textContent = `${data.count} engine(s). Statuses are separate: documented ≠ verified ≠ installed ≠ tested ≠ integrated.`;
      const rows = data.engines.map((e) => `
        <tr class="clickable" data-engine="${esc(e.engine_id)}">
          <td><strong>${esc(e.name)}</strong><div class="muted">${esc(e.engine_id)}</div></td>
          <td>${esc(e.primary_type)}</td>
          <td><span class="pill">${esc(e.lifecycle_status)}</span><div class="muted">evidence: ${esc(e.evidence_level)}</div></td>
          <td>${stateBadges(e)}</td>
          <td>${licenceBadge(e)}</td>
          <td>${esc((e.capabilities || []).slice(0, 4).join(", "))}${(e.capabilities || []).length > 4 ? " …" : ""}</td>
          <td>${esc((e.inputs || []).join(", "))}</td>
          <td>${esc((e.outputs || []).join(", "))}</td>
          <td>${esc(e.repository_url || "—")}</td>
        </tr>`).join("");
      $("#engineTable").innerHTML = `
        <thead><tr><th>Engine</th><th>Primary type</th><th>Lifecycle / evidence</th><th>States</th><th>Licence</th><th>Capabilities</th><th>Inputs</th><th>Outputs</th><th>Repository</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="9">No engines match the filters.</td></tr>'}</tbody>`;
      document.querySelectorAll("#engineTable tr.clickable").forEach((tr) => {
        tr.addEventListener("click", () => showEngine(tr.dataset.engine));
      });
    } catch (err) {
      toast("Failed to load engines: " + err.message);
    }
  }

  function populateFilterOptions(engines) {
    const all = state.allEngines || engines;
    if (!state.allEngines) {
      state.allEngines = engines;
      const lifecycles = [...new Set(engines.map((e) => e.lifecycle_status))].sort();
      const types = [...new Set(engines.map((e) => e.primary_type))].sort();
      const licences = [...new Set(engines.map((e) => e.licence))].sort();
      const add = (sel, values) => {
        const el = $(sel);
        values.forEach((v) => { if (v) { const o = document.createElement("option"); o.value = v; o.textContent = v; el.appendChild(o); } });
      };
      add("#filterLifecycle", lifecycles);
      add("#filterType", types);
      add("#filterLicence", licences);
      const catSel = $("#capCategory");
      if (catSel.options.length === 1) {
        ["visual_creation", "editing_composition", "input_output", "custom"].forEach((c) => {
          const o = document.createElement("option"); o.value = c; o.textContent = c; catSel.appendChild(o);
        });
      }
    }
  }

  async function showEngine(engineId) {
    const box = $("#engineDetail");
    box.hidden = false;
    box.innerHTML = `<p>Loading ${esc(engineId)}…</p>`;
    try {
      const [detail, report] = await Promise.all([
        api(`/api/engines/${encodeURIComponent(engineId)}`),
        api(`/api/compatibility/report/${encodeURIComponent(engineId)}?commercial_use=true`),
      ]);
      const e = detail.engine;
      const flags = detail.status_flags;
      const lic = e.licensing;
      const hw = e.hardware;
      const audio = e.audio;
      const compatRows = (list) => list.map((r) => `
        <tr>
          <td>${esc(list === report.outgoing ? r.target_engine_id : r.source_engine_id)}</td>
          <td><span class="badge cell-${esc(r.compatibility)}">${esc(r.compatibility)}</span></td>
          <td>${esc(r.required_adapter || "—")}</td>
          <td>${esc(r.evidence_level)} / ${esc(r.test_status)}</td>
          <td>${esc(r.reason)}</td>
        </tr>`).join("");
      const bm = detail.benchmarks.length
        ? detail.benchmarks.map((b) => `<tr><td>${esc(b.benchmark_id)}</td><td>${esc(b.environment)}</td><td>${esc(b.scenario)}</td><td>${esc(b.render_time_seconds)}</td><td>${esc(b.estimated_cost_usd)}</td></tr>`).join("")
        : '<tr><td colspan="5" class="muted">No benchmarks recorded. Values remain null until measured.</td></tr>';
      const lifecycleOpts = ["discovered", "research_pending", "evidence_verified", "approved_for_testing", "installation_pending", "installed", "integration_pending", "integrated", "benchmarked", "rejected", "deprecated"]
        .map((s) => `<option value="${s}" ${s === e.lifecycle_status ? "selected" : ""}>${s}</option>`).join("");
      box.innerHTML = `
        <h2>${esc(e.name)} <span class="muted">${esc(e.engine_id)} · schema ${esc(e.schema_version)}</span></h2>
        <p>${esc(e.description)}</p>
        <div>${stateBadges({ ...flags, licence_verified: flags.licence_verified })} ${licenceBadge({ licence: lic.repository_license, commercial_use: lic.commercial_use })}</div>
        <dl class="kv">
          <dt>Repository</dt><dd>${e.repository.url ? `<a href="${esc(e.repository.url)}" target="_blank" rel="noopener">${esc(e.repository.url)}</a>` : "—"} ${e.repository.archived ? '<span class="badge b-danger">archived</span>' : ""} ${e.repository.fork ? `<span class="badge b-warn">fork</span> upstream: ${esc(e.repository.upstream_url || "unknown")}` : ""}</dd>
          <dt>Checked</dt><dd>${esc(e.repository.last_checked || "—")} · branch ${esc(e.repository.default_branch || "—")} · last push ${esc(e.repository.last_push_at || "—")} · stars ${esc(e.repository.stars ?? "—")}</dd>
          <dt>Classification</dt><dd>${esc(e.classification.primary_type)}; secondary: ${esc(e.classification.secondary_types.join(", ") || "—")}</dd>
          <dt>Licence</dt><dd>${esc(lic.repository_license)} · commercial: ${esc(lic.commercial_use)} · verified: ${lic.licence_verified_at || "no"} · assets reviewed: ${lic.asset_licences_reviewed ? "yes" : "no"}<div class="muted">${esc((lic.notes || []).join(" "))}</div></dd>
          <dt>Evidence level</dt><dd>${esc(e.evidence.evidence_level)} (flags: repo=${e.evidence.repository_verified}, docs=${e.evidence.documentation_reviewed}, licence=${e.evidence.licence_verified}, impl=${e.evidence.implementation_tested}, integration=${e.evidence.integration_tested}, benchmark=${e.evidence.benchmarked})</dd>
          <dt>Hardware</dt><dd>CPU: ${esc(hw.cpu ?? "unknown")} · RAM ≥ ${esc(hw.ram_gb_min ?? "unknown")} GB · GPU: ${esc(hw.gpu_required === null ? "unknown" : hw.gpu_required)} · VRAM ≥ ${esc(hw.gpu_vram_gb_min ?? "unknown")} GB · storage ${esc(hw.storage_gb_estimate ?? "unknown")} GB<div class="muted">${esc((hw.notes || []).join(" "))}</div></dd>
          <dt>Audio / TTS</dt><dd>native TTS: ${esc(audio.native_tts === null ? "unknown" : audio.native_tts)} · bypassable: ${esc(audio.tts_bypassable === null ? "unknown" : audio.tts_bypassable)} · external audio: ${esc(audio.external_audio_supported === null ? "unknown" : audio.external_audio_supported)}<div class="muted">${esc((audio.notes || []).join(" "))}</div></dd>
          <dt>Inputs → Outputs</dt><dd>[${esc(e.inputs.join(", ") || "none declared")}] → [${esc(e.outputs.join(", ") || "none declared")}]</dd>
          <dt>Integration</dt><dd>adapter status: ${esc(e.integration.adapter_status)} · adapter: ${esc(e.integration.adapter_id || "—")}<div class="muted">${esc((e.integration.limitations || []).join(" "))}</div></dd>
          <dt>Dependencies</dt><dd>${esc((e.dependencies || []).join(", ") || "—")}</dd>
          <dt>Capabilities</dt><dd>${detail.capabilities.map((c) => `<span class="badge b-documented" title="${esc(c.description)}">${esc(c.capability_id)}</span>`).join(" ") || "none declared"}</dd>
          <dt>Notes</dt><dd><ul>${(e.notes || []).map((n) => `<li>${esc(n)}</li>`).join("")}</ul></dd>
        </dl>
        <h3>Lifecycle status</h3>
        <div class="toolbar">
          <select id="lifecycleSelect">${lifecycleOpts}</select>
          <input id="lifecycleNote" placeholder="note (optional)" />
          <button id="lifecycleApply">Update lifecycle</button>
          <span class="muted">Requires X-Admin-Token when VIDEO_OS_ADMIN_TOKEN is set.</span>
        </div>
        <h3>Benchmarks</h3>
        <table><thead><tr><th>ID</th><th>Environment</th><th>Scenario</th><th>Render seconds</th><th>Est. cost USD</th></tr></thead><tbody>${bm}</tbody></table>
        <h3>Compatibility (outgoing: this engine → target)</h3>
        <table><thead><tr><th>Target</th><th>Level</th><th>Adapter</th><th>Evidence / test</th><th>Reason</th></tr></thead><tbody>${compatRows(report.outgoing)}</tbody></table>
        <h3>Compatibility (incoming: source → this engine)</h3>
        <table><thead><tr><th>Source</th><th>Level</th><th>Adapter</th><th>Evidence / test</th><th>Reason</th></tr></thead><tbody>${compatRows(report.incoming)}</tbody></table>
        <div class="toolbar"><button id="closeEngineDetail">Close</button></div>`;
      $("#closeEngineDetail").addEventListener("click", () => { box.hidden = true; });
      $("#lifecycleApply").addEventListener("click", async () => {
        try {
          await api(`/api/engines/${encodeURIComponent(engineId)}/lifecycle`, {
            method: "POST",
            body: JSON.stringify({ status: $("#lifecycleSelect").value, note: $("#lifecycleNote").value }),
          });
          toast("Lifecycle updated");
          await loadEngines();
          await showEngine(engineId);
        } catch (err) { toast("Lifecycle update failed: " + err.message, 6000); }
      });
      box.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      box.innerHTML = `<p class="callout error">Could not load engine: ${esc(err.message)}</p>`;
    }
  }

  $("#applyEngineFilters").addEventListener("click", loadEngines);
  $("#engineSearch").addEventListener("keydown", (ev) => { if (ev.key === "Enter") loadEngines(); });

  // ---------------------------------------------------------------- capabilities
  async function loadCapabilities() {
    try {
      const p = new URLSearchParams();
      if ($("#capSearch").value.trim()) p.set("q", $("#capSearch").value.trim());
      const data = await api("/api/capabilities" + (p.toString() ? "?" + p : ""));
      state.capabilities = data.capabilities;
      const rows = data.capabilities.map((c) => `
        <tr>
          <td><code>${esc(c.capability_id)}</code></td>
          <td>${esc(c.category)}</td>
          <td>${esc(c.description)}</td>
          <td>${c.engine_count}</td>
          <td>${esc((c.verification_requirements || []).join(" "))}</td>
          <td><button data-cap="${esc(c.capability_id)}" class="cap-filter-btn">Find engines</button></td>
        </tr>`).join("");
      $("#capTable").innerHTML = `<thead><tr><th>Capability</th><th>Category</th><th>Description</th><th>Engines</th><th>Verification requirements</th><th></th></tr></thead><tbody>${rows}</tbody>`;
      document.querySelectorAll(".cap-filter-btn").forEach((btn) => btn.addEventListener("click", () => {
        document.querySelector('#tabs button[data-tab="catalogue"]').click();
        $("#engineSearch").value = "";
        for (const id of ["filterLifecycle", "filterType", "filterLicence"]) $("#" + id).value = "";
        for (const id of ["filterDocumented", "filterVerified", "filterInstalled", "filterTested", "filterIntegrated", "filterNoMock"]) $("#" + id).checked = false;
        $("#engineSearch").value = btn.dataset.cap;
        loadEngines();
      }));
    } catch (err) { toast("Failed to load capabilities: " + err.message); }
  }
  $("#applyCapFilters").addEventListener("click", loadCapabilities);
  $("#capSearch").addEventListener("keydown", (ev) => { if (ev.key === "Enter") loadCapabilities(); });

  // ---------------------------------------------------------------- compatibility matrix
  const LEVEL_LABEL = { direct: "D", conversion_required: "C", adapter_required: "A", custom_integration_required: "X", incompatible: "—", unknown: "?" };
  async function loadMatrix() {
    try {
      const p = new URLSearchParams({
        scope: $("#matrixScope").value,
        commercial_use: $("#matrixCommercial").checked ? "true" : "false",
        require_alpha: $("#matrixAlpha").checked ? "true" : "false",
        fmt: "compact",
      });
      const data = await api("/api/compatibility/matrix?" + p.toString());
      const lookup = {};
      data.cells.forEach((c) => { lookup[c.source + "\u0000" + c.target] = c; });
      const engines = data.engines;
      const head = engines.map((e) => `<th title="${esc(e)}">${esc(e)}</th>`).join("");
      const body = engines.map((src) => {
        const cells = engines.map((tgt) => {
          if (src === tgt) return '<td class="cell" style="background:#e5e7eb;color:#9ca3af">·</td>';
          const c = lookup[src + "\u0000" + tgt];
          if (!c) return "<td></td>";
          return `<td class="cell cell-${esc(c.compatibility)}" data-src="${esc(src)}" data-tgt="${esc(tgt)}" title="${esc(c.compatibility)}${c.required_adapter ? " · adapter " + esc(c.required_adapter) : ""}">${LEVEL_LABEL[c.compatibility] || "?"}</td>`;
        }).join("");
        return `<tr><th class="rowhead">${esc(src)}</th>${cells}</tr>`;
      }).join("");
      $("#matrixTable").innerHTML = `<thead><tr><th class="rowhead">source ↓ / target →</th>${head}</tr></thead><tbody>${body}</tbody>`;
      $("#matrixLegend").innerHTML = Object.entries(LEVEL_LABEL).map(([k, v]) =>
        `<span><span class="swatch cell-${k}"></span>${v} = ${esc(k)}</span>`).join(" ");
      document.querySelectorAll("#matrixTable td.cell[data-src]").forEach((td) => {
        td.addEventListener("click", async () => {
          try {
            const ctx = new URLSearchParams({
              source: td.dataset.src, target: td.dataset.tgt,
              commercial_use: $("#matrixCommercial").checked ? "true" : "false",
              require_alpha: $("#matrixAlpha").checked ? "true" : "false",
            });
            const r = await api("/api/compatibility?" + ctx.toString());
            const box = $("#compatDetail");
            box.hidden = false;
            box.innerHTML = `<h3>${esc(r.source_engine_id)} → ${esc(r.target_engine_id)}</h3>
              <div><span class="badge cell-${esc(r.compatibility)}">${esc(r.compatibility)}</span>
              ${r.raw_format_compatibility !== r.compatibility ? `<span class="muted">format result: ${esc(r.raw_format_compatibility)}</span>` : ""}</div>
              <dl class="kv"><dt>Reason</dt><dd>${esc(r.reason)}</dd>
              <dt>Required adapter</dt><dd>${esc(r.required_adapter || "—")}</dd>
              <dt>Evidence level</dt><dd>${esc(r.evidence_level)}</dd>
              <dt>Test status</dt><dd>${esc(r.test_status)}</dd>
              <dt>Limitations</dt><dd>${esc((r.limitations || []).join(" ") || "—")}</dd></dl>`;
            box.scrollIntoView({ behavior: "smooth", block: "nearest" });
          } catch (err) { toast("Compatibility lookup failed: " + err.message); }
        });
      });
    } catch (err) { toast("Failed to load compatibility matrix: " + err.message); }
  }
  $("#loadMatrix").addEventListener("click", loadMatrix);

  // ---------------------------------------------------------------- recipes
  async function loadRecipes() {
    try {
      const data = await api("/api/recipes");
      state.recipes = data.recipes;
      $("#recipeList").innerHTML = state.recipes.map((r) => `
        <li data-recipe="${esc(r.recipe_id)}" class="${r.recipe_id === state.recipeDetailId ? "active" : ""}">
          <strong>${esc(r.name)}</strong> ${r.valid ? '<span class="badge b-integrated">valid</span>' : '<span class="badge b-danger">invalid</span>'}
          <div class="muted">${esc(r.recipe_id)} · ${esc(r.video_type)} · TTS: ${esc(r.tts_mode)} · captions default: ${r.captions_default ? "on" : "off"}</div>
          <div class="muted">${esc(r.engines.join(" → "))}</div>
        </li>`).join("") || "<li>No recipes loaded.</li>";
      document.querySelectorAll("#recipeList li[data-recipe]").forEach((li) => li.addEventListener("click", () => showRecipe(li.dataset.recipe)));
      if (state.recipeDetailId) showRecipe(state.recipeDetailId);
      else if (state.recipes[0]) showRecipe(state.recipes[0].recipe_id);
    } catch (err) { toast("Failed to load recipes: " + err.message); }
  }

  async function showRecipe(recipeId) {
    state.recipeDetailId = recipeId;
    document.querySelectorAll("#recipeList li").forEach((li) => li.classList.toggle("active", li.dataset.recipe === recipeId));
    try {
      const data = await api(`/api/recipes/${encodeURIComponent(recipeId)}`);
      const r = data.recipe, v = data.validation;
      const stages = r.stages.map((s) => `
        <tr>
          <td>${esc(s.stage_id)}</td><td>${esc(s.mode)}${s.condition ? "<div class='muted'>if " + esc(s.condition) + "</div>" : ""}${s.optional ? '<div class="muted">optional</div>' : ""}</td>
          <td>${s.engine_id ? "engine: " + esc(s.engine_id) : "service: " + esc(s.service_id)}</td>
          <td>${esc((s.inputs || []).join(", "))}</td><td>${esc((s.external_inputs || []).join(", "))}</td><td>${esc((s.outputs || []).join(", "))}</td>
        </tr>`).join("");
      const checks = v.stage_checks.map((c) => `
        <tr><td>${esc(c.stage_id)}</td><td>${esc((c.effective_inputs || []).join(", "))}</td><td>${esc((c.effective_outputs || []).join(", "))}</td>
        <td>${c.errors.map((x) => `<div class="badge b-danger">${esc(x)}</div>`).join("") || "—"}</td>
        <td>${c.warnings.map((x) => `<div class="badge b-warn">${esc(x)}</div>`).join("") || "—"}</td>
        <td>${c.notes.map((x) => `<div class="muted">${esc(x)}</div>`).join("") || "—"}</td></tr>`).join("");
      const edges = v.compatibility_edges.map((e) => `
        <tr><td>${esc(e.from_stage)} (${esc(e.from_engine || e.from_service)}) → ${esc(e.to_stage)} (${esc(e.to_engine || e.to_service)})</td>
        <td><span class="badge cell-${esc(e.compatibility)}">${esc(e.compatibility)}</span></td><td>${esc(e.via_input)}</td><td>${esc(e.required_adapter || "—")}</td><td>${esc(e.reason)}</td></tr>`).join("");
      const plan = (label, p) => `<tr><td>${esc(label)}</td><td>${p.use_tts ? "yes" : "no"}</td><td>${p.use_external_narration ? "yes" : "no"}</td><td>${p.captions_enabled ? "yes" : "no"}</td><td>${esc((p.notes || []).join(" "))}</td></tr>`;
      $("#recipeDetail").innerHTML = `
        <div class="detail">
          <h2>${esc(r.name)} <span class="muted">${esc(r.recipe_id)}</span></h2>
          <p>${esc(r.description)}</p>
          <div>${v.valid ? '<span class="badge b-integrated">valid</span>' : '<span class="badge b-danger">invalid</span>'}
            <span class="pill">video type: ${esc(r.video_type)}</span><span class="pill">approval required: ${r.approval_required}</span>
            <span class="pill">cost est.: ${r.estimated_cost === null ? "not measured (null)" : esc(r.estimated_cost)}</span>
            <span class="pill">duration est.: ${r.estimated_duration_seconds === null ? "not measured (null)" : esc(r.estimated_duration_seconds)}</span></div>
          ${v.errors.length ? `<div class="callout error"><strong>Errors</strong><ul>${v.errors.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
          ${v.warnings.length ? `<div class="callout warn"><strong>Warnings</strong><ul>${v.warnings.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
          <h3>Stages</h3>
          <table><thead><tr><th>Stage</th><th>Mode</th><th>Target</th><th>Inputs</th><th>External inputs</th><th>Outputs</th></tr></thead><tbody>${stages}</tbody></table>
          <h3>Stage checks</h3>
          <table><thead><tr><th>Stage</th><th>Effective inputs</th><th>Effective outputs</th><th>Errors</th><th>Warnings</th><th>Notes</th></tr></thead><tbody>${checks}</tbody></table>
          <h3>Stage compatibility edges</h3>
          <table><thead><tr><th>Edge</th><th>Level</th><th>Input</th><th>Adapter</th><th>Reason</th></tr></thead><tbody>${edges || '<tr><td colspan="5" class="muted">No edges.</td></tr>'}</tbody></table>
          <h3>Audio plans</h3>
          <table><thead><tr><th>Scenario</th><th>Use TTS</th><th>External narration</th><th>Captions</th><th>Notes</th></tr></thead><tbody>
            ${plan("default", data.audio_plans.default)}${plan("external narration supplied", data.audio_plans.external_narration)}${plan("captions explicitly requested", data.audio_plans.captions_requested)}
          </tbody></table>
          <h3>Resource requirements</h3>
          <dl class="kv">
            <dt>Render target</dt><dd>${esc(r.resource_requirements.render_target)}</dd>
            <dt>CPU / RAM min</dt><dd>${r.resource_requirements.cpu_cores_min} cores / ${r.resource_requirements.ram_gb_min} GB</dd>
            <dt>GPU</dt><dd>${r.resource_requirements.gpu_required ? "required" : "not required"}${r.resource_requirements.gpu_required ? " · VRAM ≥ " + r.resource_requirements.vram_gb_min + " GB" : ""}</dd>
            <dt>Storage min</dt><dd>${r.resource_requirements.storage_gb_min} GB</dd>
            <dt>Failure policy</dt><dd>${esc(r.failure_policy.on_failure)} · retries ${r.failure_policy.max_retries}</dd>
            <dt>Required outputs</dt><dd>${esc(r.output_validation.required_outputs.join(", "))}</dd>
            <dt>QA checks</dt><dd>${esc(r.output_validation.required_qa_checks.join(", "))}</dd>
          </dl>
          <h3>Notes</h3><ul>${(r.notes || []).map((n) => `<li>${esc(n)}</li>`).join("") || "<li>—</li>"}</ul>
        </div>`;
    } catch (err) { $("#recipeDetail").innerHTML = `<div class="callout error">Could not load recipe: ${esc(err.message)}</div>`; }
  }

  $("#validateRecipeBtn").addEventListener("click", async () => {
    const out = $("#recipeValidateOut");
    try {
      const body = JSON.parse($("#recipeJson").value);
      const result = await api("/api/recipes/validate", { method: "POST", body: JSON.stringify(body) });
      out.textContent = JSON.stringify(result, null, 2);
    } catch (err) {
      out.textContent = "Validation failed: " + err.message;
    }
  });

  // ---------------------------------------------------------------- verification
  async function loadVerification() {
    try {
      const p = new URLSearchParams();
      if ($("#verifyNoMock").checked) p.set("include_mock", "false");
      const [data, exp] = await Promise.all([
        api("/api/engines" + (p.toString() ? "?" + p : "")),
        api("/api/catalogue/export"),
      ]);
      const rows = data.engines.map((e) => `
        <tr>
          <td><strong>${esc(e.name)}</strong><div class="muted">${esc(e.engine_id)}</div></td>
          <td>${e.repository_url ? `<a href="${esc(e.repository_url)}" target="_blank" rel="noopener">repository</a>` : "—"}</td>
          <td>${e.verified ? '<span class="badge b-verified">yes</span>' : '<span class="badge b-none">no</span>'}</td>
          <td>${e.documented ? '<span class="badge b-documented">yes</span>' : '<span class="badge b-none">no</span>'}</td>
          <td>${licenceBadge(e)}</td>
          <td>${e.licence_verified ? '<span class="badge b-licence">verified</span>' : '<span class="badge b-none">unverified</span>'}</td>
          <td>${e.tested ? '<span class="badge b-tested">tested</span>' : '<span class="badge b-none">untested</span>'}</td>
          <td>${e.integrated ? '<span class="badge b-integrated">integrated</span>' : '<span class="badge b-none">not integrated</span>'}</td>
          <td>${esc(e.lifecycle_status)}</td>
        </tr>`).join("");
      $("#verifyTable").innerHTML = `<thead><tr><th>Engine</th><th>Repository</th><th>Repo verified</th><th>Docs reviewed</th><th>Licence</th><th>Licence verified</th><th>Tested</th><th>Integrated</th><th>Lifecycle</th></tr></thead><tbody>${rows}</tbody>`;
      const un = exp.unresolved || {};
      $("#unresolvedBox").innerHTML = `<strong>Unresolved / unverified items</strong><ul>${Object.entries(un).map(([k, v]) => `<li><strong>${esc(k)}:</strong> ${esc(v)}</li>`).join("")}</ul>
        <div class="muted">No external engine has passed installation or integration tests yet. Only built-in mock engines are installed/integrated (clearly marked).</div>`;
    } catch (err) { toast("Failed to load verification data: " + err.message); }
  }
  $("#loadVerification").addEventListener("click", loadVerification);

  // ---------------------------------------------------------------- benchmarks
  async function loadBenchmarks() {
    try {
      const data = await api("/api/benchmarks");
      $("#benchmarkSummary").innerHTML = `<strong>${data.count} benchmark record(s).</strong> ${esc(data.note)}
        ${data.comparison && data.comparison.comparable === false ? `<div class="muted">${esc(data.comparison.reason || "")}</div>` : ""}`;
      const rows = data.benchmarks.map((b) => `
        <tr>
          <td>${esc(b.benchmark_id)}</td><td>${esc(b.engine_id)}</td><td>${esc(b.engine_version || "—")}</td>
          <td>${esc(b.environment)}</td><td>${esc(b.scenario)}</td><td>${esc(b.output_dimensions || "—")}</td>
          <td>${esc(b.media_duration_seconds ?? "—")}</td><td>${esc(b.render_time_seconds ?? "—")}</td><td>${esc(b.fps ?? "—")}</td>
          <td>${esc(b.peak_ram_mb ?? "—")}</td><td>${esc(b.vram_mb ?? "—")}</td><td>${esc(b.failure_rate ?? "—")}</td>
          <td>${esc(b.estimated_cost_usd ?? "—")}</td><td>${esc(b.quality_assessment || "—")}</td>
        </tr>`).join("");
      $("#benchmarkTable").innerHTML = `<thead><tr><th>ID</th><th>Engine</th><th>Version</th><th>Environment</th><th>Scenario</th><th>Output</th><th>Media sec</th><th>Render sec</th><th>FPS</th><th>RAM MB</th><th>VRAM MB</th><th>Failure %</th><th>Cost USD</th><th>Quality</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="14" class="muted">No benchmarks recorded yet. Nothing has been measured in this stage.</td></tr>'}</tbody>`;
    } catch (err) { toast("Failed to load benchmarks: " + err.message); }
  }

  // ---------------------------------------------------------------- boot
  (async function boot() {
    try {
      const h = await api("/api/health");
      $("#health").textContent = `${h.counts.engines} engines · ${h.counts.capabilities} capabilities · ${h.counts.recipes} recipes · local mock mode`;
    } catch (err) { $("#health").textContent = "API unavailable"; }
    await loadEngines();
  })();
})();
