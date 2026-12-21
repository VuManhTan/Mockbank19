
import re
import unicodedata


class WakeWord:

    # Google Speech Recognition often autocorrects the uncommon name "Gokku"
    # to the familiar product name "Google". Accept common transcript variants
    # here, without rewriting the user's normal conversation text.
    WAKE_PHRASES = (
        "alo alo",
        "gokku oi",
        "goku oi",
        "google oi",
        "ngoc cu oi",
        "goc cu oi",
        "alo alo 1 2 3",
        "alo alo mot hai ba",
    )
    SLEEP_PHRASES = (
        "ngu di",
        "ngu nhe",
        "ngu nha",
        "hay ngu",
        "ve trang thai ngu",
        "cho danh thuc",
        "cho goi wake word",
        "doi danh thuc",
    )

    @staticmethod
    def _normalize(text):
        text = text.lower().replace("đ", "d")
        text = unicodedata.normalize("NFD", text)
        text = "".join(char for char in text if unicodedata.category(char) != "Mn")
        return re.sub(r"[^a-z0-9]+", " ", text).strip()

    def __init__(self, microphone):

        self.microphone = microphone

    @classmethod
    def is_sleep_command(cls, text):
        normalized = cls._normalize(text)
        return any(phrase in normalized for phrase in cls.SLEEP_PHRASES)

    def wait_for_wake_word(self):

        print("\n[Gokku] Đang ngủ...")
        print("[Gokku] Hãy nói 'alo alo' hoặc 'Gokku ơi' để gọi tôi.")

        while True:

            text = self.microphone.listen(
                timeout=5,
                phrase_time_limit=4
            )

            if not text:
                continue

            text = self._normalize(text)

            for phrase in self.WAKE_PHRASES:

                if phrase in text:

                    print("[Gokku] Đã phát hiện Wake Word!")

                    return True
