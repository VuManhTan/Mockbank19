
import serial
import time
import threading

# Cau hinh UART
ser = serial.Serial(
    port='/dev/ttyAMA5',
    baudrate=115200,
    bytesize=serial.EIGHTBITS,
    parity=serial.PARITY_NONE,
    stopbits=serial.STOPBITS_ONE,
    timeout=0.2
)

print("RASPBERRY PI UART TEST")
print("UART connected: /dev/ttyAMA5")
print("Type message and press Enter to send.")
print("------------------------------------")

# Thread nhan du lieu
def receive_data():
    while True:
        try:
            if ser.in_waiting > 0:
                data = ser.readline().decode(
                    'utf-8', errors='replace'
                ).strip()

                if data:
                    print("\n[ESP32]:", data)
                    print("[PI] Enter message: ", end="", flush=True)

            time.sleep(0.01)

        except Exception as e:
            print("Receive error:", e)
            break

# Khoi dong thread nhan
thread = threading.Thread(
    target=receive_data,
    daemon=True
)
thread.start()

# Gui du lieu
try:
    while True:
        message = input("[PI] Enter message: ")

        if message.lower() == 'exit':
            break

        ser.write((message + '\n').encode('utf-8'))
        print("[PI] Sent:", message)

except KeyboardInterrupt:
    print("\nStopping UART test...")

finally:
    ser.close()
