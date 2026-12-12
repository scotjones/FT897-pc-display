"""
A small rigctld-compatible TCP server, so WSJT-X, loggers and anything else
that speaks Hamlib's network protocol can share the FT-897 with the display.

In those programs choose the rig "Hamlib NET rigctl", address 127.0.0.1:4532.
In WSJT-X, set Split Operation to "Fake It" or "None", and PTT to VOX (or a
separate PTT port): this server deliberately doesn't do PTT.

Supported: f F m M v V t s S l (STRENGTH RAWSTR SWR RFPOWER ALC)
\\dump_state \\chk_vfo \\get_powerstat \\get_info q, plus long names.
Everything goes through the Poller, so it never fights the display for the
serial port. Only listens on 127.0.0.1 unless told otherwise.
"""

import socket
import socketserver
import threading
import time

from . import protocol as P

# Hamlib mode bits
HL_MODE = {"AM": 0x1, "CW": 0x2, "USB": 0x4, "LSB": 0x8, "RTTY": 0x10,
           "FM": 0x20, "WFM": 0x40, "CWR": 0x80, "RTTYR": 0x100,
           "PKTLSB": 0x400, "PKTUSB": 0x800, "PKTFM": 0x1000}
FT897_MODES = 0x1CFF
LEVEL_RFPOWER, LEVEL_RAWSTR, LEVEL_SWR, LEVEL_ALC, LEVEL_STRENGTH = (
    1 << 12, 1 << 26, 1 << 28, 1 << 29, 1 << 30)
GET_LEVELS = LEVEL_RFPOWER | LEVEL_RAWSTR | LEVEL_SWR | LEVEL_ALC | LEVEL_STRENGTH

# FT-897 mode (+ DIG sub-mode) -> Hamlib mode name
DIG_TO_HL = {"RTTY-L": "RTTY", "RTTY-U": "RTTYR", "PSK31-L": "PKTLSB",
             "PSK31-U": "PKTUSB", "USER-L": "PKTLSB", "USER-U": "PKTUSB"}
# Hamlib mode name -> FT-897 mode for the set command
HL_TO_RIG = {"USB": "USB", "LSB": "LSB", "CW": "CW", "CWR": "CWR", "AM": "AM",
             "FM": "FM", "PKTUSB": "DIG", "PKTLSB": "DIG", "RTTY": "DIG",
             "RTTYR": "DIG", "PKTFM": "PKT"}
PASSBAND = {"USB": 2400, "LSB": 2400, "CW": 500, "CWR": 500, "AM": 6000,
            "FM": 15000, "WFM": 230000, "PKTUSB": 2400, "PKTLSB": 2400,
            "RTTY": 2400, "RTTYR": 2400, "PKTFM": 15000}

LONG = {"get_freq": "f", "set_freq": "F", "get_mode": "m", "set_mode": "M",
        "get_vfo": "v", "set_vfo": "V", "get_ptt": "t", "set_ptt": "T",
        "get_split_vfo": "s", "set_split_vfo": "S", "get_level": "l",
        "set_level": "L", "quit": "q"}

ENIMPL, ETIMEOUT, EIO, EINVAL, ENAVAIL = -4, -5, -6, -1, -11


