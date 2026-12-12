"""
FT-897 / FT-897D CAT protocol: pure encode/decode, no I/O.

This module deliberately has no serial, threading or GUI code in it, so it can
be unit tested on its own and ported line-for-line to an Arduino (C/C++).
See PROTOCOL.md for the same information as a byte-level reference.

Wire format
-----------
* Serial: 8 data bits, no parity, 2 stop bits (8N2). Baud 4800/9600/38400,
  chosen on the radio (menu "CAT RATE").
* Every command is exactly 5 bytes: P1 P2 P3 P4 OPCODE.
  Unused parameter bytes are 0x00.
* Read commands answer with a fixed number of bytes (see READ_* below).
  Set commands answer with a single ack byte (usually 0x00) which can be
  read and discarded.

Sources (cross-checked, because Yaesu's own docs are terse):
* FT-897 Operating Manual, "CAT Operation" section.
* Hamlib rigs/yaesu/ft897.c (widely used, field tested).
* KA7OEI's FT-817 CAT notes (the 817/857/897 share this protocol family).
Where they disagree it is noted next to the decoder.
"""

from dataclasses import dataclass, field
from typing import Optional

CMD_LEN = 5

# ---------------------------------------------------------------------------
# Opcodes (5th byte of the command)
# ---------------------------------------------------------------------------
OP_LOCK_ON = 0x00
OP_SET_FREQ = 0x01
OP_SPLIT_ON = 0x02
OP_READ_FREQ_MODE = 0x03
OP_CLAR_ON = 0x05
OP_SET_MODE = 0x07
OP_PTT_ON = 0x08
OP_RPT_SHIFT = 0x09
OP_LOCK_OFF = 0x80
OP_TOGGLE_VFO = 0x81
OP_SPLIT_OFF = 0x82
OP_CLAR_OFF = 0x85
OP_PTT_OFF = 0x88
OP_READ_RX_STATUS = 0xE7
OP_READ_TX_STATUS = 0xF7
OP_READ_TX_METERS = 0xBD   # undocumented by Yaesu, used by Hamlib
OP_READ_EEPROM = 0xBB      # undocumented, read-only, used by Hamlib
OP_SET_CLAR_FREQ = 0xF5
OP_SET_RPT_OFFSET = 0xF9
OP_SET_TONE_MODE = 0x0A    # CTCSS/DCS on/off (P1 selects which)
OP_SET_CTCSS_TONE = 0x0B

# EEPROM addresses (from Hamlib's FT-857/897 drivers). Reads only.
EEPROM_VFO = 0x0068        # bit 0: 0 = VFO A, 1 = VFO B
EEPROM_SPLIT = 0x008D      # bit 7: 1 = split on
EEPROM_DIG_MODE = 0x0078   # bits 7-5: DIG sub-mode

DIG_SUBMODES = ["RTTY-L", "RTTY-U", "PSK31-L", "PSK31-U", "USER-L", "USER-U"]

# Repeater shift (P1 of opcode 0x09)
RPT_SHIFT = {"-": 0x09, "+": 0x49, "simplex": 0x89}
# Tone mode (P1 of opcode 0x0A)
TONE_MODE = {"ctcss_enc": 0x4A, "ctcss": 0x2A, "off": 0x8A}

# Standard CTCSS tones the FT-897 supports (Hz)
CTCSS_TONES = [67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8,
               97.4, 100.0, 103.5, 107.2, 110.9, 114.8, 118.8, 123.0, 127.3,
               131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2, 165.5,
               167.9, 171.3, 173.8, 177.3, 179.9, 183.5, 186.2, 189.9, 192.8,
               196.6, 199.5, 203.5, 206.5, 210.7, 218.1, 225.7, 229.1, 233.6,
               241.8, 250.3, 254.1]

# Expected reply lengths for read commands
REPLY_LEN = {
    OP_READ_FREQ_MODE: 5,
    OP_READ_RX_STATUS: 1,
    OP_READ_TX_STATUS: 1,
    OP_READ_TX_METERS: 2,   # 2 bytes in TX; in RX the radio sends 1 byte
}

# Mode byte values (byte 5 of the 0x03 reply, and P1 of the 0x07 set command)
MODE_CODES = {
    0x00: "LSB",
    0x01: "USB",
    0x02: "CW",
    0x03: "CWR",
    0x04: "AM",
    0x06: "WFM",
    0x08: "FM",
    0x0A: "DIG",
    0x0C: "PKT",
}
MODE_NARROW_BIT = 0x80     # e.g. 0x88 = FM-N, 0x82 = CW with narrow filter
MODE_BY_NAME = {name: code for code, name in MODE_CODES.items()}
MODE_BY_NAME["FMN"] = 0x88  # settable as its own mode


