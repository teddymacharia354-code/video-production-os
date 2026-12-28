"""Pinned Kokoro CPU narration packaged for disposable production workers."""
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic
import wave

from video_os.core.speech import SpeechError

MODEL = "kokoro-v1.0.int8.onnx"
BANK = "voices-v1.0.bin"
MODEL_SHA256 = "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb"
BANK_SHA256 = "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"
VOICES = {"af_heart": "en-us", "af_sarah": "en-us", "am_michael": "en-us", "bf_emma": "en-gb"}
RATE = 24000


def chunks(text, pronunciations):
    for word, speak in sorted(pronunciations.items(), key=lambda item: -len(item[0])):
        if word and speak:
            text = re.sub(r"(?<!\w)" + re.escape(word) + r"(?!\w)", lambda _: speak, text, flags=re.I)
    text = re.sub(r'\s+', ' ', text).strip()
    for segment in re.split(r'(?<=[.!?])\s+(?=[\w“"‘])', text):
        rest = segment.strip()
        while len(rest) > 220:
            point = max(rest.rfind(',', 0, 220), rest.rfind(';', 0, 220))
            if point < 75:
                point = rest.rfind(' ', 0, 220)
            if point < 1:
                point = 220
            yield rest[:point+1].strip(), .12
            rest = rest[point+1:].lstrip()
        if rest:
            yield rest, .34 if rest.endswith(('…','...')) else .15


def render_on_worker(settings, work):
    root = Path(os.environ.get("VIDEO_OS_SCENE_ASSETS", "/opt/video-os-worker/scene-assets")) / "kokoro"
    output = work / "kokoro-narration.wav"
    if not root.is_dir():
        raise SpeechError("The worker lacks the approved Kokoro model.")
    data = work / "voice-plan.json"
    data.write_text(json.dumps(settings), encoding="utf-8")
    packages = work / "voice-packages"
    packages.mkdir()
    pip = [sys.executable, "-m", "pip", "--disable-pip-version-check", "--no-cache-dir", "-q", "install",
           "--no-index", "--no-deps", "--no-compile", "--target", str(packages),
           *map(str, sorted((root/"wheels").glob("*.whl")))]
    voiced_seconds = sum(line["end_seconds"] - line["start_seconds"] for line in settings["lines"])
    deadline = min(450, max(200, round(70 + voiced_seconds * 6)))
    with (work / "kokoro.log").open("wb") as log:
        try:
            subprocess.run(pip, stdout=log, stderr=subprocess.STDOUT, timeout=95, check=True)
            env = {"PATH":os.defpath,"PYTHONPATH":str(packages),"TMPDIR":str(work),
                   "OPENBLAS_NUM_THREADS":"1","OMP_NUM_THREADS":"1","PYTHONDONTWRITEBYTECODE":"1"}
            subprocess.run([sys.executable, str(Path(__file__).resolve()), str(root), str(data), str(output)],
                           env=env, stdout=log, stderr=subprocess.STDOUT, timeout=deadline, check=True)
        except subprocess.TimeoutExpired:
            raise TimeoutError("Kokoro exceeded its bounded CPU synthesis time.") from None
        except (OSError, subprocess.SubprocessError):
            known = ("Kokoro model or voice bank", "Narration line", "Kokoro produced a nonfinite", "ImportError", "ModuleNotFoundError")
            reason = next((line.strip() for line in reversed((work/"kokoro.log").read_text(errors="replace").splitlines())
                           if any(line.strip().startswith(name) for name in known)), "")
            if reason:
                print(reason[:200], flush=True)
            raise SpeechError("Kokoro could not produce the approved narration on this worker.") from None
    return output


def synthesize(root, request, output):
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    for name, expected in ((MODEL, MODEL_SHA256), (BANK, BANK_SHA256)):
        with (root/name).open("rb") as stream:
            if file_digest(stream,"sha256").hexdigest() != expected:
                raise ValueError("Kokoro model or voice bank does not match its approved checksum")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    model = Kokoro.from_session(ort.InferenceSession(str(root/MODEL),sess_options=options,
                                providers=["CPUExecutionProvider"]), str(root/BANK))
    with wave.open(str(output),"wb") as wav:
        wav.setparams((1,2,RATE,0,"NONE","not compressed"))
        written=0
        for line in request["lines"]:
            start, end = (round(line[key]*RATE) for key in ("start_seconds","end_seconds"))
            voice=line["voice"]
            pieces=[]
            for content, pause in chunks(line["text"], request["pronunciations"]):
                samples, rate=model.create(content,voice=voice,speed=request["speed"],lang=VOICES[voice],trim=True)
                if rate != RATE or not len(samples) or not np.isfinite(samples).all():
                    raise ValueError("Kokoro produced a nonfinite or empty narration chunk")
                fade = min(len(samples)//3, int(RATE*.007))
                if fade:
                    up=np.linspace(0,1,fade)
                    samples[:fade]*=up
                    samples[-fade:]*=up[::-1]
                pieces.extend([samples,np.zeros(int(RATE*pause),dtype=np.float32)])
            if not pieces:
                raise ValueError("Narration line is empty after preprocessing")
            spoken=np.concatenate(pieces[:-1])
            if start+len(spoken)>end:
                raise ValueError("Narration line does not fit its approved time window")
            wav.writeframesraw(b"\0\0"*(start-written))
            wav.writeframesraw(np.asarray(np.clip(spoken,-.96,.96)*32767,dtype="<i2").tobytes())
            written=start+len(spoken)


if __name__ == "__main__":
    synthesize(Path(sys.argv[1]),json.loads(Path(sys.argv[2]).read_text()),Path(sys.argv[3]))
