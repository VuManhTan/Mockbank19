"""Outbound bridge from Gokku to the counter Web Order session."""

import json
import os
import threading
import time
import urllib.error
import urllib.request

from config import WEB_ORDER_API_URL
from iot.led_status import set_status


class CloudChatBridge:
    def __init__(self, on_message, on_audio=None):
        self.base_url = os.getenv("WEB_ORDER_API_URL", WEB_ORDER_API_URL).rstrip("/")
        self.secret = os.getenv("CHATBOT_BRIDGE_SECRET", "")
        self.on_message = on_message
        self.on_audio = on_audio

    def _request(self, path, body=None):
        payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path,
            data=payload,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-Chatbot-Bridge-Key": self.secret,
            },
            method="POST" if body is not None else "GET",
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    def run(self):
        if not self.secret:
            print("[Chat bridge] Thiếu CHATBOT_BRIDGE_SECRET; bỏ qua Web Order.", flush=True)
            return
        print("[Chat bridge] Đang kết nối Web Order.", flush=True)
        threading.Thread(target=self._heartbeat_loop, name="mockbank-chat-heartbeat", daemon=True).start()
        poll_delay = 2.0
        while True:
            try:
                result = self._request("/api/chatbot/bridge/next")
                message = result.get("message")
                if not message:
                    time.sleep(poll_delay)
                    poll_delay = min(10.0, poll_delay * 2)
                    continue
                poll_delay = 2.0
                answer = None
                transcript = None
                action = None
                actions = None
                failure = None
                try:
                    if message.get("kind") == "AUDIO":
                        if not self.on_audio:
                            raise RuntimeError("STT audio chưa được cấu hình.")
                        result_value = self.on_audio(message)
                    else:
                        result_value = self.on_message(message)
                    if isinstance(result_value, dict):
                        answer = result_value.get("answer")
                        transcript = result_value.get("transcript")
                        action = result_value.get("action")
                        actions = result_value.get("actions")
                    else:
                        answer = result_value
                    if not answer:
                        raise RuntimeError("Chatbot không tạo được câu trả lời.")
                except Exception as error:
                    failure = str(error)[:500]
                    set_status("error", "web-chat")
                    print(f"[Chat bridge] Lượt chat thất bại: {failure}", flush=True)
                self._request(
                    "/api/chatbot/bridge/messages/{}/complete".format(message["requestId"]),
                    {"answer": answer, "transcript": transcript, "action": action, "actions": actions, "error": failure},
                )
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
                set_status("error", "chat-bridge")
                print(f"[Chat bridge] Backend chưa sẵn sàng: {error}", flush=True)
                time.sleep(poll_delay)
                poll_delay = min(30.0, max(3.0, poll_delay * 2))

    def _heartbeat_loop(self):
        while True:
            try:
                self._request("/api/chatbot/bridge/heartbeat", {})
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
                set_status("error", "chat-heartbeat")
                print(f"[Chat bridge] Heartbeat thất bại: {error}", flush=True)
            time.sleep(20)

    def get_kiosk_session(self):
        result = self._request("/api/chatbot/bridge/kiosk/session")
        return {
            "sessionId": str((result or {}).get("sessionId") or ""),
            "historyVersion": int((result or {}).get("historyVersion") or 0)
        }

    def begin_kiosk_turn(self, session_id, request_id, text):
        return self._request(
            f"/api/chatbot/bridge/kiosk/sessions/{session_id}/turns",
            {"requestId": request_id, "text": text}
        )

    def complete_kiosk_turn(self, session_id, request_id, answer, actions):
        return self._request(
            f"/api/chatbot/bridge/kiosk/sessions/{session_id}/turns",
            {"requestId": request_id, "answer": answer, "actions": actions}
        )

    def finish_kiosk_speech(self, session_id, request_id):
        return self._request(
            f"/api/chatbot/bridge/kiosk/sessions/{session_id}/turns/{request_id}/speech-done",
            {}
        )

    def speak_and_wait(self, text, on_speaking=None):
        result = self._request("/api/chatbot/bridge/speaker-jobs", {"text": text})
        job_id = result.get("jobId")
        if not job_id:
            raise RuntimeError("Speaker Worker không nhận yêu cầu phát.")
        speaking_notified = False
        deadline = time.time() + 180
        while time.time() < deadline:
            result = self._request("/api/chatbot/bridge/speaker-jobs/{}".format(job_id))
            job = result.get("job") or {}
            if job.get("playbackStatus") == "SPEAKING" and not speaking_notified:
                speaking_notified = True
                if on_speaking:
                    on_speaking()
            if job.get("status") == "DONE":
                return
            if job.get("status") == "FAILED":
                raise RuntimeError(job.get("lastError") or "Speaker Worker phát âm thanh thất bại.")
            time.sleep(1)
        raise TimeoutError("Quá thời gian chờ Speaker Worker.")
