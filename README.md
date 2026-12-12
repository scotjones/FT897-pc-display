# FT-897 PC Display

A radio-style front panel for a Yaesu FT-897 / FT-897D, driven over CAT.

![Receiving](docs/screenshot_rx.png)

**What you get**

- A backlit **analogue meter** with a swinging needle: S-meter in receive, PO in transmit. The PO scale follows the band, 100 W on HF and 6m, 50 W on 2m and 20 W on 70cm.
- Big **frequency** readout, **mode** (including the DIG sub-mode, e.g. `DIG USER-U`), and status lamps for **RX/TX, BUSY, VFO A/B, SPLIT, CLAR and HI SWR**.
- **Bar meters** for S, PO, ALC, SWR and MOD, fading from green through amber to red at the top end.
- **UK band plan strip:** where you are in the band, what that segment's for ("CW only", "FT8 7.074"...), and what your **licence class** allows there.
- **Signal history:** a scrolling S-meter trace over the last 1, 5 or 15 minutes (click it to change). TX periods show as dark red.
- **UTC clock**, and a compact **Mini** meter that stays on top of other windows.
- **Rig server:** lets WSJT-X, loggers and the like share the radio with this app. See below.
- **Auto-log:** writes where you listened and when you transmitted, to CSV and ADIF in `logs/`.

With **Control** ticked:

- **Band buttons** for 160m to 70cm. Each one remembers the frequency and mode you last used there.
- **Mode buttons**, **click/wheel tuning** on any digit, and **Go to MHz**.
- **A/B** (swap VFOs), **SPLIT** and **CLAR** with an offset.
- **Favourites:** one-click frequencies. FM ones can carry a repeater shift, offset and CTCSS tone.
- **Sweep:** steps across a range, plots the S-meter, then puts the radio back. Click a peak to tune to it.

| Transmitting | Control ticked |
|---|---|
| ![Transmitting](docs/screenshot_tx.png) | ![Control ticked](docs/screenshot_control.png) |

There's a **demo mode** with a simulated radio, so you can try all of this without the rig. It even keys up now and then, unprompted, like some people on 2 m.

## Windows setup (one time)

1. **Install Python 3** from <https://www.python.org/downloads/windows/>. On the first installer screen, tick **"Add python.exe to PATH"**. Tkinter comes with it.
2. **Install the two libraries** (pyserial and Pillow): double-click `install.bat`, or run `py -m pip install -r requirements.txt`.
3. **Set up the radio** (hold F for the menu):
   - **Menu 019 CAT RATE**: 9600 is a good choice.
   - **Menu 020 CAT/LIN/TUN**: must be **CAT**.

## Running it

- **Demo, no radio:** `run_demo.bat`, or `py ft897_display.py --demo`. Add `--demo-no-tx` to stop the demo rig keying up while you try the controls.
- **With the radio:** `run.bat`, pick the COM port and baud, then **Connect**. The port, baud, licence class, band memories and so on are saved in `settings.json`.
- **Straight to a port:** `py ft897_display.py --port COM14 --baud 9600`

Set your **Licence** class (Foundation, Intermediate or Full) in the top bar. It defaults to Full.

## Sharing the radio with WSJT-X, loggers and so on

Only one program can open a COM port at a time. So this app opens it, and runs a small **rig server** (Hamlib's rigctld protocol) that other programs connect to instead. It's on by default; untick **Rig server** to turn it off.

In the other program, choose:

- **Rig:** `Hamlib NET rigctl`
- **Network server:** `127.0.0.1:4532`
- **WSJT-X:** set *Split Operation* to **Fake It** or **None**, and **PTT** to **VOX** (or a separate PTT lead). This app doesn't do PTT on purpose, so CAT PTT won't work.

The other programs can read frequency, mode, VFO, split and the meters, and set frequency, mode, VFO and split. The rig server only listens on this PC (127.0.0.1).

## Favourites

The **Favourites** window has some starters (FT8 frequencies, 2m and 70cm calling channels). **Add current** saves where you are. For a repeater, set the shift (UK 2m: **-600 kHz**; UK 70cm: usually **+1.6 MHz** or **-7.6 MHz**) and the CTCSS tone, and recalling it sets all of that on the radio. They're stored in `favourites.json`.

## Auto-log

Tick **Auto-log** and the app writes to `logs/activity-YYYY-MM-DD.csv` and `.adi` (UTC dates):

- a **Listening** entry once you've stayed on a frequency for 10 seconds, with the peak S-meter reading
- a **TX** entry when a transmission ends, with how long it lasted

The radio doesn't know who you worked, so there are no callsigns. Treat it as a record of activity, not a QSO log.

## Safety

- **Control** always starts unticked. Until you tick it, the display only reads.
- The only writes the app can make are frequency, mode, VFO A/B, split, clarifier, repeater shift/offset and CTCSS. **PTT, power on/off, lock and EEPROM writes are refused** in `ft897cat/radio.py`, whatever asks for them, including the rig server.
- The controls grey out while the radio is transmitting, and the sweep stops if it keys up.
- There's no CAT command for **RF power** on the FT-897, so that can't be set from here.
- RTS and DTR are held low, so the lead itself shouldn't key the rig.

## Checks and tools

- `py ft897_probe.py` finds the radio's port and baud and prints live readings. Add `--features` to also check the VFO, split and DIG sub-mode reads and the rig server. It's read-only.
- `py ft897_control_test.py --port COM14` nudges the frequency and mode, then puts them back.
- `py -m unittest discover -s tests` runs the unit tests (no radio needed).

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| "Couldn't open port" | Wrong COM number, or another program has the port. Point that program at the rig server instead. |
| "No answer from radio" | Baud doesn't match menu 019, menu 020 isn't CAT, the radio's off, or a dodgy lead |
| "Rig server couldn't use port 4532" | Something else (perhaps a real rigctld) is already on it. Add `"rig_server_port": 4533` to `settings.json`. |
| `No module named PIL` | Run `install.bat` again |
| TX meters look shuffled | The 0xBD meter layout is undocumented. See PROTOCOL.md, it's a one-line swap. |

## Layout of the code

```
ft897cat/            Radio library, no GUI. Portable to an Arduino.
  protocol.py        CAT encode/decode (pure)
  bands.py           Band buttons and band stepping
  bandplan.py        UK band plan segments, centres of activity, licence limits
  radio.py           Polling loop, write whitelist, Poller thread
  rigctld.py         Hamlib-compatible rig server
  logbook.py         CSV / ADIF activity log
  transport.py       Serial port (8N2) and the simulated FT-897
ft897gui/            Tkinter + Pillow widgets: analogue meter, bars, panels, windows
ft897_display.py     The main window
PROTOCOL.md          Byte-level protocol reference
```

The band plan is simplified from the IARU Region 1 / RSGB plans, and the licence limits are from Ofcom's post-2024 conditions. Check the [RSGB band plans](https://rsgb.org/main/operating/band-plans/) and Ofcom's OFW611 for the real thing.

## Licence

MIT, see [LICENSE](LICENSE).
