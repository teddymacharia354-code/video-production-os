"""Optional standard-voice synthesis. No provider fallback or voice cloning."""

from pathlib import Path
from time import monotonic
from typing import Callable
import wave

from pydantic import BaseModel, Field

RATE = 16000
STANDARD_USD_PER_CHARACTER = 0.000004


class SpeechError(Exception):
    pass


class VoiceLine(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    voice: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_-]{1,32}$")
    start_seconds: float = Field(ge=0, lt=300)
    end_seconds: float = Field(gt=0, le=300)


class PollySpeech:
    def __init__(self, region, client=None):
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("polly", region_name=region, config=Config(
                connect_timeout=4, read_timeout=20, retries={"total_max_attempts": 1}
            ))
        self.client = client
        self.voice_cache = None
        self.voice_expiry = 0

    def voices(self):
        from botocore.exceptions import BotoCoreError, ClientError
        if self.voice_cache is not None and monotonic() < self.voice_expiry:
            return self.voice_cache
        try:
            paginator = self.client.get_paginator("describe_voices")
            voices = [{"id": voice["Id"], "language": voice["LanguageCode"], "name": voice["Name"]}
                      for page in paginator.paginate(Engine="standard") for voice in page.get("Voices", ())]
        except (BotoCoreError, ClientError):
            raise SpeechError("Amazon Polly could not list standard voices for this deployment.") from None
        self.voice_cache, self.voice_expiry = voices, monotonic() + 900
        return voices

    def synthesize(self, lines: list[dict], output: Path, billed: Callable, still_active: Callable):
        from botocore.exceptions import BotoCoreError, ClientError

        def silence(stream, frames):
            while frames > 0:
                n = min(frames, RATE)
                stream.writeframesraw(b"\x00\x00" * n)
                frames -= n

        written = 0
        with wave.open(str(output), "wb") as stream:
            stream.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            for line in lines:
                if not still_active():
                    raise SpeechError("The production is no longer active.")
                start = round(line["start_seconds"] * RATE)
                finish = round(line["end_seconds"] * RATE)
                silence(stream, start - written)
                try:
                    result = self.client.synthesize_speech(
                        Engine="standard", OutputFormat="pcm", SampleRate=str(RATE), TextType="text",
                        VoiceId=line["voice"], Text=line["text"],
                    )
                    with result["AudioStream"] as sound:
                        content = sound.read((finish - start + 1) * 2)
                except (BotoCoreError, ClientError):
                    raise SpeechError("Amazon Polly rejected the requested synthesis or did not respond.") from None
                billed(result.get("RequestCharacters", len(line["text"])))
                if not content or len(content) % 2 or start + len(content) // 2 > finish:
                    raise SpeechError("A synthesized line did not fit its approved timeline window. Shorten the line or extend the window.")
                stream.writeframesraw(content)
                written = start + len(content) // 2
        return output
