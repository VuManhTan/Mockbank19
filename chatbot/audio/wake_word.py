
class WakeWord:

    WAKE_PHRASES = [
        "alo alo",
        "ê Hina",
        "alo alo 1 2 3",
        "alo alo một hai ba",
    ]

    def __init__(self, microphone):

        self.microphone = microphone

    def wait_for_wake_word(self):

        print("\n[Hina] Đang ngủ...")
        print("[Hina] Hãy nói 'alo alo' để gọi tôi.")

        while True:

            text = self.microphone.listen(
                timeout=5,
                phrase_time_limit=4
            )

            if not text:
                continue

            text = text.lower().strip()

            for phrase in self.WAKE_PHRASES:

                if phrase in text:

                    print("[Hina] Đã phát hiện Wake Word!")

                    return True