# ---------------------------------------------------------------------------
# Decoded state
# ---------------------------------------------------------------------------
@dataclass
class FreqMode:
    freq_hz: int
    mode: str
    narrow: bool
    raw: bytes = b""


@dataclass
class RxStatus:
    s_raw: int             # 0..15 (0..9 = S0..S9, 10..15 = +10..+60 dB)
    squelch_open: bool     # True when a signal is opening the squelch
    tone_mismatch: bool    # CTCSS/DCS decode enabled but wrong / no tone
    off_centre: bool       # FM discriminator not centred (FM/PKT only)
    raw: int = 0

    @property
    def s_text(self) -> str:
        return s_meter_text(self.s_raw)


@dataclass
class TxStatus:
    transmitting: bool
    po_raw: int            # 0..15 power output bar segments
    high_swr: bool
    split: bool
    raw: int = 0xFF


@dataclass
class TxMeters:
    """Reply to 0xBD. Only meaningful while transmitting. All 0..15."""
    power: int
    alc: int
    swr: int
    mod: int
    raw: bytes = b""


@dataclass
class RadioState:
    """Everything the display needs, in one place."""
    connected: bool = False
    freq_mode: Optional[FreqMode] = None
    rx: Optional[RxStatus] = None
    tx: Optional[TxStatus] = None
    meters: Optional[TxMeters] = None
    error: Optional[str] = None
    vfo: Optional[str] = None          # "A" / "B" (EEPROM read, may be None)
    split: Optional[bool] = None       # from EEPROM in RX, F7 in TX
    dig_submode: Optional[str] = None  # e.g. "USER-U" when mode is DIG
    raw_log: dict = field(default_factory=dict)   # opcode -> last reply bytes


# ---------------------------------------------------------------------------
# Command builders
# ---------------------------------------------------------------------------
def cmd(opcode: int, p1: int = 0, p2: int = 0, p3: int = 0, p4: int = 0) -> bytes:
    return bytes((p1 & 0xFF, p2 & 0xFF, p3 & 0xFF, p4 & 0xFF, opcode & 0xFF))


def cmd_read_freq_mode() -> bytes:
    return cmd(OP_READ_FREQ_MODE)


def cmd_read_rx_status() -> bytes:
    return cmd(OP_READ_RX_STATUS)


def cmd_read_tx_status() -> bytes:
    return cmd(OP_READ_TX_STATUS)


def cmd_read_tx_meters() -> bytes:
    return cmd(OP_READ_TX_METERS)


def cmd_set_freq(freq_hz: int) -> bytes:
    """Set VFO frequency. Resolution is 10 Hz."""
    return bytes(freq_to_bcd(freq_hz)) + bytes((OP_SET_FREQ,))


def cmd_set_mode(mode: str) -> bytes:
    return cmd(OP_SET_MODE, MODE_BY_NAME[mode.upper()])


def cmd_toggle_vfo() -> bytes:
    return cmd(OP_TOGGLE_VFO)


def cmd_split(on: bool) -> bytes:
    return cmd(OP_SPLIT_ON if on else OP_SPLIT_OFF)


def cmd_clar(on: bool) -> bytes:
    return cmd(OP_CLAR_ON if on else OP_CLAR_OFF)


