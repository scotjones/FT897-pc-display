# FT-897 CAT protocol cheat sheet

The reference for `ft897cat/protocol.py`, and the thing to have open when porting to an Arduino.

Sources, cross-checked: the FT-897 Operating Manual (CAT Operation section), Hamlib's `rigs/yaesu/ft897.c`, and KA7OEI's FT-817 CAT notes (the 817, 857 and 897 share this protocol). Where they disagree, it says so below.

## Radio set-up

| Menu | Setting |
|------|---------|
| 019 CAT RATE | 4800 / 9600 / 38400. Must match the app. |
| 020 CAT/LIN/TUN | **CAT**. If it's on LINEAR or TUNER, the radio won't answer. |

Serial format: **8 data bits, no parity, 2 stop bits (8N2)**. No flow control.

## Command format

Every command is exactly **5 bytes**: `P1 P2 P3 P4 OPCODE`. Unused parameters are `00`.
Allow about 60 ms per command. Hamlib uses a 200 ms read timeout.

## Read commands (the ones the display uses)

| Send | Reply | Meaning |
|------|-------|---------|
| `00 00 00 00 03` | 5 bytes | Frequency + mode |
| `00 00 00 00 E7` | 1 byte | RX status (valid in receive only) |
| `00 00 00 00 F7` | 1 byte | TX status (`FF` in receive) |
| `00 00 00 00 BD` | 2 bytes in TX, 1 byte in RX | TX meters (undocumented) |

### 0x03 frequency and mode
Bytes 1 to 4 hold the frequency as packed BCD, big-endian, in units of 10 Hz.
`01 42 34 56` = 14,234,560 Hz = 14.234.56 MHz.

Byte 5 is the mode. Bit 7 means the narrow filter is on, so `0x88` is FM-N and `0x82` is CW-N.

| Code | Mode | Code | Mode |
|------|------|------|------|
| 00 | LSB | 06 | WFM |
| 01 | USB | 08 | FM |
| 02 | CW | 0A | DIG |
| 03 | CWR | 0C | PKT |
| 04 | AM | | |

DIG sub-mode (RTTY / PSK / USER, L/U) isn't in this reply. It's read from EEPROM, see below.

### 0xE7 RX status (1 byte)
| Bit | Meaning |
|-----|---------|
| 7 | 0 = squelch open (signal present), 1 = squelched |
| 6 | 0 = tone matched or decoder off, 1 = wrong or no CTCSS/DCS tone |
| 5 | 0 = discriminator centred (FM only), 1 = off frequency |
| 4 | unused |
| 3-0 | S-meter: 0 to 9 = S0 to S9, then 10 to 15 = S9+10 to S9+60 |

### 0xF7 TX status (1 byte)
Returns `FF` in receive.

| Bit | Meaning |
|-----|---------|
| 7 | 0 = transmitting, 1 = receive *(Hamlib; one FT-817 source says swapped with bit 5)* |
| 6 | 1 = high SWR |
| 5 | 1 = split on *(Hamlib's FT-897 driver; KA7OEI's FT-817 notes say the opposite)* |
| 3-0 | Power output meter, 0 to 15 |

### 0xBD TX meters (undocumented)
In TX it returns 2 bytes. Layout per Hamlib's FT-897 driver:
- byte 0: bits 7 to 4 = **PWR**, bits 3 to 0 = **ALC**
- byte 1: bits 7 to 4 = **SWR**, bits 3 to 0 = **MOD**

KA7OEI's FT-817 notes give a different layout (PWR/SWR, then MOD/ALC). If the bars look shuffled on a real radio, swap them in `decode_tx_meters()`. The app's "Raw bytes" box is there for exactly this sort of detective work.

## EEPROM reads (0xBB, undocumented, read-only)

`HI LO 00 00 BB` returns 2 bytes starting at the even address `HI LO&FE`. The byte you want is `reply[addr % 2]`. Addresses from Hamlib's FT-857/897 drivers:

| Address | Bits | Meaning |
|---------|------|---------|
| `0x0068` | bit 0 | 0 = VFO A, 1 = VFO B |
| `0x008D` | bit 7 | 1 = split on |
| `0x0078` | bits 7 to 5 | DIG sub-mode: 0 RTTY-L, 1 RTTY-U, 2 PSK31-L, 3 PSK31-U, 4 USER-L, 5 USER-U |

The app reads these about once a second in receive. It **never** writes EEPROM (`0xBC`).

## Set commands

Each returns a single ack byte (usually `00`). The app's whitelist is the first block; the second block is listed for reference and is refused by the app.

| Send | Meaning |
|------|---------|
| `F1 F2 F3 F4 01` | Set frequency (BCD, same format as 0x03) |
| `MM 00 00 00 07` | Set mode (MM from the table above, `88` = FM-N) |
| `00 00 00 00 81` | Toggle VFO A/B |
| `00 00 00 00 02` / `82` | Split on / off |
| `00 00 00 00 05` / `85` | Clarifier on / off |
| `SS 00 D1 D2 F5` | Clarifier offset: SS = `00` (+) or `FF` (-), D1 D2 = BCD of offset/10 Hz. -1230 Hz = `FF 00 01 23 F5` |
| `09` / `49` / `89` `00 00 00 09` | Repeater shift minus / plus / simplex |
| `F1 F2 F3 F4 F9` | Repeater offset, BCD in 10 Hz units. 600 kHz = `00 06 00 00 F9` |
| `T1 T2 T1 T2 0B` | CTCSS tone, BCD tenths of Hz, TX then RX. 77.0 Hz = `07 70 07 70 0B` |
| `4A` / `2A` / `8A` `00 00 00 0A` | CTCSS encoder on / encode+decode on / tones off |
| | |
| `00 00 00 00 08` / `88` | PTT on / off *(refused)* |
| `00 00 00 00 00` / `80` | Lock on / off *(refused)* |
| `00 00 00 00 0F` / `8F` | Power on / off *(refused)* |
| `.. .. .. .. BC` | EEPROM write *(refused, and best avoided)* |

There's no CAT command for RF power, so the app can't set it.

## Polling loop (what the PC app does, and what an Arduino should do)

```
loop:
  send F7, read 1 byte
  if bit7 == 0 (TX):   send BD, read 2 bytes   -> PWR / ALC / SWR / MOD
  else (RX):           send E7, read 1 byte    -> S-meter, squelch
  send 03, read 5 bytes                        -> frequency, mode
  wait ~100-150 ms
```

On an Arduino, run the radio from a hardware UART at TTL level. The FT-897's CAT jack is TTL, so a MAX232 isn't needed. Use `Serial1.begin(9600, SERIAL_8N2)` or similar. Each decoder in `protocol.py` is a handful of bit masks and ports to C almost line for line.
