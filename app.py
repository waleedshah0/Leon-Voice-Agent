import base64
import io
import logging
import os
import tempfile
import unicodedata
from pathlib import Path

import requests
from dotenv import dotenv_values, load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
CONFIG_FILE = BASE_DIR / ".env"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

load_dotenv(CONFIG_FILE, override=True)
CONFIG_VALUES = dotenv_values(CONFIG_FILE)


def get_setting(name: str, default=None):
    value = os.getenv(name)
    if value not in (None, ""):
        return value

    value = CONFIG_VALUES.get(name)
    if value not in (None, ""):
        return value

    return default


def ensure_config():
    missing = []

    if not get_setting("OPENAI_API_KEY"):
        missing.append("OPENAI_API_KEY")

    use_local = get_setting("SUPERTONE_LOCAL", "0").lower() in ("1", "true", "yes")
    if not use_local:
        for name in ("SUPERTONE_API_KEY", "SUPERTONE_VOICE_ID"):
            if not get_setting(name):
                missing.append(name)
    else:
        if not get_setting("SUPERTONE_VOICE_ID"):
            missing.append("SUPERTONE_VOICE_ID")

    if missing:
        raise RuntimeError(f"Missing required environment variable(s): {', '.join(missing)}")


def openai_client() -> OpenAI:
    return OpenAI(api_key=get_setting("OPENAI_API_KEY"))


def extract_citations(response):
    citations = []

    for item in getattr(response, "output", []) or []:
        for content in getattr(item, "content", []) or []:
            for annotation in getattr(content, "annotations", []) or []:
                if getattr(annotation, "type", None) == "url_citation":
                    citations.append(
                        {
                            "title": getattr(annotation, "title", None)
                            or getattr(annotation, "url", ""),
                            "url": getattr(annotation, "url", ""),
                        }
                    )

    return citations


def transcribe_audio(audio_file: UploadFile) -> str:
    suffix = Path(audio_file.filename or "recording.webm").suffix or ".webm"

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp:
        temp_path = Path(temp.name)
        audio_file.file.seek(0)
        temp.write(audio_file.file.read())

    try:
        with temp_path.open("rb") as file_handle:
            transcription = openai_client().audio.transcriptions.create(
                file=file_handle,
                model=get_setting("OPENAI_TRANSCRIBE_MODEL", "whisper-1"),
                response_format="text",
            )
        return transcription if isinstance(transcription, str) else transcription.text
    finally:
        temp_path.unlink(missing_ok=True)


def generate_answer(user_text: str):
    response = openai_client().responses.create(
        model=get_setting("OPENAI_CHAT_MODEL", "gpt-4o"),
        tools=[{"type": "web_search"}],
        input=[
            {
                "role": "system",
                "content": (
                    "You are a concise voice assistant. Answer naturally for spoken playback "
                    "in 280 characters or fewer. Use web search for current facts, news, "
                    "prices, schedules, or anything that may have changed."
                ),
            },
            {"role": "user", "content": user_text},
        ],
    )

    return response.output_text or "I could not generate a response.", extract_citations(response)


