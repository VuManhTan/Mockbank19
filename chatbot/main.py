import base64
import time
import threading
import uuid
import os
import subprocess
import sys
from collections import OrderedDict

from ai.chatbot import ChatBot
from admin_mode import AdminApiError, AdminModeClient, AdminResponder
from audio.microphone import Microphone
from audio.speaker import Speaker
from audio.wake_word import WakeWord
from firebase.order_manager import OrderManager
from cloud_chat_bridge import CloudChatBridge
from iot.led_status import set_status


EXIT_COMMANDS = [
    "tạm biệt",
    "thoát",
    "kết thúc",
    "dừng lại"
]

INACTIVITY_TIMEOUT = 30
web_sessions = OrderedDict()
web_sessions_lock = threading.Lock()
cloud_bridge = None


def get_web_chat_state(session_id):
    now = time.time()
    with web_sessions_lock:
        for old_id, state in list(web_sessions.items()):
            if now - state["last_seen"] > 4 * 60 * 60:
                web_sessions.pop(old_id, None)
        state = web_sessions.pop(session_id, None)
        if state is None:
            state = {
                "chatbot": ChatBot(OrderManager(shared_session_id=session_id, defer_checkout=True)),
                "lock": threading.RLock(),
                "history_version": 0,
                "last_seen": now
            }
        state["last_seen"] = now
        web_sessions[session_id] = state
        while len(web_sessions) > 100:
            web_sessions.popitem(last=False)
        return state


def get_web_chat(session_id):
    return get_web_chat_state(session_id)["chatbot"]


def handle_web_chat(message):
    state = get_web_chat_state(str(message.get("sessionId", "")))
    with state["lock"]:
        chatbot = state["chatbot"]
        history_version = int(message.get("historyVersion") or 0)
        if history_version > state["history_version"]:
            chatbot.reset()
            state["history_version"] = history_version
        print("[WEB USER]:", message.get("text", ""), flush=True)
        if AdminModeClient.is_admin_data_question(message.get("text", "")):
            answer = "Chức năng này chỉ khả dụng trong chế độ quản trị."
            return {"answer": answer, "action": None, "actions": []}
        chatbot.observe_ui_action_results(message.get("actionContext", []))
        answer = chatbot.ask(str(message.get("text", "")), request_id=message.get("requestId"))
        print("[GOKKU WEB]:", answer, flush=True)
        return {"answer": answer, "action": chatbot.last_action, "actions": chatbot.last_ui_actions}


def handle_web_audio(message):
    audio_bytes = base64.b64decode(message.get("audioBase64", ""), validate=True)
    transcript = Microphone.transcribe_wav(audio_bytes)
    result = handle_web_chat({
        "sessionId": message.get("sessionId"),
        "requestId": message.get("requestId"),
        "text": transcript,
        "actionContext": message.get("actionContext", [])
    })
    return {**result, "transcript": transcript}


