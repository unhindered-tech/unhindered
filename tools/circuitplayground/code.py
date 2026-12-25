# Unhindered test program for an Adafruit Circuit Playground Bluefruit (CircuitPython 7 or newer, its libraries
# adafruit_circuitplayground and adafruit_ble in lib/). Sends every sensor about 20 times a second as one line of
# text, over the USB cable (its serial port) and, while a phone or computer is connected, over Bluetooth (BLE UART,
# the Nordic UART service; the board advertises itself as "Unhindered CPB"):
#
#   U t=12.35 ax=0.12 ay=-0.40 az=9.71 tap=0 a=0 b=1 sw=1 tc=0000100 light=32 temp=23.1 snd=41
#
# ax ay az: acceleration in m/s2 (gravity included: the board lying flat gives az about 9.8); tap: a tap was felt
# since the last line; a / b: the buttons; sw: the slide switch; tc: the 7 touch pads A1-A6, TX as 0 / 1; light:
# 0-320; temp: degrees C; snd: sound level (no sound is kept, only its loudness). This board has no gyroscope.
# The ring of lights: dim blue while sending, green while Bluetooth is connected, white flash on a tap.
# Nothing is stored on the board; nothing is sent anywhere but the cable and the Bluetooth link.
import time

from adafruit_circuitplayground import cp

try:
    from adafruit_ble import BLERadio
    from adafruit_ble.advertising import Advertisement
    from adafruit_ble.advertising.standard import ProvideServicesAdvertisement
    from adafruit_ble.services.nordic import UARTService
    ble = BLERadio()
    ble.name = "Unhindered CPB"
    uart = UARTService()
    advert = ProvideServicesAdvertisement(uart)
    named = Advertisement()                 # (the name goes in the scan response: the advert is full)
    named.complete_name = "Unhindered CPB"
except Exception as e:          # (no Bluetooth library: the cable only)
    print("U ble off:", e)
    ble = None

RATE_S = 0.05                   # one line per 50 ms
cp.detect_taps = 1
cp.pixels.brightness = 0.05
started = time.monotonic()
flash = 0


def touches():
    return "".join("1" if t else "0" for t in (cp.touch_A1, cp.touch_A2, cp.touch_A3, cp.touch_A4, cp.touch_A5,
                                               cp.touch_A6, cp.touch_TX))


while True:
    began = time.monotonic()
    if ble is not None and not ble.connected and not ble.advertising:
        ble.start_advertising(advert, named)
    ax, ay, az = cp.acceleration
    tapped = cp.tapped
    line = "U t=%.2f ax=%.2f ay=%.2f az=%.2f tap=%d a=%d b=%d sw=%d tc=%s light=%d temp=%.1f snd=%d" % (
        began - started, ax, ay, az, tapped, cp.button_a, cp.button_b, cp.switch, touches(), cp.light,
        cp.temperature, cp.sound_level)
    print(line)
    linked = ble is not None and ble.connected
    if linked:
        try:
            uart.write((line + "\n").encode())
        except Exception:        # (the link went away mid-line)
            pass
    if tapped:
        flash = 3
    colour = (255, 255, 255) if flash else ((0, 80, 0) if linked else (0, 0, 60))
    flash = max(0, flash - 1)
    cp.pixels.fill(colour)
    time.sleep(max(0, RATE_S - (time.monotonic() - began)))
