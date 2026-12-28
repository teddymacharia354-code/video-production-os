# Video Production OS operations

## Open the coordinator

The application listens on port 8765 on the coordinator loopback interface. Start a Session Manager port forward from a workstation with AWS CLI, the Session Manager plugin, and permission to open a session on this instance.

```bash
aws ssm start-session --region us-east-1 --target i-0476d61eced640796 \
  --document-name AWS-StartPortForwardingSession \
  --parameters '{"portNumber":["8765"],"localPortNumber":["8765"]}'
```

Open http://127.0.0.1:8765/ and sign in as `operator`. Retrieve the password from AWS Secrets Manager, secret `video-production-os/operator` in `us-east-1`. The password is shared by the single-operator workspace account. All HTTP routes require authentication in the coordinator deployment.

## Research and produce

1. Open **Channels** and create a separate profile for each channel. Select the active channel before uploading files or opening a queue.
2. Open **Niche Finder** to search YouTube by topic, market, language, time, duration and category. Use **Competitor Intelligence** with a YouTube channel ID. Live requests require a restricted YouTube Data API v3 key.
3. Use **Trend Radar** to inspect recent public results or analyze an independent data export you have permission to analyze. A breakout ratio compares same-channel videos of the same format and age band. Saved opportunity assessments let you compare weighted scores, their coverage and their supporting evidence. Public YouTube statistics are displayed as observed and are not stored. Advanced analysis runs on the independent import.
4. Save a video idea with an assessment and open it from **Video Ideas**, or select **Plan from a brief** in **Production Director**. Set the length and scene count, choose whether to synthesize narration, and select **Prepare production from brief**. The Director drafts a script, chooses visual methods for each beat and compares executable strategies. Use the scene editor to revise a plan, select an alternative or add your own visuals, audio and footage from **Asset Archive**.
5. Review the immutable plan and choose **Approve and queue**. The coordinator deployment selects a temporary CPU worker by default. The secure coordinator profile accepts still-image edits of up to eight seconds and 12 fps at a 640-pixel long edge. Temporary workers support up to 300 seconds of scene input and can export 720p or 1080p using the channel's configured resolution.
6. In **Production Queue**, open a project to follow its status, stage events and any compute fallback. Play or download the export and supporting artifacts after checksum verification. Use the separate creative review panel to record findings against that export's checksum. Cloud cost records estimate usage from elapsed time and configured rates.

### Direct a production from Claude Code

Start Claude Code in the repository and describe the video and intended channel. Claude discovers the [Production Director skill](../.claude/skills/production-director/SKILL.md) as a project skill. The skill finds the live registry, compares creative strategies, prepares a reviewable plan, and uses the same approval and archive interfaces as the dashboard. Ask Claude to submit a plan for review or authorize a specific render. The [execution reference](../.claude/skills/production-director/references/execution.md) documents the authenticated client.

Kokoro narration runs on temporary CPU workers when the channel profile selects it. The voice ID, speed, pronunciation overrides and pauses belong to the channel profile. An approved production captures that profile and archives the generated WAV and model identity. Use available fixed voices from **Settings** or `/api/audio/capabilities`. Voice blending and lip synchronization are outside the qualified scope.

Upload music you have permission to use to the channel archive. `POST /api/channels/{channel_id}/assets/{asset_id}/rhythm` returns beat, onset, energy and section estimates. Reference one music track and its approved cue times in a `music_timing` plan. Check perceived sync against the finished export because the estimates can be ambiguous. The analysis currently leaves lyrics and emotional interpretation to the supplied material and editorial review.

Archive character reference images and choose the same channel character profile and compatible renderer for scenes that require a recurring character. Cartoon Shorts Kit and Styx have different rigs. Use the corresponding native continuity controls and inspect the result before extending that identity to other engines.

Book-video projects can use original or authorized page images, the hand-drawn reveal, shared speech and the final compositor. Automated book ingestion, page extraction and complete book-specific workflows have yet to be qualified.

### Integrations

See the [intelligence and hybrid production guide](INTELLIGENCE.md) for the live vidIQ and Aura settings, scene artwork and timed speech.

- Configure `YOUTUBE_API_KEY` for public research. Set `VIDEO_OS_YOUTUBE_SECRET` to read a secret containing the key as text or under `api_key`. Private analytics require a separate authorized integration. The app does not estimate actual competitor earnings.
- Creative planning on the coordinator uses Amazon Bedrock with `LLM_PROVIDER=bedrock` and `LLM_MODEL=amazon.nova-lite-v1:0` through the existing IAM role. OpenAI-compatible and Anthropic providers can be configured with `LLM_PROVIDER`, `LLM_MODEL`, and the corresponding secret. The selected provider receives the brief, relevant channel settings and an optional saved research summary when the operator requests a draft.
- Configure Aura only after confirming the existing instance ID and status. Set `NEO4J_MODE=live`, the existing `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` securely (or `VIDEO_OS_AURA_SECRET` pointing to a text or `password` secret), and `NEO4J_DATABASE` if different from `neo4j`. `video-os graph sync-aura` is an explicit write to the configured database. It merges namespaced projection nodes and leaves operational records in PostgreSQL. A failed or disabled graph sync leaves normal production available.
- The Kaggle worker submits a private versioned script to the documented T4 queue. The application sends procedural orbital scene parameters and an assignment checksum. It validates the CUDA receipt and returned MP4 before handing the scene to EC2 for editing and export. The normal **Auto** target uses CPU. Select **Kaggle GPU** for a compatible orbital scene. The project can permit an EC2 CPU fallback when Kaggle does not finish within its limit. **System Health** and **Production Director** show whether the GPU provider is verified and available. [Kaggle kernel commands](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md)
- vidIQ research is available when its authorized connection is configured. Saved observations include the provider, observation time and credits reported by the service.

