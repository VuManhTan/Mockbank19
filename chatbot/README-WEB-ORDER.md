# MockBank Web Order chatbot bridge

The integrated Web Order uses the existing chatbot in this directory: `main.py`, `ai/chatbot.py`, `ai/prompt.py`, `firebase/order_manager.py`, and `audio/microphone.py`. Each browser chat session gets its own `ChatBot` and `OrderManager` instance so conversation history and draft cart state do not cross between customers.

## Configuration

Keep the existing `WEB_ORDER_API_URL`, `OPENAI_API_KEY`, and `OPENAI_MODEL` in `chatbot/.env`. Add the same generated `CHATBOT_BRIDGE_SECRET` value to `chatbot/.env` and the backend runtime. Do not place the secret in Web Order files. Run `python main.py` from this `chatbot/` directory so the existing dotenv configuration loads.

Keep `npm run speaker:worker` running on the Raspberry Pi with the existing Firebase service account. The chatbot bridge sends outbound HTTPS requests to the backend; no customer browser connection to a Pi port is required.

## Audio path

The Web Order browser captures a short WAV clip. The Pi uses `Microphone.transcribe_wav()` and the existing `recognize_google(..., language="vi-VN")` STT. Recognized text is handled by the existing `ChatBot.ask()` and its current prompt and Function Calling. Chatbot speech is sent through `speakerNotifications` and played by the existing Speaker Worker and `scripts/speak.py`. The browser does not play TTS.

The current per-session `OrderManager` draft is isolated by chatbot session. Synchronizing its tools with the visible Web Order cart is handled by the later UI-action/cart-sync integration stage.
