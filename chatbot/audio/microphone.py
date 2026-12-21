
import io
import time
import speech_recognition as sr


# Device indexes can change when ALSA devices appear in a different order.
# Prefer the USB mic by name, then use the first device that supports capture.
MICROPHONE_DEVICE_NAME = "AB13X USB Audio"
_microphone_device_index = None


def find_microphone_device_index():
    global _microphone_device_index
    if _microphone_device_index is not None:
        return _microphone_device_index

    pyaudio = sr.Microphone.get_pyaudio()
    preferred = MICROPHONE_DEVICE_NAME.casefold()

    for attempt in range(5):
        audio = pyaudio.PyAudio()
        try:
            capture_devices = []
            for index in range(audio.get_device_count()):
                info = audio.get_device_info_by_index(index)
                if int(info.get("maxInputChannels", 0)) > 0:
                    capture_devices.append((index, str(info.get("name", ""))))

            for index, name in capture_devices:
                if preferred and preferred in name.casefold():
                    print(f"[MIC] Chọn thiết bị đầu vào {index}: {name}")
                    _microphone_device_index = index
                    return index
        finally:
            audio.terminate()

        if attempt < 4:
            time.sleep(1)

    raise RuntimeError(f"Không tìm thấy microphone '{MICROPHONE_DEVICE_NAME}' sau 5 lần dò.")


class Microphone:

    def __init__(self):

        self.recognizer = sr.Recognizer()

        self.recognizer.pause_threshold = 0.8
        self.recognizer.dynamic_energy_threshold = True

        self.last_status = None

    def listen(self, timeout=5, phrase_time_limit=10):

        self.last_status = None

        try:
            device_index = find_microphone_device_index()
            with sr.Microphone(device_index=device_index) as source:

                audio = self.recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit
                )

            print("[MIC] Đang nhận diện giọng nói...")

            text = self.recognizer.recognize_google(
                audio,
                language="vi-VN"
            )

            text = text.strip()

            self.last_status = "ok"

            if text:
                print("[USER]:", text)

            return text

        except sr.WaitTimeoutError:

            self.last_status = "timeout"
            return None

        except sr.UnknownValueError:

            self.last_status = "unrecognized"
            print("[MIC] Không nhận diện được giọng nói.")
            return None

        except sr.RequestError as e:

            self.last_status = "error"
            print("[MIC ERROR] Google Speech Recognition:", e)
            return None

        except Exception as e:

            self.last_status = "error"
            print("[MIC ERROR]", e)
            return None

    @staticmethod
    def transcribe_wav(audio_bytes):
        """Run browser WAV audio through the chatbot's existing Google STT path."""
        recognizer = sr.Recognizer()
        with sr.AudioFile(io.BytesIO(audio_bytes)) as source:
            audio = recognizer.record(source)
        text = recognizer.recognize_google(audio, language="vi-VN").strip()
        if not text:
            raise RuntimeError("Không nhận diện được giọng nói.")
        return text
