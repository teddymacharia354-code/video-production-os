"use strict";

const page = document.querySelector("#view");
const channelPicker = document.querySelector("#channel");
const notice = document.querySelector("#notice");
let activeView = "overview";
let runId = 0;
let channels = [];
let ideaDraft = null;
let revisedProject = null;
let projectTimer;
let projectRequest = 0;

function node(tag, content, attributes = {}) {
  const item = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value !== undefined && value !== null) item.setAttribute(name, value);
  }
  for (const child of [content].flat(Infinity)) {
    if (child instanceof Node) item.append(child);
    else if (child !== undefined && child !== null) item.append(document.createTextNode(String(child)));
  }
  return item;
}
const card = (title, contents) => node("section", [node("h2", title), contents], {class: "card"});
const paragraph = (text) => node("p", text);
const option = (value, label = value) => node("option", label, {value});
const select = (name, choices) => node("select", choices.map(([v, label]) => option(v, label)), {name});
const input = (name, props = {}) => node("input", null, {name, ...props});
const field = (title, control) => node("label", [title, control]);
const textarea = (name, value = "") => node("textarea", value, {name});
const detail = (title, value) => node("details", [node("summary", title), node("pre", JSON.stringify(value, null, 2))]);
const prettyNumber = (value) => typeof value === "number" ? value.toLocaleString() : "Unavailable";
const feature = (name) => name.replaceAll("_", " ");
const button = (label, action, secondary = false) => {
  const item = node("button", label, {type: "button", class: secondary ? "secondary" : undefined});
  item.addEventListener("click", () => act(item, action));
  return item;
};
function table(headers, rows, empty = "No records yet.") {
  if (!rows.length) return paragraph(empty);
  return node("div", node("table", [
    node("thead", node("tr", headers.map((h) => node("th", h, {scope: "col"})))),
    node("tbody", rows.map((row) => node("tr", row.map((v) => node("td", v))))),
  ]), {class: "table"});
}
function updateNotice(message = "", error = false) {
  notice.hidden = !message;
  notice.className = error ? "error" : "";
  notice.textContent = message;
}
async function act(control, action) {
  control.disabled = true;
  updateNotice();
  try { await action(); }
  catch (error) { updateNotice(error.message, true); }
  finally { control.disabled = false; }
}
async function api(url, method = "GET", data, type = "application/json") {
  const response = await fetch(url, {
    method, headers: data === undefined ? {} : {"Content-Type": type},
    body: data === undefined ? undefined : type === "application/json" ? JSON.stringify(data) : data,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(Array.isArray(error.detail) ? error.detail.map((item) => item.msg).join(". ")
      : error.detail || `Request failed (${response.status})`);
  }
  return response.json();
}
function form(contents, action, label = "Save") {
  const submit = node("button", label, {type: "submit"});
  const element = node("form", [contents, node("div", submit)], {class: "stack"});
  element.addEventListener("submit", (event) => {
    event.preventDefault();
    act(submit, () => action(new FormData(element), element));
  });
  return element;
}
function channelPath() {
  if (!channelPicker.value) throw new Error("Select an active channel or create one in Channels.");
  return `/api/channels/${encodeURIComponent(channelPicker.value)}`;
}
async function refreshChannels(preferred = channelPicker.value) {
  ({channels} = await api("/api/channels"));
  channelPicker.replaceChildren(option("", "Choose a channel"), ...channels.map((c) => option(c.channel_id, c.name)));
  channelPicker.value = channels.some((c) => c.channel_id === preferred) ? preferred : "";
}
const views = {
  async overview() {
    const state = await api("/api/workspace/status");
    return [
      node("div", [
        card("Channels", [node("h3", channels.length), button("Manage channels", () => navigate("channels"), true)]),
        card("Research", [paragraph(state.vidiq_configured ? "vidIQ research enabled" : state.youtube_configured ? "YouTube search configured" : "Connect a research provider for live results"),
          button("Open Niche Finder", () => navigate("research"), true)]),
        card("Production", [paragraph(state.video_export), button("Open Production Director", () => navigate("projects"), true)]),
      ], {class: "grid"}),
      card("System health", table(["Service", "Status"], [
        ["Database", state.database], ["Artifact archive", state.archive],
        ["Free disk", `${(state.disk_free_bytes / 1024 ** 3).toFixed(1)} GiB`],
        ["Host RAM available", state.memory_bytes.MemAvailable ? `${Math.round(state.memory_bytes.MemAvailable / 1024 ** 2)} MiB` : "Unavailable"],
        ["Host swap available", state.memory_bytes.SwapFree !== undefined ? `${Math.round(state.memory_bytes.SwapFree / 1024 ** 2)} MiB` : "Unavailable"],
        ["Free workspace inodes", prettyNumber(state.inodes_free)],
        ["Queue dispatch", state.dispatch_ready === false ? `Waiting for ${state.blocked_by.join(", ")}` : "Ready"],
        ["Host CPU load (1 min)", state.cpu_load ? state.cpu_load[0].toFixed(2) : "Unavailable"],
      ])),
    ];
  },
  async research() {
    const [saved, observations] = await Promise.all([api("/api/research/niches"), api("/api/research/observations")]);
    const results = node("div");
    return [
      card("vidIQ niche research", vidiqForm("keywords")),
      card("YouTube public search", searchForm(results)),
      results,
      card("Assess an opportunity", assessmentForm(saved.weights, observations)),
      card("Saved provider observations", observationTable(observations)),
      card("Compare saved niches", table(["Niche", "Region / language", "Score", "Coverage", "Evidence"],
        saved.niches.map((n) => [
          n.query.topic, `${n.query.region} / ${n.query.language}`,
          n.scoring.score ?? "Unrated", `${n.scoring.coverage_percent}%`,
          detail("Assessment", {criteria: n.assessments, notes: n.notes, method: n.scoring.method}),
        ]))),
    ];
  },
  async trends() {
    const results = node("div");
    const breakoutResults = node("div");
    return [
      card("vidIQ trends and outliers", vidiqForm("trends")),
      card("Recent YouTube videos", [paragraph("Search recent uploads by views or date. The result reflects the selected topic, time window and region."),
        searchForm(results, {days: 30, order: "viewCount"})]),
      results,
      card("Analyze independent observations", [paragraph("Upload a JSON export you have permission to analyze. The app compares a video with other uploads from its channel, age band and format."),
        node("details", [node("summary", "Import JSON format"), node("pre", JSON.stringify({
          source: "Authorized creator analytics export", licensed_for_analysis: true, collected_at: "2026-12-10T00:00:00Z",
          records: [{channel: "Channel A", title: "Video title", published_at: "2026-12-01T00:00:00Z",
            views: 320, subscribers: 220, duration_seconds: 90, topic: "Topic", format: "short"}],
        }, null, 2))]),
        form(field("Observations JSON", input("observations", {type: "file", accept: "application/json,.json", required: ""})),
          async (data) => {
            const file = data.get("observations");
            if (file.size > 500000) throw new Error("The observations file must be smaller than 500 kB.");
            const analysis = await api("/api/research/observations/analyze", "POST", JSON.parse(await file.text()));
            breakoutResults.replaceChildren(card("Breakout analysis", [
              paragraph(analysis.method),
              table(["Video", "Channel", "Views/day", "Views/subscriber", "Breakout"], analysis.videos.map((v) => [
                v.title, v.channel, v.views_per_day, v.view_subscriber_ratio ?? "Unavailable", v.breakout_ratio ?? "Insufficient baseline",
              ])),
              detail("Channels, sampled topics and brief candidates", {
                channels: analysis.channels, topics: analysis.topics, candidates: analysis.brief_candidates,
              }),
            ]));
          }, "Analyze observations")]),
      breakoutResults,
    ];
  },
  async competitors() {
    const results = node("div");
    return [card("vidIQ competitor and channel research", vidiqForm("competitors")),
      card("Public channel uploads", form(
      field("YouTube channel ID", input("id", {placeholder: "UC…", required: "", maxlength: 24})),
      async (data) => {
        const info = await api(`/api/research/competitors/${encodeURIComponent(data.get("id").trim())}`);
        results.replaceChildren(card(info.channel.title, [
          paragraph(`${prettyNumber(info.channel.subscribers)} subscribers · ${prettyNumber(info.channel.public_videos)} public uploads · YouTube`),
          paragraph(info.sample), renderVideos(info.videos),
        ]));
      }, "Look up channel")), results];
  },
  async ideas() {
    const {niches} = await api("/api/research/niches");
    return card("Saved video ideas", table(["Niche", "Idea", "Format", "Action"], niches.flatMap((n) => n.ideas.map((idea) => [
      n.query.topic, [node("strong", idea.title), paragraph(idea.audience_question), paragraph(idea.angle)],
      `${idea.format} · ${idea.timing}`,
      button("Use in project", async () => {
        revisedProject = null;
        ideaDraft = {title: idea.title, brief: `${idea.audience_question}\n\n${idea.angle}\n\nEvidence: ${idea.evidence}`, research_id: n.id};
        await navigate("projects");
      }, true),
    ])), "Save an assessment with an idea in Niche Finder."));
  },
  async channels() {
    const existing = channels.find((c) => c.channel_id === channelPicker.value);
    return [
      card("Channel portfolio", table(["Channel", "Niche", "Market", "Action"], channels.map((c) => [
        c.name, c.niche, [c.language, c.target_geography].filter(Boolean).join(" / "),
        button("Edit", async () => { channelPicker.value = c.channel_id; await navigate("channels"); }, true),
      ]))),
      card(existing ? `Edit ${existing.name}` : "Create a channel", channelForm(existing)),
      existing ? card("Add a channel", channelForm(null)) : null,
    ];
  },
  async archive() {
    if (!channelPicker.value) return paragraph("Select an active channel to manage its archive.");
    const base = channelPath();
    const assets = await api(`${base}/assets`);
    return [
      card("Upload an asset", form(field("PNG, JPEG, WAV, MP3 or MP4 · up to 64 MiB",
        input("file", {type: "file", required: "", accept: "image/png,image/jpeg,audio/wav,audio/mpeg,video/mp4"})),
      async (data) => {
        const file = data.get("file");
        await api(`${base}/assets?name=${encodeURIComponent(file.name)}`, "POST", file, file.type);
        await navigate("archive");
        updateNotice("Asset verified and archived.");
      }, "Upload")),
      card("Channel archive", table(["Asset", "Type", "Bytes", "SHA-256"], assets.map((asset) => [
        node("a", asset.name, {href: `${base}/assets/${asset.asset_id}`, target: "_blank", rel: "noopener"}),
        asset.mime, prettyNumber(asset.size), node("code", asset.sha256.slice(0, 16), {title: asset.sha256}),
      ]))),
    ];
  },
  async projects() {
    if (!channelPicker.value) return paragraph("Select an active channel to create a production project.");
    const base = channelPath();
    const [assets, saved, options] = await Promise.all([
      api(`${base}/assets`), api("/api/research/niches"), api(`${base}/production-options`),
    ]);
    return card("Create a production plan", projectForm(base, assets, saved.niches, options));
  },
  async queue(projectId) {
    if (!channelPicker.value) return paragraph("Select an active channel to view its queue.");
    const base = channelPath();
    const jobs = await api(`${base}/projects`);
    const result = node("div", paragraph("Open a project to review its plan, progress and output."));
    if (projectId && jobs.some((job) => job.id === projectId)) await showProject(result, base, projectId);
    return [card("Channel production queue", [
      table(["Project", "Status", "Progress", "Attempts", ""], jobs.map((job) => [
        job.title, job.status, `${Math.round(job.progress * 100)}%`, job.attempt,
        button("Open", () => showProject(result, base, job.id), true),
      ])),
      button("Refresh queue", () => navigate("queue"), true),
    ]), result];
  },
  async usage() {
    const data = await api("/api/workspace/usage");
    return [
      card("Execution history", table(["Worker", "Target", "Job", "State", "Last report", "CPU load", "RAM available", "Disk free"], data.workers.map((w) => [
        w.worker_id, w.target, w.job_id, w.state, w.last_heartbeat_at ? new Date(w.last_heartbeat_at).toLocaleString() : "Unavailable",
        Number.isFinite(w.meta?.cpu_load?.[0]) ? w.meta.cpu_load[0].toFixed(2) : "Unavailable",
        Number.isFinite(w.meta?.memory_kib?.MemAvailable) ? `${Math.round(w.meta.memory_kib.MemAvailable / 1024)} MiB` : "Unavailable",
        Number.isFinite(w.meta?.disk_free_bytes) ? `${(w.meta.disk_free_bytes / 1024 ** 3).toFixed(1)} GiB` : "Unavailable",
      ]))),
      card("Measured compute", table(["Job", "Channel", "Usage", "Incremental compute", "Basis"], data.costs.map((c) => [
        c.job_id, c.channel_id, `${c.quantity.toFixed(2)} ${c.unit}s`, `$${c.amount_usd.toFixed(2)}`, `${c.description} · ${c.basis}`,
      ]))),
    ];
  },
  async inventory() {
    const [data, graph] = await Promise.all([api("/api/catalogue/inventory"), api("/api/graph/status")]);
    const details = node("div");
    return [
      card("Agreed production catalogue", table(["Requested entry", "Catalogue identities", "Evidence note"],
        data.agreed_entries.map((item) => [item.agreed, item.ids.join(", ") || "Identity unresolved", item.identity_note || ""])),
      ),
      card("Engine readiness", table(["Engine", "Type", "Readiness", "Pinned source", "Licence", ""],
        data.catalogue.map((item) => [item.name, item.kind, item.classification_status,
          item.upstream?.commit?.slice(0, 12) || "—",
          item.licensing.repository_license, button("Inspect", async () => {
            const related = graph.connected_to_neo4j ? await api(`/api/graph/aura/engines/${item.engine_id}`) : null;
            details.replaceChildren(card(item.name, [
              item.original_skills?.length ? node("ul", item.original_skills.map((url) =>
                node("li", node("a", url.split("/").slice(-3).join("/"), {href: url, rel: "noopener", target: "_blank"})))) : null,
              detail("Manifest and dependencies", item), related ? detail("Aura relationships", related) : null,
            ]));
          }, true)]))),
      card("Pinned source without a runtime entry", table(["Source", "Revision"], data.upstream_inventory
        .filter((upstream) => !data.catalogue.some((engine) => engine.engine_id === upstream.id))
        .map((upstream) => [node("a", upstream.name, {href: upstream.url, target: "_blank", rel: "noopener"}),
          upstream.commit?.slice(0, 12) || "Unavailable"]))),
      details,
    ];
  },
  async settings() {
    const [data, vid, graph] = await Promise.all([
      api("/api/workspace/status"), api("/api/research/vidiq/status"), api("/api/graph/status"),
    ]);
    const provider = node("div");
    return card("Integrations", [table(["Service", "Status"], [
      ["YouTube Data API", data.youtube_configured ? "Key configured" : "Key required"],
      ["Script drafting", data.reasoning_configured ? "Provider configured" : "Provider and model required"],
      ["vidIQ", vid.connected ? `Connected · ${vid.operations.join(", ")}` : vid.detail || "Key required"],
      ["Neo4j Aura", data.neo4j ? "Connected" : graph.aura.configured ? "Temporarily unavailable" : "Not configured"],
      ["S3 archive", data.archive], ["PostgreSQL", data.database],
      ["Bounded CPU queue", data.compute.bounded_cpu_enabled ? "Enabled" : "Disabled"],
      ["Temporary EC2 workers", data.compute.ec2_dispatch ? "Enabled" : "Unavailable"],
      ["Kaggle GPU", data.compute.kaggle_gpu_verified ? "Production-verified" :
        data.compute.kaggle_configured ? "Credentials configured · awaiting GPU qualification" : "Unavailable"],
    ]),
    node("div", [
      vid.configured ? button("Check vidIQ credits", async () => {
        const data = await api("/api/research/vidiq", "POST", {operation: "balance"});
        provider.replaceChildren(detail("Balance reported by vidIQ", data.result));
      }, true) : null,
      graph.aura.configured ? button("Sync graph to Aura", async () => {
        const sync = await api("/api/graph/aura/sync", "POST", {});
        updateNotice(`Aura projection synced · ${sync.nodes} nodes and ${sync.relationships} relationships`);
      }, true) : null,
      button("List audio providers and voices", async () => {
        provider.replaceChildren(detail("Audio capabilities", await api("/api/audio/capabilities")));
      }, true),
    ], {class: "row"}), provider]);

  },
};

function searchForm(results, defaults = {}) {
  return form([
    field("Topic", input("topic", {required: "", minlength: 2, maxlength: 160})),
    node("div", [
      field("Region", input("region", {value: "US", required: "", pattern: "[A-Z]{2}"})),
      field("Language", input("language", {value: "en", required: ""})),
      field("Lookback days", input("days", {type: "number", min: 7, max: 365, value: defaults.days || 90, required: ""})),
      field("Category ID", input("category", {placeholder: "Any", pattern: "[0-9]{1,4}"})),
      field("Duration", select("duration", [["any", "Any"], ["short", "Under 4 min"], ["medium", "4–20 min"], ["long", "Over 20 min"]])),
      field("Order", select("order", defaults.order
        ? [["viewCount", "Views"], ["date", "Newest"], ["relevance", "Relevance"]]
        : [["relevance", "Relevance"], ["viewCount", "Views"], ["date", "Newest"]])),
    ], {class: "row"}),
  ], async (data) => {
    const query = Object.fromEntries(data);
    query.category = query.category || null;
    const observed = await api("/api/research/search", "POST", query);
    results.replaceChildren(card("YouTube search results", [
      paragraph(`Observed ${new Date(observed.observed_at).toLocaleString()} · ${observed.videos.length} matching videos`),
      renderVideos(observed.videos),
      ...observed.limits.map(paragraph),
      table(["Channel", "Subscribers", "Public videos", ""], observed.channels.map((c) => [
        node("a", c.title, {href: c.url, target: "_blank", rel: "noopener"}), prettyNumber(c.subscribers),
        prettyNumber(c.public_videos), button("Investigate", async () => {
          await navigate("competitors");
          page.querySelector('input[name="id"]').value = c.id;
          page.querySelector('form button[type="submit"]').click();
        }, true),
      ])),
    ]));
  }, "Search YouTube");
}
function renderVideos(videos) {
  return table(["Video", "Published", "Duration", "Views", "Likes", "Comments"], videos.map((v) => [
    [v.thumbnail?.startsWith("https://i.ytimg.com/") ? node("img", null, {src: v.thumbnail, alt: "", class: "thumb", loading: "lazy"}) : null,
      node("div", node("a", v.title, {href: v.url, target: "_blank", rel: "noopener"})), node("small", v.channel)],
    v.published_at.slice(0, 10), v.duration.replace(/^PT/, "").toLowerCase(),
    prettyNumber(v.views), prettyNumber(v.likes), prettyNumber(v.comments),
  ]));
}
function assessmentForm(weights, observations = []) {
  return form([
    paragraph("Use independent observations and cite your evidence. A higher rating means more favorable conditions for a new channel."),
    node("div", [field("Niche", input("topic", {required: "", maxlength: 160})),
      field("Region", input("region", {required: "", value: "US", pattern: "[A-Z]{2}"})),
      field("Language", input("language", {required: "", value: "en"}))], {class: "row"}),
    node("details", [node("summary", "Rate opportunity criteria"), ...Object.entries(weights).map(([criterion, weight]) =>
      node("fieldset", [
        node("legend", `${feature(criterion)} · ${weight}% weight`),
        node("div", [
          field("Rating (0–5)", input(`${criterion}_rating`, {type: "number", min: 0, max: 5})),
          field("Basis", select(`${criterion}_basis`, [["observation", "Observation"], ["estimate", "Estimate"], ["assumption", "Assumption"]])),
          field("Evidence URL", input(`${criterion}_url`, {type: "url"})),
        ], {class: "row"}),
        field("Rationale", input(`${criterion}_reason`, {maxlength: 1000})),
      ])
    )]),
    field("Research notes", textarea("notes")),
    observations.length ? field("Link an existing provider observation", select("observation_id", [
      ["", "None"], ...observations.map((o) => [o.id, `${o.topic} · ${o.operation}`]),
    ])) : null,
    node("details", [node("summary", "Save a video idea"),
      field("Working title", input("idea_title", {maxlength: 200})), field("Audience question", textarea("idea_question")),
      field("Distinct angle", textarea("idea_angle")), field("Evidence or content gap", textarea("idea_evidence")),
      node("div", [
        field("Format", select("idea_format", [["long-form", "Long-form"], ["short", "Short"], ["series", "Series"]])),
        field("Timing", select("idea_timing", [["evergreen", "Evergreen"], ["emerging", "Emerging"], ["time-sensitive", "Time-sensitive"]])),
      ], {class: "row"}),
    ]),
  ], async (data) => {
    const assessments = {};
    for (const key of Object.keys(weights)) {
      if (data.get(`${key}_rating`) === "") continue;
      assessments[key] = {rating: Number(data.get(`${key}_rating`)), reason: data.get(`${key}_reason`),
        basis: data.get(`${key}_basis`), source_url: data.get(`${key}_url`) || null};
    }
    const ideas = data.get("idea_title") ? [{
      title: data.get("idea_title"), audience_question: data.get("idea_question"), angle: data.get("idea_angle"),
      evidence: data.get("idea_evidence"), format: data.get("idea_format"), timing: data.get("idea_timing"),
    }] : [];
    await api("/api/research/niches", "POST", {query: {topic: data.get("topic"), region: data.get("region"),
      language: data.get("language")}, notes: data.get("notes"), assessments, ideas,
      observations: data.get("observation_id") ? [data.get("observation_id")] : []});
    await navigate("research");
    updateNotice("Assessment saved.");
  }, "Save assessment");
}
function channelForm(existing) {
  const values = existing || {};
  const attributes = [
    ["name", "Channel name"], ["niche", "Niche"], ["target_audience", "Target audience"],
    ["language", "Language"], ["target_geography", "Target geography"], ["branding", "Branding"],
    ["visual_identity", "Visual identity"], ["tone", "Narration tone"], ["script_style", "Script style"],
    ["content_strategy", "Content strategy"], ["monetization_goals", "Monetization goals"],
  ];
  return form([
    node("div", [
      field("Channel ID", input("channel_id", {value: values.channel_id, required: "", readonly: existing ? "" : undefined,
        pattern: "[a-z0-9][a-z0-9_-]{1,63}", placeholder: "my-channel"})),
      ...attributes.map(([name, label]) => field(label, input(name, {value: values[name] || (name === "language" ? "en" : ""),
        required: name === "name" ? "" : undefined, maxlength: 350}))),
    ], {class: "grid"}),
    node("details", [node("summary", "Output, voice, publishing and QA preferences"),
      field("Advanced channel preferences", textarea("preferences", JSON.stringify({
        default_output: values.default_output,
        narration_voice_profile: values.narration_voice_profile,
        publishing: values.publishing,
        qa_requirements: values.qa_requirements,
        budget_per_video_usd: values.budget_per_video_usd,
        monthly_budget_usd: values.monthly_budget_usd,
      }, null, 2))),
    ]),
  ], async (data) => {
    const edited = Object.fromEntries(data);
    const preferences = JSON.parse(edited.preferences || "{}");
    delete edited.preferences;
    const payload = {...values, ...edited, ...preferences};
    await api(existing ? `/api/channels/${existing.channel_id}` : "/api/channels", existing ? "PUT" : "POST", payload);
    await refreshChannels(payload.channel_id);
    await navigate("channels");
    updateNotice("Channel profile saved.");
  });
}

function projectForm(base, assets, niches, options) {
  const sceneList = node("div");
  const result = node("div");
  const images = assets.filter((a) => a.mime.startsWith("image/") || a.mime === "video/mp4");
  const draft = revisedProject?.base === base ? revisedProject.request : ideaDraft || {};
  const originalScenes = new WeakMap();
  const originalLayers = new WeakMap();
  const audio = assets.filter((asset) => asset.mime.startsWith("audio/"));
  const soundtracks = node("div");
  const methods = new Set(options.engines.flatMap((engine) => engine.methods));
  function addLayer(overlayList, original = {}) {
    if (overlayList.children.length >= 4) throw new Error("A scene can have up to four overlay layers.");
    const layer = node("div", [
      field("Image or clip", select("layer_image", images.map((a) => [a.asset_id, a.name]))),
      ...[["x", "Center X", 0.5, 0, 1], ["y", "Center Y", 0.5, 0, 1],
        ["scale", "Scale", 0.5, 0.05, 3], ["opacity", "Opacity", 1, 0, 1]].map(([name, label, value, min, max]) =>
        field(label, input(name, {type: "number", value: original.position?.[name] ?? value, min, max, step: 0.01}))),
    ], {class: "row", "data-layer": ""});
    layer.append(field("Layer keyframes JSON (optional)", textarea("keyframes",
      original.keyframes?.length ? JSON.stringify(original.keyframes) : "")),
    button("Remove layer", () => layer.remove(), true));
    if (original.asset_id) layer.querySelector('[name="layer_image"]').value = original.asset_id;
    originalLayers.set(layer, original);
    overlayList.append(layer);
  }
  function addTrack(original = {}) {
    if (soundtracks.children.length >= 6) throw new Error("Use up to six audio tracks.");
    const track = node("div", [
      field("Audio asset", select("asset_id", audio.map((a) => [a.asset_id, a.name]))),
      field("Role", select("role", [["music", "Mixed music"], ["instrumental", "Instrumental stem"],
        ["vocals", "Vocal stem"], ["sfx", "Sound effect"]])),
      field("Offset (seconds)", input("offset_seconds", {type: "number", min: 0, max: 299.9,
        step: "any", value: original.offset_seconds ?? 0})),
      field("Volume (0–1)", input("volume", {type: "number", min: 0, max: 1,
        step: "any", value: original.volume ?? 0.3})),
      field("Duck under narration", select("ducking", [["true", "Yes"], ["false", "No"]])),
    ], {class: "row"});
    if (original.asset_id) track.querySelector('[name="asset_id"]').value = original.asset_id;
    track.querySelector('[name="role"]').value = original.role || "music";
    track.querySelector('[name="ducking"]').value = String(original.ducking ?? true);
    track.append(button("Remove", () => track.remove(), true));
    soundtracks.append(track);
  }
  function scene(beat = {}) {
    const overlayList = node("div");
    const layout = node("fieldset", [
      node("legend", "Scene"),
      field("Story beat", input("beat", {required: "", maxlength: 1200, value: beat.beat})),
      node("div", [
        field("Duration (seconds)", input("seconds", {type: "number", value: beat.seconds || 3, min: 0.5, max: 30, step: "any", required: ""})),
        field("Visual purpose", select("purpose", [
          ["establishing", "Establishing shot"], ["character_reaction", "Character reaction"],
          ["object_focus", "Object focus"], ["explanation", "Explanation"], ["emotional", "Emotional beat"], ["tension", "Tension"],
        ])),
        field("Background image or clip", select("image", [
          ["", "No uploaded background"], ...images.map((a) => [a.asset_id, a.name])])),
        field("Transition in", select("transition", [["cut", "Cut"], ["fade", "Fade"], ["xfade", "Crossfade"], ["wipe", "Wipe"], ["dissolve", "Dissolve"]])),
        field("Overlap (seconds)", input("overlap", {type: "number",
          value: beat.transition?.duration_seconds || 0.25, min: 0.05, max: 13.5, step: "any"})),
      ], {class: "row"}),
      node("details", [
        node("summary", "Generate scene artwork"),
        field("Visual method", select("art_method", [
          ["", "Use uploaded media"], ["auto", "Compare artwork methods"], ["diagram", "Numbered flow diagram"],
          ["wireframe", "3D wireframe illustration"], ["card", "Designed title card"],
          ["chart", "Animated data chart (EC2)"], ["character", "Stickman character scene (EC2)"],
          ["vinyl", "Paper Vinyl beat animation (EC2)"],
          ["collage", "Vox paper collage (EC2)"],
          ["motion_title", "Animated title (HyperFrames or Remotion)"], ["orbit", "3D orbit scene (worker)"],
          ["geometry", "Right-triangle geometry (Manim)"],
          ["art_motion", "Huashu timed graphic"], ["drawn_story", "Hand-drawn illustration reveal"],
          ["cartoon", "Cartoon rig"], ["styx3d", "3D Stickman"], ["scenic_route", "Scenic map route"],
          ["painted", "Painted landscape motion"],
        ].filter(([method]) => !method || method === "auto" || methods.has(method) || method === beat.graphic?.method))),
        field("Artwork heading (defaults to story beat)", input("art_title", {maxlength: 120, value: beat.graphic?.title})),
        field("Labels, one per line", textarea("art_labels", beat.graphic?.labels?.join("\n") || "")),
        field("Accent color", input("art_accent", {type: "color", value: beat.graphic?.accent || "#74e2b8"})),
        field("Chart values, one label = number per line", textarea("chart_data",
          beat.graphic?.chart?.map(({label, value}) => `${label} = ${value}`).join("\n") || "")),
        field("Chart units", input("chart_units", {maxlength: 38, value: beat.graphic?.units || ""})),
        field("Illustration plate", select("source_image", [["", "Choose an illustration"], ...images.filter((a) => a.mime.startsWith("image/")).map((a) => [a.asset_id, a.name])])),
        field("Map points JSON", textarea("route", beat.graphic?.route?.length ? JSON.stringify(beat.graphic.route) : "")),
        field("Existing character ID", input("character_id", {maxlength: 48, value: beat.character_id})),
        field("Reveal cue times in seconds, one per line", textarea("vinyl_beats",
          beat.graphic?.beats?.map((cue) => cue.seconds).join("\n") || "")),
        field("Character direction", select("character_preset", [
          ["", "No character direction"], ["room:observe:wide", "Observe from a wide shot"],
          ["street:walk:follow", "Walk and follow"], ["hall:react:push_in", "React during a push-in"],
        ])),
        field("Capability hints for catalogue search", input("capability_hints", {
          maxlength: 300, value: beat.capability_hints?.join(", "), placeholder: "3d_character_animation, scientific_visualization",
        })),
        field("Lock visual engine ID (optional)", input("locked_engine", {maxlength: 64, value: beat.locked_engine})),
      ]),
      node("details", [
        node("summary", "Camera keyframes and image layers"),
        field("Custom camera JSON (optional)", textarea("camera", beat.camera ? JSON.stringify(beat.camera) : "")),
        overlayList,
        images.length ? button("Add image layer", () => addLayer(overlayList), true) : null,
      ]),
    ], {"data-scene": ""});
    layout.append(button("Remove scene", () => {
      if (sceneList.children.length > 1) layout.remove();
    }, true));
    if (beat.purpose) layout.querySelector('[name="purpose"]').value = beat.purpose;
    if (beat.graphic?.character) {
      const c = beat.graphic.character;
      const preset = [c.setting, c.action, c.framing].join(":");
      const dropdown = layout.querySelector('[name="character_preset"]');
      if (![...dropdown.options].some((option) => option.value === preset)) {
        dropdown.append(node("option", "Keep supplied character direction", {value: preset}));
      }
      dropdown.value = preset;
    }
    layout.querySelector('[name="image"]').value = beat.assets?.[0]?.asset_id || "";
    layout.querySelector('[name="art_method"]').value = beat.graphic?.method || "";
    layout.querySelector('[name="source_image"]').value = beat.graphic?.source_image || "";
    layout.querySelector('[name="transition"]').value = beat.transition?.type || "cut";
    for (const layer of beat.assets?.slice(1) || []) addLayer(overlayList, layer);
    originalScenes.set(layout, beat);
    sceneList.append(layout);
  }
  for (const beat of draft.scenes?.length ? draft.scenes : [{}]) scene(beat);
  for (const track of draft.soundtracks || []) addTrack(track);
  const research = select("research_id", [["", "None"], ...niches.map((n) => [n.id, n.query.topic])]);
  research.value = draft.research_id || "";
  const project = form([
    field("Project title", input("title", {required: "", value: draft.title})),
    field("Brief", textarea("brief", draft.brief || "")),
    field("Script (optional)", textarea("script", draft.script || "")),
    node("details", [node("summary", "Optional timed speech synthesis"),
      paragraph("Choose standard Amazon Polly voices and give each line a window. A supplied narration file takes precedence only when timed speech is omitted."),
      field("Voice line JSON", textarea("voice_lines", draft.voice_lines?.length ? JSON.stringify(draft.voice_lines, null, 2) : "")),
      node("small", 'Example: [{"text":"A cube has six faces.","voice":"Joanna","start_seconds":0,"end_seconds":4}]'),
    ]),
    node("details", [node("summary", "Timed captions (optional)"),
      field("Caption cue JSON", textarea("captions", draft.captions?.length ? JSON.stringify(draft.captions, null, 2) : "")),
      node("small", 'Example: [{"start_seconds":0,"end_seconds":2,"text":"Opening line"}]'),
    ]),
    node("div", [
      field("Niche assessment", research),
      field("Strategy choice", select("strategy_index", [["0", "Top scored"], ["1", "Alternative 1"], ["2", "Alternative 2"]])),
      field("Compute", select("compute", [["auto", "Recommended"], ["bounded_cpu", "Bounded coordinator CPU"],
        ...(options.cpu_workers ? [["ec2_cpu", "Temporary EC2 CPU"]] : []),
        ...(options.gpu_workers ? [["kaggle_gpu", "Kaggle GPU for compatible scenes"]] : [])])),
      field("Output orientation", select("orientation", [["channel", "Channel default"], ["landscape", "Landscape"], ["portrait", "Portrait"]])),
      field("Narration file", select("narration", [["", "No narration"], ...assets.filter((a) => a.mime.startsWith("audio/")).map((a) => [a.asset_id, a.name])])),
    ], {class: "row"}),
    audio.length ? node("details", [node("summary", "Music and sound effects"),
      soundtracks, button("Add audio track", () => addTrack(), true),
    ]) : null,
    sceneList,
    node("div", button("Add scene", () => {
      if (sceneList.children.length >= 30) throw new Error("Each project can have up to 30 scenes.");
      scene();
    }, true)),
  ], async (data) => {
    const scenes = Array.from(sceneList.children, (item) => {
      const value = (key) => item.querySelector(`[name="${key}"]`).value;
      const art = value("art_method");
      const image = value("image");
      const original = originalScenes.get(item);
      const background = original.assets?.[0];
      const layers = image ? [background?.asset_id === image ? background : {asset_id: image}] : [];
      const graphic = art ? {method: art, title: value("art_title") || value("beat").slice(0, 120),
        labels: value("art_labels").split("\n").map((x) => x.trim()).filter(Boolean), accent: value("art_accent")} : null;
      if (graphic) {
        graphic.source_image = value("source_image") || null;
        graphic.route = value("route").trim() ? JSON.parse(value("route")) : [];
        graphic.chart = value("chart_data").split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
          const split = line.lastIndexOf("=");
          const number = line.slice(split + 1).trim();
          if (split <= 0 || !number || !Number.isFinite(Number(number))) {
            throw new Error("Enter chart values as label = number.");
          }
          return {label: line.slice(0, split).trim(), value: Number(number)};
        });
        graphic.units = value("chart_units");
        graphic.beats = value("vinyl_beats").split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
          const seconds = Number(line);
          if (!Number.isFinite(seconds)) throw new Error("Enter one Paper Vinyl beat time per line.");
          return {seconds, strength: original.graphic?.beats?.find((cue) => cue.seconds === seconds)?.strength || 1};
        });
        const [setting, action, framing] = value("character_preset").split(":");
        if (setting) graphic.character = {setting, action, framing, mood: original.graphic?.character?.mood || "dusk"};
      }
      for (const layer of item.querySelectorAll("[data-layer]")) {
        const previous = originalLayers.get(layer);
        const position = {...previous.position, fit: previous.position?.fit || "contain"};
        for (const key of ["x", "y", "scale", "opacity"]) {
          position[key] = Number(layer.querySelector(`[name="${key}"]`).value);
        }
        const keyframes = layer.querySelector('[name="keyframes"]').value.trim();
        layers.push({...previous, asset_id: layer.querySelector('[name="layer_image"]').value, position,
          keyframes: keyframes ? JSON.parse(keyframes) : []});
      }
      const transition = value("transition");
      return {beat: value("beat"), seconds: Number(value("seconds")), purpose: value("purpose"), assets: layers, graphic,
        character_id: value("character_id").trim() || null,
        suggested_engines: original.suggested_engines || [], direction: original.direction || "",
        capability_hints: value("capability_hints").split(",").map((part) => part.trim()).filter(Boolean),
        locked_engine: value("locked_engine").trim() || null,
        transition: {type: transition, easing: original.transition?.easing,
          duration_seconds: transition === "cut" ? 0 : Number(value("overlap"))},
        camera: value("camera").trim() ? JSON.parse(value("camera")) : null};
    });
    const payload = Object.fromEntries(["title", "brief", "script", "narration", "orientation", "research_id", "compute"]
      .map((key) => [key, data.get(key)]));
    payload.narration ||= null;
    payload.research_id ||= null;
    payload.strategy_index = Number(data.get("strategy_index"));
    payload.voice_lines = data.get("voice_lines").trim() ? JSON.parse(data.get("voice_lines")) : [];
    payload.captions = data.get("captions").trim() ? JSON.parse(data.get("captions")) : [];
    payload.soundtracks = Array.from(soundtracks.children, (track) => {
      const get = (key) => track.querySelector(`[name="${key}"]`).value;
      return {asset_id: get("asset_id"), role: get("role"), volume: Number(get("volume")),
        offset_seconds: Number(get("offset_seconds")), ducking: get("ducking") === "true"};
    });
    const job = await api(`${base}/projects`, "POST", {...payload, scenes});
    ideaDraft = null;
    revisedProject = null;
    await showProject(result, base, job.id);
    result.scrollIntoView({behavior: "smooth"});
  }, "Prepare plan");
  for (const key of ["compute", "orientation", "narration", "strategy_index"]) {
    if (draft[key] !== undefined && draft[key] !== null) project.elements.namedItem(key).value = draft[key];
  }
  const directorSeconds = input("director_seconds", {type: "number", value: 30, min: 5, max: 300});
  const directorScenes = input("director_scenes", {type: "number", value: 4, min: 1, max: 30});
  const directorNarration = select("director_narration", [["off", "No narration"], ["on", "Synthesize narration"]]);
  return [project, options.drafting ? node("details", [
    node("summary", "Plan from a brief"),
    paragraph("Uses the channel and available engines to draft an editable script and scenes. Rendering requires approval."),
    field("Target seconds", directorSeconds),
    field("Scenes", directorScenes),
    field("Narration", directorNarration),
    button("Prepare production from brief", async () => {
      const job = await api(`${base}/projects/from-brief`, "POST", {
        brief: project.elements.namedItem("brief").value,
        research_id: project.elements.namedItem("research_id").value || null,
        compute: project.elements.namedItem("compute").value,
        duration_seconds: Number(directorSeconds.value),
        scene_count: Number(directorScenes.value),
        include_narration: directorNarration.value === "on",
      });
      await showProject(result, base, job.id);
      result.scrollIntoView({behavior: "smooth"});
    }),
    button("Generate draft", async () => {
      const currentBrief = project.elements.namedItem("brief").value;
      const generated = await api(`${base}/script-draft`, "POST", {
        brief: currentBrief, duration_seconds: 30, scene_count: 4,
      });
      project.elements.namedItem("title").value ||= generated.title;
      project.elements.namedItem("script").value = generated.script;
      sceneList.replaceChildren();
      for (const beat of generated.scenes) scene(beat);
      updateNotice("Draft ready. Review the script, scene beats and asset selections.");
    }, true),
  ]) : null, result];
}

