"""
One-off check that frequency and mode writes work on the real radio.

Only receive-safe writes are used (set frequency 0x01, set mode 0x07); the
Radio class refuses anything else. It refuses to run if the radio is
transmitting, and it puts the original frequency and mode back at the end.

    py ft897_control_test.py --port COM14 --baud 9600
"""

import argparse
import sys
import time

from ft897cat import protocol as P
from ft897cat.radio import Radio
from ft897cat.transport import SerialTransport


def show(r, label):
    fm = r.read_freq_mode()
    print(f"{label:28} {P.format_freq(fm.freq_hz)} MHz {fm.mode}{'-N' if fm.narrow else ''}"
          f"   (raw {fm.raw.hex(' ').upper()})")
    return fm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM14")
    ap.add_argument("--baud", type=int, default=9600)
    a = ap.parse_args()

    r = Radio(SerialTransport(a.port, a.baud))
    try:
        if r.read_tx_status().transmitting:
            print("Radio is transmitting. Not touching it.")
            return 1
        orig = show(r, "Original:")
        orig_mode = "FMN" if (orig.mode == "FM" and orig.narrow) else orig.mode
        if orig_mode not in P.MODE_BY_NAME:
            print(f"Mode {orig.mode} can't be set over CAT, so I won't change it.")
            return 1
        ok = True

        r.set_frequency(orig.freq_hz + 1_000)
        time.sleep(0.3)
        fm = show(r, "After +1 kHz:")
        ok &= fm.freq_hz == orig.freq_hz + 1_000

        other = "USB" if orig_mode != "USB" else "LSB"
        r.set_mode(other)
        time.sleep(0.3)
        fm = show(r, f"After mode -> {other}:")
        ok &= fm.mode == other

        r.set_mode(orig_mode)
        r.set_frequency(orig.freq_hz)
        time.sleep(0.3)
        fm = show(r, "Restored:")
        restored = fm.freq_hz == orig.freq_hz and fm.mode == orig.mode
        print("\nFrequency and mode writes:", "WORK" if ok else "DIDN'T READ BACK AS EXPECTED")
        print("Original settings restored:", "YES" if restored else "NO - please check the radio")
        return 0 if ok and restored else 1
    finally:
        r.close()


if __name__ == "__main__":
    sys.exit(main())
