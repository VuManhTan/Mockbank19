"""Send Hina speech through the existing Raspberry Pi Speaker Worker queue."""


class WorkerSpeaker:
    def __init__(self, bridge):
        self.bridge = bridge

    def speak(self, text):
        if not text:
            return
        self.bridge.speak_and_wait(str(text))

    def stop(self):
        # The shared worker owns playback. This adapter never opens or stops the device.
        return None

    def shutdown(self):
        return None
