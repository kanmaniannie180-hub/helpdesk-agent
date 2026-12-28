"""HTTP API and web page."""
import base64
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import config, guardrails
from .agent import HelpdeskAgent
from .voice import Voice, VoiceError

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
MAX_AUDIO_BYTES = 12_000_000
THREAD_ID = r"^[\w-]{8,64}$"
agent, voice = HelpdeskAgent(), Voice()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await agent.start()
    yield
    await agent.stop()


app = FastAPI(title="HR/IT helpdesk agent", lifespan=lifespan)


class ChatRequest(BaseModel):
    message: str = Field(max_length=20_000)
    thread_id: str = Field(pattern=THREAD_ID)


@app.get("/")
async def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health")
async def health():
    return {"ok": True, "voice": voice.available(), "model": config.LLM_MODEL}


@app.post("/api/chat")
async def chat(req: ChatRequest):
    return await agent.ask(req.message, req.thread_id)


@app.post("/api/voice")
async def voice_chat(audio: UploadFile = File(), thread_id: str = Form(pattern=THREAD_ID)):
    """Speech in, speech out. The transcript takes the same path as typed text."""
    if not voice.available():
        raise HTTPException(503, "Speech models are missing. Run python scripts/download_models.py.")
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "That recording is too large.")
    try:
        transcript = await run_in_threadpool(voice.transcribe, data)
    except VoiceError as exc:
        raise HTTPException(422, str(exc)) from exc
    result = await agent.ask(transcript, thread_id)
    speech = await run_in_threadpool(voice.speak, result["answer"])
    return {"transcript": guardrails.redact_pii(transcript)[0], **result,
            "audio_wav_base64": base64.b64encode(speech).decode()}
