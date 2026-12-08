
import io
import speech_recognition as sr


# PyAudio index from `sr.Microphone.list_microphone_names()` on this Pi.
MICROPHONE_DEVICE_INDEX = 1  # AB13X USB Audio (ALSA hw:3,0)


class Microphone:

    def __init__(self):

        self.recognizer = sr.Recognizer()

        self.recognizer.pause_threshold = 0.8
        self.recognizer.dynamic_energy_threshold = True

        self.last_status = None

    def listen(self, timeout=5, phrase_time_limit=10):

        self.last_status = None

        try:

            with sr.Microphone(device_index=MICROPHONE_DEVICE_INDEX) as source:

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
