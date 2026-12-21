
import os
import re
import tempfile
import fcntl
from datetime import datetime
from zoneinfo import ZoneInfo
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame

from gtts import gTTS
from iot.led_status import set_status


_ONES = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")


def _read_three_digits(number, full=False):
    hundreds, remainder = divmod(number, 100)
    tens, ones = divmod(remainder, 10)
    words = []

    if hundreds or full:
        words.extend((_ONES[hundreds], "trăm"))

    if tens > 1:
        words.extend((_ONES[tens], "mươi"))
        if ones == 1:
            words.append("mốt")
        elif ones == 4:
            words.append("tư")
        elif ones == 5:
            words.append("lăm")
        elif ones:
            words.append(_ONES[ones])
    elif tens == 1:
        words.append("mười")
        if ones:
            words.append("lăm" if ones == 5 else _ONES[ones])
    elif ones:
        if hundreds or full:
            words.append("lẻ")
        words.append(_ONES[ones])

    return " ".join(words)


def number_to_vietnamese_words(number):
    number = int(number)
    if number == 0:
        return "không"
    if number < 0:
        return "âm " + number_to_vietnamese_words(-number)

    groups = []
    while number:
        groups.append(number % 1000)
        number //= 1000
    scales = ("", "nghìn", "triệu", "tỷ", "nghìn tỷ", "triệu tỷ")
    parts = []
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if not group:
            continue
        parts.append(_read_three_digits(group, full=bool(parts) and group < 100))
        if index < len(scales) and scales[index]:
            parts.append(scales[index])
    return " ".join(parts)


def make_currency_spoken(text):
    # Read formatted VND amounts as words so TTS doesn't pronounce separators
    # as decimal points (for example, "85.000" -> "tám mươi lăm nghìn đồng").
    currency_amount = re.compile(
        r"(?<!\w)(\d{1,3}(?:[.,\s]\d{3})+|\d+)\s*(?:₫|VND|đồng)(?!\w)",
        re.IGNORECASE,
    )

    def replace(match):
        amount = int(re.sub(r"\D", "", match.group(1)))
        return f"{number_to_vietnamese_words(amount)} đồng"

    return currency_amount.sub(replace, str(text))


class Speaker:

    def __init__(self):

        # SDL needs the audio subsystem initialized before listing devices.
        pygame.mixer.init()

        try:
            from pygame._sdl2 import get_audio_device_names

            output_devices = get_audio_device_names(False)
        except (ImportError, pygame.error):
            output_devices = []

        requested_device = os.getenv("AUDIO_OUTPUT_DEVICE", "").strip()
        selected_device = None

        if requested_device:
            selected_device = next(
                (
                    device for device in output_devices
                    if requested_device.lower() in device.lower()
                ),
                None
            )

            if not selected_device:
                print(
                    f"[SPEAKER] Không tìm thấy thiết bị '{requested_device}'. "
                    f"Thiết bị khả dụng: {output_devices}"
                )

        if not selected_device:
            preferred_names = (
                "ROBOT RB525",
                "MockBank Speaker",
                "Headset Adapter",
                "Headphones"
            )

            selected_device = next(
                (
                    device
                    for preferred_name in preferred_names
                    for device in output_devices
                    if preferred_name.lower() in device.lower()
                ),
                None
            )

        if selected_device:
            try:
                pygame.mixer.quit()
                pygame.mixer.init(devicename=selected_device)
                print("[SPEAKER] Output device:", selected_device)
            except pygame.error as error:
                print(
                    f"[SPEAKER] Không mở được '{selected_device}': {error}. "
                    "Dùng thiết bị phát mặc định."
                )
                pygame.mixer.init()
        else:
            print("[SPEAKER] Output devices:", output_devices or "default")

        print("[SPEAKER] Audio system initialized.")

    def speak(self, text):

        if not text:
            return

        text = make_currency_spoken(text)

        filename = None

        try:

            tts = gTTS(
                text=text,
                lang="vi"
            )

            with tempfile.NamedTemporaryFile(
                suffix=".mp3",
                delete=False
            ) as temp:

                filename = temp.name

            tts.save(filename)

            pygame.mixer.music.load(filename)

            lock_path = os.getenv(
                "SPEAKER_DEVICE_LOCK_FILE",
                "/tmp/mockbank-audio-device.lock"
            )
            with open(lock_path, "a") as device_lock:
                fcntl.flock(device_lock.fileno(), fcntl.LOCK_EX)
                try:
                    set_status("chatbot", "local-chatbot")
                    pygame.mixer.music.play()
                    clock_time = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).strftime("%H:%M:%S")
                    print(f"[{clock_time}] [CHATBOT] Bắt đầu phát câu trả lời.", flush=True)

                    while pygame.mixer.music.get_busy():
                        pygame.time.Clock().tick(20)
                finally:
                    pygame.mixer.music.stop()
                    set_status("end", "local-chatbot")
                    fcntl.flock(device_lock.fileno(), fcntl.LOCK_UN)
                set_status("ready", "local-chatbot")

        except Exception as e:

            print("[SPEAKER ERROR]", e)
            set_status("error", "local-chatbot")

        finally:

            pygame.mixer.music.stop()

            if filename and os.path.exists(filename):
                os.remove(filename)

    def stop(self):

        pygame.mixer.music.stop()

    def shutdown(self):

        pygame.mixer.quit()

        print("[SPEAKER] Audio system stopped.")