def cmd_set_clar_offset(offset_hz: int) -> bytes:
    """Clarifier offset, +/- 9.99 kHz in 10 Hz steps. P1 = 0x00 (+) or
    0xFF (-), P2 unused, P3-P4 = BCD of |offset| / 10. (Hamlib ft897.c)"""
    tens = min(999, abs(int(offset_hz)) // 10)
    s = f"{tens:04d}"
    return bytes((0xFF if offset_hz < 0 else 0x00, 0x00,
                  int(s[0]) << 4 | int(s[1]), int(s[2]) << 4 | int(s[3]),
                  OP_SET_CLAR_FREQ))


def cmd_set_rpt_shift(direction: str) -> bytes:
    return cmd(OP_RPT_SHIFT, RPT_SHIFT[direction])


def cmd_set_rpt_offset(offset_hz: int) -> bytes:
    """Repeater offset, same BCD format as frequency (10 Hz units)."""
    return bytes(freq_to_bcd(offset_hz)) + bytes((OP_SET_RPT_OFFSET,))


def cmd_set_ctcss_tone(tone_hz: float) -> bytes:
    """P1-P2 = TX tone, P3-P4 = RX tone, each 4 BCD digits of tenths of Hz.
    e.g. 77.0 Hz -> 07 70 07 70 0B."""
    s = f"{int(round(tone_hz * 10)):04d}"
    b = [int(s[0]) << 4 | int(s[1]), int(s[2]) << 4 | int(s[3])]
    return bytes(b + b + [OP_SET_CTCSS_TONE])


def cmd_set_tone_mode(mode: str) -> bytes:
    return cmd(OP_SET_TONE_MODE, TONE_MODE[mode])


def cmd_read_eeprom(addr: int) -> bytes:
    """Reads 2 bytes starting at the even address; reply byte addr % 2 is
    the one asked for."""
    return cmd(OP_READ_EEPROM, addr >> 8, addr & 0xFE)


# ---------------------------------------------------------------------------
# BCD helpers
# ---------------------------------------------------------------------------
def bcd_to_freq(b: bytes) -> int:
    """4 packed-BCD bytes, big endian, units of 10 Hz -> Hz.
    e.g. 01 42 34 56 -> 14,234,560 Hz."""
    digits = 0
    for byte in b[:4]:
        hi, lo = byte >> 4, byte & 0x0F
        if hi > 9 or lo > 9:
            raise ValueError(f"not BCD: {b[:4].hex(' ')}")
        digits = digits * 100 + hi * 10 + lo
    return digits * 10


def freq_to_bcd(freq_hz: int) -> list:
    tens = int(round(freq_hz / 10))
    if not 0 <= tens <= 99_999_999:
        raise ValueError("frequency out of range")
    s = f"{tens:08d}"
    return [int(s[i]) << 4 | int(s[i + 1]) for i in range(0, 8, 2)]


# ---------------------------------------------------------------------------
# Reply decoders
# ---------------------------------------------------------------------------
def decode_freq_mode(reply: bytes) -> FreqMode:
    if len(reply) != 5:
        raise ValueError(f"0x03 reply should be 5 bytes, got {len(reply)}")
    mode_byte = reply[4]
    base = mode_byte & 0x7F
    return FreqMode(
        freq_hz=bcd_to_freq(reply[:4]),
        mode=MODE_CODES.get(base, f"?{base:02X}"),
        narrow=bool(mode_byte & MODE_NARROW_BIT),
        raw=bytes(reply),
    )


def decode_rx_status(b: int) -> RxStatus:
    """0xE7 reply, valid only in receive.
    bit 7: 0 = squelch open (signal), 1 = squelched
    bit 6: 0 = tone matched / decode off, 1 = wrong or no tone
    bit 5: 0 = discriminator centred (or not FM), 1 = off centre
    bit 4: unused
    bits 3-0: S-meter 0..15
    """
    return RxStatus(
        s_raw=b & 0x0F,
        squelch_open=not (b & 0x80),
        tone_mismatch=bool(b & 0x40),
        off_centre=bool(b & 0x20),
        raw=b,
    )


def decode_tx_status(b: int) -> TxStatus:
    """0xF7 reply.
    In receive the radio answers 0xFF (Hamlib relies on this).
    bit 7: 0 = PTT keyed (transmitting), 1 = receive
    bit 6: 1 = high SWR warning
    bit 5: 1 = split on (Hamlib's FT-897 driver; KA7OEI's FT-817 notes
           say the opposite, Hamlib is the one in daily use on 897s)
    bits 3-0: power output meter 0..15
    Note: one source claims bits 5 and 7 are swapped. Hamlib's reading of
    bit 7 is used because it is in daily use by lots of FT-897 owners.
    """
    tx = not (b & 0x80)
    return TxStatus(
        transmitting=tx,
        po_raw=(b & 0x0F) if tx else 0,
        high_swr=bool(b & 0x40) if tx else False,
        split=bool(b & 0x20) if tx else False,
        raw=b,
    )


def decode_tx_meters(reply: bytes) -> Optional[TxMeters]:
    """0xBD reply (undocumented). Two bytes in TX, one byte in RX.
    Layout per Hamlib ft897.c:
      byte0: bits 7-4 power, bits 3-0 ALC
      byte1: bits 7-4 SWR,   bits 3-0 MOD
    (KA7OEI's FT-817 notes give a different layout; if the bars look
    shuffled on a real 897, swap them here.)
    """
    if len(reply) != 2:
        return None
    return TxMeters(
        power=reply[0] >> 4,
        alc=reply[0] & 0x0F,
        swr=reply[1] >> 4,
        mod=reply[1] & 0x0F,
        raw=bytes(reply),
    )


def s_meter_text(s_raw: int) -> str:
    if s_raw <= 9:
        return f"S{s_raw}"
    return f"S9+{(s_raw - 9) * 10}"


def format_freq(freq_hz: int) -> str:
    """14234560 -> '14.234.56' (MHz.kHz.10s-of-Hz, radio style)."""
    mhz, rem = divmod(freq_hz, 1_000_000)
    khz, hz = divmod(rem, 1000)
    return f"{mhz}.{khz:03d}.{hz // 10:02d}"