async function showProject(target, base, jobId) {
  const request = ++projectRequest;
  clearTimeout(projectTimer);
  const job = await api(`${base}/projects/${jobId}`);
  if (request !== projectRequest) return;
  const control = (label, action) => button(label, async () => {
    await api(`${base}/projects/${job.id}/control`, "POST", {action, plan_id: job.plan_id});
    await showProject(target, base, jobId);
  }, action !== "approve");
  const actions = [button("Refresh status", () => showProject(target, base, jobId), true)];
  if (activeView === "queue") {
    const params = new URLSearchParams({channel: channelPicker.value, project: jobId});
    actions.push(node("a", "Open project link", {href: `/?${params}`}));
  }
  if (job.request) actions.push(button("Prepare a revised plan", async () => {
    revisedProject = {base, request: job.request};
    await navigate("projects");
  }, true));
  if (job.status === "AWAITING_APPROVAL") actions.push(control("Approve and queue", "approve"));
  if (job.status === "FAILED" && job.attempt < 3) actions.push(control("Retry", "retry"));
  if (!["COMPLETED", "CANCELLED"].includes(job.status)) actions.push(control("Cancel", "cancel"));
  const artifact = job.result?.artifact;
  const results = [];
  if (artifact) {
    const url = `${base}/assets/${artifact.asset_id}`;
    results.push(node("video", null, {controls: "", preload: "metadata", src: url}),
      node("p", node("a", "Open archived MP4", {href: url, target: "_blank", rel: "noopener"})));
  }
  if (job.result?.supporting?.length) {
    results.push(node("ul", job.result.supporting.map((file) =>
      node("li", node("a", file.name, {
        href: `${base}/assets/${file.asset_id}`, target: "_blank", rel: "noopener",
      })))));
  }
  if (job.status === "COMPLETED") {
    const editorial = await api(`${base}/projects/${jobId}/creative-review`);
    results.push(card("Creative review", [
      editorial.automated_observations ? detail("Measured visual and rhythm observations", editorial.automated_observations) : null,
      table(["Reviewer", "Evidence", "Recommendation", "Findings"], editorial.reviews.map((review) => [
        review.reviewer, feature(review.observed), feature(review.recommendation),
        review.findings.map((line) => `${line.second == null ? "" : `${line.second}s · `}${line.finding}`).join(" / "),
      ])),
      form([
        field("Evidence reviewed", select("observed", [["video_and_audio", "Video and audio"], ["video", "Video"], ["contact_sheet", "Contact sheet"]])),
        field("Area", select("area", ["story", "hook", "visuals", "continuity", "motion", "pacing", "camera", "audio", "brief", "reference"].map((s) => [s, feature(s)]))),
        field("Finding", textarea("finding")),
        field("Recommendation", select("recommendation", [["needs_review", "Needs more review"], ["revise", "Revise"], ["ready_for_operator", "Ready for operator"]])),
      ], async (data) => {
        const recommendation = data.get("recommendation");
        await api(`${base}/projects/${jobId}/creative-review`, "POST", {artifact_sha256: artifact.sha256,
          reviewer: "human", observed: data.get("observed"), recommendation,
          findings: [{area: data.get("area"), finding: data.get("finding"), severity: recommendation === "revise" ? "revision" : "note"}]});
        await showProject(target, base, jobId);
        updateNotice("Creative review saved to this export.");
      }, "Save creative review"),
    ]));
    results.push(card("Production feedback", form([
      field("Rating (1–5)", input("rating", {type: "number", min: 1, max: 5, value: 4, required: ""})),
      field("What worked or should change?", textarea("note")),
    ], async (data) => {
      await api(`${base}/projects/${jobId}/feedback`, "POST", {rating: Number(data.get("rating")), note: data.get("note")});
      updateNotice("Saved to this channel's production feedback.");
    })));
  }
  if (job.result?.qa) {
    const qa = job.result.qa;
    results.push(table(["QA check", "Result"], Object.entries(qa.checks).map(([key, pass]) =>
      [feature(key), pass ? "Pass" : "Fail"])),
    paragraph(`Review manually: ${qa.review_required.join(", ")}.`));
  }
  target.replaceChildren(card(job.title, [
    paragraph(`${job.status} · ${Math.round(job.progress * 100)}% · Attempt ${job.attempt}`),
    job.error ? paragraph(job.error) : null,
    job.plan ? paragraph(job.plan.selection_reason) : null,
    node("div", actions, {class: "row"}),
    ...results,
    job.plan?.hybrid ? card("Scene strategy comparison", [
      paragraph(job.plan.hybrid.scoring),
      table(["Alternative", "Predicted score", "Scene methods"], job.plan.hybrid.alternatives.map((candidate) => [
        candidate.index === job.plan.hybrid.strategy.index ? "Selected" : `Alternative ${candidate.index}`,
        candidate.predicted_score, candidate.scenes.map((scene) => `${scene.scene_id} · ${scene.method} · ${scene.engine}`).join(", "),
      ])),
      detail("Engine candidates and readiness", job.plan.hybrid.candidates),
      Object.keys(job.plan.hybrid.creative_references || {}).length ? node("ul",
        Object.entries(job.plan.hybrid.creative_references).map(([engine, reference]) => node("li", [
          node("a", feature(engine.replaceAll("-", " ")), {href: reference.source, target: "_blank", rel: "noopener"}),
          ` · ${reference.guidance}`,
        ]))) : null,
    ]) : null,
    detail("Production plan and scene instructions", job.plan),
    table(["Event", "Status", "Time"], job.events.map((event) => [
      event.message, event.status, new Date(event.at).toLocaleString(),
    ])),
  ]));
  if (["QUEUED", "RUNNING", "QA", "UPLOADING"].includes(job.status)) {
    projectTimer = setTimeout(() => {
      if (target.isConnected) showProject(target, base, jobId).catch((err) => updateNotice(err.message, true));
    }, 5000);
  }
}

