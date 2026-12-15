"""HTTP API for the kiosk UI. Run: ``python -m voice_memory.api`` (api.host:api.port, default 127.0.0.1:8001).

- ``POST /turn``        ``{"session_id": "kiosk-01", "text": "where is her office?", "speak": true, "language"?, "reception"?}``
                        -> TurnResult. Typed or spoken in Hindi, Kannada, Malayalam, Telugu or Tamil, it is answered in that
                        language (``TurnResult.language``); ``language`` is only a hint (the tapped language button).
                        ``reception``: the receptionist's state from the kiosk (``reception.ReceptionContext``).
- ``POST /turn/audio``  multipart: ``session_id`` + ``audio`` (16-bit PCM WAV, any rate) [+ ``language``, ``reception`` (JSON)]
- ``POST /receptionist`` ``{"session_id": ..., "language"?, "reception"?}``: the on-screen "Talk to the receptionist" button
                        -> the Ticket plus ``handoff_to`` (receptionist | coordinator), ``message``, ``speech``, ``room_id``
- ``POST /translate``   ``{"text": <English>, "language": "kn"}`` -> ``{text, speech, complete}``: for the kiosk's own sentences
- ``POST /reception/notice`` ``{"reception": {...}, "language": "kn"}`` -> the "receptionist is away" notice, in that language
- ``GET  /languages``   the supported languages, and whether the translator and the voices are ready
- ``POST /session/reset`` ``{"session_id": ...}``: a new visitor; forget the conversation
- ``GET /health``: this module, plus rag-core's /health when reachable

TurnResult carries the screen ``answer``, the spoken ``speech`` (and its WAV as base64 when
``speak``), the buttons in ``options``, ``room_ids`` for navigation, and ``latency_ms``.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

import json

from voice_memory.config import get_settings
from voice_memory.i18n.languages import LANGUAGES
from voice_memory.receptionist import ButtonReply, Receptionist, TurnResult, build_receptionist
from voice_memory.reception import ReceptionContext, away_text
from voice_memory.speech.audio import read_wav, resample

_state: dict[str, Receptionist] = {}


def receptionist() -> Receptionist:
    if "r" not in _state:
        _state["r"] = build_receptionist(get_settings())
    return _state["r"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(receptionist)  # load the speech models before the first visitor
    yield


app = FastAPI(title="voice-memory: CHRIST University 8th floor receptionist", version="0.1.0", lifespan=lifespan)


class TurnRequest(BaseModel):
    session_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    speak: bool = True
    language: str | None = None
    reception: ReceptionContext | None = None


class SessionRequest(BaseModel):
    session_id: str = Field(min_length=1)
    language: str | None = None
    reception: ReceptionContext | None = None


class TranslateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    language: str = Field(min_length=2, max_length=3)
    reception: ReceptionContext | None = None  # names in the text (a coordinator) are written the way the sheet spells them


class TranslateBatch(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=60)
    language: str = Field(min_length=2, max_length=3)


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    language: str = Field(min_length=2, max_length=3)


class NoticeRequest(BaseModel):
    reception: ReceptionContext
    language: str = "en"


@app.post("/turn", response_model=TurnResult)
async def turn(request: TurnRequest) -> TurnResult:
    return await run_in_threadpool(receptionist().handle_text, request.session_id, request.text, speak=request.speak,
                                   language=request.language, reception=request.reception)


def _reception_from_form(raw: str | None) -> ReceptionContext | None:
    if not raw:
        return None
    try:
        return ReceptionContext.model_validate(json.loads(raw))
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=f"reception must be the JSON of a ReceptionContext: {exc}") from exc


@app.post("/turn/audio", response_model=TurnResult)
async def turn_audio(session_id: str = Form(...), audio: UploadFile = File(...), speak: bool = Form(True),
                     language: str | None = Form(None), reception: str | None = Form(None)) -> TurnResult:
    try:
        samples, rate = read_wav(await audio.read())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"audio must be 16-bit PCM WAV: {exc}") from exc
    target = get_settings().audio.sample_rate
    samples = resample(samples, rate, target)
    return await run_in_threadpool(receptionist().handle_audio, session_id, samples, target, speak=speak,
                                   language=language, reception=_reception_from_form(reception))


@app.post("/receptionist", response_model=ButtonReply)
async def call_receptionist(request: SessionRequest) -> ButtonReply:
    return await run_in_threadpool(receptionist().press_receptionist_button, request.session_id,
                                   reception=request.reception, language=request.language)


@app.post("/translate")
async def translate(request: TranslateRequest) -> dict:
    """English -> a supported language, for sentences the kiosk writes itself (a route, a facility, a notice)."""
    if request.language not in LANGUAGES:
        raise HTTPException(status_code=422, detail=f"language is one of {', '.join(LANGUAGES)}")
    r = receptionist()

    def work() -> dict:
        from voice_memory.receptionist import _RECEPTION

        token = _RECEPTION.set(request.reception)
        try:
            said = r.interp.say(request.text, request.language)
        finally:
            _RECEPTION.reset(token)
        return {"text": said.text, "speech": said.speech, "complete": said.complete, "language": request.language}

    return await run_in_threadpool(work)


@app.post("/translate/batch")
async def translate_batch(request: TranslateBatch) -> dict:
    """Many English sentences at once (a route's steps, the notices under an answer)."""
    if request.language not in LANGUAGES:
        raise HTTPException(status_code=422, detail=f"language is one of {', '.join(LANGUAGES)}")
    r = receptionist()
    return {"texts": await run_in_threadpool(lambda: [x.text for x in r.interp.say_many(request.texts, request.language)]),
            "language": request.language}


@app.post("/speak")
async def speak(request: SpeakRequest) -> Response:
    """A sentence in Hindi, Kannada, Malayalam, Telugu or Tamil as a WAV (the sentence is already in that language)."""
    if request.language not in LANGUAGES or request.language == "en":
        raise HTTPException(status_code=422, detail="language is one of hi, kn, ml, te, ta")
    r = receptionist()

    def work() -> bytes | None:
        return r.tts.say(r.interp.for_voice(request.text, request.language), request.language).wav

    wav = await run_in_threadpool(work)
    if wav is None:
        raise HTTPException(status_code=404, detail="no voice for this language: the browser's voice is used instead")
    return Response(wav, media_type="audio/wav")


@app.post("/reception/notice")
async def reception_notice(request: NoticeRequest) -> dict:
    """The notice a visitor sees while the receptionist is away, in their language."""
    if request.language not in LANGUAGES:
        raise HTTPException(status_code=422, detail=f"language is one of {', '.join(LANGUAGES)}")
    ctx = request.reception
    if not ctx.away:
        return {"away": False, "text": "", "speech": "", "language": request.language}
    r = receptionist()

    def work() -> dict:
        from voice_memory.receptionist import _RECEPTION

        token = _RECEPTION.set(ctx)
        try:
            said = r.interp.say(away_text(ctx), request.language)
        finally:
            _RECEPTION.reset(token)
        return {"away": True, "text": said.text, "speech": said.speech, "language": request.language,
                "english": away_text(ctx)}

    return await run_in_threadpool(work)


@app.get("/languages")
async def languages() -> dict:
    r = receptionist()
    return {
        "enabled": r.interp.enabled,
        "languages": [{"code": l.code, "name": l.name, "native": l.native, "bcp47": l.bcp47}
                      for l in LANGUAGES.values() if l.code in get_settings().language.supported],
        "translator_ready": r.interp.translator_ready,
        "translator_error": getattr(r.interp.translator, "error", None),
        "voices": r.tts.indic_ready,
    }


@app.post("/session/reset")
async def reset(request: SessionRequest) -> dict:
    receptionist().new_visitor(request.session_id)
    return {"status": "reset"}


@app.get("/health")
async def health() -> dict:
    r = receptionist()
    out = {"status": "ok", "faculty_known": len(r.kb.people), "stt": type(r.stt).__name__,
           "tts": type(r.tts._engine).__name__, "rag": None,
           "languages": {"enabled": r.interp.enabled, "translator_ready": r.interp.translator_ready,
                         "translator_error": getattr(r.interp.translator, "error", None),
                         "voices_loaded": r.tts.indic_loaded}}
    try:
        out["rag"] = r.rag.health() if hasattr(r.rag, "health") else "inprocess"
    except Exception as exc:  # noqa: BLE001
        out["rag"] = f"unreachable: {exc}"
    return out


def main() -> None:
    import uvicorn

    cfg = get_settings().api
    uvicorn.run(app, host=cfg.host, port=cfg.port)


if __name__ == "__main__":
    main()
