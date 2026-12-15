
import serial
import time

# UART configuration
SERIAL_PORT = "/dev/ttyAMA5"
BAUD_RATE = 115200

# Connect ESP32
try:
    esp32 = serial.Serial(
        port=SERIAL_PORT,
        baudrate=BAUD_RATE,
        timeout=1
    )
    time.sleep(2)
    esp32.reset_input_buffer()

    print("Connected to ESP32 successfully!")

except serial.SerialException as e:
    print("UART connection error:", e)
    exit()


def send_rgb(r, g, b):
    command = f"LED,{r},{g},{b}\n"
    esp32.write(command.encode("utf-8"))
    esp32.flush()

    print(f"Sent: {command.strip()}")


def turn_off():
    esp32.write(b"LED_OFF\n")
    esp32.flush()
    print("LED OFF")


print("\n========== RGB LED TEST ==========")
print("R   : RED")
print("G   : GREEN")
print("B   : BLUE")
print("OFF : TURN OFF LED")
print("Q   : EXIT")
print("==================================")

try:
    while True:
        color = input("\nEnter color: ").strip().upper()

        if color == "R":
            send_rgb(255, 0, 0)

        elif color == "G":
            send_rgb(0, 255, 0)

        elif color == "B":
            send_rgb(0, 0, 255)

        elif color == "OFF":
            turn_off()

        elif color == "Q":
            turn_off()
            print("Exit RGB test.")
            break

        else:
            print("Invalid command! Use R, G, B, OFF or Q.")

        time.sleep(0.05)

except KeyboardInterrupt:
    print("\nProgram interrupted.")
    turn_off()

finally:
    esp32.close()
    print("UART closed.")