async function navigate(view, projectId) {
  clearTimeout(projectTimer);
  ++projectRequest;
  const current = ++runId;
  activeView = view;
  for (const b of document.querySelectorAll("[data-view]")) {
    if (b.dataset.view === view) {
      b.setAttribute("aria-current", "page");
      document.querySelector("#heading").textContent = b.textContent;
    } else b.removeAttribute("aria-current");
  }
  updateNotice();
  page.replaceChildren(paragraph("Loading…"));
  try {
    await initialChannels;
    if (current !== runId) return;
    const content = await views[view](projectId);
    if (current === runId) {
      page.replaceChildren(...[content].flat(Infinity).filter(Boolean));
    }
  } catch (error) {
    if (current === runId) {
      page.replaceChildren();
      updateNotice(error.message, true);
    }
  }
}
for (const b of document.querySelectorAll("[data-view]")) b.addEventListener("click", () => navigate(b.dataset.view));
channelPicker.addEventListener("change", () => {
  sessionStorage.setItem("video-os-channel", channelPicker.value);
  navigate(activeView);
});
const startup = new URLSearchParams(window.location.search);
const initialChannels = refreshChannels(startup.get("channel") || sessionStorage.getItem("video-os-channel") || "");
initialChannels.then(() => {
  if (runId === 0) {
    const projectId = startup.get("project");
    if (projectId && channelPicker.value) navigate("queue", projectId);
    else navigate("overview");
  }
}).catch((err) => updateNotice(err.message, true));

