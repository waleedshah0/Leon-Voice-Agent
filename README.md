# Voice Agent

A Python web voice agent. The browser records microphone audio, the server transcribes it with OpenAI Whisper, sends the text to an OpenAI GPT model with web search enabled, then returns spoken audio from Supertone Supertonic 3.

## Flow

1. Browser records the user with `MediaRecorder`.
2. `POST /api/voice` sends the audio to Flask.
3. Flask transcribes audio through OpenAI `audio.transcriptions` using `whisper-1`.
4. Flask calls the OpenAI Responses API with the `web_search` tool enabled.
5. Flask sends the generated answer to Supertone TTS using `supertonic_api_3`.
6. Browser plays the returned audio.

The project already defaults to those models, but you can override them with environment variables if needed:

```bash
OPENAI_TRANSCRIBE_MODEL=whisper-1
SUPERTONE_MODEL=supertonic_api_3
```

## Setup

```bash
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Fill in `.env`:

```bash
OPENAI_API_KEY=sk-your-openai-key
SUPERTONE_API_KEY=your-supertone-api-key
SUPERTONE_VOICE_ID=your-supertone-voice-id
SUPERTONE_LOCAL=0
OPENAI_TRANSCRIBE_MODEL=whisper-1
OPENAI_CHAT_MODEL=gpt-4o
SUPERTONE_MODEL=supertonic_api_3
SUPERTONE_LANGUAGE=en
SUPERTONE_STYLE=neutral
SUPERTONE_OUTPUT_FORMAT=mp3
```

To use local on-device Supertonic TTS instead of the cloud API:

```bash
SUPERTONE_LOCAL=1
SUPERTONE_VOICE_ID=M1
```

Then run the server locally:

```bash
uvicorn app:app --host 0.0.0.0 --port 3000
```

For development with auto-reload:

```bash
uvicorn app:app --host 0.0.0.0 --port 3000 --reload
```

Open `http://localhost:3000`.

## Notes

- The OpenAI key should never be committed. Keep it in `.env` only.
- Rotate the OpenAI key that was pasted into chat because it has been exposed.
- Supertone requires a valid API key and voice ID from the Supertone console.
