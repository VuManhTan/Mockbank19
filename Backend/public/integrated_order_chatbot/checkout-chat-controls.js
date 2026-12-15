(() => {
  const form = document.querySelector('#assistant-text-form');
  const input = document.querySelector('#assistant-text-input');
  if (!form || !input) return;

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text || !window.MockBankAssistant) return;
    input.value = '';
    await window.MockBankAssistant.sendText(text);
  });
})();
