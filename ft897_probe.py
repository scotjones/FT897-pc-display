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

READ_OPS = {P.OP_READ_FREQ_MODE, P.OP_READ_RX_STATUS, P.OP_READ_TX_STATUS,
            P.OP_READ_EEPROM}


def query(t, command, n):
    assert command[4] in READ_OPS, "probe only sends read commands"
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
    ap.add_argument("--features", action="store_true",
                    help="also read VFO/split/DIG from EEPROM (read-only) and test "
                         "the rig server with read queries")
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
    if a.features:
        features(t)
    t.close()
    return 0


def features(t):
    print("\nEEPROM reads (0xBB, read-only):")
    for name, addr in (("VFO", P.EEPROM_VFO), ("split", P.EEPROM_SPLIT),
                       ("DIG sub-mode", P.EEPROM_DIG_MODE)):
        r = query(t, P.cmd_read_eeprom(addr), 2)
        print(f"  {name:13} addr {addr:04X}: reply {r.hex(' ').upper() or 'nothing'}")
        if len(r) == 2:
            b = r[addr % 2]
            if addr == P.EEPROM_VFO:
                print(f"                -> VFO {'B' if b & 1 else 'A'}")
            elif addr == P.EEPROM_SPLIT:
                print(f"                -> split {'ON' if b & 0x80 else 'off'}")
            else:
                print(f"                -> {P.DIG_SUBMODES[b >> 5] if (b >> 5) < 6 else '?'}"
                      " (only meaningful in DIG mode)")

    from ft897cat.radio import Poller, Radio
    from ft897cat.rigctld import RigServer, probe as ask
    print("\nRig server (reads only) on 127.0.0.1:4599:")
    poller = Poller(Radio(t), lambda s: None)
    poller.start()
    srv = RigServer(lambda: poller, port=4599)
    srv.start()
    time.sleep(1)
    try:
        for q in ("f", "m", "v", "s", "t", "l STRENGTH"):
            print(f"  {q:11} -> {ask(port=4599, line=q).strip().replace(chr(10), ' | ')}")
    finally:
        srv.stop()
        poller.stop()
        poller.join(2)


if __name__ == "__main__":
    sys.exit(main())
