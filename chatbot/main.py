
from ai.chatbot import ChatBot
from audio.microphone import Microphone
from audio.speaker import Speaker
from audio.wake_word import WakeWord
from firebase.order_manager import OrderManager


EXIT_COMMANDS = [
    "tạm biệt",
    "thoát",
    "kết thúc",
    "dừng lại"
]

INACTIVITY_TIMEOUT = 15


def main():

    print("================================")
    print("       IOT AI VOICE CHATBOT")
    print("================================")

    order_manager = OrderManager()
    chatbot = ChatBot(order_manager)
    microphone = Microphone()
    speaker = Speaker()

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
