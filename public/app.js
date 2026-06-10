const recordButton = document.querySelector('#recordButton');
const stopButton = document.querySelector('#stopButton');
const statusLabel = document.querySelector('#status');
const transcript = document.querySelector('#transcript');
const answer = document.querySelector('#answer');
const citations = document.querySelector('#citations');
const audio = document.querySelector('#replyAudio');
const orb = document.querySelector('#orb');

const API_BASE_URL = window.location.origin;
const VOICE_API_URL = `${API_BASE_URL}/api/voice`;
const HEALTH_API_URL = `${API_BASE_URL}/api/health`;
const AUTO_STOP_MS = 8000;

let recorder;
let chunks = [];
let autoStopTimer;

recordButton.addEventListener('click', startRecording);
stopButton.addEventListener('click', stopRecording);

setUiState('disabled');
init();

async function init() {
  setStatus('Checking configuration…');
  const health = await checkApiHealth();

  if (!health.ok) {
    setStatus('API offline');
    return;
  }

  const needsCloudSupertone = !health.usingLocalSupertone;
  const hasTtsConfig = health.hasSupertoneVoice && (health.usingLocalSupertone || health.hasSupertoneKey);

  if (!health.hasOpenAIKey || !hasTtsConfig) {
    setStatus('Config needed');
    return;
  }

  setUiState('ready');
}

async function startRecording() {
  try {
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      throw new Error('This browser does not support microphone recording.');
    }

    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    chunks = [];
    recorder = new MediaRecorder(stream, { mimeType: getMimeType() });

    recorder.addEventListener('dataavailable', (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    });

    recorder.addEventListener('stop', async () => {
      clearTimeout(autoStopTimer);
      stream.getTracks().forEach((track) => track.stop());
      await sendRecording();
    });

    recorder.start();
    setUiState('recording');
    setStatus(`Listening. Speak now; auto-sends in ${AUTO_STOP_MS / 1000}s.`);

    autoStopTimer = window.setTimeout(() => {
      if (recorder && recorder.state === 'recording') {
        stopRecording();
      }
    }, AUTO_STOP_MS);
  } catch (error) {
    setStatus(getMicErrorMessage(error));
  }
}

function stopRecording() {
  if (recorder && recorder.state === 'recording') {
    clearTimeout(autoStopTimer);
    recorder.stop();
    setUiState('processing');
  }
}

async function sendRecording() {
  try {
    const blob = new Blob(chunks, { type: getMimeType() });
    const form = new FormData();
    form.append('audio', blob, `recording.${blob.type.includes('mp4') ? 'mp4' : 'webm'}`);

    const response = await fetch(VOICE_API_URL, {
      method: 'POST',
      body: form
    });

    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Voice agent request failed.');

    transcript.textContent = data.transcript;
    answer.textContent = data.answer;
    renderCitations(data.citations || []);

    const src = `data:${data.audio.contentType};base64,${data.audio.base64}`;
    audio.src = src;
    await audio.play();
    setUiState('ready');
  } catch (error) {
    setStatus(error.message || 'Something went wrong.');
    setUiState('ready');
  }
}

function renderCitations(items) {
  citations.replaceChildren();

  for (const item of items) {
    const link = document.createElement('a');
    link.href = item.url;
    link.target = '_blank';
    link.rel = 'noreferrer';
    link.textContent = item.title || item.url;
    citations.append(link);
  }
}

function setUiState(state) {
  const recording = state === 'recording';
  const processing = state === 'processing';
  const disabled = state === 'disabled';

  recordButton.disabled = recording || processing || disabled;
  stopButton.disabled = !recording;
  orb.classList.toggle('recording', recording);

  if (recording) setStatus('Listening');
  if (processing) setStatus('Thinking');
  if (state === 'ready') setStatus('Ready');
  if (disabled) setStatus('Loading...');
}

function setStatus(value) {
  statusLabel.textContent = value;
}

async function checkApiHealth() {
  try {
    const response = await fetch(HEALTH_API_URL);
    const data = await response.json();

    if (!response.ok || !data.ok) {
      setStatus('Python API offline');
      return { ok: false };
    }

    return { ok: true, ...data };
  } catch (error) {
    setStatus(error.message || 'Python API offline');
    return { ok: false };
  }
}

function getMimeType() {
  if (MediaRecorder.isTypeSupported('audio/webm;codecs=opus')) return 'audio/webm;codecs=opus';
  if (MediaRecorder.isTypeSupported('audio/mp4')) return 'audio/mp4';
  return 'audio/webm';
}

function getMicErrorMessage(error) {
  if (!error) return 'Microphone permission failed.';

  if (error.name === 'NotAllowedError' || error.name === 'PermissionDeniedError') {
    return 'Microphone access is blocked. Allow mic permission and try again.';
  }

  if (error.name === 'NotFoundError') {
    return 'No microphone was found on this device.';
  }

  if (error.name === 'NotSupportedError') {
    return 'This browser cannot record microphone audio.';
  }

  return error.message || 'Microphone permission failed.';
}
