
import serial
import time

PORT = "/dev/ttyAMA5"
BAUD = 115200

ser = serial.Serial(PORT, BAUD, timeout=1)
time.sleep(2)

ser.reset_input_buffer()

def send_command(command):
    ser.write((command + "\n").encode("ascii"))
    ser.flush()

    print("\n[TX]", command)

    response = ser.readline().decode(
        "ascii", errors="replace"
    ).strip()

    if response:
        print("[RX]", response)
    else:
        print("[RX] No response")

try:
    while True:
        print("\n====== RGB LED TEST ======")
        print("1. RED")
        print("2. GREEN")
        print("3. BLUE")
        print("4. WHITE")
        print("5. LED OFF")
        print("6. CUSTOM RGB")
        print("0. EXIT")

        choice = input("Select: ").strip()

        if choice == "1":
            send_command("LED,255,0,0")

        elif choice == "2":
            send_command("LED,0,255,0")

        elif choice == "3":
            send_command("LED,0,0,255")

        elif choice == "4":
            send_command("LED,255,255,255")

        elif choice == "5":
            send_command("LED,OFF")

        elif choice == "6":
            try:
                r = int(input("Red (0-255): "))
                g = int(input("Green (0-255): "))
                b = int(input("Blue (0-255): "))

                if all(0 <= x <= 255 for x in (r, g, b)):
                    send_command(f"LED,{r},{g},{b}")
                else:
                    print("Values must be 0-255")

            except ValueError:
                print("Invalid RGB value")

        elif choice == "0":
            break

        else:
            print("Invalid choice")

finally:
    ser.close()
    print("UART closed")
