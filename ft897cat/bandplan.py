"""
UK band plan (simplified from the IARU Region 1 / RSGB band plans) and UK
licence limits (Ofcom, after the 2024 licence changes).

Simplified means: the main segments and the well-known centres of activity
only. The RSGB band plan is the real reference (rsgb.org > Operating > Band
plans), and Ofcom's OFW611 is the legal one for licence limits.

Pure data + lookups, no I/O, so this ports to an Arduino as tables.
"""

# Segment kinds -> (short label, colour)
KINDS = {
    "cw": ("CW only", "#4da3ff"),
    "narrow": ("Narrow / digital", "#c58cff"),
    "digi": ("Digital (auto)", "#9a6cff"),
    "all": ("All modes", "#3ddc84"),
    "ssb": ("All modes, SSB", "#3ddc84"),
    "beacon": ("Beacons, listen only", "#ff4d4d"),
    "sat": ("Satellites", "#ffb000"),
    "fm": ("FM simplex", "#2ec4b6"),
    "rpt_in": ("Repeater inputs", "#ff8c42"),
    "rpt_out": ("Repeater outputs", "#ff8c42"),
    "dv": ("Digital voice / packet", "#9a6cff"),
}

# kHz ranges per band
SEGMENTS = {
    "160m": [(1810, 1838, "cw"), (1838, 1843, "narrow"), (1843, 2000, "ssb")],
    "80m": [(3500, 3570, "cw"), (3570, 3600, "narrow"), (3600, 3800, "ssb")],
    "60m": [(5258.5, 5264, "all"), (5276, 5284, "all"), (5288.5, 5292, "beacon"),
            (5298, 5307, "all"), (5313, 5323, "all"), (5333, 5338, "all"),
            (5354, 5358, "all"), (5362, 5374.5, "all"), (5378, 5382, "all"),
            (5395, 5401.5, "all"), (5403.5, 5406.5, "all")],
    "40m": [(7000, 7040, "cw"), (7040, 7050, "narrow"), (7050, 7060, "digi"),
            (7060, 7200, "ssb")],
    "30m": [(10100, 10130, "cw"), (10130, 10150, "narrow")],
    "20m": [(14000, 14070, "cw"), (14070, 14099, "narrow"), (14099, 14101, "beacon"),
            (14101, 14112, "digi"), (14112, 14350, "ssb")],
    "17m": [(18068, 18095, "cw"), (18095, 18109, "narrow"), (18109, 18111, "beacon"),
            (18111, 18120, "digi"), (18120, 18168, "ssb")],
    "15m": [(21000, 21070, "cw"), (21070, 21110, "narrow"), (21110, 21149, "digi"),
            (21149, 21151, "beacon"), (21151, 21450, "ssb")],
    "12m": [(24890, 24915, "cw"), (24915, 24929, "narrow"), (24929, 24931, "beacon"),
            (24931, 24940, "digi"), (24940, 24990, "ssb")],
    "10m": [(28000, 28070, "cw"), (28070, 28190, "narrow"), (28190, 28225, "beacon"),
            (28225, 29100, "ssb"), (29100, 29200, "fm"), (29200, 29300, "digi"),
            (29300, 29510, "sat"), (29520, 29590, "rpt_in"), (29590, 29610, "fm"),
            (29610, 29700, "rpt_out")],
    "6m": [(50000, 50100, "cw"), (50100, 50500, "narrow"), (50500, 51410, "all"),
           (51410, 51590, "fm"), (51590, 52000, "all")],
    "2m": [(144000, 144025, "sat"), (144025, 144150, "cw"), (144150, 144400, "ssb"),
           (144400, 144490, "beacon"), (144490, 144794, "all"), (144794, 144990, "dv"),
           (144990, 145194, "rpt_in"), (145194, 145594, "fm"), (145594, 145794, "rpt_out"),
           (145794, 146000, "sat")],
    "70cm": [(430000, 432000, "all"), (432000, 432150, "cw"), (432150, 432400, "ssb"),
             (432400, 432490, "beacon"), (432490, 433000, "all"), (433000, 433400, "rpt_out"),
             (433400, 433600, "fm"), (433600, 435000, "all"), (435000, 438000, "sat"),
             (438000, 440000, "dv")],
}

