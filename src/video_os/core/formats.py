"""Normalised media formats and the directional output -> input acceptance table.

Formats are the media tokens engines consume (`inputs`) and produce (`outputs`).
The acceptance table says which input tokens a target stage can accept directly
from a given output token. Anything not listed here needs a registered adapter
(conversion or bridge) or is incompatible.
"""

from __future__ import annotations

OUTPUT_FORMATS: dict[str, str] = {
    "png": "PNG still image (may carry an alpha channel)",
    "jpeg": "JPEG still image",
    "webp": "WebP still image",
    "mp4": "MP4 video",
    "webm": "WebM video",
    "transparent_video": "Video with alpha channel (for example WebM VP9 alpha or ProRes 4444)",
    "image_sequence": "Ordered sequence of frames or still images",
    "svg": "SVG vector scene or asset",
    "html": "HTML page or scene rendered in a browser",
    "canvas": "HTML Canvas 2D drawing code or export",
    "webgl": "WebGL scene",
    "threejs": "Three.js scene code",
    "blender_project": "Blender project (.blend) or Blender scene script",
    "project_file": "Editable project file for an editor (for example FCPXML or timeline JSON)",
    "wav": "WAV audio",
    "mp3": "MP3 audio",
    "script": "Script or narration text",
    "storyboard": "Structured storyboard",
    "text": "Plain text input such as a topic or prompt",
}

INPUT_FORMATS: dict[str, str] = {
    "image": "Still image (PNG, JPEG or WebP)",
    "reference_image": "Reference image for character, environment or style",
    "video": "Video file (MP4 or WebM)",
    "transparent_video": "Video with alpha channel",
    "image_sequence": "Image sequence",
    "svg": "SVG file or scene",
    "html": "HTML page or scene",
    "canvas": "Canvas 2D scene code",
    "webgl": "WebGL scene",
    "threejs": "Three.js scene",
    "blender_scene": "Blender scene or .blend project",
    "audio": "Audio file (WAV or MP3) such as narration or music",
    "script": "Script or narration text",
    "storyboard": "Storyboard document",
    "text": "Plain text such as a topic or prompt",
    "project_file": "Editable project file",
}

# Direct acceptance: output token -> target input tokens it satisfies without conversion.
ACCEPTANCE: dict[str, list[str]] = {
    "mp4": ["video"],
    "webm": ["video"],
    "transparent_video": ["transparent_video", "video"],
    "image_sequence": ["image_sequence", "image", "video"],
    "png": ["image", "reference_image"],
    "jpeg": ["image", "reference_image"],
    "webp": ["image", "reference_image"],
    "svg": ["svg"],
    "html": ["html"],
    "canvas": ["canvas"],
    "webgl": ["webgl"],
    "threejs": ["threejs"],
    "blender_project": ["blender_scene", "project_file"],
    "project_file": ["project_file"],
    "wav": ["audio"],
    "mp3": ["audio"],
    "script": ["script", "text"],
    "storyboard": ["storyboard"],
    "text": ["text", "script"],
}

# Inputs that may legitimately come from outside the recipe (the user or the Director).
EXTERNAL_INPUTS: set[str] = {"script", "text", "reference_image", "storyboard"}

# Known platform services that a recipe stage can name instead of an engine.
SERVICE_FORMATS: dict[str, dict[str, object]] = {
    "central-audio-service": {
        "description": "Centralised TTS / narration / music / SFX service. External narration takes priority; TTS is optional; no silent provider fallback.",
        "inputs": ["script", "audio"],
        "outputs": ["wav"],
    },
    "media-encoder": {
        "description": "Final mux and encode of assembled video and audio tracks.",
        "inputs": ["video", "audio", "image", "image_sequence", "transparent_video"],
        "outputs": ["mp4"],
    },
}


def is_direct(output: str, target_input: str) -> bool:
    return target_input in ACCEPTANCE.get(output, [])


def validate_output_tokens(tokens: list[str]) -> list[str]:
    return [t for t in tokens if t not in OUTPUT_FORMATS]


def validate_input_tokens(tokens: list[str]) -> list[str]:
    return [t for t in tokens if t not in INPUT_FORMATS]
