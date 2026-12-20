
import os
import tempfile
import fcntl
from datetime import datetime
from zoneinfo import ZoneInfo
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame

from gtts import gTTS
from iot.led_status import set_status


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
