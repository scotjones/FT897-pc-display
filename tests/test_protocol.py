import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ft897cat import protocol as P
from ft897cat import bands as B
from ft897cat.radio import Poller, Radio
from ft897cat.transport import SimulatedFT897


class ProtocolTests(unittest.TestCase):
    def test_read_commands_are_5_bytes(self):
        self.assertEqual(P.cmd_read_freq_mode(), bytes([0, 0, 0, 0, 0x03]))
        self.assertEqual(P.cmd_read_rx_status(), bytes([0, 0, 0, 0, 0xE7]))
        self.assertEqual(P.cmd_read_tx_status(), bytes([0, 0, 0, 0, 0xF7]))

    def test_freq_bcd_round_trip(self):
        # Manual example style: 01 42 34 56 = 14.234.56 MHz
        self.assertEqual(P.bcd_to_freq(bytes([0x01, 0x42, 0x34, 0x56])), 14_234_560)
        self.assertEqual(P.freq_to_bcd(14_234_560), [0x01, 0x42, 0x34, 0x56])
        self.assertEqual(P.freq_to_bcd(432_100_000), [0x43, 0x21, 0x00, 0x00])
        self.assertEqual(P.cmd_set_freq(7_074_000), bytes([0x00, 0x70, 0x74, 0x00, 0x01]))

    def test_decode_freq_mode(self):
        fm = P.decode_freq_mode(bytes([0x14, 0x52, 0x50, 0x00, 0x88]))
        self.assertEqual(fm.freq_hz, 145_250_000)
        self.assertEqual(fm.mode, "FM")
        self.assertTrue(fm.narrow)
        self.assertEqual(P.format_freq(fm.freq_hz), "145.250.00")

    def test_rx_status(self):
        rx = P.decode_rx_status(0x09)
        self.assertEqual(rx.s_text, "S9")
        self.assertTrue(rx.squelch_open)
        rx = P.decode_rx_status(0x80 | 0x0B)
        self.assertEqual(rx.s_text, "S9+20")
        self.assertFalse(rx.squelch_open)

    def test_tx_status(self):
        self.assertFalse(P.decode_tx_status(0xFF).transmitting)
        tx = P.decode_tx_status(0x6A)
        self.assertTrue(tx.transmitting)
        self.assertEqual(tx.po_raw, 10)
        self.assertTrue(tx.high_swr)

    def test_tx_meters(self):
        self.assertIsNone(P.decode_tx_meters(b"\x00"))
        m = P.decode_tx_meters(bytes([0xA3, 0x27]))
        self.assertEqual((m.power, m.alc, m.swr, m.mod), (10, 3, 2, 7))

    def test_bad_bcd_rejected(self):
        with self.assertRaises(ValueError):
            P.bcd_to_freq(bytes([0xFF, 0, 0, 0]))


class SimulatorTests(unittest.TestCase):
    def test_poll_and_control(self):
        r = Radio(SimulatedFT897())
        s = r.poll()
        self.assertTrue(s.connected)
        self.assertEqual(s.freq_mode.mode, "USB")
        r.set_frequency(7_074_000)
        r.set_mode("LSB")
        fm = r.read_freq_mode()
        self.assertIn(fm.freq_hz, range(7_073_990, 7_074_100))
        self.assertEqual(fm.mode, "LSB")

    def test_simulator_transmits_eventually(self):
        sim = SimulatedFT897()
        sim._next_tx = time.monotonic()
        s = Radio(sim).poll()
        self.assertTrue(s.tx.transmitting)
        self.assertIsNotNone(s.meters)


class BandTests(unittest.TestCase):
    def test_band_lookup_and_step(self):
        self.assertEqual(B.BANDS[B.band_index(7_134_940)][0], "40m")
        self.assertIsNone(B.band_index(9_000_000))
        i40 = B.band_index(7_100_000)
        self.assertEqual(B.BANDS[B.step_band(7_100_000, +1)][0], "30m")
        self.assertEqual(B.BANDS[B.step_band(7_100_000, -1)][0], "60m")
        self.assertEqual(B.BANDS[B.step_band(435_000_000, +1)][0], "160m")  # wraps
        self.assertEqual(B.BANDS[B.step_band(9_000_000, +1)][0], "30m")      # out of band
        self.assertEqual(B.BANDS[B.step_band(9_000_000, -1)][0], "40m")
        self.assertIsNotNone(i40)

    def test_tunable(self):
        self.assertTrue(B.is_tunable(145_500_000))
        self.assertFalse(B.is_tunable(300_000_000))


class SafetyTests(unittest.TestCase):
    def test_only_freq_and_mode_writes_allowed(self):
        r = Radio(SimulatedFT897())
        for op in (P.OP_PTT_ON, P.OP_LOCK_ON, 0x0F, 0x8F, 0xBC):
            with self.assertRaises(PermissionError):
                r._send(P.cmd(op))

    def test_out_of_range_refused(self):
        r = Radio(SimulatedFT897())
        with self.assertRaises(ValueError):
            r.set_frequency(300_000_000)

    def test_poller_sends_latest_request_only(self):
        sim = SimulatedFT897()
        sent = []
        orig = sim.write
        sim.write = lambda d: (sent.append(d), orig(d))
        p = Poller(Radio(sim), lambda s: None)
        for f in (7_100_000, 7_100_010, 7_100_020):
            p.request("freq", f)
        p.request("mode", "LSB")
        p._send_pending()
        writes = [d for d in sent if d[4] in (P.OP_SET_FREQ, P.OP_SET_MODE)]
        self.assertEqual(writes, [P.cmd_set_mode("LSB"), P.cmd_set_freq(7_100_020)])


if __name__ == "__main__":
    unittest.main()