### Add an engine

Register the manifest in the catalogue and verify the pinned repository revision, licence, hardware requirements, installation and integration evidence. Follow the selected project's documented install procedure on a dedicated worker. Place the operator-installed executable and an `adapter.json` inside the configured engine root under the engine ID. The adapter spec accepts `adapter_path` (relative executable path), `timeout_seconds` and `contract_version` (currently `1.0`).

The executable receives `--request PATH --response PATH`. Its request contains the stage work directory, structured context, expected formats and input paths with SHA-256 hashes. It returns `{"artifacts":[{"path":"result.mp4","format":"mp4"}]}` with output paths relative to its stage work directory. The runtime checks returned paths and formats and hashes verified files. Run trusted, pinned adapters with the least privileges needed for their workload. The catalogue treats discovery, install, integration testing, benchmarking and production approval as separate states.

The worker-side `video-os recipe run-installed` command validates an approved recipe and runs installed engine stages on a dedicated worker. Supply an input manifest with `inputs` (objects with `path` and `format`), `context` and `conditions` (named booleans). The workspace queue combines approved scene bindings and uploaded media with FFmpeg. Check **Engine Registry** for each binding's current scope, worker evidence and licence. Independently installed adapters use the dedicated worker runtime, and service stages require an explicit service binding.

## Services and backups

- Docker Compose `deploy/compose.yaml` runs the API, queue coordinator, database backup, and maintenance processes with restart policies. `video-production-os-db` is a dedicated PostgreSQL 16 container with a named data volume and a loopback-only port. The application applies its additive schema baseline at startup.
- The private S3 archive is `video-production-os-090597374830-us-east-1`. Public access is blocked, TLS and server-side encryption are enabled, and versioning is on. Temporary dispatch artifacts expire after three days.
- The queue binds each attempt to its approved plan, enforces a monthly compute budget and a retry limit, and runs one job at a time in this deployment. CPU workers use the project's instance profile and no-ingress security group, IMDSv2, encrypted disposable root volumes, a hard shutdown timer and coordinator cleanup for specifically tagged attempts. Optional GPU stages use Kaggle quota. The production queue records the execution target and any approved CPU fallback.
- CloudWatch namespace `VideoProductionOS` receives coordinator RAM, swap, disk, inode and CPU load readings. Dispatch also checks the coordinator container's memory headroom before claiming work. Worker RAM and CPU observations are stored with worker status. Rotating app and worker logs are available through Docker Compose.
- The backup service creates a PostgreSQL custom-format dump every 24 hours and checks its table of contents. The maintenance process uploads the dump, verifies its SHA-256, and removes the local copy after verification. S3 expires daily dumps after 35 days. Versioning protects archived artifacts separately.

To rehearse recovery, download a specific `backups/` object to protected storage, run `pg_restore --list` with a PostgreSQL 16 client, restore into an empty isolated target via `pg_restore --exit-on-error --no-owner`, and verify channels, jobs, QA, and representative archive links. Repoint the app to the restored database after verification. Never restore over the running database during a rehearsal.

To update the deployment after code changes, publish a worker bundle using `deploy/publish-runtime.sh` with a portable CPython 3.11 installation and the archive bucket. Browser-backed releases use the scene-assets directory produced by `deploy/package-scene-assets.sh`. The input directory includes licences, pinned upstream files, and the selected browser and Node executables. Use the content-addressed key as `AWS_WORKER_RUNTIME_KEY` in the protected environment. Build and restart the Compose services after active productions finish. `deploy/Dockerfile.release` can apply application-only changes on the previous pinned image when the coordinator has a tight disk budget.

Manim native dependency builds belong on a disposable AL2023 x86-64 worker. Build CPython 3.11-compatible packages from the catalogue's pinned Manim commit with the distro's Cairo and Pango development dependencies. Verify that Manim, ManimPango and Cairo import successfully, then package the installed Python modules, dynamically linked native libraries and upstream revision marker as `manim-runtime/{packages,native,revision}` in a gzip archive. Supply the checksum-verified archive with `VIDEO_OS_MANIM_RUNTIME` when preparing scene assets. The Blender worker receives its separately staged SHA-256-pinned `bpy` wheel and uses `VIDEO_OS_BLENDER_DEPS` to package its pinned Python dependencies. The orbit adapter bounds native Cycles frames and interpolates to delivery timing on small CPU workers.

For a coordinator rollback, wait for the active queue attempt to finish, restore the protected environment from the previous release, and retag that release's saved Docker image as `video-production-os:local`. Run `docker compose -f deploy/compose.yaml up -d --no-deps --no-build api worker maintenance`. Check the authenticated dashboard before approving new work. Keep the PostgreSQL volume and S3 archive in place. If an approved plan uses a newer worker bundle, leave its immutable runtime key available until the job finishes or cancel the job before rollback.

Both Claude and Codex can use the authenticated API and its shared approval queue. See [Agent workflow](AGENT_WORKFLOW.md).
