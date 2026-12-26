#!/usr/bin/env python3
"""Builds the seed engine catalogue and mock-engine manifests for schema 1.0.

Facts come from `research/repo_verification.json` and `research/repo_verification_extra.json`
(GitHub API + README/LICENSE checks performed on 2026-12-25). No repository was cloned.
Capabilities are conservative: they reflect repository descriptions and README excerpts
that were actually reviewed, and the manifest notes say that full documentation was not
audited and nothing was installed or executed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from video_os.core.manifest import EvidenceBlock, derive_evidence_level  # noqa: E402

CHECKED = "2026-12-25T23:00:00Z"
RESEARCH = json.loads((ROOT / "research" / "repo_verification.json").read_text())
RESEARCH_EXTRA = json.loads((ROOT / "research" / "repo_verification_extra.json").read_text())
BY_ID = {r["engine_id"]: r for r in RESEARCH["repositories"]}
EXTRA_BY_ID = {r["engine_id"]: r for r in RESEARCH_EXTRA["candidates"]}
LICENSE_FILES = {r["repo"]: r["license_file"] for r in RESEARCH_EXTRA["license_checks"]}

DOCS_NOTE = (
    "Metadata verified via GitHub API and README excerpt review on 2026-12-25. "
    "Full documentation, source code and third-party assets were not audited. "
    "Repository was not cloned, installed or executed."
)
CAPS_NOTE = (
    "Capabilities, inputs and outputs were inferred conservatively from the repository "
    "description and README excerpt. Confirm against the source before marking this engine "
    "integration-tested."
)

# Metadata table. `lic` overrides GitHub API detection where a LICENSE file was inspected.
ENTRIES = [
    dict(
        id="cartoon-shorts-kit", slug="WinkLore/cartoon-shorts-kit",
        primary="animation_engine", secondary=["character_animation", "3d_scene_engine", "production_skill"],
        caps=["2d_character_animation", "3d_environment_generation", "character_acting", "scene_composition",
              "rendering", "encoding", "script_input", "storyboard_input", "reference_image_input",
              "mp4_output", "png_output", "image_sequence_output"],
        inputs=["script", "storyboard", "reference_image"], outputs=["mp4"],
        deps=["node>=18", "remotion", "three.js", "ffmpeg", "python>=3.10 (audio/checker)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=1.0,
                notes=["README: about 1 GB free disk, Node.js 18+; tested on Windows 11, macOS/Linux expected but not tested.",
                       "Remotion renders frames in a headless browser."]),
        audio=dict(native_tts=False, tts_bypassable=None, external_audio_supported=True, audio_export=[],
                   notes=["README: kit has no voices, music or sound effects; the user records or supplies voice."]),
        adapter_status="not_started", aspects=["9:16"], editable_output=False,
        limitations=["No built-in voice or music.", "Full pipeline was not installed or run."],
        notes=[DOCS_NOTE, CAPS_NOTE],
        aliases=["Muse Animated Shorts / Cartoon Shorts Kit"], tags=["animation", "vertical", "remotion", "threejs"],
    ),
    dict(
        id="claude-animation-base", slug="JohnHeibel/ClaudeAnimationBase",
        primary="animation_engine", secondary=["character_animation", "rendering_framework", "production_skill"],
        caps=["2d_character_animation", "hand_drawn_visuals", "character_expression", "character_acting",
              "image_animation", "rendering", "script_input", "storyboard_input", "mp4_output", "png_output"],
        inputs=["script", "storyboard"], outputs=["mp4", "png"],
        deps=["node", "google-chrome", "p5.js", "p5.brush", "ffmpeg"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=False, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: without a dedicated GPU p5.brush watercolour fills render slowly (seconds per frame)."]),
        audio=dict(native_tts=None, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README excerpt does not document audio handling."]),
        adapter_status="not_started", aspects=[], editable_output=True,
        limitations=["CPU rendering is slow for watercolour fills.", "Chrome and ffmpeg are required."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["animation", "hand-drawn", "p5js"],
    ),
    dict(
        id="story-to-handdrawn-video", slug="gnipbao/story-to-handdrawn-video",
        primary="image_story_engine", secondary=["production_skill", "rendering_framework", "animation_engine"],
        caps=["hand_drawn_visuals", "image_animation", "image_sequence_generation", "scene_composition",
              "rendering", "encoding", "script_input", "image_input", "reference_image_input",
              "mp4_output", "png_output", "image_sequence_output"],
        inputs=["script", "image", "reference_image"], outputs=["mp4", "png", "image_sequence"],
        deps=["node>=20", "python>=3.10", "ffmpeg", "remotion", "headless browser"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["Image generation is done by an agent image tool, not locally by the repo."]),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=True, audio_export=[],
                   notes=["README: outputs a silent MP4 picture track for later narration/BGM."]),
        adapter_status="not_started", aspects=["3:4"], editable_output=True,
        limitations=["README is in Chinese.", "Outputs a silent picture track; narration/music must be added later.",
                     "New image generation needs an agent image tool."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["hand-drawn", "story", "remotion"],
    ),
    dict(
        id="claude-3d-animated-shorts", slug="thuann-vn/claude-3d-animated-shorts",
        primary="animation_engine", secondary=["3d_scene_engine", "character_animation", "production_skill"],
        caps=["3d_character_animation", "3d_environment_generation", "character_acting", "scene_composition",
              "rendering", "script_input", "storyboard_input", "reference_image_input", "mp4_output", "png_output"],
        inputs=["script", "storyboard", "reference_image"], outputs=["mp4", "png"],
        deps=["node", "three.js", "ffmpeg", "ElevenLabs API (voice/timings)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: three.js frames rendered frame by frame on the local machine; no AI video model."]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README: tools use ElevenLabs voice with word timings. Whether native TTS can be bypassed was not audited."]),
        adapter_status="not_started", aspects=["9:16"], editable_output=False,
        licence_override="MIT", licence_source_file=True,
        limitations=["Requires an ElevenLabs API key for native voice (paid dependency).",
                     "Asset fetch script downloads third-party rigs/fonts that are not redistributed; their licences were not reviewed."],
        notes=[DOCS_NOTE, CAPS_NOTE,
               "GitHub API reported NOASSERTION, but LICENSE file contains MIT text (inspected 2026-12-25)."],
        aliases=["Claude 3D Animated Shorts (3D)"], tags=["3d", "threejs", "shorts"],
    ),
    dict(
        id="create-blender-story-video", slug="yoruuuchan/create-blender-story-video",
        primary="production_skill", secondary=["3d_scene_engine", "orchestration_engine", "rendering_framework"],
        caps=["3d_environment_generation", "3d_character_animation", "scene_composition", "rendering", "encoding",
              "quality_assurance", "timeline_editing", "script_input", "storyboard_input", "reference_image_input",
              "blender_project_output", "mp4_output", "png_output"],
        inputs=["script", "storyboard", "reference_image"], outputs=["blender_project", "mp4", "png"],
        deps=["python", "blender", "davinci-resolve (editing)", "ffmpeg"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: Blender Cycles rendering with resumable, verified frame rendering; 4K delivery.",
                       "Cycles can run on CPU or GPU; requirement is not documented, so it stays unknown."]),
        audio=dict(native_tts=False, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["Example videos are silent."]),
        adapter_status="not_started", aspects=["16:9", "9:16"], editable_output=True,
        limitations=["Needs Blender and (for the documented edit step) DaVinci Resolve.", "No audio pipeline documented."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["blender", "3d", "story"],
    ),
    dict(
        id="what-if-animation", slug="kelano86/what-if-animation",
        primary="animation_engine", secondary=["character_animation", "explainer_engine", "production_skill", "motion_graphics"],
        caps=["2d_character_animation", "character_expression", "character_acting", "kinetic_typography",
              "scene_composition", "rendering", "script_input", "svg_output", "mp4_output"],
        inputs=["script"], outputs=["mp4", "svg"],
        deps=["node>=18", "ffmpeg", "python>=3.9", "numpy", "pillow", "remotion", "ElevenLabs API"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["Frames drawn as SVG and rendered by Remotion; no image/video model."]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README: voice and sound effects come from ElevenLabs with word timings; paid API key required."]),
        adapter_status="not_started", aspects=["9:16"], editable_output=False,
        limitations=["Requires an ElevenLabs API key (paid credits) for the documented voice/SFX path.",
                     "Native TTS bypass has not been audited."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["what-if", "svg", "remotion", "comedy"],
    ),
    dict(
        id="stickman-video-director", slug="doorlessai/stickman-video-director",
        primary="animation_engine", secondary=["character_animation", "explainer_engine", "production_skill", "image_story_engine"],
        caps=["stickman_animation", "2d_character_animation", "character_acting", "scene_composition", "rendering",
              "subtitles", "script_input", "mp4_output"],
        inputs=["script"], outputs=["mp4"],
        deps=["python", "node", "remotion", "ffmpeg", "TTS provider (voiceover)", "manim (optional, per README)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README is large (68k chars); hardware requirements were not fully extracted."]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README: voiceover, captions and SFX built in; bypass of native TTS not yet audited."]),
        adapter_status="not_started", aspects=[], editable_output=False,
        limitations=["Built-in voiceover/captions/SFX must be reviewed and bypassed to use the central TTS service.",
                     "Full README not audited."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["stickman", "psychology", "remotion", "tts"],
    ),
    dict(
        id="huashu-art-motion", slug="alchaincyf/huashu-art-motion",
        primary="animation_engine", secondary=["motion_graphics", "explainer_engine", "production_skill"],
        caps=["hand_drawn_visuals", "painterly_visuals", "image_animation", "kinetic_typography",
              "scene_composition", "rendering", "script_input", "mp4_output"],
        inputs=["script"], outputs=["mp4"],
        deps=["node", "browser (headless)", "ffmpeg"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None, notes=[]),
        audio=dict(native_tts=None, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["Audio handling not documented in the reviewed excerpt."]),
        adapter_status="not_started", aspects=[], editable_output=False,
        limitations=["Skill instructions and much of the documentation are in Chinese."],
        notes=[DOCS_NOTE, CAPS_NOTE, "README: 35 art styles and 9 explainer animation grammars."],
        tags=["art", "motion", "explainer"],
    ),
    dict(
        id="explainer-video", slug="doorlessai/explainer-video",
        primary="explainer_engine", secondary=["animation_engine", "motion_graphics", "rendering_framework", "production_skill"],
        caps=["infographic_generation", "data_visualization", "scientific_visualization", "kinetic_typography",
              "3d_environment_generation", "scene_composition", "rendering", "encoding", "subtitles",
              "script_input", "mp4_output", "html_output", "canvas_output", "webgl_output"],
        inputs=["script"], outputs=["mp4"],
        deps=["node", "three.js", "canvas", "ffmpeg", "optional TTS backends (edge-tts, ElevenLabs)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: 132 deterministic Three.js/WebGL/Canvas templates; 1080p MP4 output."]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README: finished MP4 includes voice, captions and sound; TTS providers include edge-tts and ElevenLabs."]),
        adapter_status="not_started", aspects=["16:9"], editable_output=False,
        limitations=["Native TTS and caption steps must be bypassed for the central audio service.",
                     "Full README (95k chars) not audited."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["explainer", "threejs", "canvas", "motion"],
    ),
    dict(
        id="lumreels", slug="lumtekvn/lumreels",
        primary="animation_engine", secondary=["explainer_engine", "production_skill", "rendering_framework"],
        caps=["image_animation", "kinetic_typography", "scene_composition", "rendering", "encoding", "subtitles",
              "script_input", "video_input", "audio_input", "html_output", "svg_output", "canvas_output",
              "webgl_output", "mp4_output"],
        inputs=["script", "video", "audio"], outputs=["mp4", "html", "svg", "canvas", "webgl"],
        deps=["node>=22", "ffmpeg", "kokoro (local TTS)", "vieneu (local TTS)", "edge-tts (optional)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: local voice generation (Kokoro, VieNeu); 160+ visual styles."]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=True, audio_export=[],
                   notes=["README: local English/Vietnamese voice-overs plus synthesized music/SFX; accepts own footage/audio."]),
        adapter_status="not_started", aspects=["9:16", "16:9"], editable_output=True,
        limitations=["README highlights vertical 9:16 output primarily.", "Native TTS path must be bypassed for central TTS."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["reels", "html", "svg", "webgl", "tts"],
    ),
    dict(
        id="faceless-shorts-creator", slug="hassancs91/claude-faceless-shorts-creator",
        primary="animation_engine", secondary=["motion_graphics", "production_skill", "image_story_engine"],
        caps=["kinetic_typography", "subtitles", "scene_composition", "rendering", "encoding", "script_input",
              "image_input", "reference_image_input", "mp4_output", "png_output"],
        inputs=["script", "reference_image", "image"], outputs=["mp4", "png"],
        deps=["node", "remotion", "ffmpeg", "ElevenLabs API", "optional AI video models (Seedance/Kling/Veo bake-off records)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: Remotion TSX compositions; no footage or stock."]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README: ElevenLabs voice with word-exact synced captions."]),
        adapter_status="not_started", aspects=["9:16"], editable_output=True,
        limitations=["ElevenLabs API dependency for native voice/captions.", "Some tracks reference external AI video models."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["shorts", "remotion", "captions", "tts"],
    ),
    dict(
        id="manim-skill", slug="awesome-skills/manim-skill",
        primary="explainer_engine", secondary=["production_skill", "rendering_framework", "animation_engine"],
        caps=["scientific_visualization", "data_visualization", "kinetic_typography", "scene_composition",
              "rendering", "script_input", "mp4_output"],
        inputs=["script"], outputs=["mp4"],
        deps=["python", "manim (Manim Community Edition 0.22)", "ffmpeg", "latex (for MathTex)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: Manim renders explanatory animations; hardware requirements not documented."]),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=None, audio_export=[],
                   notes=["No TTS mentioned in the reviewed excerpt."]),
        adapter_status="not_started", aspects=[], editable_output=True,
        limitations=["Focused on mathematical/technical explanatory animation.", "No audio pipeline documented."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["manim", "math", "explainer"],
    ),
    dict(
        id="vocaloid-style-mv-pipeline", slug="EGSECDA/vocaloid-style-mv-pipeline",
        primary="animation_engine", secondary=["production_skill", "rendering_framework", "orchestration_engine"],
        caps=["music_video_visuals", "hand_drawn_visuals", "kinetic_typography", "scene_composition", "rendering",
              "encoding", "audio_input", "script_input", "image_input", "reference_image_input",
              "image_sequence_output", "mp4_output", "canvas_output", "webgl_output"],
        inputs=["audio", "script", "image", "reference_image"], outputs=["mp4", "image_sequence"],
        deps=["node", "playwright/chromium", "ffmpeg", "blender (optional toon 3D shots)", "AI illustration tooling"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: Canvas2D/WebGL2 animation captured frame by frame in a headless browser."]),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=True, audio_export=[],
                   notes=["Consumes a song and lyrics; audio is an input, not generated."]),
        adapter_status="not_started", aspects=["16:9", "9:16"], editable_output=True,
        limitations=["Requires a song/audio input and lyrics.", "Some shots optionally use Blender toon-3D scripts."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["music-video", "canvas", "webgl", "lyrics"],
    ),
    dict(
        id="paint-mv-skills", slug="lintsinghua/paint-mv-skills",
        primary="animation_engine", secondary=["production_skill", "image_story_engine"],
        caps=["music_video_visuals", "painterly_visuals", "hand_drawn_visuals", "image_animation",
              "scene_composition", "rendering", "encoding", "audio_input", "script_input", "mp4_output"],
        inputs=["audio", "script"], outputs=["mp4"],
        deps=["node", "p5.brush", "headless chrome", "ffmpeg", "faster-whisper (optional lyric alignment)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None, notes=[]),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=True, audio_export=[],
                   notes=["Takes a song and lyrics as input and mixes the final video with the song."]),
        adapter_status="not_started", aspects=[], editable_output=True,
        licence_override="MIT", licence_source_file=True,
        limitations=["Requires a song/audio file and lyrics.", "README is in Chinese."],
        notes=[DOCS_NOTE, CAPS_NOTE,
               "GitHub API reported NOASSERTION, but LICENSE file contains MIT text (inspected 2026-12-25)."],
        tags=["music-video", "watercolour", "p5js"],
    ),
    dict(
        id="story-video-skill", slug="huynhcongdac/story-video-skill",
        primary="image_story_engine", secondary=["production_skill", "animation_engine"],
        caps=["image_animation", "scene_composition", "subtitles", "rendering", "encoding", "script_input",
              "image_input", "reference_image_input", "mp4_output"],
        inputs=["script", "image", "reference_image"], outputs=["mp4"],
        deps=["python>=3.10", "node>=18", "ffmpeg", "numpy", "pillow", "Vbee or ElevenLabs TTS API"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: AI scene images and face-consistent characters; image generation via agent tooling."]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README: narration via Vbee or ElevenLabs (word timestamps with ElevenLabs)."]),
        adapter_status="not_started", aspects=[], editable_output=False,
        limitations=["README is in Vietnamese.", "Paid TTS provider (Vbee/ElevenLabs) used by the native pipeline."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["story", "ai-images", "tts"],
    ),
    dict(
        id="stickman-skill", slug="krishnagoswami52/stickman-skill",
        primary="animation_engine", secondary=["character_animation", "explainer_engine", "production_skill"],
        caps=["stickman_animation", "2d_character_animation", "character_acting", "scene_composition",
              "rendering", "encoding", "script_input", "audio_input", "storyboard_input", "mp4_output"],
        inputs=["script", "audio", "storyboard"], outputs=["mp4"],
        deps=["python", "node", "ffmpeg", "kokoro (local TTS)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: MP4 rendered entirely from code; storyboard approval step."]),
        audio=dict(native_tts=True, tts_bypassable=True, external_audio_supported=True, audio_export=[],
                   notes=["README: built-in free Kokoro voiceover; can also cut the film to a user-supplied MP3."]),
        adapter_status="not_started", aspects=[], editable_output=False,
        limitations=["Built-in Kokoro voice path must be disabled for central TTS.",
                     "Overlaps with stickman-video-director; kept separate for now."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["stickman", "kokoro", "story"],
    ),
    dict(
        id="hyperframes", slug="heygen-com/hyperframes",
        primary="video_editor", secondary=["composition_engine", "rendering_framework", "motion_graphics"],
        caps=["scene_composition", "multi_layer_compositing", "timeline_editing", "kinetic_typography",
              "scene_transitions", "rendering", "encoding", "video_input", "image_input", "audio_input",
              "html_output", "mp4_output"],
        inputs=["video", "image", "html", "audio"], outputs=["mp4"],
        deps=["node>=22.19", "npm package hyperframes"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: write HTML, render MP4; open-source AI video editor by HeyGen."]),
        audio=dict(native_tts=None, tts_bypassable=None, external_audio_supported=True, audio_export=[],
                   notes=["Accepts audio input; native TTS not documented in the reviewed excerpt."]),
        adapter_status="not_started", aspects=[], editable_output=True,
        limitations=["Large repository; audio and multi-layer details need audit during integration."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["editor", "html", "renderer", "apache2"],
    ),
    dict(
        id="openchatcut", slug="Kimsoo0119/openchatcut",
        primary="video_editor", secondary=["composition_engine", "orchestration_engine", "motion_graphics"],
        caps=["timeline_editing", "subtitles", "scene_transitions", "visual_effects", "multi_layer_compositing",
              "audio_mixing", "rendering", "encoding", "video_input", "audio_input", "image_input",
              "mp4_output", "wav_output", "project_file_output"],
        inputs=["video", "audio", "image"], outputs=["mp4", "wav", "project_file"],
        deps=["node", "remotion", "ffmpeg", "browser"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: local-first conversational editor with Remotion rendering and multi-track timeline."]),
        audio=dict(native_tts=None, tts_bypassable=None, external_audio_supported=True, audio_export=["mp3", "wav"],
                   notes=["README: production exports include MP4, audio, captions, FCPXML and project data."]),
        adapter_status="not_started", aspects=[], editable_output=True,
        licence_override="AGPL-3.0", commercial_override="restricted",
        limitations=["AGPL-3.0: strong copyleft; commercial use permitted but distribution/network-use obligations apply; legal review required.",
                     "The supplied URL is a GitHub fork; upstream is Avalonbtc/openchatcut and source is 0xsline/OpenChatCut. Canonical source is unresolved.",
                     "Transcription and some AI features need host-supplied model providers."],
        notes=[DOCS_NOTE, CAPS_NOTE,
               "Repository check 2026-12-25: Kimsoo0119/openchatcut is a fork (parent Avalonbtc/openchatcut, source 0xsline/OpenChatCut, 2 stars)."],
        tags=["editor", "timeline", "agpl"],
    ),
    dict(
        id="firered-openstoryline", slug="FireRedTeam/FireRed-OpenStoryline",
        primary="video_editor", secondary=["orchestration_engine", "composition_engine"],
        caps=["timeline_editing", "scene_composition", "subtitles", "audio_mixing", "rendering", "encoding",
              "script_input", "video_input", "image_input", "audio_input", "mp4_output", "script_output"],
        inputs=["script", "text", "video", "image", "audio"], outputs=["mp4", "script"],
        deps=["python>=3.11", "node (web UI)", "ffmpeg", "LLM API keys (for script/media planning)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README mentions online media search/download and LLM planning; GPU requirement not documented."]),
        audio=dict(native_tts=None, tts_bypassable=None, external_audio_supported=True, audio_export=[],
                   notes=["README: music, voiceover and font recommendations; TTS provider details not audited."]),
        adapter_status="not_started", aspects=[], editable_output=True,
        limitations=["Requires LLM API keys.", "Downloads online stock media; third-party asset licensing was not reviewed.",
                     "Uses its own TTS/voiceover steps that must be bypassed for the central audio service."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["editor", "agent", "llm", "apache2"],
    ),
    dict(
        id="openmontage", slug="OpenMontageInc/OpenMontage",
        primary="orchestration_engine", secondary=["production_engine", "video_editor", "composition_engine", "production_skill"],
        caps=["scene_composition", "timeline_editing", "audio_mixing",
              "rendering", "encoding", "script_input", "video_input", "image_input", "audio_input",
              "mp4_output", "subtitles"],
        inputs=["script", "text", "video", "image", "audio"], outputs=["mp4"],
        deps=["python", "node", "remotion", "manim", "ffmpeg", "LLM API keys", "TTS providers (ElevenLabs)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README signals Remotion/Manim/ffmpeg and possible GPU usage; hardware not documented."]),
        audio=dict(native_tts=None, tts_bypassable=None, external_audio_supported=True, audio_export=[],
                   notes=["README: scripting, animation, voiceovers, editing and final rendering; TTS providers configured inside."]),
        adapter_status="not_started", aspects=[], editable_output=True,
        licence_override="AGPL-3.0", commercial_override="restricted",
        limitations=["AGPL-3.0: strong copyleft; legal review required before commercial use.",
                     "Large production system that overlaps with this platform's orchestration role; integrate selected parts only."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["orchestration", "remotion", "manim", "agpl"],
    ),
    dict(
        id="remotion-skills", slug="remotion-dev/skills",
        primary="production_skill", secondary=["rendering_framework"],
        caps=["script_input"], inputs=["script"], outputs=[],
        deps=["remotion"],
        hw=dict(cpu=None, ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None, notes=[]),
        audio=dict(native_tts=None, tts_bypassable=None, external_audio_supported=None, audio_export=[], notes=[]),
        adapter_status="not_started", aspects=[], editable_output=False,
        licence_override="unknown", licence_verified=False, commercial_override="unknown",
        limitations=["This repository contains agent skills/best practices for Remotion, not a renderer or engine.",
                     "No LICENSE file was found in the repository on 2026-12-25; licence and commercial-use status are unknown.",
                     "Remotion itself has separate licence terms that must be reviewed."],
        notes=[DOCS_NOTE, CAPS_NOTE], aliases=["Official Remotion Agent Skills"], tags=["remotion", "skills"],
    ),
    dict(
        id="pireel", slug="pireel/pireel",
        primary="video_editor", secondary=["composition_engine", "orchestration_engine"],
        caps=["timeline_editing", "subtitles", "scene_composition", "rendering", "encoding",
              "video_input", "audio_input", "image_input", "mp4_output", "project_file_output"],
        inputs=["video", "audio", "image"], outputs=["mp4", "project_file"],
        deps=["node", "pnpm", "ffmpeg (export)", "browser"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None, notes=[]),
        audio=dict(native_tts=None, tts_bypassable=None, external_audio_supported=False, audio_export=[],
                   notes=["README: local import/edit/preview/export run independently; AI model and transcription providers are supplied by the embedding host."]),
        adapter_status="not_started", aspects=[], editable_output=True,
        licence_override="AGPL-3.0", commercial_override="restricted",
        limitations=["AGPL-3.0-only (separate Agent connector is Apache-2.0); legal review required.",
                     "AI caption/transcription/generation features require host-supplied providers."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["editor", "captions", "agpl"],
    ),
    dict(
        id="vox-director", slug="Alisa0808/vox-director",
        primary="explainer_engine", secondary=["production_skill", "animation_engine", "image_story_engine"],
        caps=["paper_cut_visuals", "infographic_generation", "kinetic_typography", "scene_composition",
              "rendering", "encoding", "subtitles", "script_input", "image_input", "mp4_output"],
        inputs=["script", "text"], outputs=["mp4"],
        deps=["python", "ffmpeg", "Atlas Cloud API (LLM, image, TTS, music)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["Generation runs on Atlas Cloud APIs; local step is ffmpeg assembly."]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README: voice-over (xai/tts) and music generated via Atlas Cloud; paid API dependency."]),
        adapter_status="not_started", aspects=[], editable_output=True,
        limitations=["Requires paid Atlas Cloud API for script, images, voice and music.",
                     "Native TTS path must be bypassed to use the central TTS service."],
        notes=[DOCS_NOTE, CAPS_NOTE], tags=["vox", "paper-collage", "explainer", "cloud-api"],
    ),
    # ---- projects located by search (exact name/identity confirmed 2026-12-25) ----
    dict(
        id="style-short", slug="kelano86/style-short", extra=True,
        primary="production_skill", secondary=["animation_engine", "motion_graphics"],
        caps=["2d_character_animation", "kinetic_typography", "scene_composition", "rendering",
              "script_input", "video_input", "reference_image_input", "mp4_output"],
        inputs=["script", "video", "reference_image"], outputs=["mp4"],
        deps=["node", "three.js", "remotion", "ffmpeg"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None, notes=[]),
        audio=dict(native_tts=None, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["Audio not documented in the reviewed excerpt."]),
        adapter_status="not_started", aspects=[], editable_output=False,
        limitations=["Needs three reference videos from a target channel to extract style rules."],
        notes=[DOCS_NOTE, CAPS_NOTE, "Located by GitHub search for the missing 'Style Short' project; name and description match."],
        tags=["style-transfer", "remotion", "threejs"],
    ),
    dict(
        id="toon-pov", slug="haiderfarooq3/toon-pov", extra=True,
        primary="animation_engine", secondary=["character_animation", "image_story_engine", "production_skill"],
        caps=["2d_character_animation", "character_expression", "character_acting", "painterly_visuals",
              "scene_composition", "subtitles", "rendering", "script_input", "audio_input", "mp4_output"],
        inputs=["script", "audio"], outputs=["mp4"],
        deps=["node", "canvas 2d", "kokoro (local TTS)", "whisper.cpp", "ffmpeg"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None, notes=[]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README: free local Kokoro voice plus whisper.cpp word alignment; 9:16 and 16:9."]),
        adapter_status="not_started", aspects=["9:16", "16:9"], editable_output=False,
        limitations=["Built-in Kokoro voice and whisper alignment must be bypassed or disabled for central TTS/caption rules."],
        notes=[DOCS_NOTE, CAPS_NOTE, "Located by GitHub search for the missing 'Toon POV' project; name and description match."],
        tags=["cartoon", "pov", "kokoro"],
    ),
    dict(
        id="book-video-production-skill", slug="yuwenbin121/book-video-production-skill", extra=True,
        primary="production_skill", secondary=["explainer_engine", "image_story_engine", "orchestration_engine"],
        caps=["subtitles", "scene_composition", "rendering", "encoding", "quality_assurance",
              "script_input", "image_input", "mp4_output"],
        inputs=["script", "text", "image"], outputs=["mp4"],
        deps=["codex skill", "hyperframes/remotion", "python", "ffmpeg", "TTS (Chinese voiceover)"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None, notes=[]),
        audio=dict(native_tts=True, tts_bypassable=None, external_audio_supported=None, audio_export=[],
                   notes=["README: Chinese voiceover and burned/soft captions in the native workflow."]),
        adapter_status="not_started", aspects=["9:16"], editable_output=True,
        limitations=["README is Chinese-first; workflow targets 30-60s vertical book videos.",
                     "Native voiceover/captions must be bypassed for the central TTS/caption rules."],
        notes=[DOCS_NOTE, CAPS_NOTE, "Located by GitHub search for the missing 'Book Video Production Skill' project; exact name match."],
        tags=["books", "vertical", "hyperframes", "remotion"],
    ),
    dict(
        id="map-shorts", slug="ozguryrr-design/map-shorts", extra=True,
        primary="animation_engine", secondary=["explainer_engine", "production_skill"],
        caps=["map_animation", "3d_environment_generation", "kinetic_typography", "scene_composition",
              "rendering", "encoding", "script_input", "mp4_output"],
        inputs=["script", "text"], outputs=["mp4"],
        deps=["python", "cairo", "ffmpeg"],
        hw=dict(cpu="unknown", ram_gb_min=None, gpu_required=None, gpu_vram_gb_min=None, storage_gb_estimate=None,
                notes=["README: satellite map animation, cinematic camera flights, 3D world."]),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=None, audio_export=[],
                   notes=["README (Turkish): produces map-animation Shorts without narration; narration is not generated."]),
        adapter_status="not_started", aspects=["9:16"], editable_output=False,
        limitations=["README is in Turkish.", "Production flow is centred on vertical Shorts."],
        notes=[DOCS_NOTE, CAPS_NOTE, "Located by GitHub search for the missing 'Map Shorts' project; exact name match."],
        tags=["maps", "shorts", "cairo"],
    ),
]


def repo_record(entry: dict) -> dict:
    eid = entry["id"]
    if entry.get("extra"):
        r = EXTRA_BY_ID[eid]
        full_name = r["full_name"]
    else:
        r = BY_ID[eid]
        full_name = r["full_name"]
    slug = entry["slug"]
    branch = r.get("default_branch") or "main"
    pushed = r.get("pushed_at")
    return {
        "url": f"https://github.com/{full_name}",
        "default_branch": branch,
        "commit": None,
        "last_checked": CHECKED,
        "exists": True,
        "archived": r.get("archived"),
        "fork": eid == "openchatcut",
        "upstream_url": "https://github.com/Avalonbtc/openchatcut" if eid == "openchatcut" else None,
        "last_push_at": pushed,
        "stars": r.get("stars"),
        "documentation_url": f"https://github.com/{full_name}#readme",
    }


def licence_for(entry: dict) -> tuple[str, str, bool, list[str], dict]:
    """Return (licence, commercial_use, licence_verified, notes, extra_sources)."""
    src_notes: list[str] = []
    extra_sources: list[dict] = []
    if "licence_override" in entry:
        lic = entry["licence_override"]
    else:
        r = BY_ID.get(entry["id"]) or EXTRA_BY_ID.get(entry["id"])
        api_lic = r.get("license_spdx")
        lic = api_lic if api_lic in {"MIT", "Apache-2.0", "AGPL-3.0", "GPL-3.0", "BSD-3-Clause", "BSD-2-Clause"} else "unknown"
    verified = entry.get("licence_verified", True)
    if entry.get("licence_source_file") or entry["id"] in {r["repo"].split("/")[1] for r in RESEARCH_EXTRA["license_checks"] if r["license_file"]}:
        verified = True
        extra_sources.append({
            "type": "license_file",
            "url": f"https://github.com/{entry['slug']}/blob/main/LICENSE",
            "checked_at": CHECKED,
            "note": "LICENSE file text inspected via raw.githubusercontent.com.",
        })
    if "commercial_override" in entry:
        commercial = entry["commercial_override"]
        if commercial == "restricted":
            src_notes.append(
                f"{lic}: commercial use is restricted; legal review is required before production use."
            )
    elif lic in {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Unlicense", "CC0-1.0"}:
        commercial = "allowed"
    elif lic in {"AGPL-3.0", "GPL-3.0", "LGPL-3.0"}:
        commercial = "restricted"
        src_notes.append(
            f"{lic}: commercial use is permitted, but strong copyleft obligations apply; legal review is required before use."
        )
    else:
        commercial = "unknown"
    if not verified:
        lic = "unknown"
        commercial = "unknown"
    src_notes.append(
        "Licence status reflects repository-level licence detection/inspection only; "
        "third-party assets, downloaded models and external API terms were not reviewed."
    )
    return lic, commercial, verified, src_notes, extra_sources


def name_map_name(entry: dict) -> str:
    return NAME_MAP.get(entry["id"], entry["id"])


def build_manifest(entry: dict) -> dict:
    r = (BY_ID.get(entry["id"]) or EXTRA_BY_ID.get(entry["id"]))
    repo = repo_record(entry)
    lic, commercial, lic_verified, lic_notes, lic_sources = licence_for(entry)
    sources = [
        {"type": "github_repo_api", "url": f"https://api.github.com/repos/{entry['slug']}",
         "checked_at": CHECKED,
         "note": "Repository metadata checked: existence, archived, default branch, last push, stars, licence detection."},
        {"type": "readme", "url": f"https://github.com/{entry['slug']}#readme",
         "checked_at": CHECKED,
         "note": "README excerpt reviewed to confirm project identity and documented functionality."},
    ] + lic_sources
    flags = {
        "repository_verified": True,
        "documentation_reviewed": True,
        "licence_verified": lic_verified,
        "implementation_tested": False,
        "integration_tested": False,
        "benchmarked": False,
    }
    evidence = {**flags, "evidence_level": derive_evidence_level(flags).value, "sources": sources}
    hw = entry.get("hw", {})
    audio = entry.get("audio", {})
    caps = sorted(set(entry["caps"]))
    manifest = {
        "schema_version": "1.0",
        "engine_id": entry["id"],
        "name": name_map_name(entry),
        "description": r.get("description") or "",
        "repository": repo,
        "classification": {
            "primary_type": entry["primary"],
            "secondary_types": entry.get("secondary", []),
        },
        "lifecycle_status": "evidence_verified",
        "evidence": evidence,
        "capabilities": caps,
        "inputs": entry["inputs"],
        "outputs": entry["outputs"],
        "dependencies": entry.get("deps", []),
        "hardware": {
            "cpu": hw.get("cpu"),
            "ram_gb_min": hw.get("ram_gb_min"),
            "gpu_required": hw.get("gpu_required"),
            "gpu_vram_gb_min": hw.get("gpu_vram_gb_min"),
            "storage_gb_estimate": hw.get("storage_gb_estimate"),
            "notes": hw.get("notes", []),
        },
        "audio": {
            "native_tts": audio.get("native_tts"),
            "tts_bypassable": audio.get("tts_bypassable"),
            "external_audio_supported": audio.get("external_audio_supported"),
            "audio_export": audio.get("audio_export", []),
            "notes": audio.get("notes", []),
        },
        "licensing": {
            "repository_license": lic,
            "commercial_use": commercial,
            "licence_source": (f"https://api.github.com/repos/{entry['slug']}" if lic_verified else None),
            "licence_verified_at": (CHECKED if lic_verified else None),
            "asset_licences_reviewed": False,
            "notes": lic_notes,
        },
        "integration": {
            "adapter_status": entry.get("adapter_status", "not_started"),
            "adapter_id": None,
            "limitations": entry.get("limitations", []),
            "notes": ["No adapter implemented; repository not cloned. Compatibility results are based on declared I/O only."],
        },
        "benchmarks": [],
        "notes": entry.get("notes", []),
        "installed": False,
        "available_for_selection": False,
        "production_approved": False,
        "aliases": entry.get("aliases", []),
        "tags": entry.get("tags", []),
        "aspect_ratios": entry.get("aspects", []),
        "frame_rates": [],
        "alpha_support": ("transparent_video" in entry["outputs"]) or None,
        "editable_output": entry.get("editable_output"),
        "visual_family": None,
        "supported_styles": [],
        "estimated_cost_usd_per_minute": None,
        "estimated_runtime_minutes": None,
        "explicit_compatibility": {},
        "incompatible_with": [],
        "adapter": None,
        "spec_path": None,
        "resources_path": None,
    }
    # Human-readable name = GitHub repo name (or explicit name).
    manifest["name"] = entry.get("name") or NAME_MAP.get(entry["id"], entry["id"])
    return manifest


NAME_MAP = {
    "cartoon-shorts-kit": "Cartoon Shorts Kit",
    "claude-animation-base": "Claude Animation Base",
    "story-to-handdrawn-video": "Story to Handdrawn Video",
    "claude-3d-animated-shorts": "Claude 3D Animated Shorts",
    "create-blender-story-video": "Create Blender Story Video",
    "what-if-animation": "What If Animation",
    "stickman-video-director": "Stickman Video Director",
    "huashu-art-motion": "Huashu Art Motion",
    "explainer-video": "Explainer Video",
    "lumreels": "LumReels",
    "faceless-shorts-creator": "Faceless Shorts Creator",
    "manim-skill": "Manim Skill",
    "vocaloid-style-mv-pipeline": "Vocaloid Style MV Pipeline",
    "paint-mv-skills": "Paint MV Skills",
    "story-video-skill": "Story Video Skill",
    "stickman-skill": "Stickman Skill",
    "hyperframes": "HyperFrames",
    "openchatcut": "OpenChatCut",
    "firered-openstoryline": "FireRed OpenStoryline",
    "openmontage": "OpenMontage",
    "remotion-skills": "Remotion Skills",
    "pireel": "Pireel",
    "vox-director": "Vox Director",
    "style-short": "Style Short",
    "toon-pov": "Toon POV",
    "book-video-production-skill": "Book Video Production Skill",
    "map-shorts": "Map Shorts",
}


# --------------------------------------------------------------------------- mock engines

MOCK_ENGINES = [
    dict(
        id="mock_what_if_animation", name="What If Animation (mock adapter)", family="flat_2d",
        desc="Built-in mock of a character-driven comedic animation engine. Generates synthetic still/clip assets locally for tests and dry runs; not a real creative renderer.",
        primary="animation_engine", secondary=["character_animation"],
        caps=["2d_character_animation", "character_expression", "character_acting", "image_animation", "scene_composition", "rendering", "encoding", "script_input", "reference_image_input", "png_output", "mp4_output"],
        inputs=["script", "reference_image"], outputs=["png", "mp4"], styles=["cartoon", "expressive", "comedy"],
        hw=dict(cpu="2 vCPU (mock)", ram_gb_min=4, gpu_required=False, gpu_vram_gb_min=0, storage_gb_estimate=5),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=True, audio_export=["mp4"]),
        cost=0.15, runtime=2.0, adapter="mock:what_if_animation",
    ),
    dict(
        id="mock_stickman", name="Stickman Video Director (mock adapter)", family="flat_2d",
        desc="Built-in mock of stickman character animation for human-interaction and psychology scenes.",
        primary="animation_engine", secondary=["character_animation", "explainer_engine"],
        caps=["stickman_animation", "2d_character_animation", "character_acting", "scene_composition", "rendering", "encoding", "script_input", "storyboard_input", "png_output", "mp4_output"],
        inputs=["script", "storyboard"], outputs=["png", "mp4"], styles=["minimalist", "stickman"],
        hw=dict(cpu="2 vCPU (mock)", ram_gb_min=3, gpu_required=False, gpu_vram_gb_min=0, storage_gb_estimate=4),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=True, audio_export=["mp4"]),
        cost=0.10, runtime=1.5, adapter="mock:stickman",
    ),
    dict(
        id="mock_paper_vinyl", name="Paper Vinyl (mock adapter)", family="paper_craft",
        desc="Built-in mock of miniature paper-craft environments for establishing and world-building scenes.",
        primary="animation_engine", secondary=["image_story_engine"],
        caps=["paper_cut_visuals", "2d_environment_generation", "scene_composition", "rendering", "encoding", "script_input", "reference_image_input", "png_output", "mp4_output"],
        inputs=["script", "reference_image"], outputs=["png", "mp4"], styles=["paper_craft", "miniature", "tactile"],
        hw=dict(cpu="2 vCPU (mock)", ram_gb_min=4, gpu_required=False, gpu_vram_gb_min=0, storage_gb_estimate=5),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=True, audio_export=["mp4"]),
        cost=0.12, runtime=2.0, adapter="mock:paper_vinyl",
    ),
    dict(
        id="mock_html_explainer", name="HTML Explainer Renderer (mock adapter)", family="diagram",
        desc="Built-in mock of an HTML/SVG diagram explainer renderer. Produces diagram stills plus SVG/HTML sidecars.",
        primary="explainer_engine", secondary=["rendering_framework"],
        caps=["infographic_generation", "data_visualization", "kinetic_typography", "scene_composition", "rendering", "script_input", "svg_output", "html_output", "png_output", "mp4_output"],
        inputs=["script"], outputs=["png", "svg", "html", "mp4"], styles=["clean_infographic", "flat_design", "technical"],
        hw=dict(cpu="2 vCPU (mock)", ram_gb_min=2, gpu_required=False, gpu_vram_gb_min=0, storage_gb_estimate=2),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=True, audio_export=["mp4"]),
        cost=0.03, runtime=0.5, adapter="mock:html_explainer",
    ),
    dict(
        id="mock_manim", name="Manim (mock adapter)", family="diagram",
        desc="Built-in mock of Manim-style mathematical and geometric animation.",
        primary="explainer_engine", secondary=["rendering_framework"],
        caps=["scientific_visualization", "data_visualization", "kinetic_typography", "scene_composition", "rendering", "script_input", "png_output", "mp4_output"],
        inputs=["script"], outputs=["png", "mp4"], styles=["mathematical", "clean", "technical"],
        hw=dict(cpu="2 vCPU (mock)", ram_gb_min=4, gpu_required=False, gpu_vram_gb_min=0, storage_gb_estimate=4),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=False, audio_export=[]),
        cost=0.05, runtime=1.5, adapter="mock:manim",
    ),
    dict(
        id="mock_painterly", name="Painterly Scene Engine (mock adapter)", family="painterly",
        desc="Built-in mock of painterly illustrated scenes for emotional storytelling and narrated stories.",
        primary="animation_engine", secondary=["image_story_engine"],
        caps=["painterly_visuals", "hand_drawn_visuals", "image_animation", "scene_composition", "rendering", "script_input", "reference_image_input", "png_output"],
        inputs=["script", "reference_image"], outputs=["png"], styles=["watercolor", "painterly", "storybook"],
        hw=dict(cpu="2 vCPU (mock)", ram_gb_min=4, gpu_required=False, gpu_vram_gb_min=0, storage_gb_estimate=4),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=True, audio_export=[]),
        cost=0.18, runtime=2.5, adapter="mock:painterly",
    ),
    dict(
        id="mock_blender_cinematic", name="Blender Cinematic Renderer (mock adapter)", family="glossy_3d",
        desc="Built-in mock of a Blender-based cinematic 3D renderer. Declares a GPU requirement so the scheduler must choose a GPU target.",
        primary="animation_engine", secondary=["3d_scene_engine", "rendering_framework"],
        caps=["3d_character_animation", "3d_environment_generation", "keyframe_animation", "scene_composition", "rendering", "encoding", "script_input", "storyboard_input", "reference_image_input", "png_output", "mp4_output", "blender_project_output"],
        inputs=["script", "storyboard", "reference_image"], outputs=["mp4", "png", "blender_project"], styles=["glossy_3d", "cinematic"],
        hw=dict(cpu="4 vCPU (mock)", ram_gb_min=16, gpu_required=True, gpu_vram_gb_min=12, storage_gb_estimate=30),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=True, audio_export=["mp4"]),
        cost=0.80, runtime=6.0, adapter="mock:blender_cinematic",
    ),
    dict(
        id="mock_wan_video", name="Wan Image-to-Video (mock adapter)", family="photoreal_ai",
        desc="Built-in mock of GPU-heavy image-to-video inference. Requires a GPU target.",
        primary="production_engine", secondary=[],
        caps=["video_generation", "image_animation", "rendering", "image_input", "mp4_output"],
        inputs=["image", "reference_image", "script"], outputs=["mp4"], styles=["photoreal", "ai_cinematic"],
        hw=dict(cpu="8 vCPU (mock)", ram_gb_min=32, gpu_required=True, gpu_vram_gb_min=16, storage_gb_estimate=60),
        audio=dict(native_tts=False, tts_bypassable=True, external_audio_supported=False, audio_export=[]),
        cost=1.60, runtime=12.0, adapter="mock:wan_video",
    ),
    dict(
        id="mock_faceless_shorts", name="Faceless Shorts Creator (mock adapter)", family="diagram",
        desc="Built-in mock of a faceless shorts creator. Declares native TTS so the platform must bypass it and use the central TTS service.",
        primary="animation_engine", secondary=[],
        caps=["kinetic_typography", "subtitles", "scene_composition", "rendering", "script_input", "png_output", "mp4_output"],
        inputs=["script"], outputs=["png", "mp4"], styles=["stock", "minimal"],
        hw=dict(cpu="2 vCPU (mock)", ram_gb_min=2, gpu_required=False, gpu_vram_gb_min=0, storage_gb_estimate=2),
        audio=dict(native_tts=True, tts_bypassable=True, external_audio_supported=True, audio_export=["mp4"]),
        cost=0.06, runtime=1.0, adapter="mock:faceless_shorts",
    ),
]


def build_mock(entry: dict) -> dict:
    mock_flags = {
        "repository_verified": True, "documentation_reviewed": True, "licence_verified": True,
        "implementation_tested": True, "integration_tested": True, "benchmarked": False,
    }
    return {
        "schema_version": "1.0",
        "engine_id": entry["id"],
        "name": entry["name"],
        "description": entry["desc"],
        "repository": {
            "url": None, "default_branch": None, "commit": None, "last_checked": None,
            "exists": None, "archived": None, "fork": None, "upstream_url": None,
            "last_push_at": None, "stars": None, "documentation_url": None,
        },
        "classification": {"primary_type": entry["primary"], "secondary_types": entry["secondary"]},
        "lifecycle_status": "integrated",
        "evidence": {
            "repository_verified": True,
            "documentation_reviewed": True,
            "licence_verified": True,
            "implementation_tested": True,
            "integration_tested": True,
            "benchmarked": False,
            "evidence_level": derive_evidence_level(mock_flags).value,
            "sources": [{
                "type": "test_run", "url": "tests/", "checked_at": CHECKED,
                "note": "Built-in mock adapter in this repository, exercised by the automated test suite. Not an external project.",
            }],
        },
        "capabilities": sorted(set(entry["caps"])),
        "inputs": entry["inputs"],
        "outputs": entry["outputs"],
        "dependencies": ["ffmpeg", "pillow"],
        "hardware": {
            "cpu": entry["hw"]["cpu"], "ram_gb_min": entry["hw"]["ram_gb_min"],
            "gpu_required": entry["hw"]["gpu_required"], "gpu_vram_gb_min": entry["hw"]["gpu_vram_gb_min"],
            "storage_gb_estimate": entry["hw"]["storage_gb_estimate"],
            "notes": ["Declared requirements for mock execution; they exist to exercise scheduling rules."],
        },
        "audio": {**entry["audio"], "notes": ["Mock engine; native TTS must be bypassed when present."]},
        "licensing": {
            "repository_license": "MIT",
            "commercial_use": "allowed",
            "licence_source": "src/video_os/core/engines_mock.py (built-in mock adapter, part of this repository)",
            "licence_verified_at": CHECKED,
            "asset_licences_reviewed": True,
            "notes": ["Built-in mock adapter written for this repository; not a third-party project."],
        },
        "integration": {
            "adapter_status": "installed",
            "adapter_id": entry["adapter"],
            "limitations": ["Synthetic mock output for local tests and dry runs; not a real creative engine."],
            "notes": ["Adapter is implemented in this repository and covered by the automated tests."],
        },
        "benchmarks": [],
        "notes": ["Built-in mock engine. Its evidence flags refer to this repository's own tests, not to any external project."],
        "installed": True,
        "available_for_selection": True,
        "production_approved": True,
        "aliases": [],
        "tags": ["mock", "built-in"],
        "aspect_ratios": ["16:9", "9:16"],
        "frame_rates": [24],
        "alpha_support": True,
        "editable_output": False,
        "visual_family": entry["family"],
        "supported_styles": entry["styles"],
        "estimated_cost_usd_per_minute": entry["cost"],
        "estimated_runtime_minutes": entry["runtime"],
        "explicit_compatibility": {},
        "incompatible_with": [],
        "adapter": entry["adapter"],
        "spec_path": None,
        "resources_path": None,
    }


def main() -> None:
    from pydantic import TypeAdapter
    from video_os.core.manifest import EngineManifest

    catalogue = [build_manifest(e) for e in ENTRIES]
    mocks = [build_mock(e) for e in MOCK_ENGINES]

    # Validate against the schema before writing.
    ta = TypeAdapter(EngineManifest)
    for m in catalogue + mocks:
        ta.validate_python(m)

    out_dir = ROOT / "src" / "video_os" / "data" / "engines"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "catalogue.json").write_text(json.dumps(catalogue, indent=1) + "\n", encoding="utf-8")
    (out_dir / "mock_engines.json").write_text(json.dumps(mocks, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(catalogue)} catalogue entries and {len(mocks)} mock engines")


if __name__ == "__main__":
    main()
