"""Local speech: Whisper (speech to text) and Piper (text to speech) via sherpa-onnx.

Runs on CPU with no API key. Piper reads the checked answer word for word, which a
speech-to-speech model does not guarantee, so what you hear is what the guardrails passed.
"""
import io
import re
from functools import cached_property

import numpy as np
import sherpa_onnx
import soundfile as sf

from . import config

MAX_SECONDS = 30
_DIGITS = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "three": "3", "four": "4",
           "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}
_WORD = "|".join(sorted(_DIGITS, key=len, reverse=True))  # "one" before "o"
_SPOKEN_ID = re.compile(rf"\bE[\s,.-]*((?:(?:{_WORD}|\d)[\s,-]*){{2,5}}(?:{_WORD}|\d))\b", re.I)


class VoiceError(ValueError):
    pass


def fix_employee_ids(text: str) -> str:
    """'E-102', 'e 1 0 2' and 'E one oh two' all become 'E102'."""
    def join(m: re.Match) -> str:
        return "E" + "".join(_DIGITS.get(t.lower(), t) for t in re.findall(rf"{_WORD}|\d", m[1], re.I))
    return _SPOKEN_ID.sub(join, text)


def speakable(text: str) -> str:
    """Drop citation marks and spell out things a voice reads badly."""
    text = re.sub(r"\s*\[\d+\]", "", text)
    text = re.sub(r"\[REDACTED_\w+\]", "redacted", text)
    text = re.sub(r"\b(E|HD|LT|MN)-?(\d{3,6})\b", lambda m: f"{' '.join(m[1])} {' '.join(m[2])}", text)
    text = re.sub(r"\bINR\s*([\d,]+)", lambda m: m[1].replace(",", "") + " rupees", text)
    text = re.sub(r"(\d+)\.0\b", r"\1", text)
    return re.sub(r"[*_`#]", "", text)


class Voice:
    @cached_property
    def stt(self):
        base = config.SPEECH_MODELS_DIR / "sherpa-onnx-whisper-base.en"
        return sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(base / "base.en-encoder.int8.onnx"), decoder=str(base / "base.en-decoder.int8.onnx"),
            tokens=str(base / "base.en-tokens.txt"), num_threads=2)

    @cached_property
    def tts(self):
        base = config.SPEECH_MODELS_DIR / "vits-piper-en_US-amy-low"
        return sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
            vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                model=str(base / "en_US-amy-low.onnx"), tokens=str(base / "tokens.txt"),
                data_dir=str(base / "espeak-ng-data")), num_threads=2)))

    def available(self) -> bool:
        return (config.SPEECH_MODELS_DIR / "sherpa-onnx-whisper-base.en").is_dir() and \
               (config.SPEECH_MODELS_DIR / "vits-piper-en_US-amy-low").is_dir()

    def transcribe(self, wav: bytes) -> str:
        try:
            samples, rate = sf.read(io.BytesIO(wav), dtype="float32", always_2d=True)
        except sf.LibsndfileError as exc:
            raise VoiceError("Could not read that audio. Send a WAV file.") from exc
        mono = samples.mean(axis=1)
        if len(mono) > MAX_SECONDS * rate:
            raise VoiceError(f"Please keep recordings under {MAX_SECONDS} seconds.")
        # Whisper invents text for silence, so check for a signal first.
        if len(mono) < 0.3 * rate or float(np.sqrt(np.mean(mono**2))) < 0.002:
            raise VoiceError("I didn't hear anything. Please try again.")
        stream = self.stt.create_stream()
        stream.accept_waveform(rate, mono)
        self.stt.decode_stream(stream)
        return fix_employee_ids(stream.result.text.strip())

    def speak(self, text: str) -> bytes:
        audio = self.tts.generate(speakable(text))
        out = io.BytesIO()
        sf.write(out, np.array(audio.samples, dtype=np.float32), audio.sample_rate, format="WAV", subtype="PCM_16")
        return out.getvalue()