def dump_state() -> str:
    rx = [(100_000, 56_000_000), (76_000_000, 108_000_000),
          (118_000_000, 164_000_000), (420_000_000, 470_000_000)]
    tx = [(1_800_000, 2_000_000), (3_500_000, 4_000_000), (5_250_000, 5_450_000),
          (7_000_000, 7_300_000), (10_100_000, 10_150_000), (14_000_000, 14_350_000),
          (18_068_000, 18_168_000), (21_000_000, 21_450_000), (24_890_000, 24_990_000),
          (28_000_000, 29_700_000), (50_000_000, 54_000_000),
          (144_000_000, 148_000_000), (430_000_000, 450_000_000)]
    lines = ["1", "2", "1"]  # protocol version, rig model (dummy), ITU region
    for lo, hi in rx:
        lines.append(f"{lo}.000000 {hi}.000000 0x{FT897_MODES:x} -1 -1 0x3 0x1")
    lines.append("0 0 0 0 0 0 0")
    for lo, hi in tx:
        lines.append(f"{lo}.000000 {hi}.000000 0x{FT897_MODES:x} 5000 100000 0x3 0x1")
    lines.append("0 0 0 0 0 0 0")
    lines += [f"0x{FT897_MODES:x} 10", f"0x{FT897_MODES:x} 100", "0 0"]
    lines += ["0x1e 2400", "0x2 500", "0x1 6000", "0x20 15000", "0 0"]
    lines += ["9990", "0", "0", "0", "0", "0"]          # rit xit ifshift announces preamp att
    lines += ["0x0", "0x0", f"0x{GET_LEVELS:x}", "0x0", "0x0", "0x0"]
    lines += ["vfo_ops=0x0", "ptt_type=0x0", "targetable_vfo=0x0",
              "has_set_vfo=1", "has_get_vfo=1", "has_set_freq=1", "has_get_freq=1",
              "has_set_conf=0", "has_get_conf=0", "has_power2mW=0", "has_mW2power=0",
              "timeout=1000", "rig_model=2", "rigctld_version=FT-897 PC Display",
              "done"]
    return "\n".join(lines) + "\n"


