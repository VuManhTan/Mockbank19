# Raspberry Pi speaker worker

In the deployed setup, Express and the Mock Bank run on Cloud Run. Cloud Run cannot output sound through the Raspberry Pi's speaker, so the webhook writes one `speakerNotifications` job to Firestore in the same transaction that marks an order paid. The worker below runs on the Pi, claims jobs, plays the existing `scripts/speak.py` notification, then marks the job `DONE`.

## Prepare the Pi

1. Copy/clone this project onto the Raspberry Pi. Use Node.js 20 or newer and Python 3.
2. Configure the Pi's audio output and test that it can play sound.
3. Install TTS packages:

   ```bash
   python3 -m venv .venv
   . .venv/bin/activate
   pip install -r scripts/requirements.txt
   ```

4. Create a Google service account for the Pi with the `Cloud Datastore User` role on the existing Firebase project. Store its JSON key outside the project directory with file access restricted to the Pi user. Do not commit or copy it into the public Hosting directory.
5. Set the worker's environment. For example, create `.env` in the project root with:

   ```dotenv
   FIREBASE_PROJECT_ID=loathongbaochuyenkhoan-aaab1
   GOOGLE_APPLICATION_CREDENTIALS=/home/pi/keys/firebase-speaker-worker.json
   ```

   Use the actual protected key path on the Pi. This worker needs Firestore access; it does not need the Mock Bank webhook secret or admin password. Configure the same generated `CHATBOT_BRIDGE_SECRET` in the backend runtime and `chatbot/.env` for the Python chatbot. Do not commit secrets or copy them into public Hosting files.

6. Start the worker from the project root:

   ```bash
   npm run speaker:worker
   ```

Keep the worker running as a systemd service for unattended operation. It checks Firestore every 10 seconds while idle by default; set `SPEAKER_POLL_MS` to change the interval. The worker holds its device lease while it polls so it does not repeatedly write lock updates to Firestore.

## Start the Raspberry Pi programs at boot

The project root contains `mockbank.service` and `scripts/run_mockbank.sh`. The service starts the local chatbot, Speaker Worker, ESP32 LED controller, encoder volume handler, an automatic Bluetooth connection loop for the `MockBank Speaker` A2DP sink, and Chromium in kiosk mode at the Web Order page. The LED controller owns the UART; `esp32/encoder_test.py` receives encoder events from it over localhost so the two programs do not compete for the serial port.

Install or refresh the system service after changing these files:

```bash
sudo cp ~/MockBank/mockbank.service /etc/systemd/system/mockbank.service
sudo loginctl enable-linger pi
sudo systemctl daemon-reload
sudo systemctl enable --now mockbank.service
```

After a later update, use `sudo systemctl restart mockbank.service`. Check logs with `journalctl -u mockbank.service -f`.

## Cloud Run configuration

Set `TTS_MODE=queue` on the Cloud Run service. Do not run the direct local TTS path in Cloud Run. Grant the Cloud Run runtime service account Firestore access as described in `FIREBASE_DEPLOY.md`. The Pi worker and Cloud Run must point to the same Firebase project.

The queue prevents webhook retries from enqueuing a second notification for the same transaction. If a worker crashes while a notification is being played, its three-minute lease can expire and the job may be attempted again; physical audio playback cannot be guaranteed exactly once across a device crash.

## Chatbot audio

The same Pi Speaker Worker also processes Web chatbot TTS jobs from `speakerNotifications`. It runs the existing `scripts/speak.py` player for both job types, protects the output with a Firestore device lease, and chooses waiting transaction notifications before Web chatbot speech. Keep a single worker service running on the Pi. Web chatbot responses use the backend bridge and Speaker Worker. The original local wake-word assistant keeps its `chatbot/audio/speaker.py` TTS path; both playback paths use `/tmp/mockbank-audio-device.lock` (`flock`) to avoid simultaneous access to the Pi output device. Configure the same `CHATBOT_BRIDGE_SECRET` on the backend and in `chatbot/.env`; do not expose it to Web Order.

## Thời gian phát thông báo

The Raspberry Pi prints the current Vietnam time when spoken audio begins. The Speaker Worker labels Web Order chatbot replies as `[CHATBOT]` and QR payment announcements as `[QR]`; the local wake-word chatbot also prints `[CHATBOT]`. These are clock readings only; no elapsed latency is calculated.

## Persistent Mock Bank data

The demo accounts are stored in `bankAccounts` and `bankTransactions` in Firestore now. On first use, the original demo accounts are inserted if missing; subsequent logins do not reset their balances. Existing in-memory balances from before this change cannot be recovered after the old process has stopped.
