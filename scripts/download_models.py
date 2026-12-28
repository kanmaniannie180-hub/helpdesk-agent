"""Download the speech models (about 275 MB) into ./models, or the folder given as an argument.

    python scripts/download_models.py [folder]
"""
import sys
import tarfile
import urllib.request
from pathlib import Path

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
MODELS = {"sherpa-onnx-whisper-base.en": "asr-models", "vits-piper-en_US-amy-low": "tts-models"}
UNUSED = {"base.en-encoder.onnx", "base.en-decoder.onnx"}  # full precision; the app uses int8

target = Path(sys.argv[1] if len(sys.argv) > 1 else "models")
target.mkdir(parents=True, exist_ok=True)
for name, group in MODELS.items():
    done = target / name / ".complete"
    if done.exists():
        print(f"{name}: already downloaded")
        continue
    print(f"{name}: downloading", flush=True)
    with urllib.request.urlopen(f"{BASE}/{group}/{name}.tar.bz2", timeout=60) as response, \
            tarfile.open(fileobj=response, mode="r|bz2") as archive:
        for member in archive:
            if Path(member.name).name not in UNUSED and "test_wavs" not in member.name:
                archive.extract(member, target, filter="data")
    done.touch()
print("Speech models are ready in", target)
