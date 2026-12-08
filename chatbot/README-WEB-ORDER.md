# MockBank Web Order chatbot bridge

The integrated Web Order uses the existing chatbot in this directory: `main.py`, `ai/chatbot.py`, `ai/prompt.py`, `firebase/order_manager.py`, and `audio/microphone.py`. Each browser chat session gets its own `ChatBot` and `OrderManager` instance so conversation history and cart state do not cross between customers. The local wake-word assistant can pair with one browser order session; after pairing, terminal order tools and the Web Order UI use the same Firestore cart and table. Conversation histories remain separate per device.

## Configuration

Keep the existing `WEB_ORDER_API_URL`, `OPENAI_API_KEY`, and `OPENAI_MODEL` in `chatbot/.env`. Add the same generated `CHATBOT_BRIDGE_SECRET` value to `chatbot/.env` and the backend runtime. Do not place the secret in Web Order files. Run `python main.py` from this `chatbot/` directory so the existing dotenv configuration loads.

Keep `npm run speaker:worker` running on the Raspberry Pi with the existing Firebase service account. The chatbot bridge sends outbound HTTPS requests to the backend; no customer browser connection to a Pi port is required.

## Audio path

The Web Order browser captures a short WAV clip. The Pi uses `Microphone.transcribe_wav()` and the existing `recognize_google(..., language="vi-VN")` STT. Recognized text is handled by the existing `ChatBot.ask()` and its current prompt and Function Calling. Chatbot speech is sent through `speakerNotifications` and played by the existing Speaker Worker and `scripts/speak.py`. The browser does not play TTS.

The local wake-word assistant in `main.py` keeps its original `audio.speaker.Speaker` path and does not wait on the Web bridge for its prompts. Local playback and Speaker Worker playback share `/tmp/mockbank-audio-device.lock` (`flock`) so they do not use the Pi output device at the same time.

## Pair the local terminal with a browser order

Open the Web Order chatbot and choose **Ghép giỏ hàng với Hina trên Pi**. Within three minutes, wake local Hina and say **“ghép mã”** followed by the six digits displayed in the browser. The code is single use and associates only that browser chat session with the terminal order tools. The browser cart refreshes from Firestore while the page is open.
