"""Send Hina speech through the existing Raspberry Pi Speaker Worker queue."""


class WorkerSpeaker:
    def __init__(self, bridge):
        self.bridge = bridge

    def speak(self, text):
        if not text:
            return
        try:
            self.bridge.speak_and_wait(str(text))
        except Exception as error:
            # A bridge/auth/worker failure must not terminate the microphone
            # loop. Keep audio on the shared Speaker Worker; never fall back
            # to direct playback that could race transaction announcements.
            print(f"[Speaker Queue ERROR] Không phát được qua Speaker Worker: {error}", flush=True)

    def stop(self):
        # The shared worker owns playback. This adapter never opens or stops the device.
        return None

    def shutdown(self):
        return None
