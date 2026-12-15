
import serial
import subprocess
import time
import re
import threading

# ==========================================
# UART CONFIGURATION
# ==========================================

SERIAL_PORT = "/dev/ttyAMA5"
BAUD_RATE = 115200

# Volume adjustment step
VOLUME_STEP = 0.05

# Maximum volume
MAX_VOLUME = 1.0

# Minimum volume
MIN_VOLUME = 0.0

# ==========================================
# OPEN UART
# ==========================================

try:
    esp32 = serial.Serial(
        SERIAL_PORT,
        BAUD_RATE,
        timeout=0.1
    )

    time.sleep(2)
    esp32.reset_input_buffer()

    print("UART connected to ESP32!")

except serial.SerialException as e:
    print("UART ERROR:", e)
    raise SystemExit(1)


# ==========================================
# PIPEWIRE FUNCTIONS
# ==========================================

def get_volume():

    result = subprocess.run(
        ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        print("Cannot read volume:", result.stderr.strip())
        return None

    match = re.search(r"Volume:\s*([0-9.]+)", result.stdout)

    if match:
        return float(match.group(1))

    return None


def set_volume(value):

    value = max(MIN_VOLUME, min(MAX_VOLUME, value))

    result = subprocess.run(
        [
            "wpctl",
            "set-volume",
            "@DEFAULT_AUDIO_SINK@",
            str(round(value, 2))
        ],
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        print("Volume error:", result.stderr.strip())
        return

    show_volume()


def show_volume():

    volume = get_volume()

    if volume is not None:
        percent = round(volume * 100)

        print(f"Current volume: {percent}%")


def volume_up():

    current = get_volume()

    if current is None:
        return

    new_volume = current + VOLUME_STEP

    set_volume(new_volume)


def volume_down():

    current = get_volume()

    if current is None:
        return

    new_volume = current - VOLUME_STEP

    set_volume(new_volume)


def toggle_mute():

    result = subprocess.run(
        [
            "wpctl",
            "set-mute",
            "@DEFAULT_AUDIO_SINK@",
            "toggle"
        ],
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        print("Mute error:", result.stderr.strip())
        return

    print("Mute toggled")

    show_volume()


# ==========================================
# UART COMMAND PROCESSING
# ==========================================

def process_command(command):

    command = command.strip()

    if command == "VOL,+":

        print("\nEncoder: VOLUME UP")
        volume_up()

    elif command == "VOL,-":

        print("\nEncoder: VOLUME DOWN")
        volume_down()

    elif command == "MUTE":

        print("\nEncoder: MUTE")
        toggle_mute()

    elif command.startswith("JOY,"):

        # Ignore joystick data during encoder testing
        pass

    elif command == "PONG":

        print("ESP32 PONG")

    elif command:

        print("UART:", command)


# ==========================================
# UART RECEIVE THREAD
# ==========================================

def uart_receiver():

    while running:

        try:

            if esp32.in_waiting:

                line = esp32.readline().decode(
                    "utf-8",
                    errors="ignore"
                ).strip()

                if line:
                    process_command(line)

        except serial.SerialException as e:

            print("UART RECEIVE ERROR:", e)
            break

        time.sleep(0.005)


# ==========================================
# MAIN PROGRAM
# ==========================================

running = True

print("\n================================")
print("       ENCODER VOLUME TEST")
print("================================")

show_volume()

print("\nRotate encoder to adjust volume.")
print("Press encoder to toggle mute.")
print("Press Ctrl+C to exit.")
print("================================\n")

receiver_thread = threading.Thread(
    target=uart_receiver,
    daemon=True
)

receiver_thread.start()

try:

    while True:
        time.sleep(0.5)

except KeyboardInterrupt:

    print("\nStopping encoder test...")

finally:

    running = False

    esp32.close()

    print("UART disconnected.")