function vidiqForm(mode) {
  const result = node("div");
  const choices = [["keywords", "Keyword research"], ["competitors", "Competitor discovery"],
    ["trends", "Trending videos"], ["outliers", "Breakout videos"], ["channel", "Channel growth"]];
  const operations = select("operation", choices);
  operations.value = mode;
  const defaults = node("div", [
    field("Research operation", operations),
    field("Topic", input("topic", {maxlength: 150})),
    field("YouTube channel ID (channel growth)", input("channel", {pattern: "UC[A-Za-z0-9_-]{22}"})),
    field("Region", input("region", {value: "US", pattern: "[A-Z]{2}", required: ""})),
    field("Language", input("language", {value: "en", pattern: "[a-z]{2,3}", required: ""})),
    field("Trending format", select("duration", [["long", "Long-form"], ["short", "Shorts"]])),
  ], {class: "row"});
  return [paragraph("Runs one read-only vidIQ request. Research can use credits from your vidIQ balance."),
    form(defaults, async (data) => {
      const observation = await api("/api/research/vidiq", "POST", {
        operation: data.get("operation"), topic: data.get("topic"), channel_id: data.get("channel") || null,
        region: data.get("region"), language: data.get("language"), duration: data.get("duration"),
      });
      result.replaceChildren(renderObservation(observation));
      updateNotice("Saved this vidIQ observation.");
    }, "Run vidIQ research"), result];
}

