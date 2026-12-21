(() => {
  const launcher = document.querySelector('#assistant-launcher');
  const panel = document.querySelector('#assistant-panel');
  const closeButton = document.querySelector('#assistant-close');
  const minimizeButton = document.querySelector('#assistant-minimize');
  const clearHistoryButton = document.querySelector('#assistant-clear-history');
  const status = document.querySelector('#assistant-status');
  const statusLabel = document.querySelector('#assistant-status-label');
  const conversation = document.querySelector('#assistant-conversation');
  if (!launcher || !panel) return;
  // This page is the fixed counter kiosk and shares its session with the Pi.
  const IS_KIOSK = true;
  const SESSION_KEY = 'mockbank-kiosk-chat-session';
  const WELCOME_MESSAGE = 'Xin chào! Mình có thể giúp bạn tìm món và đặt hàng bằng giọng nói.';
  const renderedRequests = new Set();
  let session = null;
  let pollTimer = null;
  let pollInFlight = false;
  let sessionPromise = null;
  let appliedCartVersion = -1;
  let historyVersion = null;
  let messageCursor = '';
  let activeTurn = false;
  const reportedActions = new Set();

  const states = {
    idle: 'Đang chờ bạn', listening: 'Đang nghe bạn nói', thinking: 'Đang chuẩn bị câu trả lời',
    speaking: 'Đang phát qua loa cửa hàng', error: 'Gặp sự cố, vui lòng thử lại'
  };

  function setState(value, message) {
    const state = String(value || 'idle').toLowerCase();
    const safeState = Object.hasOwn(states, state) ? state : 'idle';
    status.dataset.state = safeState;
    panel.dataset.robotState = safeState;
    launcher.dataset.robotState = safeState;
    statusLabel.textContent = message || states[safeState];
  }

  function addMessage(kind, text, requestId = '') {
    const message = String(text || '').trim();
    if (!message) return;
    if (requestId && renderedRequests.has(requestId)) return;
    const item = document.createElement('article');
    item.className = `assistant-message ${kind === 'user' ? 'assistant-message-user' : 'assistant-message-bot'}`;
    if (requestId) {
      item.dataset.requestId = requestId;
      renderedRequests.add(requestId);
    }
    if (kind !== 'user') {
      const avatar = document.createElement('span');
      avatar.className = 'assistant-message-avatar';
      avatar.setAttribute('aria-hidden', 'true');
      avatar.textContent = '✦';
      item.append(avatar);
    }
    const body = document.createElement('p');
    body.textContent = message;
    item.append(body);
    conversation.append(item);
    while (conversation.children.length > 40) conversation.firstElementChild.remove();
    conversation.scrollTop = conversation.scrollHeight;
  }

  function upsertMessage(kind, text, requestId) {
    const existing = [...conversation.querySelectorAll('[data-request-id]')].find(item => item.dataset.requestId === requestId);
    if (existing) {
      existing.querySelector('p').textContent = String(text || '');
      return;
    }
    addMessage(kind, text, requestId);
  }

  function resetConversationView() {
    conversation.replaceChildren();
    renderedRequests.clear();
    reportedActions.clear();
    messageCursor = '';
    addMessage('bot', WELCOME_MESSAGE);
  }

  function setOpen(open) {
    panel.hidden = !open;
    panel.setAttribute('aria-hidden', String(!open));
    launcher.setAttribute('aria-expanded', String(open));
    if (open) {
      panel.classList.remove('is-minimized');
      minimizeButton.setAttribute('aria-label', 'Thu nhỏ chatbot');
      closeButton.focus();
      activateSession();
      startPolling();
    } else {
      window.MockBankVoice?.cancel();
      window.MockBankAssistant?.cancelAudio();
      if (!IS_KIOSK) stopPolling();
      launcher.focus();
    }
  }

  function readSavedSession() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(SESSION_KEY) || 'null');
      if (saved && saved.sessionId && saved.sessionToken && Date.parse(saved.expiresAt) > Date.now()) return saved;
    } catch { /* Start a fresh session when saved data is invalid. */ }
    sessionStorage.removeItem(SESSION_KEY);
    return null;
  }

  async function ensureSession() {
    if (session) return session;
    if (sessionPromise) return sessionPromise;
    session = readSavedSession();
    if (session) return session;
    sessionPromise = (async () => {
      const response = await apiFetch('/api/chatbot/kiosk/sessions', { method: 'POST' });
      const data = await response.json();
      if (!response.ok || !data.success) throw new Error(data.message || 'Chưa thể kết nối trợ lý.');
      session = { sessionId: data.sessionId, sessionToken: data.sessionToken, expiresAt: data.expiresAt, availability: data.availability };
      sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
      await window.MockBankOrderUI?.bootstrapCart?.();
      const available = data.availability?.chatbotAvailable && data.availability?.speakerAvailable;
      return session;
    })().finally(() => { sessionPromise = null; });
    return sessionPromise;
  }

  function activateSession() {
    ensureSession().then(() => {
      if (session?.availability) {
        const available = session.availability.chatbotAvailable && session.availability.speakerAvailable;
        if (available && status.dataset.state === 'error') window.MockBankAssistantUI?.setState('idle');
      }
    }).catch(error => {
      window.MockBankAssistantUI?.setState('error', error.message || 'Chưa kết nối được với trợ lý');
    });
  }

  async function pollMessages() {
    if (pollInFlight || (panel.hidden && !IS_KIOSK)) return;
    pollInFlight = true;
    try {
      const current = await ensureSession();
      const messagesUrl = new URL(`/api/chatbot/sessions/${encodeURIComponent(current.sessionId)}/messages`, location.origin);
      if (messageCursor) messagesUrl.searchParams.set('since', messageCursor);
      const response = await apiFetch(messagesUrl.toString(), {
        headers: { 'X-Chat-Session-Token': current.sessionToken }
      });
      const data = await response.json();
      if (!response.ok || !data.success) throw new Error(data.message || 'Mất kết nối với trợ lý.');
      const serverHistoryVersion = Number(data.historyVersion || 0);
      if (historyVersion !== null && serverHistoryVersion > historyVersion) resetConversationView();
      if (historyVersion !== null && serverHistoryVersion < historyVersion) return;
      historyVersion = serverHistoryVersion;
      for (const message of data.messages || []) {
        if (message.updatedAt && (!messageCursor || message.updatedAt > messageCursor)) messageCursor = message.updatedAt;
      }
      if (data.cart && Number(data.cart.version) > appliedCartVersion) {
        window.MockBankOrderUI?.applyRemoteCart?.(data.cart);
        appliedCartVersion = Number(data.cart.version);
      }
      const available = data.availability?.chatbotAvailable && data.availability?.speakerAvailable;
      let hasProcessing = false;
      let isSpeaking = false;
      let audioFailed = false;
      for (const message of data.messages || []) {
        if (message.status === 'PENDING' || message.status === 'PROCESSING') {
          hasProcessing = true;
          upsertMessage('user', message.transcript || message.text || 'Đang nhận diện giọng nói…', message.requestId);
        } else if (message.status === 'DONE') {
          upsertMessage('user', message.transcript || message.text || 'Tin nhắn thoại', message.requestId);
          addMessage('bot', message.answer, `${message.requestId}-answer`);
          if (Array.isArray(message.actions) && message.actions.length && window.MockBankUIActionController) {
            try {
              const actionWasApplied = window.MockBankUIActionController.hasApplied?.(message.requestId) === true;
              const results = await window.MockBankUIActionController.apply(message.requestId, message.actions);
              if (!reportedActions.has(message.requestId)) {
                const actionResponse = await apiFetch(`/api/chatbot/sessions/${encodeURIComponent(current.sessionId)}/actions`, {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json', 'X-Chat-Session-Token': current.sessionToken },
                  body: JSON.stringify({ requestId: message.requestId, results })
                });
                if (actionResponse.ok) reportedActions.add(message.requestId);
              }
              if (!actionWasApplied && message.actions.some(action => action.type === 'OPEN_CHECKOUT') && results.every(result => result.success)) {
                window.MockBankOrderUI?.navigateCheckout?.();
                return;
              }
            } catch (error) { console.warn('[MockBank AI] Không gửi được kết quả UI action:', error.message); }
          }
          if (message.audioStatus === 'SPEAKING') isSpeaking = true;
          if (message.audioStatus === 'FAILED') audioFailed = true;
          if (message.audioStatus === 'PENDING' || message.audioStatus === 'PREPARING' || message.audioStatus === 'PROCESSING') hasProcessing = true;
        } else if (message.status === 'FAILED') {
          upsertMessage('user', message.transcript || message.text || 'Tin nhắn thoại', message.requestId);
          addMessage('bot', message.lastError || 'Mình chưa xử lý được yêu cầu này. Bạn thử lại nhé.', `${message.requestId}-answer`);
        }
      }
      if (isSpeaking) window.MockBankAssistantUI?.setState('speaking', 'Raspberry Pi đang phát qua loa cửa hàng');
      else if (!data.availability?.chatbotAvailable) window.MockBankAssistantUI?.setState('error', 'Trợ lý AI mất kết nối với Raspberry Pi.');
      else if (audioFailed || (!data.availability?.speakerAvailable && (data.messages || []).some(message => message.speak && ['PENDING', 'PREPARING', 'PROCESSING', 'CANCEL_REQUESTED'].includes(message.audioStatus)))) window.MockBankAssistantUI?.setState('error', 'Không kết nối được loa Raspberry Pi. Âm thanh không phát trên trình duyệt.');
      else if (hasProcessing) window.MockBankAssistantUI?.setState('thinking');
      else if (status.dataset.state === 'thinking' || status.dataset.state === 'error') window.MockBankAssistantUI?.setState('idle');
      activeTurn = hasProcessing || isSpeaking;
    } catch (error) {
      window.MockBankAssistantUI?.setState('error', error.message || 'Chưa kết nối được với trợ lý');
      activeTurn = false;
    } finally {
      pollInFlight = false;
      if (pollTimer) pollTimer = setTimeout(pollMessages, activeTurn ? 1500 : 10000);
    }
  }

  function startPolling() {
    if (pollTimer) return;
    pollTimer = setTimeout(pollMessages, 0);
  }

  function stopPolling() {
    clearTimeout(pollTimer);
    pollTimer = null;
  }

  async function sendText(text) {
    const message = String(text || '').trim();
    if (!message) return { success: false, message: 'Không nhận được nội dung giọng nói.' };
    try {
      const current = await ensureSession();
      const requestId = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}_${Math.random().toString(36).slice(2)}_${Math.random().toString(36).slice(2)}`;
      const response = await apiFetch(`/api/chatbot/sessions/${encodeURIComponent(current.sessionId)}/messages`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Chat-Session-Token': current.sessionToken },
        body: JSON.stringify({ requestId, text: message, speak: panel.dataset.soundEnabled !== 'false' })
      });
      const data = await response.json();
      if (!response.ok || !data.success) throw new Error(data.message || 'Chưa thể gửi yêu cầu.');
      addMessage('user', message, requestId);
      window.MockBankAssistantUI?.setState('thinking', 'Đang gửi đến trợ lý trên Raspberry Pi');
      return { success: true, requestId };
    } catch (error) {
      window.MockBankAssistantUI?.setState('error', error.message || 'Chưa thể gửi yêu cầu');
      addMessage('bot', error.message || 'Chưa thể gửi yêu cầu. Vui lòng thử lại.');
      return { success: false, message: error.message };
    }
  }

  async function sendAudio(audioBlob) {
    try {
      const current = await ensureSession();
      const requestId = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}_${Math.random().toString(36).slice(2)}_${Math.random().toString(36).slice(2)}`;
      upsertMessage('user', 'Đang nhận diện giọng nói…', requestId);
      const speak = panel.dataset.soundEnabled !== 'false';
      const response = await apiFetch(`/api/chatbot/sessions/${encodeURIComponent(current.sessionId)}/audio?requestId=${encodeURIComponent(requestId)}&speak=${speak}`, {
        method: 'POST',
        headers: { 'Content-Type': 'audio/wav', 'X-Chat-Session-Token': current.sessionToken },
        body: audioBlob
      });
      const data = await response.json();
      if (!response.ok || !data.success) throw new Error(data.message || 'Chưa thể gửi giọng nói.');
      window.MockBankAssistantUI?.setState('thinking', 'Đang nhận diện và xử lý trên Raspberry Pi');
      return { success: true, requestId };
    } catch (error) {
      window.MockBankAssistantUI?.setState('error', error.message || 'Chưa gửi được giọng nói');
      addMessage('bot', error.message || 'Chưa gửi được giọng nói. Vui lòng thử lại.');
      return { success: false, message: error.message };
    }
  }

  async function cancelAudio() {
    try {
      const current = session || readSavedSession();
      if (!current) return;
      await apiFetch(`/api/chatbot/sessions/${encodeURIComponent(current.sessionId)}/cancel-audio`, {
        method: 'POST',
        headers: { 'X-Chat-Session-Token': current.sessionToken }
      });
    } catch { /* Closing the overlay must not block or affect transaction audio. */ }
  }

  async function clearHistory() {
    if (!window.confirm('Xóa toàn bộ lịch sử trò chuyện đã lưu? Giỏ hàng và bàn hiện tại sẽ được giữ nguyên.')) return;
    clearHistoryButton.disabled = true;
    try {
      const current = await ensureSession();
      const response = await apiFetch(`/api/chatbot/sessions/${encodeURIComponent(current.sessionId)}/messages`, {
        method: 'DELETE',
        headers: { 'X-Chat-Session-Token': current.sessionToken }
      });
      const data = await response.json();
      if (!response.ok || !data.success) throw new Error(data.message || 'Chưa thể xóa lịch sử trò chuyện.');
      historyVersion = Number(data.historyVersion || 0);
      resetConversationView();
      window.MockBankAssistantUI?.setState('idle', 'Đã xóa lịch sử trò chuyện');
    } catch (error) {
      window.MockBankAssistantUI?.setState('error', error.message || 'Chưa thể xóa lịch sử trò chuyện.');
    } finally {
      clearHistoryButton.disabled = false;
    }
  }

  launcher.addEventListener('click', () => setOpen(panel.hidden));
  closeButton.addEventListener('click', () => setOpen(false));
  minimizeButton.addEventListener('click', () => {
    const minimized = panel.classList.toggle('is-minimized');
    if (minimized) window.MockBankVoice?.cancel();
    minimizeButton.setAttribute('aria-label', minimized ? 'Mở rộng chatbot' : 'Thu nhỏ chatbot');
  });
  clearHistoryButton.addEventListener('click', clearHistory);
  window.MockBankAssistantUI = {
    setState,
    addMessage,
    setMicAvailable(available, message) {
      const mic = document.querySelector('#assistant-mic');
      const hint = document.querySelector('#assistant-control-hint');
      if (mic) {
        mic.disabled = !available;
        mic.classList.toggle('is-ready', Boolean(available));
      }
      if (hint && message) hint.textContent = message;
    },
  };
  async function mutateCart(action) {
    const current = await ensureSession();
    const response = await apiFetch(`/api/chatbot/sessions/${encodeURIComponent(current.sessionId)}/cart/actions`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Chat-Session-Token': current.sessionToken }, body: JSON.stringify(action)
    });
    const data = await response.json();
    if (!response.ok || !data.success) throw new Error(data.message || 'Không thể cập nhật giỏ hàng.');
    window.MockBankOrderUI?.applyRemoteCart?.(data.cart);
    appliedCartVersion = Number(data.cart.version);
    return data.cart;
  }
  window.MockBankAssistant = { sendText, sendAudio, cancelAudio, connect: ensureSession, mutateCart, close: () => setOpen(false) };
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !panel.hidden) setOpen(false);
  });
  if (IS_KIOSK) { activateSession(); startPolling(); }
})();