# Centres of activity, kHz
SPOTS = [
    (1836, "WSPR"), (1840, "FT8"),
    (3560, "CW QRP"), (3573, "FT8"), (3690, "SSB QRP"), (3760, "Emergency"),
    (5357, "FT8"),
    (7030, "CW QRP"), (7074, "FT8"), (7090, "SSB QRP"), (7110, "Emergency"),
    (7165, "SSTV"),
    (10116, "CW QRP"), (10136, "FT8"),
    (14060, "CW QRP"), (14074, "FT8"), (14080, "FT4"), (14230, "SSTV"),
    (14285, "SSB QRP"), (14300, "Emergency"),
    (18086, "CW QRP"), (18100, "FT8"), (18130, "SSB QRP"), (18160, "Emergency"),
    (21060, "CW QRP"), (21074, "FT8"), (21285, "SSB QRP"), (21340, "SSTV"),
    (21360, "Emergency"),
    (24906, "CW QRP"), (24915, "FT8"), (24950, "SSB QRP"),
    (28060, "CW QRP"), (28074, "FT8"), (28360, "SSB QRP"), (28680, "SSTV"),
    (29600, "FM calling"),
    (50090, "CW calling"), (50150, "SSB calling"), (50313, "FT8"), (51510, "FM calling"),
    (144050, "CW calling"), (144174, "FT8"), (144300, "SSB calling"),
    (144800, "APRS"), (145500, "FM calling"),
    (432050, "CW calling"), (432174, "FT8"), (432200, "SSB calling"),
    (433500, "FM calling"),
]

# UK licence limits: (low_hz, high_hz, Foundation W, Intermediate W, Full W)
# None = not permitted for that class.
LICENCE = [
    (1_810_000, 1_850_000, 25, 100, 1000),
    (1_850_000, 2_000_000, 25, 32, 32),
    (3_500_000, 3_800_000, 25, 100, 1000),
    (5_258_500, 5_264_000, None, None, 100), (5_276_000, 5_284_000, None, None, 100),
    (5_288_500, 5_292_000, None, None, 100), (5_298_000, 5_307_000, None, None, 100),
    (5_313_000, 5_323_000, None, None, 100), (5_333_000, 5_338_000, None, None, 100),
    (5_354_000, 5_358_000, None, None, 100), (5_362_000, 5_374_500, None, None, 100),
    (5_378_000, 5_382_000, None, None, 100), (5_395_000, 5_401_500, None, None, 100),
    (5_403_500, 5_406_500, None, None, 100),
    (7_000_000, 7_200_000, 25, 100, 1000),
    (10_100_000, 10_150_000, 25, 100, 400),
    (14_000_000, 14_350_000, 25, 100, 1000),
    (18_068_000, 18_168_000, 25, 100, 1000),
    (21_000_000, 21_450_000, 25, 100, 1000),
    (24_890_000, 24_990_000, 25, 100, 1000),
    (28_000_000, 29_700_000, 25, 100, 1000),
    (50_000_000, 51_000_000, 25, 100, 1000),
    (51_000_000, 52_000_000, 25, 100, 100),
    (144_000_000, 146_000_000, 25, 100, 1000),
    (430_000_000, 432_000_000, 25, 40, 40),
    (432_000_000, 440_000_000, 25, 100, 400),
]
CLASSES = ("Foundation", "Intermediate", "Full")

# What the FT-897 itself can put out, by band (watts)
RIG_MAX_W = [(0, 60_000_000, 100), (60_000_000, 200_000_000, 50),
             (200_000_000, 500_000_000, 20)]


def rig_max_watts(freq_hz: int) -> int:
    for lo, hi, w in RIG_MAX_W:
        if lo <= freq_hz < hi:
            return w
    return 100


def segment_at(band: str, freq_hz: int):
    """(lo_khz, hi_khz, kind) for the segment containing freq_hz, or None."""
    khz = freq_hz / 1000
    for seg in SEGMENTS.get(band, []):
        if seg[0] <= khz <= seg[1]:
            return seg
    return None


def nearby_spot(freq_hz: int, within_khz: float = 3):
    khz = freq_hz / 1000
    best = None
    for f, label in SPOTS:
        d = abs(f - khz)
        if d <= within_khz and (best is None or d < best[0]):
            best = (d, f, label)
    return (best[1], best[2]) if best else None


def licence_limit(freq_hz: int, licence_class: str):
    """Max power in watts for this class here, or None if not permitted."""
    idx = 2 + CLASSES.index(licence_class)
    for row in LICENCE:
        if row[0] <= freq_hz <= row[1]:
            return row[idx]
    return None