function renderObservation(observation) {
  const payload = observation.result;
  const arrays = payload && typeof payload === "object" ? Object.entries(payload).filter(([, values]) =>
    Array.isArray(values) && values.some((row) => row && typeof row === "object")) : [];
  return card(`vidIQ · ${observation.operation}`, [
    paragraph(`Provider report · ${new Date(observation.observed_at).toLocaleString()} · Credits ${observation.credits_used ?? "not reported"}`),
    ...readProviderTables(payload?.text),
    ...arrays.slice(0, 3).map(([name, values]) => {
      const fields = [...new Set(values.slice(0, 6).flatMap((item) => item && typeof item === "object" ?
        Object.keys(item).filter((key) => ["number", "string", "boolean"].includes(typeof item[key])) : []))].slice(0, 7);
      return fields.length ? node("div", [node("h3", feature(name)), table(fields.map(feature),
        values.slice(0, 15).map((item) => fields.map((key) => item?.[key] ?? "—")))]) : null;
    }),
    detail("Observation data and provenance", observation),
  ]);
}

function observationTable(rows) {
  const selected = node("div");
  return [table(["Topic", "Provider", "Research", "Credits", ""], rows.map((row) => [
    row.topic, row.provider, row.operation, row.credits_used ?? "Unreported",
    button("Revisit", async () => selected.replaceChildren(renderObservation(
      await api(`/api/research/observations/${row.id}`))), true),
  ])), selected];
}


function readProviderTables(text) {
  if (typeof text !== "string" || !text.includes("|")) return [];
  const lines = text.split("\n");
  const sections = [];
  let title = "Provider results";
  const split = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((part) => part.trim());
  for (let index = 0; index < lines.length - 1; index++) {
    if (lines[index].startsWith("#")) title = lines[index].replace(/^#+\s*/, "");
    if (!lines[index].trim().startsWith("|") || !/^\s*\|[\s|:-]+\|\s*$/.test(lines[index + 1])) continue;
    const headers = split(lines[index]);
    const rows = [];
    index += 2;
    while (index < lines.length && lines[index].trim().startsWith("|")) {
      if (rows.length < 20) rows.push(split(lines[index]));
      index++;
    }
    sections.push(node("div", [node("h3", title), table(headers, rows)]));
    index--;
    if (sections.length >= 5) break;
  }
  return sections;
}
