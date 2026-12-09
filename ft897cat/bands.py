"""
FT-897 amateur bands (UK allocations) and band stepping. Pure data + logic,
no I/O, so it ports to an Arduino as a simple table.

Each band: (name, low_hz, high_hz, default_freq_hz, default_mode)
Defaults are only used the first time you visit a band; after that the app
remembers where you left it.
"""

BANDS = [
    ("160m", 1_810_000, 2_000_000, 1_840_000, "LSB"),
    ("80m", 3_500_000, 3_800_000, 3_650_000, "LSB"),
    ("60m", 5_258_500, 5_406_500, 5_366_500, "USB"),
    ("40m", 7_000_000, 7_200_000, 7_100_000, "LSB"),
    ("30m", 10_100_000, 10_150_000, 10_116_000, "CW"),
    ("20m", 14_000_000, 14_350_000, 14_200_000, "USB"),
    ("17m", 18_068_000, 18_168_000, 18_130_000, "USB"),
    ("15m", 21_000_000, 21_450_000, 21_200_000, "USB"),
    ("12m", 24_890_000, 24_990_000, 24_940_000, "USB"),
    ("10m", 28_000_000, 29_700_000, 28_500_000, "USB"),
    ("6m", 50_000_000, 52_000_000, 50_150_000, "USB"),
    ("2m", 144_000_000, 146_000_000, 145_500_000, "FM"),
    ("70cm", 430_000_000, 440_000_000, 433_500_000, "FM"),
]

# What the FT-897 can tune at all (receive ranges, roughly per the manual).
# Writes outside these are refused before they reach the radio.
TUNABLE = [
    (100_000, 56_000_000),
    (76_000_000, 108_000_000),
    (118_000_000, 164_000_000),
    (420_000_000, 470_000_000),
]


def is_tunable(freq_hz: int) -> bool:
    return any(lo <= freq_hz <= hi for lo, hi in TUNABLE)


def band_index(freq_hz: int):
    """Index of the band containing freq_hz, or None."""
    for i, (_, lo, hi, _, _) in enumerate(BANDS):
        if lo <= freq_hz <= hi:
            return i
    return None


def step_band(freq_hz: int, direction: int) -> int:
    """Index of the next band up (+1) or down (-1), wrapping round.
    Works out of band too: picks the next band edge in that direction."""
    i = band_index(freq_hz)
    n = len(BANDS)
    if i is not None:
        return (i + direction) % n
    if direction > 0:
        for j, b in enumerate(BANDS):
            if b[1] > freq_hz:
                return j
        return 0
    for j in range(n - 1, -1, -1):
        if BANDS[j][2] < freq_hz:
            return j
    return n - 1
