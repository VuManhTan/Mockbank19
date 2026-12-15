
import serial
import time

ser = serial.Serial("/dev/ttyAMA5", 115200, timeout=1)

time.sleep(2)
ser.reset_input_buffer()

print("JOYSTICK ADC TEST")
print("Move joystick and observe X, Y")
print("Press Ctrl+C to exit\n")

try:
    while True:
        line = ser.readline().decode(
            "utf-8",
            errors="ignore"
        ).strip()

        if line.startswith("JOY,"):
            parts = line.split(",")

            if len(parts) == 4:
                x = int(parts[1])
                y = int(parts[2])
                sw = int(parts[3])

                print(
                    f"X={x:4d} | Y={y:4d} | SW={sw}"
                )

except KeyboardInterrupt:
    print("\nTest stopped")

finally:
    ser.close()