def synthesize_speech(text: str):
    use_local = get_setting("SUPERTONE_LOCAL", "0").lower() in ("1", "true", "yes")

    if use_local:
        try:
            from supertonic import TTS
        except ImportError as e:
            logger.error("Supertonic package missing", exc_info=e)
            raise RuntimeError("Local Supertonic requested but the package is not installed.")

        try:
            import soundfile as sf
        except ImportError as e:
            logger.error("soundfile package missing", exc_info=e)
            raise RuntimeError("Local Supertonic TTS requires the 'soundfile' package.")

        # Sanitize text: remove only non-Latin scripts (Urdu, Arabic, CJK, etc.)
        # Keep ASCII, Latin letters, numbers, punctuation, and symbols
        sanitized = ""
        for char in text:
            category = unicodedata.category(char)
            # Keep ASCII (includes ASCII letters, digits, punctuation, spaces)
            if ord(char) < 128:
                sanitized += char
            # Keep Latin letters (Ll, Lu, Lt, Lm)
            elif category in ('Ll', 'Lu', 'Lt', 'Lm'):
                sanitized += char
            # Keep numbers, punctuation, symbols, and separators
            elif category[0] in ('N', 'P', 'S', 'Z'):
                sanitized += char
            # Filter out 'Lo' (Letter, Other) - includes CJK, Arabic, Urdu, Devanagari, etc.
        
        sanitized = sanitized.strip()
        if not sanitized:
            logger.warning(f"Sanitization removed all content from: {text[:100]}")
            sanitized = "Response could not be synthesized."

        voice_name = get_setting("SUPERTONE_VOICE_ID", "F5")
        tts = TTS(auto_download=True)
        style = tts.get_voice_style(voice_name=voice_name)

        try:
            wav, _duration = tts.synthesize(
                text=sanitized,
                lang=get_setting("SUPERTONE_LANGUAGE", "en"),
                voice_style=style,
                total_steps=8,
                speed=1.0,
            )
        except ValueError as e:
            logger.warning(f"Supertonic synthesis failed for text, using fallback: {e}")
            # Fallback: use only ASCII letters and spaces
            fallback = "".join(c for c in sanitized if ord(c) < 128)
            if not fallback.strip():
                fallback = "Response could not be synthesized."
            wav, _duration = tts.synthesize(
                text=fallback,
                lang=get_setting("SUPERTONE_LANGUAGE", "en"),
                voice_style=style,
                total_steps=8,
                speed=1.0,
            )

        buf = io.BytesIO()
        sf.write(buf, wav.squeeze(), 44100, format="WAV")
        buf.seek(0)
        return buf.read(), "audio/wav"

    voice_id = get_setting("SUPERTONE_VOICE_ID")
    endpoint = f"https://supertoneapi.com/v1/text-to-speech/{voice_id}"

    response = requests.post(
        endpoint,
        headers={
            "Content-Type": "application/json",
            "x-sup-api-key": get_setting("SUPERTONE_API_KEY", ""),
        },
        json={
            "text": text[:300],
            "language": get_setting("SUPERTONE_LANGUAGE", "en"),
            "style": get_setting("SUPERTONE_STYLE", "neutral"),
            "model": get_setting("SUPERTONE_MODEL", "supertonic_api_3"),
            "output_format": get_setting("SUPERTONE_OUTPUT_FORMAT", "mp3"),
            "voice_settings": {"speed": 1},
        },
        timeout=60,
    )
    response.raise_for_status()

    return response.content, response.headers.get("content-type", "audio/mp3")


app = FastAPI(title="Voice Agent")
app.mount("/static", StaticFiles(directory=PUBLIC_DIR), name="static")


@app.get("/", response_class=FileResponse)
def index():
    return PUBLIC_DIR / "index.html"


@app.get("/api/health")
def health():
    use_local = get_setting("SUPERTONE_LOCAL", "0").lower() in ("1", "true", "yes")

    return {
        "ok": True,
        "transcriptionModel": get_setting("OPENAI_TRANSCRIBE_MODEL", "whisper-1"),
        "chatModel": get_setting("OPENAI_CHAT_MODEL", "gpt-4o"),
        "ttsModel": get_setting("SUPERTONE_MODEL", "supertonic_api_3"),
        "usingLocalSupertone": use_local,
        "hasOpenAIKey": bool(get_setting("OPENAI_API_KEY")),
        "hasSupertoneKey": bool(get_setting("SUPERTONE_API_KEY")),
        "hasSupertoneVoice": bool(get_setting("SUPERTONE_VOICE_ID")),
    }


@app.post("/api/voice")
def voice(audio: UploadFile = File(...)):
    try:
        ensure_config()

        transcript_text = transcribe_audio(audio).strip()
        if not transcript_text:
            raise HTTPException(status_code=400, detail="I could not detect speech in that recording.")

        answer_text, citations = generate_answer(transcript_text)
        speech_bytes, content_type = synthesize_speech(answer_text)

        return {
            "transcript": transcript_text,
            "answer": answer_text,
            "citations": citations,
            "audio": {
                "contentType": content_type,
                "base64": base64.b64encode(speech_bytes).decode("ascii"),
            },
        }
    except requests.HTTPError as error:
        detail = error.response.text if error.response is not None else str(error)
        logger.exception("Supertone TTS failed")
        raise HTTPException(status_code=502, detail=f"Supertone TTS failed: {detail}")
    except RuntimeError as error:
        logger.exception("Runtime error in voice endpoint")
        raise HTTPException(status_code=400, detail=str(error))
    except Exception as error:
        logger.exception("Unexpected error in voice endpoint")
        raise HTTPException(status_code=500, detail=str(error) or "Voice request failed.")


if __name__ == "__main__":
    import uvicorn

    port = int(get_setting("PORT", "3000"))
    uvicorn.run("app:app", host="0.0.0.0", port=port, log_level="info")