class RigServer:
    def __init__(self, get_poller, host="127.0.0.1", port=4532, on_change=None):
        """get_poller: callable returning the current Poller (or None)."""
        self.get_poller = get_poller
        self.host, self.port = host, port
        self.on_change = on_change   # callback(n_clients)
        self.clients = 0
        self._srv = None
        self._fresh_until = 0.0

    # -- lifecycle -------------------------------------------------------------
    def start(self):
        server = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                server._client_delta(+1)
                try:
                    for raw in self.rfile:
                        line = raw.decode("ascii", "ignore").strip()
                        if not line:
                            continue
                        reply, close = server.handle_line(line)
                        if reply:
                            self.wfile.write(reply.encode())
                        if close:
                            break
                except (ConnectionError, OSError):
                    pass
                finally:
                    server._client_delta(-1)

        class TCP(socketserver.ThreadingTCPServer):
            daemon_threads = True
            allow_reuse_address = True

        self._srv = TCP((self.host, self.port), Handler)
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    def stop(self):
        if self._srv:
            self._srv.shutdown()
            self._srv.server_close()
            self._srv = None

    def _client_delta(self, d):
        self.clients += d
        if self.on_change:
            self.on_change(self.clients)

    # -- radio access ----------------------------------------------------------
    def _state(self):
        p = self.get_poller()
        if p is None:
            raise IOError("radio not connected")
        if time.monotonic() < self._fresh_until or p.latest is None \
                or time.monotonic() - p.latest_t > 1.5:
            # something just changed: read the radio rather than the cache
            st = p.submit(lambda r: r.poll()).result(timeout=3)
            return st
        if not p.latest.connected:
            raise IOError(p.latest.error or "radio not answering")
        return p.latest

    def _do(self, fn):
        p = self.get_poller()
        if p is None:
            raise IOError("radio not connected")
        p.submit(fn).result(timeout=3)
        self._fresh_until = time.monotonic() + 0.5

    # -- protocol --------------------------------------------------------------
    def handle_line(self, line: str):
        """Returns (reply_text, close_connection)."""
        if line[0] in "+;|,":   # extended response formats: not supported
            return f"RPRT {ENIMPL}\n", False
        if line.startswith("\\"):
            parts = line[1:].split()
            name = parts[0]
            cmd = LONG.get(name, "\\" + name)
            args = parts[1:]
        else:
            cmd, args = line[0], line[1:].split()
        try:
            return self._dispatch(cmd, args)
        except PermissionError:
            return f"RPRT {ENAVAIL}\n", False
        except (IOError, TimeoutError):
            return f"RPRT {EIO}\n", False
        except (ValueError, IndexError, KeyError):
            return f"RPRT {EINVAL}\n", False
        except Exception:
            return f"RPRT {EIO}\n", False

    def _dispatch(self, cmd, args):
        ok = "RPRT 0\n"
        if cmd == "q":
            return "", True
        if cmd == "\\chk_vfo":
            return "0\n", False
        if cmd == "\\dump_state":
            return dump_state(), False
        if cmd == "\\get_powerstat":
            return "1\n", False
        if cmd in ("\\get_info", "_"):
            return "Yaesu FT-897 via FT-897 PC Display\n", False
        if cmd == "f":
            st = self._state()
            return f"{st.freq_mode.freq_hz}\n", False
        if cmd == "F":
            hz = int(float(args[0]))
            self._do(lambda r: r.set_frequency(hz))
            return ok, False
        if cmd == "m":
            st = self._state()
            name = st.freq_mode.mode
            if name == "DIG":
                name = DIG_TO_HL.get(st.dig_submode or "USER-U", "PKTUSB")
            elif name == "PKT":
                name = "PKTFM"
            return f"{name}\n{PASSBAND.get(name, 2400)}\n", False
        if cmd == "M":
            mode = args[0].upper()
            if mode not in HL_TO_RIG:
                raise ValueError(mode)
            rig_mode = HL_TO_RIG[mode]
            self._do(lambda r: r.set_mode(rig_mode))
            return ok, False
        if cmd == "v":
            st = self._state()
            return f"VFO{st.vfo or 'A'}\n", False
        if cmd == "V":
            want = args[0].upper()
            if want in ("CURRVFO", "MAIN", "VFO"):
                return ok, False
            st = self._state()
            if want in ("VFOA", "VFOB") and f"VFO{st.vfo or 'A'}" != want:
                self._do(lambda r: r.toggle_vfo())
            return ok, False
        if cmd == "t":
            st = self._state()
            return f"{1 if st.tx and st.tx.transmitting else 0}\n", False
        if cmd == "T":
            if args and args[0] == "0":
                return ok, False      # "un-key": nothing to do
            raise PermissionError("PTT is disabled in this app")
        if cmd == "s":
            st = self._state()
            cur = st.vfo or "A"
            other = "B" if cur == "A" else "A"
            # Split off: you transmit on the VFO you're on. Split on: the other one.
            return (f"1\nVFO{other}\n" if st.split else f"0\nVFO{cur}\n"), False
        if cmd == "S":
            on = args[0] == "1"
            self._do(lambda r: r.set_split(on))
            return ok, False
        if cmd == "l":
            st = self._state()
            what = args[0].upper()
            if what == "STRENGTH":
                raw = st.rx.s_raw if st.rx else 0
                n = raw - 9
                return f"{n * (10 if n > 0 else 6)}\n", False
            if what == "RAWSTR":
                return f"{st.rx.s_raw if st.rx else 0}\n", False
            if what == "RFPOWER":
                po = st.tx.po_raw if st.tx and st.tx.transmitting else 0
                return f"{po / 15:.6f}\n", False
            if what == "SWR":
                m = st.meters
                return f"{1.0 + (m.swr / 15) * 2 if m else 1.0:.6f}\n", False
            if what == "ALC":
                m = st.meters
                return f"{m.alc / 15 if m else 0:.6f}\n", False
            raise KeyError(what)
        return f"RPRT {ENIMPL}\n", False


def probe(host="127.0.0.1", port=4532, line="f"):
    """Tiny client, handy for testing: probe(line='\\\\dump_state')."""
    with socket.create_connection((host, port), timeout=3) as s:
        s.sendall((line + "\n").encode())
        time.sleep(0.3)
        return s.recv(65536).decode()
