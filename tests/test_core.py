"""
Tests der plattformunabhängigen Kernlogik (laufen auch ohne Windows/Soundkarte).

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audio_recorder import (  # noqa: E402
    LoopbackDevice,
    RecorderListener,
    SessionSettings,
    SessionState,
    SplitReason,
    StopReason,
    TrackSegmenter,
    downmix_to_stereo,
    find_quietest_cut,
    pick_virtual_device,
)
from hoerbert_utils import (  # noqa: E402
    TrackMeta,
    looks_like_ad,
    build_track_filename,
    next_free_track_number,
    sanitize_filename_part,
)
from mp3_exporter import ExportJob, Mp3Exporter, find_ffmpeg, parse_loudnorm_json  # noqa: E402

RATE = 48000
BLOCK = 480  # 10 ms – wie WASAPI


def tone(seconds: float, amp: float = 0.3, freq: float = 440.0) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    mono = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return np.stack([mono, mono], axis=1)


def silence(seconds: float) -> np.ndarray:
    return np.zeros((int(seconds * RATE), 2), dtype=np.float32)


class Collector(RecorderListener):
    def __init__(self):
        self.finished = []
        self.discarded = []
        self.ended = []
        self.errors = []
        self.states = []

    def on_status(self, status):
        if not self.states or self.states[-1] != status.state:
            self.states.append(status.state)

    def on_track_finished(self, track):
        self.finished.append(track)

    def on_track_discarded(self, no, secs, reason):
        self.discarded.append((no, secs, reason))

    def on_session_ended(self, reason):
        self.ended.append(reason)

    def on_error(self, message):
        self.errors.append(message)


def feed(seg: TrackSegmenter, audio: np.ndarray) -> None:
    for i in range(0, len(audio), BLOCK):
        seg.feed(audio[i:i + BLOCK])


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


class SegmenterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.events = Collector()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, **kw) -> TrackSegmenter:
        return TrackSegmenter(SessionSettings(**kw), RATE, self.tmp, 1, self.events)

    def test_silence_split_discard_and_autostop(self):
        seg = self.make()
        feed(seg, silence(3.0))         # Warte-Modus: kein Auto-Stopp vor erstem Track
        self.assertEqual(seg.state, SessionState.WAITING_FIRST)
        feed(seg, tone(5.0))            # Track 1
        feed(seg, silence(2.0))         # -> Split
        feed(seg, tone(1.0))            # Klick -> verworfen
        feed(seg, silence(2.0))
        feed(seg, tone(4.0))            # Track 2
        feed(seg, silence(16.0))        # -> Split + Auto-Stopp

        self.assertEqual([t.track_no for t in self.events.finished], [1, 2])
        self.assertEqual(len(self.events.discarded), 1)
        self.assertEqual(self.events.ended, [StopReason.AUTOSTOP])
        self.assertTrue(seg.finished)
        # Länge = Inhalt + Vorlauf (<=0,5 s) + Ausklang (0,5 s), keine langen Stille-Enden
        d1 = wav_seconds(self.events.finished[0].wav_path)
        d2 = wav_seconds(self.events.finished[1].wav_path)
        self.assertAlmostEqual(d1, 5.0 + 0.5 + 0.5, delta=0.05)
        self.assertAlmostEqual(d2, 4.0 + 0.5 + 0.5, delta=0.05)
        self.assertEqual(self.events.finished[0].reason, SplitReason.SILENCE)

    def test_pause_inside_track_is_kept(self):
        seg = self.make()
        feed(seg, tone(3.0))
        feed(seg, silence(1.0))         # kürzer als Pausenlänge -> bleibt im Track
        feed(seg, tone(3.0))
        seg.stop()
        self.assertEqual(len(self.events.finished), 1)
        self.assertAlmostEqual(self.events.finished[0].duration_s, 7.0, delta=0.05)
        self.assertEqual(self.events.ended, [StopReason.USER])

    def test_smtc_split_cuts_at_gap_despite_delay(self):
        seg = self.make(use_silence_split=False)
        a = TrackMeta("Song A", "Band", "Album")
        b = TrackMeta("Song B", "Band", "Album")
        seg.split(a, SplitReason.SMTC)  # vor dem ersten Audio: nur Metadaten
        feed(seg, tone(10.0, freq=440))
        feed(seg, silence(0.3))         # kurze Lücke zwischen den Songs
        feed(seg, tone(1.5, freq=660))  # Song B läuft schon 1,5 s ...
        seg.split(b, SplitReason.SMTC)  # ... bevor das SMTC-Ereignis eintrifft
        feed(seg, tone(6.0, freq=660))
        seg.stop()

        tracks = self.events.finished
        self.assertEqual([t.meta.title for t in tracks], ["Song A", "Song B"])
        # Schnitt mitten in der 0,3-s-Lücke: A ≈ 10,15 s, B ≈ 0,15 + 7,5 s
        self.assertAlmostEqual(tracks[0].duration_s, 10.15, delta=0.06)
        self.assertAlmostEqual(tracks[1].duration_s, 7.65, delta=0.06)

    def test_late_smtc_event_on_fresh_track_only_updates_metadata(self):
        seg = self.make()
        feed(seg, tone(4.0))
        feed(seg, silence(2.0))         # Stille-Split -> Track 1
        feed(seg, tone(1.0))            # Track 2 beginnt durch Audio ...
        seg.split(TrackMeta("Neu", "X"), SplitReason.SMTC)  # ... SMTC kommt verspätet
        feed(seg, tone(5.0))
        seg.stop()
        self.assertEqual(len(self.events.finished), 2)
        self.assertEqual(self.events.finished[1].meta.title, "Neu")
        self.assertEqual(self.events.discarded, [])

    def test_manual_split(self):
        seg = self.make()
        feed(seg, tone(4.0))
        seg.split(None, SplitReason.MANUAL)
        feed(seg, tone(4.0))
        seg.stop()
        self.assertEqual(len(self.events.finished), 2)
        self.assertEqual(self.events.finished[0].reason, SplitReason.MANUAL)
        self.assertAlmostEqual(self.events.finished[0].duration_s, 4.0, delta=0.05)

    def test_no_silence_split_autostop_trims(self):
        seg = self.make(use_silence_split=False, autostop_s=5.0)
        feed(seg, tone(4.0))
        feed(seg, silence(6.0))
        self.assertEqual(self.events.ended, [StopReason.AUTOSTOP])
        self.assertAlmostEqual(self.events.finished[0].duration_s, 4.5, delta=0.05)

    def test_find_quietest_cut(self):
        audio = np.concatenate([tone(2.0), silence(0.4), tone(1.0)])
        cut = find_quietest_cut(audio, int(2.5 * RATE), int(0.02 * RATE))
        self.assertAlmostEqual(cut / RATE, 2.2, delta=0.03)

    def test_downmix(self):
        self.assertEqual(downmix_to_stereo(np.zeros((10, 1), np.float32)).shape, (10, 2))
        out = downmix_to_stereo(np.ones((10, 6), np.float32))
        self.assertEqual(out.shape, (10, 2))
        self.assertLessEqual(float(out.max()), 1.0 + 1e-6)


class SpotifyModeTests(unittest.TestCase):
    def test_pick_virtual_device(self):
        speakers = LoopbackDevice(1, "Lautsprecher (Realtek) [Loopback]", 2, 48000, True)
        voicemeeter = LoopbackDevice(2, "VoiceMeeter Input (VB-Audio VoiceMeeter VAIO) [Loopback]", 2, 48000, False)
        cable = LoopbackDevice(3, "CABLE Input (VB-Audio Virtual Cable) [Loopback]", 2, 48000, False)
        self.assertIsNone(pick_virtual_device([speakers]))
        self.assertEqual(pick_virtual_device([speakers, voicemeeter, cable]), cable)
        self.assertEqual(pick_virtual_device([speakers, voicemeeter]), voicemeeter)
        self.assertFalse(speakers.is_virtual)
        self.assertIn("unhörbar", cable.display_name)

    def test_looks_like_ad(self):
        self.assertTrue(looks_like_ad(TrackMeta("Advertisement", "")))
        self.assertTrue(looks_like_ad(TrackMeta("Spotify", "")))
        self.assertTrue(looks_like_ad(TrackMeta("Jetzt Premium testen", "Spotify")))
        self.assertFalse(looks_like_ad(TrackMeta("Alle meine Entchen", "Kinderchor", "Lieder")))
        self.assertFalse(looks_like_ad(TrackMeta("", "")))


class UtilsTests(unittest.TestCase):
    def test_sanitize(self):
        self.assertEqual(sanitize_filename_part("Bibi & Tina: Pferdeglück!"), "Bibi_Tina_Pferdeglueck")
        self.assertEqual(sanitize_filename_part("Die drei ??? – Folge 12"), "Die_drei_Folge_12")
        self.assertEqual(sanitize_filename_part("Café Größe"), "Cafe_Groesse")
        self.assertEqual(sanitize_filename_part("???"), "Track")

    def test_filenames(self):
        self.assertEqual(build_track_filename(1, "Kapitel", scheme="nr_prefix_nr"), "001_Kapitel_01.mp3")
        self.assertEqual(build_track_filename(3, "Hörspiel"), "003_Hoerspiel.mp3")
        self.assertEqual(build_track_filename(7, "Mix", "Über den Wolken", "nr_prefix_title"),
                         "007_Mix_Ueber_den_Wolken.mp3")
        self.assertEqual(build_track_filename(2, "Fallback", "", "nr_title"), "002_Fallback.mp3")
        self.assertEqual(build_track_filename(4, "", ""), "004_Track.mp3")

    def test_artist_title_names(self):
        f = lambda t, a, p="Mix": build_track_filename(5, p, t, "artist_title", artist=a)
        self.assertEqual(f("Der Löwe schläft heut' Nacht", "Kinderchor"),
                         "Kinderchor - Der Loewe schlaeft heut Nacht.mp3")
        self.assertEqual(f("Thunderstruck", "AC/DC"), "AC DC - Thunderstruck.mp3")
        self.assertEqual(f("Song (feat. Max & Moritz)", "Bibi & Tina"),
                         "Bibi Tina - Song (feat Max Moritz).mp3")
        self.assertEqual(f("Nur Titel", ""), "Nur Titel.mp3")
        self.assertEqual(f("", "", "Hörspiel"), "Hoerspiel 005.mp3")
        self.assertEqual(f("???", "!!!", ""), "Track 005.mp3")
        long = f("x" * 200, "y" * 100)
        self.assertLessEqual(len(long), 110)
        for name in (f("Café: Größe? *Test*", "Ärzte"), long):
            self.assertRegex(name, r"^[A-Za-z0-9 ,()\-]+\.mp3$")

    def test_next_free_number(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(next_free_track_number(tmp), 1)
            (tmp / "001_A.mp3").touch()
            (tmp / "014_B.mp3").touch()
            (tmp / "notiz.txt").touch()
            self.assertEqual(next_free_track_number(tmp), 15)
        finally:
            shutil.rmtree(tmp)

    def test_parse_loudnorm(self):
        sample = '[Parsed_loudnorm_0 @ 0x1]\n{\n\t"input_i" : "-23.5",\n\t"input_tp" : "-4.0",\n' \
                 '\t"input_lra" : "5.1",\n\t"input_thresh" : "-34.0",\n\t"target_offset" : "0.2"\n}\n'
        self.assertEqual(parse_loudnorm_json(sample)["input_i"], "-23.5")
        self.assertIsNone(parse_loudnorm_json("nothing"))


@unittest.skipUnless(find_ffmpeg(), "ffmpeg nicht gefunden")
class ExporterTests(unittest.TestCase):
    def test_export_with_tags_and_loudnorm(self):
        import json
        import subprocess
        import threading

        tmp = Path(tempfile.mkdtemp())
        try:
            wav = tmp / "in.wav"
            data = (tone(4.0, amp=0.05) * 32767).astype("<i2")
            with wave.open(str(wav), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(data.tobytes())

            done = threading.Event()
            results, errors = [], []
            exporter = Mp3Exporter(
                find_ffmpeg(),
                on_finished=lambda r: (results.append(r), done.set()),
                on_failed=lambda j, e: (errors.append(e), done.set()),
            )
            out = tmp / "001_Test.mp3"
            exporter.submit(ExportJob(1, wav, out, "Über Titel", "Künstler", "Album", True, 4.0))
            self.assertTrue(done.wait(60))
            exporter.shutdown()
            self.assertEqual(errors, [])
            self.assertTrue(results[0].normalized)
            self.assertTrue(out.exists())
            self.assertFalse(wav.exists())          # WAV nach Erfolg gelöscht
            self.assertFalse(Path(str(out) + ".part").exists())

            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries",
                 "stream=sample_rate,channels,bit_rate,codec_name:format_tags",
                 "-of", "json", str(out)],
                capture_output=True, text=True,
            )
            if probe.returncode == 0:
                info = json.loads(probe.stdout)
                stream = info["streams"][0]
                self.assertEqual(stream["codec_name"], "mp3")
                self.assertEqual(int(stream["sample_rate"]), 44100)
                self.assertEqual(int(stream["channels"]), 2)
                self.assertEqual(int(stream["bit_rate"]), 192000)
                tags = {k.lower(): v for k, v in info["format"]["tags"].items()}
                self.assertEqual(tags["title"], "Über Titel")
                self.assertEqual(tags["artist"], "Künstler")
                self.assertEqual(tags["album"], "Album")
                self.assertEqual(tags["track"], "1")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
