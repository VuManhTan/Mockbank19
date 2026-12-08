import base64
import time
import threading
from collections import OrderedDict

from ai.chatbot import ChatBot
from audio.microphone import Microphone
from audio.worker_speaker import WorkerSpeaker
from audio.wake_word import WakeWord
from firebase.order_manager import OrderManager
from cloud_chat_bridge import CloudChatBridge


EXIT_COMMANDS = [
    "tạm biệt",
    "thoát",
    "kết thúc",
    "dừng lại"
]

INACTIVITY_TIMEOUT = 15
web_sessions = OrderedDict()
web_sessions_lock = threading.Lock()
cloud_bridge = None


def get_web_chat(session_id):
    now = time.time()
    with web_sessions_lock:
        for old_id, state in list(web_sessions.items()):
            if now - state["last_seen"] > 4 * 60 * 60:
                web_sessions.pop(old_id, None)
        state = web_sessions.pop(session_id, None)
        if state is None:
            state = {"chatbot": ChatBot(OrderManager(shared_session_id=session_id)), "last_seen": now}
        state["last_seen"] = now
        web_sessions[session_id] = state
        while len(web_sessions) > 100:
            web_sessions.popitem(last=False)
        return state["chatbot"]


def handle_web_chat(message):
    chatbot = get_web_chat(str(message.get("sessionId", "")))
    chatbot.observe_ui_action_results(message.get("actionContext", []))
    answer = chatbot.ask(
        str(message.get("text", "")),
        request_id=message.get("requestId")
    )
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

    order_manager = OrderManager()
    chatbot = ChatBot(order_manager)
    microphone = Microphone()
    cloud_bridge = CloudChatBridge(handle_web_chat, handle_web_audio)
    threading.Thread(target=cloud_bridge.run, name="mockbank-chat-bridge", daemon=True).start()
    speaker = WorkerSpeaker(cloud_bridge)

    wake_word = WakeWord(microphone)

    print("\n[SYSTEM] Hina đã sẵn sàng!")

    try:

        while True:

            # =================================
            # STATE 1: SLEEP
            # =================================

            wake_word.wait_for_wake_word()

            print("\n[Hina] Đã thức dậy!")

            speaker.speak(
                "Tôi đây! Bạn muốn đặt món gì?"
            )

            # =================================
            # STATE 2: ACTIVE
            # =================================

            while True:

                print("\n[Hina] Đang chờ yêu cầu của bạn...")

                question = microphone.listen(
                    timeout=INACTIVITY_TIMEOUT,
                    phrase_time_limit=10
                )

                # 15 giây không phát hiện giọng nói
                if microphone.last_status == "timeout":

                    print(
                        "\n[Hina] Bạn đã im lặng 15 giây."
                    )

                    speaker.speak(
                        "Tôi sẽ ngủ nhé. Khi cần, hãy gọi Hey Hina!"
                    )

                    chatbot.reset()

                    break

                # Lỗi kết nối hoặc lỗi nhận diện
                if microphone.last_status == "error":

                    print("[SYSTEM] Lỗi microphone hoặc kết nối.")

                    speaker.speak(
                        "Hiện tại tôi gặp lỗi nhận diện giọng nói."
                    )

                    break

                # Không nhận diện được câu nói
                if not question:

                    continue

                normalized_question = question.lower().strip()

                # Người dùng muốn kết thúc
                if any(command in normalized_question for command in EXIT_COMMANDS):

                    print("\n[Hina] Người dùng kết thúc hội thoại.")

                    speaker.speak(
                        "Tạm biệt! Khi cần, hãy gọi Hey Hina nhé."
                    )

                    chatbot.reset()

                    break

                # Gửi câu hỏi đến AI
                answer = chatbot.ask(question)

                print("\n[HINA]:", answer)
                speaker.speak(answer)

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
                        print("\n[CHECKOUT] Giỏ hàng đã sẵn sàng.")
                        print("[CHECKOUT] Tổng tiền:",
                                chatbot.last_action["total"])
                        print("[CHECKOUT] Items:",
                                chatbot.last_action["items"])

                # Quay lại đầu vòng ACTIVE
                # Người dùng có thể tiếp tục order


    except KeyboardInterrupt:

        print("\n[SYSTEM] Người dùng dừng chương trình.")

    finally:

        speaker.shutdown()

        print("[SYSTEM] Hina đã dừng.")


if __name__ == "__main__":
    main()
