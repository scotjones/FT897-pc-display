# FT-897 PC Display

A big, friendly display for a Yaesu FT-897 / FT-897D over CAT. It shows:

- **Frequency** in large amber digits, plus **mode** (with -N for narrow)
- **RX / TX** indicator and **BUSY** (squelch open)
- **S-meter** with peak hold (S1 to S9+60)
- While transmitting: **PO**, **ALC**, **SWR** and **MOD** bars, plus a HI SWR warning

There's a **demo mode** with a simulated radio, so you can try it without the rig. It even keys up now and then, unprompted, like some people on 2 m.

![Display with controls](docs/screenshot_control.png)

![Transmitting](docs/screenshot_tx.png)

## Windows setup (one time)

1. **Install Python 3** from <https://www.python.org/downloads/windows/>. On the first installer screen, tick **"Add python.exe to PATH"**. Tkinter, which the window uses, is included as standard.
2. **Install pyserial.** Double-click `install.bat`, or in a terminal in this folder run:
   ```
   py -m pip install -r requirements.txt
   ```
3. **Find the COM port.** Open Device Manager, then *Ports (COM & LPT)*. Your USB CAT lead shows up as something like "USB Serial Port (COM5)". The app lists ports for you anyway.
4. **Set up the radio** (press and hold F to get into the menu):
   - **Menu 019 CAT RATE**: pick 4800, 9600 or 38400. 9600 is a good default.
   - **Menu 020 CAT/LIN/TUN**: must be **CAT**.

## Running it

- **Demo, no radio:** double-click `run_demo.bat`, or run `py ft897_display.py --demo`
- **With the radio:** double-click `run.bat`. Pick the COM port and baud (matching menu 019), then click **Connect**.
- **Straight to a port:** `py ft897_display.py --port COM5 --baud 9600`

Your port and baud are saved to `settings.json`, so next time it's just Connect.

Tick **Raw bytes** to see the exact bytes the radio sends back. This is handy for checking things against the radio and for the Arduino version.

## Controlling the radio

Tick **Control** to unlock the controls. It always starts unticked, so the app is read-only until you ask.

- **◀ Band ▶** steps through 160m, 80m, 60m, 40m, 30m, 20m, 17m, 15m, 12m, 10m, 6m, 2m and 70cm, wrapping round at the ends. Each band remembers the frequency and mode you last used there. Until you've visited a band, it goes to a sensible default (UK band plan).
- **Mode buttons:** LSB, USB, CW, CWR, AM, FM, FM-N, DIG and PKT.
- **Click to tune:** hover over a digit of the frequency (it gets underlined). The mouse wheel steps that digit. A click on its top half steps it up, and on its bottom half steps it down.
- **Go to MHz:** type e.g. `7.074` or `145.5` and press Enter.

Safety: the only commands the app can send are *set frequency* and *set mode*. Anything else, including PTT, power, lock and EEPROM writes, is refused in `ft897cat/radio.py` before it reaches the port. The controls also grey out while the radio is transmitting, and frequencies outside the FT-897's range are refused.

`ft897_control_test.py` is a one-off check that writes work on your rig. It nudges the frequency by 1 kHz, flips the mode, then puts both back.

## Read-only probe

`py ft897_probe.py` hunts through your COM ports and baud rates until the radio answers, then prints ten live readings. It only ever sends the three status queries (`03`, `E7`, `F7`), so it can't change anything on the radio.

## Only one program can have the COM port at a time

If you also run logging or digimode software (WSJT-X, Log4OM, fldigi and so on), Windows lets only one of them open the port. Close the others while using this, or put a CAT-sharing tool in between. Proper sharing is a sensible next step.

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| "Couldn't open port" | Wrong COM number, or another program has the port |
| "No answer from radio" | Baud doesn't match menu 019, menu 020 isn't CAT, radio off, or a dodgy lead |
| Frequency shows but TX meters look shuffled | The 0xBD meter byte layout is undocumented. See PROTOCOL.md, it's a one-line swap |

## Layout of the code

```
ft897cat/protocol.py   Pure CAT encode/decode. No I/O. This is the bit to port to Arduino.
ft897cat/transport.py  Real serial port (8N2) and the simulated FT-897
ft897cat/radio.py      Polling loop and set_frequency / set_mode (the only writes allowed)
ft897cat/bands.py      Band plan and band stepping
ft897_display.py       The Tkinter window
PROTOCOL.md            Byte-level protocol reference
tests/                 py -m unittest discover -s tests
```

## Safety note

While **Control** is off, the app only sends read commands. With it on, it can also set frequency and mode, and nothing else. It never sends PTT, and it holds the serial RTS/DTR lines low, so it shouldn't key the rig.

## Licence

MIT, see [LICENSE](LICENSE).
