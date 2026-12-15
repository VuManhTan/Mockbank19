# MockBank Web Order chatbot bridge

The integrated Web Order is the fixed counter kiosk. Its session, ChatBot instance, conversation history, and cart are shared with the local wake-word assistant running on the Raspberry Pi.

## Configuration

Keep the existing `WEB_ORDER_API_URL`, `OPENAI_API_KEY`, and `OPENAI_MODEL` in `chatbot/.env`. Add the same generated `CHATBOT_BRIDGE_SECRET` value to `chatbot/.env` and the backend runtime. Do not place the secret in Web Order files. Run `python main.py` from this `chatbot/` directory so the existing dotenv configuration loads.

Keep `npm run speaker:worker` running on the Raspberry Pi with the existing Firebase service account. The chatbot bridge sends outbound HTTPS requests to the backend; no customer browser connection to a Pi port is required.

## Audio path

The Web Order browser captures a short WAV clip. The Pi uses `Microphone.transcribe_wav()` and the existing `recognize_google(..., language="vi-VN")` STT. Recognized text is handled by the existing `ChatBot.ask()` and its current prompt and Function Calling. Chatbot speech is sent through `speakerNotifications` and played by the existing Speaker Worker and `scripts/speak.py`. The browser does not play TTS.

The local wake-word assistant in `main.py` keeps its original `audio.speaker.Speaker` path and does not wait on the Web bridge for its prompts. Local playback and Speaker Worker playback share `/tmp/mockbank-audio-device.lock` (`flock`) so they do not use the Pi output device at the same time.

## Counter kiosk

Open `https://<web-order-host>/integrated_order_chatbot/` on the fixed counter screen. That page creates the active kiosk session automatically. The Pi terminal uses the same session and conversation; the kiosk updates its transcript, UI actions, and cart while the chatbot overlay is open or closed.
