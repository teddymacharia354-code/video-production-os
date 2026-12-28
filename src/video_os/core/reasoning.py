"""Provider-neutral, opt-in drafting for a production brief."""

import json
from threading import BoundedSemaphore
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, Field, ValidationError, model_validator

from video_os.core.scene_art import SceneGraphic


class DraftError(Exception):
    pass


class DraftRequest(BaseModel):
    brief: str = Field(min_length=5, max_length=6000)
    duration_seconds: int = Field(default=30, ge=5, le=300)
    scene_count: int = Field(default=4, ge=1, le=30)
    include_narration: bool = False
    research_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    require_renderable: bool = False
    compute: Literal["auto", "bounded_cpu", "ec2_cpu", "kaggle_gpu"] = "auto"


class DraftScene(BaseModel):
    beat: str = Field(min_length=1, max_length=1200)
    seconds: float = Field(ge=0.5, le=30)
    purpose: Literal["establishing", "character_reaction", "object_focus", "explanation", "emotional", "tension"]
    graphic: SceneGraphic | None = None
    suggested_engines: list[str] = Field(default_factory=list, max_length=3)
    direction: str = Field(default="", max_length=400)
    narration_text: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def check_graphic(self):
        graphic = self.graphic
        if graphic:
            graphic.validate_method(graphic.method, self.seconds)
        return self


class ScriptDraft(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    script: str = Field(min_length=1, max_length=15000)
    scenes: list[DraftScene] = Field(min_length=1, max_length=30)


class ReasoningProvider(Protocol):
    def generate(self, system: str, context: str) -> str: ...


class OpenAICompatible:
    def __init__(self, api_key, model, base_url):
        self.api_key, self.model, self.base_url = api_key, model, base_url.rstrip("/")

    def generate(self, system, context):
        response = httpx.post(self.base_url + "/chat/completions", timeout=60,
                              headers={"Authorization": f"Bearer {self.api_key}"}, json={
                                  "model": self.model, "response_format": {"type": "json_object"},
                                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": context}],
                              })
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]


class AnthropicMessages:
    def __init__(self, api_key, model):
        self.api_key, self.model = api_key, model

    def generate(self, system, context):
        response = httpx.post(
            "https://api.anthropic.com/v1/messages", timeout=60,
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
            json={"model": self.model, "max_tokens": 3500, "system": system,
                  "messages": [{"role": "user", "content": context}]},
        )
        response.raise_for_status()
        return "".join(block["text"] for block in response.json()["content"] if block["type"] == "text")


class BedrockConverse:
    def __init__(self, model, region):
        import boto3
        from botocore.config import Config

        self.model = model
        self.client = boto3.client("bedrock-runtime", region_name=region, config=Config(
            connect_timeout=4, read_timeout=55, retries={"mode": "adaptive", "total_max_attempts": 2},
        ))

    def generate(self, system, context):
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            result = self.client.converse(
                modelId=self.model,
                system=[{"text": system}],
                messages=[{"role": "user", "content": [{"text": context}]}],
                inferenceConfig={"maxTokens": 4500, "temperature": .45},
                toolConfig={
                    "tools": [{"toolSpec": {"name": "draft_production", "description": "Return the creative plan as data.",
                                           "inputSchema": {"json": ScriptDraft.model_json_schema()}}}],
                    "toolChoice": {"any": {}},
                },
            )
        except (BotoCoreError, ClientError) as error:
            code = error.response["Error"]["Code"] if isinstance(error, ClientError) else type(error).__name__
            raise DraftError(f"The configured reasoning provider could not draft this project ({code}).") from None
        content = result["output"]["message"]["content"]
        draft = next((block["toolUse"]["input"] for block in content
                      if "toolUse" in block and block["toolUse"]["name"] == "draft_production"), None)
        if draft:
            return json.dumps(draft)
        response = "".join(item.get("text", "") for item in content).strip()
        if response.startswith("```") and response.endswith("```"):
            response = response.split("\n", 1)[-1].rsplit("```", 1)[0]
        return response


