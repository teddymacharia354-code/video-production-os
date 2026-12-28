# Research intelligence and scene production

## Implementation order

1. Reconcile agreed names against the existing engine registry, evidence, dependencies and recipe records.
2. Enable existing Aura and vidIQ credentials in the private coordinator. Use read-only tool discovery and check the existing graph connection.
3. Store provider observations in PostgreSQL. Project topics, channel references and evidence links into Aura.
4. Compare executable scene strategies and bind the selected recipe and runtime bundle to approval.
5. Execute the workflow through the existing queue, verify every returned artifact, record QA and capture human feedback.

## Inventory reconciliation

Open **Engine & Skill Inventory** for source URLs, aliases, manifests, licence, capabilities, supported I/O, dependencies, evidence timestamps and runtime status. The JSON report is available at `/api/catalogue/inventory`. Related engine and skill records retain their original identities.

| Agreed reference | Catalogue match |
| --- | --- |
| Remotion Skills | `remotion-skills` |
| HyperFrames | `hyperframes` |
| Explainer Video Vox Director | `explainer-video` and `vox-director`, distinct repositories |
| OpenMontage | `openmontage` |
| Stickman Video Director | `stickman-video-director` |
| Claude 3D Animated Shorts | `claude-3d-animated-shorts` |
| Cartoon Shorts Kit | `cartoon-shorts-kit` |
| Story to Handdrawn Video | `story-to-handdrawn-video` |
| Claude Animation Base | `claude-animation-base` |
| Toon POV | `toon-pov` |
| Explainer Video 10 | Exact identity unresolved. `explainer-video` is a candidate. |
| What If Animation | `what-if-animation` |
| Create Blender Story Video | `create-blender-story-video` |
| Manim Skill Map Shorts | `manim-skill` and `map-shorts`, distinct repositories |
| Book Video Production | `book-video-production-skill` |
| Story Video Skill | `story-video-skill`; its specific character-story workflow requires a runtime test |
| Stickman Skill | `stickman-skill`, distinct from the Director |
| Paper Vinyl Paint MV Skills | `paint-mv-skills` identified. Exact Paper Vinyl source unresolved. |
| Vocaloid Style MV Pipeline | `vocaloid-style-mv-pipeline` |

Documented third-party entries remain candidates until their dependencies and execution adapters are installed and tested. The executor supports trusted installed adapters through the existing dedicated-worker CLI. The dashboard presently wires the packaged Pillow and FFmpeg stages. A wireframe plate is a geometric illustration. Character rigs, animation repositories and their provider-dependent stages have separate requirements.

## Research and graph

- Open **Niche Finder** for keyword research and **Trend Radar** for trending videos and outliers. **Competitor Intelligence** accepts a research topic or a channel ID. Requests rediscover read-only MCP tools and use the configured vidIQ credential. The independent YouTube Data API connection is optional for these requests.
- Research results retain provider, tool, arguments, observation date and raw provider results. Each operation requests a bounded result. Only provider-reported usage is shown as charged credits. Credit balance is available under **Settings**. [vidIQ tool credit policy](https://support.vidiq.com/en/articles/15082430-vidiq-mcp)
- Saved observations are accessible in **Niche Finder** and can be attached as evidence to a niche assessment. PostgreSQL owns the records. The Aura projection stores observation and topic relationships and references to named public channels.
- The existing Aura database is loaded by Secrets Manager. The pooled driver probes the configured database, backs off when unavailable, and falls back to the local graph projection for planning. Only Video OS namespaced nodes and edges are merged. **Settings** can explicitly resync the catalogue. **Engine & Skill Inventory → Inspect** queries related capabilities, dependencies, evidence, tested compatibility relationships, recipes and capability-overlap alternatives.
- `var/deploy/integrations.env` contains secret names only. `VIDEO_OS_AURA_SECRET` refers to the secret with URI, username, password and database. `VIDEO_OS_VIDIQ_SECRET` refers to the API-key secret. The maintenance container receives no provider credentials.

## Production Director

Enter a brief and add scenes. Each scene can use imported media, a designed card, an explanatory flow diagram or a geometric 3D wireframe. Provide labels under **Generate scene artwork**. **Compare artwork methods** lets the Director rank variants for that scene. Set the strategy choice or lock the individual scene method before approving. Capability hints extend the catalogue search for that scene. An explicit engine lock must point to an executable binding for the selected method. From a saved project, use **Prepare a revised plan** to reopen the source inputs with a fresh approval.

The stored plan captures audience, narrative and visual direction, scene purposes, transitions, candidate readiness, predicted strategy scores, actual prior outcomes and human feedback. Production-approval, available binding, channel engine policy, licence and directional compatibility are hard gates. Predicted scores expose their factors and observed feedback sample size. The chosen plan stores the typed recipe, source checksums and exact cloud runtime key.

An approved recipe gives its independent artwork stages to the shared DAG executor and passes verified PNGs to FFmpeg. The queue retains stage time, engine identifiers, intermediate images, QA, output checksums and artifacts. The **Production Queue** supports retry, cancellation and completion feedback. Temporary workers support plans with up to 300 source seconds, subject to the existing process timeouts and archive size limit. The coordinator CPU profile remains limited to 60 seconds.

### Audio

Upload primary narration, music and effects independently. Timed speech synthesis is optional and uses standard Amazon Polly voices from **Settings**. A line has `text`, `voice`, `start_seconds` and `end_seconds`. A production can use several voices with distinct windows. Synthesis starts only after approval. Each line must fit its approved window. The worker can retry a render with an already verified speech asset. Downstream mixing uses editable offsets, levels and music ducking. Captions and all audio remain optional.

The project can assemble supplied original music, vocals and visuals. Generation and mastering adapters beyond the current audio capabilities remain separate integration work. [Polly synthesis API](https://docs.aws.amazon.com/polly/latest/APIReference/API_SynthesizeSpeech.html)
