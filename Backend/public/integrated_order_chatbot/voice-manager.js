(() => {
  const button = document.querySelector('#assistant-mic');
  const panel = document.querySelector('#assistant-panel');
  const label = document.querySelector('#assistant-mic-label');
  const hint = document.querySelector('#assistant-control-hint');
  if (!button) return;

  const TARGET_RATE = 16000;
  const MAX_SECONDS = 15;
  let stream = null;
  let context = null;
  let source = null;
  let processor = null;
  let silentGain = null;
  let chunks = [];
  let recording = false;
  let stopTimer = null;

  function encodeWav(buffers, inputRate) {
    const totalLength = buffers.reduce((sum, buffer) => sum + buffer.length, 0);
    const input = new Float32Array(totalLength);
    let offset = 0;
    for (const buffer of buffers) {
      input.set(buffer, offset);
      offset += buffer.length;
    }
    const ratio = inputRate / TARGET_RATE;
    const outputLength = Math.floor(input.length / ratio);
    const bytes = new ArrayBuffer(44 + outputLength * 2);
    const view = new DataView(bytes);
    const writeText = (position, value) => [...value].forEach((character, index) => view.setUint8(position + index, character.charCodeAt(0)));
    writeText(0, 'RIFF');
    view.setUint32(4, 36 + outputLength * 2, true);
    writeText(8, 'WAVE');
    writeText(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, TARGET_RATE, true);
    view.setUint32(28, TARGET_RATE * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeText(36, 'data');
    view.setUint32(40, outputLength * 2, true);
    for (let index = 0; index < outputLength; index += 1) {
      const sample = Math.max(-1, Math.min(1, input[Math.floor(index * ratio)] || 0));
      view.setInt16(44 + index * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    }
    return new Blob([bytes], { type: 'audio/wav' });
  }

  async function releaseCapture() {
    clearTimeout(stopTimer);
    stopTimer = null;
    if (processor) {
      processor.onaudioprocess = null;
      processor.disconnect();
    }
    source?.disconnect();
    silentGain?.disconnect();
    stream?.getTracks().forEach(track => track.stop());
    const closingContext = context;
    processor = source = silentGain = context = stream = null;
    if (closingContext && closingContext.state !== 'closed') await closingContext.close().catch(() => {});
  }

  async function stopCapture(submit) {
    if (!recording) return;
    recording = false;
    button.classList.remove('is-recording');
    button.setAttribute('aria-label', 'Bắt đầu nói');
    label.textContent = 'Đang gửi giọng nói…';
    hint.textContent = 'Đang chuyển giọng nói thành yêu cầu.';
    const captured = chunks;
    const rate = context?.sampleRate || TARGET_RATE;
    chunks = [];
    await releaseCapture();
    if (!submit || !captured.length) {
      window.MockBankAssistantUI?.setState('idle');
      label.textContent = 'Chạm để bắt đầu nói';
      hint.textContent = 'Nhấn micro, nói tối đa 15 giây rồi nhấn lại để gửi.';
      return;
    }
    try {
      const wav = encodeWav(captured, rate);
      window.MockBankAssistantUI?.setState('thinking', 'Đang gửi giọng nói đến Raspberry Pi');
      const result = await window.MockBankAssistant?.sendAudio(wav);
      if (!result?.success) throw new Error(result?.message || 'Chưa gửi được giọng nói.');
    } catch (error) {
      window.MockBankAssistantUI?.setState('error', error.message || 'Lỗi gửi giọng nói');
    } finally {
      button.classList.remove('is-recording');
      label.textContent = 'Chạm để bắt đầu nói';
      hint.textContent = 'Nhấn micro, nói tối đa 15 giây rồi nhấn lại để gửi.';
    }
  }

  async function startCapture() {
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true }
      });
      if (panel.hidden || panel.classList.contains('is-minimized')) {
        stream.getTracks().forEach(track => track.stop());
        stream = null;
        return;
      }
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextClass) throw new Error('Trình duyệt không hỗ trợ thu âm.');
      context = new AudioContextClass({ sampleRate: TARGET_RATE });
      await context.resume();
      source = context.createMediaStreamSource(stream);
      processor = context.createScriptProcessor(4096, 1, 1);
      silentGain = context.createGain();
      silentGain.gain.value = 0;
      chunks = [];
      processor.onaudioprocess = event => {
        if (recording) chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
      };
      source.connect(processor);
      processor.connect(silentGain);
      silentGain.connect(context.destination);
      recording = true;
      button.classList.add('is-recording');
      button.setAttribute('aria-label', 'Dừng và gửi giọng nói');
      label.textContent = 'Đang nghe bạn nói…';
      hint.textContent = 'Nhấn micro lần nữa để gửi; tự dừng sau 15 giây.';
      window.MockBankAssistantUI?.setState('listening', 'Đang thu âm từ microphone thiết bị của bạn');
      stopTimer = setTimeout(() => stopCapture(true), MAX_SECONDS * 1000);
    } catch (error) {
      await releaseCapture();
      window.MockBankAssistantUI?.setState('error', error.name === 'NotAllowedError' ? 'Bạn chưa cấp quyền microphone.' : (error.message || 'Không mở được microphone.'));
      label.textContent = 'Không mở được microphone';
      hint.textContent = 'Kiểm tra quyền truy cập microphone rồi thử lại.';
    }
  }

  button.addEventListener('click', () => recording ? stopCapture(true) : startCapture());
  window.MockBankVoice = {
    cancel() {
      if (!recording) return;
      recording = false;
      chunks = [];
      releaseCapture();
      button.classList.remove('is-recording');
      label.textContent = 'Chạm để bắt đầu nói';
      hint.textContent = 'Nhấn micro, nói tối đa 15 giây rồi nhấn lại để gửi.';
    }
  };
  window.MockBankAssistantUI?.setMicAvailable(
    Boolean(navigator.mediaDevices?.getUserMedia && (window.AudioContext || window.webkitAudioContext)),
    'Nhấn micro, nói tối đa 15 giây rồi nhấn lại để gửi.'
  );
})();
