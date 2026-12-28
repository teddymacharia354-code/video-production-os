# Running production from Claude or Codex

Both agents use the same authenticated Video Production OS API and approval queue. Open the workstation Session Manager port forward described in [Operations](OPERATIONS.md), then use `http://127.0.0.1:8765`. The operator credential belongs in a local secret or environment variable such as `VIDEO_OS_OPERATOR_TOKEN`. Keep it out of prompts, checked-in settings, and command output.

Claude Code discovers the [Production Director skill](../.claude/skills/production-director/SKILL.md) from the project directory. Its API client reads the deployed catalogue and request schemas, submits plans, and verifies archive downloads.

## From brief to reviewed video

1. Read `GET /api/channels` and `GET /api/channels/{channel_id}` for the channel identity. Read saved research with `GET /api/research/niches` or make an authorized vidIQ request with `POST /api/research/vidiq`. Save useful research and attach its ID to the project.
2. Read `GET /api/catalogue/inventory` for readiness, the immutable source revision and links to upstream skill instructions. An agent can consult the original instructions for creative direction. The registry shows whether the corresponding Video OS binding can execute.
3. Translate the brief into the typed project input from `GET /openapi.json`. Use `POST /api/channels/{channel_id}/script-draft` when a server reasoning provider is configured. An agent already working on the brief can draft the same editable scenes directly.
4. Call `POST /api/channels/{channel_id}/projects`. Use its `plan.hybrid.alternatives` to compare complete scene assignments. Choose one with `strategy_index` when preparing the project. Pass a scene's `locked_engine` or explicit visual method to constrain the comparison. To revise, take the existing editable request and submit it with a fresh idempotency key.
5. Present the exact proposed plan, evidence and cost to the operator. On their approval, call `POST /api/channels/{channel_id}/projects/{job_id}/control` with `{"action":"approve","plan_id":"<approved plan ID>"}`.
6. Poll `GET /api/channels/{channel_id}/projects/{job_id}` for lifecycle events. Completed results contain technical QA, stage timing, engine revisions, SHA-256 checksums and archive IDs. Download them through the channel asset route. Use `POST /api/channels/{channel_id}/projects/{job_id}/creative-review` to record editorial findings against the inspected export checksum. Record human preferences through the separate feedback endpoint.

Browser and numerical rendering stages run on temporary CPU workers and are serialized when a recipe uses more than one. An approval retains the original worker bundle digest. Uploaded assets, supplied narration, optional Kokoro or Polly dialogue, tracks and sound effects use the same archive and composition pipeline. The planner can use one engine or different engines across scenes.

## Scene examples

Pillow supports `card`, `diagram`, and `wireframe`. Uploaded PNG or MP4 uses `assets`. The Matplotlib binding accepts labeled numerical data and draws an animated chart:

```json
{
  "beat": "Compare two illustrative readings",
  "purpose": "explanation",
  "seconds": 6,
  "graphic": {
    "method": "chart",
    "title": "Two observations",
    "units": "units",
    "chart": [{"label":"First","value":12},{"label":"Second","value":17}]
  }
}
```

The Stickman scene binding accepts typed character direction and uses the pinned upstream animation code:

```json
{
  "beat": "The lead notices the light across the street",
  "purpose": "character_reaction",
  "seconds": 5,
  "graphic": {
    "method": "character",
    "title": "Across the street",
    "character": {"setting":"street","action":"react","framing":"push_in","mood":"night"}
  }
}
```

Original skills describing other workflows remain available at their pinned upstream links. An agent can plan an external workflow or prepare assets under separately reviewed permissions. Use the registry's evidence and runtime requirements before placing any engine into a production DAG.
