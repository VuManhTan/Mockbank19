# MockBank Web Order chatbot bridge

The integrated Web Order is the fixed counter kiosk. Its session, ChatBot instance, conversation history, and cart are shared with the local wake-word assistant running on the Raspberry Pi.

## Configuration

Keep the existing `WEB_ORDER_API_URL`, `OPENAI_API_KEY`, and `OPENAI_MODEL` in `chatbot/.env`. Add the same generated `CHATBOT_BRIDGE_SECRET` value to `chatbot/.env` and the backend runtime. Do not place the secret in Web Order files. Run `python main.py` from this `chatbot/` directory so the existing dotenv configuration loads.

Keep `npm run speaker:worker` running on the Raspberry Pi with the existing Firebase service account. The chatbot bridge sends outbound HTTPS requests to the backend; no customer browser connection to a Pi port is required.

## Audio path

The Web Order browser captures a short WAV clip. The Pi uses `Microphone.transcribe_wav()` and the existing `recognize_google(..., language="vi-VN")` STT. Recognized text is handled by the existing `ChatBot.ask()` and its current prompt and Function Calling. Chatbot speech is sent through `speakerNotifications` and played by the existing Speaker Worker and `scripts/speak.py`. The browser does not play TTS.

The local wake-word assistant in `main.py` keeps its original `audio.speaker.Speaker` path and does not wait on the Web bridge for its prompts. Local playback and Speaker Worker playback share `/tmp/mockbank-audio-device.lock` (`flock`) so they do not use the Pi output device at the same time.

## Voice Admin Mode

Admin Mode is off when the Pi starts. After the existing wake-word/STT flow recognizes the exact phrase `Tôi là admin` (or one of its explicit variants), the Pi asks the backend to create a read-only admin session. The request uses the existing `CHATBOT_BRIDGE_SECRET`; the backend checks the existing `ADMIN_USERNAME` and `ADMIN_PASSWORD` configuration internally. The password is not copied to the Pi, spoken, logged, or sent to the LLM.

Enable the feature in the backend runtime only after considering who can speak near the kiosk:

- `CHATBOT_ADMIN_VOICE_ENABLED=true` (opt-in; disabled otherwise)
- `ADMIN_USERNAME` (existing Web Admin setting; defaults to `admin`)
- `ADMIN_PASSWORD` (existing Web Admin secret)
- `CHATBOT_BRIDGE_SECRET` (same generated secret on the backend and Pi)

The Pi already needs `WEB_ORDER_API_URL`, `CHATBOT_BRIDGE_SECRET`, `OPENAI_API_KEY`, and `OPENAI_MODEL` for the current bridge/chatbot. No admin password or admin token is added to `.env` or source control. Admin tokens are held in RAM only, are checked by the backend on each report request, and expire after five minutes idle by default. Set backend `CHATBOT_ADMIN_IDLE_TTL_MS` to adjust the idle window (minimum 60 seconds). Restarting the backend invalidates all voice admin sessions.

Voice admin reports are read-only and are computed from Firestore collections `orders`, `products`, `bankTransactions`, and `bankOrderSettlements`. Revenue counts paid orders and excludes cancelled/refunded orders; bank transaction pairs are grouped by `transferId` to avoid counting both sides of a transfer. Product inventory is reported only if a stock field is actually stored. In Admin Mode the LLM classifies a request into an allowlisted report intent, the backend validates that intent and computes the Firestore report, then the LLM phrases the returned report. The admin LLM has no tools or credentials. In User Mode, the Pi and Web Order bridge block recognized private business-metric questions before they reach the LLM and do not call admin endpoints.

The bridge secret identifies the trusted Raspberry Pi, not the person speaking near it. Since wake phrase recognition is not speaker authentication, anyone with physical access to the kiosk can attempt to activate voice admin when the backend opt-in is enabled. For a public kiosk, add a physical admin enable control or speaker verification before enabling this feature.

## Counter kiosk

Open `https://<web-order-host>/integrated_order_chatbot/` on the fixed counter screen. That page creates the active kiosk session automatically. The Pi terminal uses the same session and conversation; the kiosk updates its transcript, UI actions, and cart while the chatbot overlay is open or closed.
