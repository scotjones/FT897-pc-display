"""
Read-only FT-897 CAT probe.

Finds which COM port and baud rate the radio answers on, then prints a few
live readings. It only sends the three status queries below. Nothing that
changes frequency, mode, PTT or anything else is ever sent:
    00 00 00 00 03   read frequency + mode
    00 00 00 00 E7   read RX status (S-meter, squelch)
    00 00 00 00 F7   read TX status

    py ft897_probe.py                  # try every port and baud
    py ft897_probe.py --port COM5      # just that port
    py ft897_probe.py --port COM5 --baud 9600 --count 20
"""

import argparse
import sys
import time

from ft897cat import protocol as P
from ft897cat.transport import SerialTransport, list_serial_ports

ALLOWED = {P.cmd_read_freq_mode(), P.cmd_read_rx_status(), P.cmd_read_tx_status()}


def query(t, command, n):
    assert command in ALLOWED, "probe only sends read commands"
    t.reset_input()
    t.write(command)
    return t.read(n)


def try_port(port, baud):
    try:
        t = SerialTransport(port, baud, timeout=0.4)
    except Exception as e:
        print(f"  {port} @ {baud}: can't open ({e})")
        return None
    try:
        r = query(t, P.cmd_read_freq_mode(), 5)
    except Exception as e:  # e.g. Bluetooth COM ports that hang on write
        print(f"  {port} @ {baud}: write failed ({e})")
        t.close()
        return None
    if len(r) == 5:
        try:
            fm = P.decode_freq_mode(r)
            print(f"  {port} @ {baud}: ANSWERED  {r.hex(' ').upper()}  -> "
                  f"{P.format_freq(fm.freq_hz)} MHz {fm.mode}")
            return t
        except ValueError:
            pass
    print(f"  {port} @ {baud}: no sensible reply ({r.hex(' ').upper() or 'nothing'})")
    t.close()
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--baud", type=int)
    ap.add_argument("--count", type=int, default=10)
    a = ap.parse_args()

    # Skip Bluetooth virtual ports: they hang on write and are never the radio
    ports = [a.port] if a.port else [d for d, desc in list_serial_ports()
                                     if "bluetooth" not in desc.lower()]
    print("Serial ports:", ", ".join(f"{d} ({desc})" for d, desc in list_serial_ports()) or "none")
    bauds = [a.baud] if a.baud else [9600, 4800, 38400]

    t = None
    for port in ports:
        for baud in bauds:
            t = try_port(port, baud)
            if t:
                break
        if t:
            break
    if not t:
        print("\nNo FT-897 found. Check menu 020 = CAT, menu 019 baud, the lead, and that "
              "no other program (WSJT-X, logger) has the port open.")
        return 1

    print(f"\nLive readings (read-only), {a.count} samples:")
    for _ in range(a.count):
        fm_raw = query(t, P.cmd_read_freq_mode(), 5)
        tx_raw = query(t, P.cmd_read_tx_status(), 1)
        rx_raw = query(t, P.cmd_read_rx_status(), 1)
        line = f"03={fm_raw.hex(' ').upper():14}  F7={tx_raw.hex().upper():2}  E7={rx_raw.hex().upper():2}"
        try:
            fm = P.decode_freq_mode(fm_raw)
            tx = P.decode_tx_status(tx_raw[0])
            line += f"  | {P.format_freq(fm.freq_hz)} {fm.mode}{'-N' if fm.narrow else ''}"
            if tx.transmitting:
                line += f"  TX PO={tx.po_raw}/15{' HI-SWR' if tx.high_swr else ''}"
            else:
                rx = P.decode_rx_status(rx_raw[0])
                line += f"  RX {rx.s_text}{' BUSY' if rx.squelch_open else ''}"
        except Exception as e:
            line += f"  | decode error: {e}"
        print(line)
        time.sleep(0.3)
    t.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