def main():

    global cloud_bridge

    print("================================")
    print("       IOT AI VOICE CHATBOT")
    print("================================")

    led_controller = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "esp32", "ledrgb.py"))
    try:
        subprocess.Popen(
            [sys.executable, led_controller],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        set_status("ready", "chatbot-startup")
    except Exception as error:
        print(f"[LED] Không khởi động được bộ điều khiển đèn: {error}", flush=True)

    try:
        local_order_manager = OrderManager()
        local_chatbot = ChatBot(local_order_manager)
        order_manager = local_order_manager
        chatbot = local_chatbot
        active_kiosk_session = None
        # Admin Mode is process-local and always starts disabled.
        admin_client = None
        admin_responder = None
        microphone = Microphone()
        cloud_bridge = CloudChatBridge(handle_web_chat, handle_web_audio)
        threading.Thread(target=cloud_bridge.run, name="mockbank-chat-bridge", daemon=True).start()
        # Keep the original local wake-word chatbot on its local TTS path.
        # Web Order answers are queued separately by Backend.completeMessage().
        speaker = Speaker()
        wake_word = WakeWord(microphone)
    except Exception:
        set_status("error", "chatbot-startup")
        raise

    print("\n[SYSTEM] Gokku đã sẵn sàng!")

    try:

        while True:

            # =================================
            # STATE 1: SLEEP
            # =================================

            wake_word.wait_for_wake_word()

            print("\n[Gokku] Đã thức dậy!")

            speaker.speak(
                "Tôi đây! Bạn muốn đặt món gì?"
            )
            last_interaction_at = time.monotonic()

            # =================================
            # STATE 2: ACTIVE
            # =================================

            while True:

                print("\n[Gokku] Đang chờ yêu cầu của bạn...")

                remaining_timeout = INACTIVITY_TIMEOUT - (time.monotonic() - last_interaction_at)
                if remaining_timeout <= 0:
                    microphone.last_status = "timeout"
                    question = None
                else:
                    question = microphone.listen(
                        timeout=remaining_timeout,
                        phrase_time_limit=10
                    )

                # 30 giây không có đối thoại thì quay lại chờ wake word.
                if microphone.last_status == "timeout":

                    print(
                        "\n[Gokku] Không có đối thoại trong 30 giây."
                    )

                    speaker.speak(
                        "Tôi sẽ ngủ nhé. Khi cần, hãy gọi Gokku!"
                    )

                    if not active_kiosk_session:
                        local_chatbot.reset()

                    break

                # Lỗi kết nối hoặc lỗi nhận diện
                if microphone.last_status == "error":

                    print("[SYSTEM] Lỗi microphone hoặc kết nối.")
                    set_status("error", "microphone")

                    speaker.speak(
                        "Hiện tại tôi gặp lỗi nhận diện giọng nói."
                    )

                    break

                # Không nhận diện được câu nói
                if not question:
                    # Ambient noise or unclear speech must not restart the idle deadline.
                    if microphone.last_status == "unrecognized":
                        print("[MIC] Không nhận diện được lời nói; vẫn giữ nguyên thời gian chờ ngủ.", flush=True)
                    continue

                normalized_question = question.lower().strip()

                if admin_client and AdminModeClient.is_logout_phrase(question):
                    try:
                        admin_client.logout()
                    except AdminApiError:
                        pass
                    admin_client = None
                    if admin_responder:
                        admin_responder.reset()
                    admin_responder = None
                    print("[MODE] Trở về USER MODE.", flush=True)
                    speaker.speak("Đã thoát chế độ quản trị. Chatbot trở về chế độ người dùng.")
                    last_interaction_at = time.monotonic()
                    continue

                # The spoken phrase is only a request to authenticate. It is
                # never sent to the LLM or treated as proof of admin identity.
                if AdminModeClient.is_activation_phrase(question):
                    if admin_client:
                        try:
                            admin_client.logout()
                        except AdminApiError:
                            pass
                    admin_client = None
                    if admin_responder:
                        admin_responder.reset()
                    admin_responder = None
                    client = AdminModeClient()
                    try:
                        client.activate()
                        responder = AdminResponder()
                        admin_client = client
                        admin_responder = responder
                        print("[MODE] Backend đã xác thực, chuyển sang ADMIN MODE.", flush=True)
                        speaker.speak("Đã kích hoạt chế độ quản trị. Xin chào quản trị viên.")
                    except AdminApiError:
                        client.token = None
                        print("[MODE] Backend từ chối kích hoạt Admin Mode.", flush=True)
                        speaker.speak("Không thể xác thực quyền quản trị.")
                    last_interaction_at = time.monotonic()
                    continue

                # Go back to wake-word listening without stopping the service.
                if wake_word.is_sleep_command(question):
                    print("\n[Gokku] Người dùng yêu cầu chuyển sang trạng thái ngủ.")
                    speaker.speak("Được, tôi sẽ ngủ. Khi cần, hãy gọi Gokku nhé.")
                    if not active_kiosk_session:
                        local_chatbot.reset()
                    break

                # Admin reports are fetched from authenticated backend APIs.
                # The LLM only phrases a report; it cannot access admin APIs.
                if admin_client:
                    try:
                        intent = admin_responder.classify(question)
                        report = admin_client.query(question, intent)
                        answer = admin_responder.answer(question, report)
                    except AdminApiError as error:
                        if error.status == 401:
                            admin_client = None
                            if admin_responder:
                                admin_responder.reset()
                            admin_responder = None
                            answer = "Phiên quản trị đã hết hạn. Chatbot trở về chế độ người dùng."
                            print("[MODE] Admin session expired; returned to USER MODE.", flush=True)
                        else:
                            answer = "Hiện không thể đọc dữ liệu quản trị từ máy chủ."
                    print("\n[GOKKU ADMIN]:", answer)
                    speaker.speak(answer)
                    last_interaction_at = time.monotonic()
                    continue

                if AdminModeClient.is_admin_data_question(question):
                    speaker.speak("Chức năng này chỉ khả dụng trong chế độ quản trị.")
                    last_interaction_at = time.monotonic()
                    continue

                # Người dùng muốn kết thúc
                if any(command in normalized_question for command in EXIT_COMMANDS):

                    print("\n[Gokku] Người dùng kết thúc hội thoại.")

                    speaker.speak(
                        "Tạm biệt! Khi cần, hãy gọi Gokku nhé."
                    )
                    last_interaction_at = time.monotonic()

                    if not active_kiosk_session:
                        local_chatbot.reset()

                    break

                # The fixed counter kiosk and Pi terminal share one ChatBot,
                # conversation history and OrderManager. Customer phones use
                # their own isolated session.
                kiosk_session = ""
                kiosk_history_version = 0
                terminal_request_id = None
                try:
                    kiosk_info = cloud_bridge.get_kiosk_session()
                    kiosk_session = kiosk_info.get("sessionId", "")
                    kiosk_history_version = int(kiosk_info.get("historyVersion") or 0)
                except Exception as error:
                    print("[KIOSK SYNC] Chưa đọc được phiên kiosk:", error)
                    set_status("error", "kiosk-session")

                if kiosk_session:
                    print("[KIOSK SYNC] Đang xử lý lệnh trên Web Order tại quầy.", flush=True)
                    state = get_web_chat_state(kiosk_session)
                    chatbot = state["chatbot"]
                    order_manager = chatbot.order_manager
                    active_kiosk_session = kiosk_session
                    terminal_request_id = f"terminal_{uuid.uuid4().hex}"
                    try:
                        cloud_bridge.begin_kiosk_turn(kiosk_session, terminal_request_id, question)
                    except Exception as error:
                        print("[KIOSK SYNC] Không ghi được lượt thoại lên kiosk:", error)
                        set_status("error", "kiosk-turn-start")
                        last_interaction_at = time.monotonic()
                        continue
                    with state["lock"]:
                        if kiosk_history_version > state["history_version"]:
                            chatbot.reset()
                            state["history_version"] = kiosk_history_version
                        answer = chatbot.ask(question, request_id=terminal_request_id)
                        terminal_actions = list(chatbot.last_ui_actions)
                        try:
                            cloud_bridge.complete_kiosk_turn(kiosk_session, terminal_request_id, answer, terminal_actions)
                        except Exception as error:
                            print("[KIOSK SYNC] Không hoàn tất được lượt thoại trên kiosk:", error)
                            set_status("error", "kiosk-turn-complete")
                else:
                    if active_kiosk_session:
                        print("[KIOSK SYNC] Không có kiosk đang hoạt động; quay về phiên local.")
                        active_kiosk_session = None
                    chatbot = local_chatbot
                    order_manager = local_order_manager
                    answer = chatbot.ask(question)
                    if chatbot.last_ui_actions:
                        print("[KIOSK SYNC] Không gửi được UI action vì chưa có phiên Web Order tại quầy.", flush=True)
                        chatbot.last_ui_actions = []
                        answer = (
                            "Mình chưa kết nối được Web Order tại quầy nên chưa thực hiện thao tác. "
                            "Hãy mở trang Web Order tại quầy rồi nói lại nhé."
                        )

                print("\n[GOKKU]:", answer)
                speaker.speak(answer)
                last_interaction_at = time.monotonic()
                if kiosk_session and terminal_request_id:
                    try:
                        cloud_bridge.finish_kiosk_speech(kiosk_session, terminal_request_id)
                    except Exception as error:
                        print("[KIOSK SYNC] Không cập nhật được trạng thái loa:", error)
                        set_status("error", "kiosk-speech-finish")

                # Kiểm tra xem người dùng có yêu cầu thanh toán không.
                if chatbot.last_action:
                    if chatbot.last_action["type"] == "order_created":
                        action = chatbot.last_action
                        print("\n[ORDER] Đơn đã được Render ghi vào Firebase.")
                        print("[ORDER] Mã đơn:", action["orderId"])
                        print("[ORDER] Bàn:", action["tableId"])
                        print("[ORDER] Tổng tiền:", action["amount"])
                        print("[ORDER] Thanh toán:", action["paymentMethod"])
                        print("[ORDER] Món:", action["items"])
                        if action.get("paymentUrl"):
                            print("[ORDER] Link thanh toán:", action["paymentUrl"])

                    elif chatbot.last_action["type"] == "checkout":
                        if chatbot.last_action.get("paymentMethod"):
                            print(
                                "[VOICE] Đã chọn phương thức thanh toán; "
                                "tiếp tục nghe hội thoại. Sau 30 giây im lặng "
                                "sẽ quay về chờ wake word.",
                                flush=True,
                            )
                            # Keep the active conversation and kiosk context.
                            # The next iteration listens again; only the normal
                            # 30-second inactivity branch returns to wake-word sleep.
                            continue

                        print("\n[CHECKOUT] Giỏ hàng đã sẵn sàng.")
                        print("[CHECKOUT] Tổng tiền:",
                                chatbot.last_action.get("total", "không rõ"))
                        print("[CHECKOUT] Items:",
                                chatbot.last_action.get("items", []))

                # Quay lại đầu vòng ACTIVE
                # Người dùng có thể tiếp tục order


    except KeyboardInterrupt:

        print("\n[SYSTEM] Người dùng dừng chương trình.")

    except Exception:
        set_status("error", "chatbot-main")
        raise

    finally:

        speaker.shutdown()

        print("[SYSTEM] Gokku đã dừng.")


if __name__ == "__main__":
    main()