class ScriptDirector:
    def __init__(self, settings):
        self.provider: ReasoningProvider | None = None
        self.in_flight = BoundedSemaphore(1)
        if settings.llm_model and settings.llm_provider == "openai" and settings.openai_api_key:
            self.provider = OpenAICompatible(settings.openai_api_key, settings.llm_model, settings.openai_base_url)
        elif settings.llm_model and settings.llm_provider == "anthropic" and settings.anthropic_api_key:
            self.provider = AnthropicMessages(settings.anthropic_api_key, settings.llm_model)
        elif settings.llm_model and settings.llm_provider == "bedrock":
            self.provider = BedrockConverse(settings.llm_model, settings.aws_region)

    def draft(self, channel, request: DraftRequest, scene_methods=(), engines=(), research=None) -> ScriptDraft:
        if self.provider is None:
            raise DraftError("Connect a reasoning provider to generate a script draft.")
        if not request.scene_count * .5 <= request.duration_seconds <= request.scene_count * 30:
            raise DraftError("The requested duration does not fit the chosen number of scenes.")
        context = {
            "channel": channel.model_dump(include={
                "name", "niche", "target_audience", "language", "target_geography", "tone", "script_style",
                "visual_identity", "content_restrictions", "content_strategy",
                "default_output", "qa_requirements", "budget_per_video_usd", "preferred_engines",
            }),
            "request": request.model_dump(),
            "available_visual_methods": list(scene_methods),
            "executable_scene_engines": list(engines),
            "research_context": research,
        }
        system = (
            "Draft an original narration script and editable scene beats. Follow the channel language, audience, "
            "style and restrictions. Use only facts present in the brief. Preserve uncertainty and avoid copying competitors. "
            "Match the requested count and runtime; each scene is 0.5 to 30 seconds. "
            "Author a distinctive opening, visual contrast, escalation or explanation, and an ending appropriate to the channel. "
            "Select a concrete visual method supported by an executable engine, with a specific subject and justification in direction. "
            "Viewer-facing graphic titles must communicate the actual story or idea. Use meaningful text from the brief; "
            "never print production directions, method names such as Kinetic Typography or Labeled Diagram, or engine names on screen. "
            "For a quiet or silent production, make the visual sequence understandable from the headings and labels alone. "
            "Use the creative guidance attached to available engines as editorial references within their verified scope. "
            "Combine approaches when the story moves from one kind of explanation or action to another. "
            "Select the best engines for each scene in suggested_engines, independently, preserving meaningful variation. "
            "For require_renderable, supply a valid graphic at every scene and use no assumed external assets. "
            "If include_narration is true, include short voice lines under two spoken words per second of that scene. Otherwise leave narration_text empty. "
            "Use chart values or beat times only when supported by the brief or clearly identified as illustrative. Never guess media IDs or deployment state. "
            "Return JSON without Markdown. Use fields title, script, scenes. Scene fields are beat, seconds, purpose, graphic, "
            "suggested_engines, direction, narration_text. Purpose must be establishing, character_reaction, object_focus, "
            "explanation, emotional, or tension. Graphic fields are optional according to method: title, method, labels, "
            "accent (#RRGGBB), chart (label and value), units, character (setting room/street/hall, action observe/walk/react, "
            "framing wide/push_in/follow, mood dusk/night), beats (seconds and strength). For geometry, omit chart to use legs 3 and 4, "
            "or supply exactly two leg lengths between 1 and 10 without the hypotenuse or areas. Write beat as a sentence, with suggested_engines "
            "and direction at the same level as beat. For a place the chosen engine cannot draw, "
            "use an available visual approach and describe the setting in the story."
        )
        try:
            if not self.in_flight.acquire(blocking=False):
                raise DraftError("Another creative brief is being drafted. Wait for that request to finish.")
            try:
                try:
                    result = ScriptDraft.model_validate_json(self.provider.generate(system, json.dumps(context)))
                except ValidationError as response_error:
                    context["correction"] = [{"path": error["loc"], "problem": error["msg"]}
                                              for error in response_error.errors(include_input=False)[:12]]
                    result = ScriptDraft.model_validate_json(self.provider.generate(system, json.dumps(context)))
            finally:
                self.in_flight.release()
        except (httpx.HTTPError, ValueError, ValidationError, KeyError, IndexError, TypeError):
            raise DraftError("The provider did not return a usable script draft.") from None
        if len(result.scenes) != request.scene_count or abs(
            sum(beat.seconds for beat in result.scenes) - request.duration_seconds
        ) > 2:
            raise DraftError("The draft did not match the requested scene count or duration.")
        if scene_methods and any(scene.graphic and scene.graphic.method not in {"auto", *scene_methods}
                                 for scene in result.scenes):
            raise DraftError("The draft uses a visual method unavailable to this channel.")
        if request.require_renderable and any(scene.graphic is None for scene in result.scenes):
            raise DraftError("The proposed brief requires unspecified media. Add visual constraints and draft it again.")
        engine_ids = {engine["id"] for engine in engines}
        for scene in result.scenes:
            scene.suggested_engines = [engine for engine in scene.suggested_engines if engine in engine_ids]
            if not request.include_narration:
                scene.narration_text = ""
        return result
