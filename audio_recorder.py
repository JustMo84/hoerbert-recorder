"""
audio_recorder.py
=================

Mitschnitt des Windows-Systemaudios per WASAPI-Loopback (PyAudioWPatch) und
automatische Aufteilung in einzelne Tracks – per SMTC-Trackwechsel, manuellem
Split und/oder Stille-Erkennung (Hybrid-Modus).

Aufbau
------
``list_loopback_devices()``
    Listet alle Ausgabegeräte, die per Loopback mitgeschnitten werden können.

``TrackSegmenter``
    Reine Logik ohne Threads und ohne Audio-Hardware. Bekommt Audio-Blöcke
    (float32, Stereo) sowie Split-Anforderungen und entscheidet: warten /
    aufnehmen / Track beenden / Session stoppen. Schreibt jeden Track als
    temporäre WAV-Datei. Dadurch ist die Logik ohne Windows testbar
    (siehe ``tests/test_core.py``).

``LoopbackRecorder``
    Öffnet den Loopback-Stream, betreibt den Worker-Thread, liefert Pegel für
    das VU-Meter und reicht Befehle der GUI (Start/Stopp/Split) thread-sicher
    an den Segmenter weiter.

Delay-Ausgleich ("Hold-Back"-Ringpuffer)
-----------------------------------------
SMTC-Ereignisse kommen oft 0,5–2 s *nach* dem tatsächlichen Titelwechsel an.
Deshalb wird während der Aufnahme das jeweils jüngste Audio (Standard 2,5 s)
**nicht sofort** in die Datei geschrieben, sondern in einem Ringpuffer
zurückgehalten. Trifft ein Trackwechsel ein, wird in diesem Puffer die leiseste
Stelle gesucht (die Lücke zwischen zwei Songs bzw. der Beginn eines Fade-ins)
und genau dort geschnitten: Der Teil davor gehört zum alten Track, der Teil
danach wird zum Anfang des neuen Tracks. So wird kein Anfang abgeschnitten
und kein Rest des Vorgängers angehängt.

Derselbe Puffer erlaubt es, bei Stille-Splits die Pause am Track-Ende sauber
abzuschneiden.

Threading
---------
* PortAudio ruft ``_audio_callback`` in einem Echtzeit-Thread auf – dort wird
  nur der Rohblock in eine Queue gelegt.
* Ein Worker-Thread verarbeitet Blöcke und Befehle *nacheinander* (keine Locks
  im Segmenter nötig) und meldet Ereignisse an den ``RecorderListener``.
* Die GUI übersetzt diese Ereignisse in Qt-Signale -> kein Einfrieren.

Besonderheit WASAPI-Loopback
----------------------------
Spielt Windows *gar nichts* ab, liefert der Loopback-Stream keine Daten. Der
Worker misst deshalb die Zeit seit dem letzten Block und füllt Lücken mit
digitaler Stille auf (``GAP_FILL_AFTER_S``). Stille-Split und Auto-Stopp
funktionieren so auch, wenn der Player seinen Audio-Stream schließt.
"""

from __future__ import annotations

import logging
import math
import os
import queue
import threading
import time
import wave
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

import numpy as np

from hoerbert_utils import TrackMeta

try:  # PyAudioWPatch gibt es nur für Windows.
    import pyaudiowpatch as pyaudio
except ImportError:  # pragma: no cover - auf Nicht-Windows-Systemen
    pyaudio = None

log = logging.getLogger(__name__)

DB_FLOOR = -100.0          # Untergrenze für dB-Werte (statt -inf)
OUT_CHANNELS = 2           # intern immer Stereo
LEVEL_INTERVAL_S = 0.04    # Pegel-Updates an die GUI (~25 fps)
STATUS_INTERVAL_S = 0.25   # Status-Updates (Audio-Zeit)
GAP_FILL_AFTER_S = 0.25    # so lange ohne Daten -> Stille einfügen
STREAM_BUFFER_S = 0.02     # PortAudio-Puffer
ANALYSIS_WIN_S = 0.02      # Fenster für die Schnittpunkt-Suche


def amplitude_to_db(value: float) -> float:
    """Lineare Amplitude (0..1) -> dBFS, nach unten auf DB_FLOOR begrenzt."""
    if value <= 0.0:
        return DB_FLOOR
    return max(DB_FLOOR, 20.0 * math.log10(value))


def block_rms_db(block: np.ndarray) -> float:
    """RMS-Pegel eines Blocks (alle Kanäle zusammen) in dBFS."""
    if block.size == 0:
        return DB_FLOOR
    rms = float(np.sqrt(np.mean(np.square(block, dtype=np.float64))))
    return amplitude_to_db(rms)


def windowed_db(audio: np.ndarray, win: int) -> np.ndarray:
    """RMS-Pegel (dBFS) in aufeinanderfolgenden Fenstern der Länge *win*."""
    count = len(audio) // win
    if count == 0:
        return np.zeros(0)
    frames = audio[: count * win].reshape(count, win, -1).astype(np.float64)
    power = np.mean(np.square(frames), axis=(1, 2))
    return 10.0 * np.log10(power + 1e-12)


def find_quietest_cut(audio: np.ndarray, search_samples: int, win: int) -> int:
    """Sucht in den letzten *search_samples* Samples die leiseste Stelle.

    Gibt den Index (bezogen auf *audio*) zurück, an dem geschnitten werden
    soll: die Mitte des leisesten zusammenhängenden Bereichs (Minimum + 3 dB).
    Liegt dort eine echte Pause zwischen zwei Songs, wird also mittig in der
    Pause getrennt.
    """
    start = max(0, len(audio) - search_samples)
    levels = windowed_db(audio[start:], win)
    if len(levels) < 2:
        return len(audio)
    m = int(np.argmin(levels))
    limit = levels[m] + 3.0
    left, right = m, m
    while left > 0 and levels[left - 1] <= limit:
        left -= 1
    while right < len(levels) - 1 and levels[right + 1] <= limit:
        right += 1
    return start + ((left + right + 1) // 2) * win


def downmix_to_stereo(frames: np.ndarray) -> np.ndarray:
    """Wandelt (n, Kanäle) in (n, 2) um (Mono -> beidseitig, 5.1/7.1 -> Stereo).

    WASAPI-Kanalreihenfolge: FL FR FC LFE BL BR SL SR. LFE wird verworfen.
    """
    channels = frames.shape[1]
    if channels == 2:
        return frames
    if channels == 1:
        return np.repeat(frames, 2, axis=1)
    left = frames[:, 0].copy()
    right = frames[:, 1].copy()
    norm = 1.0
    if channels >= 3:
        left += 0.707 * frames[:, 2]
        right += 0.707 * frames[:, 2]
        norm += 0.707
    if channels >= 6:
        left += 0.707 * frames[:, 4]
        right += 0.707 * frames[:, 5]
        norm += 0.707
    if channels >= 8:
        left += 0.707 * frames[:, 6]
        right += 0.707 * frames[:, 7]
        norm += 0.707
    return (np.stack([left, right], axis=1) / norm).astype(np.float32)


def float_to_pcm16(block: np.ndarray) -> bytes:
    """float32 (-1..1) -> 16-Bit-PCM (Little Endian) mit Clipping."""
    return (np.clip(block, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


# ---------------------------------------------------------------------------
# Geräte
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LoopbackDevice:
    index: int
    name: str
    channels: int
    sample_rate: int
    is_default: bool

    @property
    def clean_name(self) -> str:
        return self.name.replace(" [Loopback]", "")

    @property
    def is_virtual(self) -> bool:
        """Virtuelles Audiokabel (VB-CABLE, VoiceMeeter, …) – nicht hörbar."""
        name = self.name.lower()
        return any(key in name for key in VIRTUAL_DEVICE_KEYWORDS)

    @property
    def display_name(self) -> str:
        star = "★ " if self.is_default else ""
        virtual = "   [virtuell, unhörbar]" if self.is_virtual else ""
        return f"{star}{self.clean_name}{virtual}"


# Namensbestandteile virtueller Audiogeräte
VIRTUAL_DEVICE_KEYWORDS = ("cable", "vb-audio", "voicemeeter", "virtual audio", "virtual cable")


def pick_virtual_device(devices: list[LoopbackDevice]) -> Optional[LoopbackDevice]:
    """Bevorzugt "CABLE Input" (VB-CABLE), sonst irgendein virtuelles Gerät,
    das *nicht* Windows-Standardgerät ist."""
    candidates = [d for d in devices if d.is_virtual]
    candidates.sort(key=lambda d: ("cable input" not in d.name.lower(), d.is_default, d.name.lower()))
    return candidates[0] if candidates else None


def backend_available() -> bool:
    return pyaudio is not None


def list_loopback_devices() -> list[LoopbackDevice]:
    """Liefert alle WASAPI-Loopback-Geräte, das Standardgerät zuerst.

    Raises:
        RuntimeError: wenn PyAudioWPatch fehlt oder WASAPI nicht verfügbar ist.
    """
    if pyaudio is None:
        raise RuntimeError(
            "PyAudioWPatch ist nicht installiert (oder dies ist kein Windows-System).\n"
            "Installation: pip install PyAudioWPatch"
        )
    pa = pyaudio.PyAudio()
    try:
        try:
            wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        except OSError as exc:
            raise RuntimeError("WASAPI ist auf diesem System nicht verfügbar.") from exc

        default_name = None
        default_index = wasapi.get("defaultOutputDevice", -1)
        if default_index is not None and default_index >= 0:
            default_name = pa.get_device_info_by_index(default_index)["name"]

        devices: list[LoopbackDevice] = []
        for info in pa.get_loopback_device_info_generator():
            name = info["name"]
            devices.append(
                LoopbackDevice(
                    index=int(info["index"]),
                    name=name,
                    channels=max(1, int(info["maxInputChannels"])),
                    sample_rate=int(info["defaultSampleRate"]),
                    is_default=bool(default_name) and default_name in name,
                )
            )
        devices.sort(key=lambda d: (not d.is_default, d.name.lower()))
        return devices
    finally:
        pa.terminate()


# ---------------------------------------------------------------------------
# Einstellungen, Zustände, Ereignisse
# ---------------------------------------------------------------------------
@dataclass
class SessionSettings:
    threshold_db: float = -50.0     # darunter gilt Audio als Stille
    use_silence_split: bool = True  # Stille-Split (Hybrid-Fallback) aktiv?
    split_silence_s: float = 1.5    # so lange Stille -> Track beenden
    autostop_s: float = 15.0        # so lange kein Audio -> Session beenden
    min_track_s: float = 3.0        # kürzere Schnipsel werden verworfen
    lookback_s: float = 2.5         # Hold-Back-Puffer für SMTC-Verzögerung
    preroll_s: float = 0.5          # Vorlauf beim Start aus der Stille
    tail_s: float = 0.5             # Ausklang (Stille) am Track-Ende


class SessionState(Enum):
    IDLE = "idle"                    # keine Session (nur Pegelanzeige)
    WAITING_FIRST = "waiting_first"  # Session gestartet, warte auf erstes Audio
    RECORDING = "recording"          # Track wird aufgenommen
    WAITING_NEXT = "waiting_next"    # Pause, warte auf nächsten Track


class SplitReason:
    SILENCE = "Stille"
    SMTC = "Trackwechsel"
    MANUAL = "Manuell"
    STOP = "Stopp"
    AUTOSTOP = "Auto-Stopp"


class StopReason:
    USER = "user"
    AUTOSTOP = "autostop"
    DEVICE_CLOSED = "device_closed"
    ERROR = "error"


@dataclass(frozen=True)
class StatusUpdate:
    state: SessionState
    track_no: int
    track_seconds: float = 0.0
    silence_seconds: float = 0.0
    autostop_in: Optional[float] = None
    meta: TrackMeta = field(default_factory=TrackMeta)


@dataclass(frozen=True)
class FinishedTrack:
    track_no: int
    wav_path: Path
    duration_s: float
    meta: TrackMeta
    reason: str  # warum der Track beendet wurde (SplitReason)


class RecorderListener:
    """Ereignis-Schnittstelle. Alle Methoden werden im Worker-Thread
    aufgerufen – Implementierungen müssen thread-sicher sein."""

    def on_level(self, left_db: float, right_db: float) -> None: ...
    def on_status(self, status: StatusUpdate) -> None: ...
    def on_track_finished(self, track: FinishedTrack) -> None: ...
    def on_track_discarded(self, track_no: int, content_s: float, reason: str) -> None: ...
    def on_session_ended(self, reason: str) -> None: ...
    def on_error(self, message: str) -> None: ...


# ---------------------------------------------------------------------------
# Track-Logik (ohne Threads / Hardware)
# ---------------------------------------------------------------------------
class TrackSegmenter:
    """Zustandsautomat einer Aufnahme-Session.

    ::

        WAITING_FIRST --Audio--> RECORDING --Stille >= Pause--> WAITING_NEXT
                                  |  ^   ^                          |
                 SMTC/Manuell ----+  |   +-----------Audio----------+
                 (Schnitt im Puffer) |
                                     +-- neuer Track beginnt sofort
        WAITING_NEXT --kein Audio >= Auto-Stopp--> Session-Ende
    """

    def __init__(
        self,
        settings: SessionSettings,
        sample_rate: int,
        temp_dir: Path,
        first_track_no: int,
        listener: RecorderListener,
        initial_meta: Optional[TrackMeta] = None,
    ) -> None:
        s = settings
        self.settings = s
        self.rate = int(sample_rate)
        self.temp_dir = Path(temp_dir)
        self.listener = listener

        self.state = SessionState.WAITING_FIRST
        self.track_no = first_track_no
        self.finished = False

        self._split_samples = int(s.split_silence_s * self.rate)
        self._autostop_samples = int(s.autostop_s * self.rate)
        self._preroll_samples = int(s.preroll_s * self.rate)
        self._tail_samples = int(s.tail_s * self.rate)
        self._lookback_samples = int(s.lookback_s * self.rate)
        self._win = max(1, int(ANALYSIS_WIN_S * self.rate))
        # Der Hold-Back-Puffer muss die längste Stille fassen, die am Ende
        # abgeschnitten werden soll, und die SMTC-Verzögerung.
        silence_to_trim = s.split_silence_s if s.use_silence_split else s.autostop_s
        self._hold_samples = int((max(s.lookback_s, silence_to_trim) + s.tail_s + 0.25) * self.rate)

        self._latest_meta = initial_meta or TrackMeta()  # für den nächsten Track
        self._track_meta = TrackMeta()                   # des laufenden Tracks

        self._preroll: deque[np.ndarray] = deque()
        self._preroll_len = 0
        self._hold: deque[np.ndarray] = deque()
        self._hold_len = 0

        self._writer: Optional[wave.Wave_write] = None
        self._wav_path: Optional[Path] = None
        self._written = 0      # bereits in die WAV geschriebene Samples
        self._lead = 0         # davon Vorlauf (zählt nicht zur Mindestlänge)

        self._silence_run = 0  # Samples seit dem letzten lauten Block
        self._had_track = False
        self._clock = 0
        self._last_status_clock = -(10**12)

        self._emit_status(force=True)

    # == öffentliche API ===================================================
    def feed(self, block: np.ndarray) -> None:
        """Verarbeitet einen Block float32-Samples der Form (n, 2)."""
        if self.finished or len(block) == 0:
            return
        n = len(block)
        self._clock += n
        loud = block_rms_db(block) > self.settings.threshold_db

        try:
            if self.state in (SessionState.WAITING_FIRST, SessionState.WAITING_NEXT):
                if loud:
                    self._start_track(self._take_preroll(), lead=True)
                    self._append_hold(block)
                    self._silence_run = 0
                else:
                    self._push_preroll(block)
                    self._silence_run += n
                    if self._had_track and self._silence_run >= self._autostop_samples:
                        self.stop(StopReason.AUTOSTOP)
                        return

            elif self.state == SessionState.RECORDING:
                self._append_hold(block)
                if loud:
                    self._silence_run = 0
                else:
                    self._silence_run += n
                    if self.settings.use_silence_split and self._silence_run >= self._split_samples:
                        self._finish_track(SplitReason.SILENCE, trim_silence=True)
                        self._set_state(SessionState.WAITING_NEXT)
                    elif self._silence_run >= self._autostop_samples:
                        # nur erreichbar, wenn der Stille-Split abgeschaltet ist
                        self._finish_track(SplitReason.AUTOSTOP, trim_silence=True)
                        self.state = SessionState.WAITING_NEXT  # Track ist schon abgeschlossen
                        self.stop(StopReason.AUTOSTOP)
                        return
        except OSError as exc:  # z. B. Festplatte voll
            self._fail(exc)
            return
        self._emit_status()

    def split(self, meta: Optional[TrackMeta], reason: str) -> None:
        """Externer Trackwechsel (SMTC) oder manueller Split.

        * ``meta`` – Metadaten des *neuen* Tracks (``None`` = bisherige behalten)
        * SMTC: Schnitt an der leisesten Stelle im Hold-Back-Puffer
        * Manuell: Schnitt genau jetzt
        """
        if self.finished:
            return
        new_meta = meta if (meta is not None and not meta.is_empty) else self._latest_meta

        if self.state != SessionState.RECORDING:
            # Noch kein Track offen -> Metadaten gelten für den nächsten Track.
            self._latest_meta = new_meta
            self._emit_status(force=True)
            return

        track_content = self._written - self._lead + self._hold_len
        if reason == SplitReason.SMTC and track_content < self._lookback_samples + self.rate:
            # Der Track läuft erst seit Kurzem: Er wurde durch einsetzendes
            # Audio gestartet und das SMTC-Ereignis kommt verspätet hinterher.
            # Kein Schnitt – nur die Metadaten des laufenden Tracks ersetzen.
            self._track_meta = self._latest_meta = new_meta
            self._emit_status(force=True)
            return

        try:
            audio = self._hold_array()
            if reason == SplitReason.SMTC:
                cut = find_quietest_cut(audio, self._lookback_samples, self._win)
            else:
                cut = len(audio)
            remainder = self._finish_track(reason, cut=cut, audio=audio)
            self._latest_meta = new_meta

            levels = windowed_db(remainder, self._win)
            if len(levels) and levels.max() > self.settings.threshold_db:
                # Der neue Track hat schon begonnen -> Rest ist sein Anfang.
                self._start_track([remainder], lead=False)
                quiet_tail = 0
                for value in levels[::-1]:
                    if value > self.settings.threshold_db:
                        break
                    quiet_tail += self._win
                self._silence_run = min(self._silence_run, quiet_tail)
            else:
                # Nur Stille übrig -> auf den nächsten Track warten.
                self._set_state(SessionState.WAITING_NEXT)
                if len(remainder):
                    self._push_preroll(remainder)
        except OSError as exc:
            self._fail(exc)
            return
        self._emit_status(force=True)

    def stop(self, reason: str = StopReason.USER) -> None:
        """Beendet die Session; ein laufender Track wird sauber abgeschlossen."""
        if self.finished:
            return
        if self.state == SessionState.RECORDING:
            try:
                self._finish_track(SplitReason.STOP, trim_silence=True)
            except OSError as exc:
                self.listener.on_error(f"Fehler beim Abschließen des Tracks: {exc}")
                self._abort_track()
        self.finished = True
        self._set_state(SessionState.IDLE)
        self.listener.on_session_ended(reason)

    # == Puffer ============================================================
    def _push_preroll(self, block: np.ndarray) -> None:
        if self._preroll_samples <= 0:
            return
        self._preroll.append(block)
        self._preroll_len += len(block)
        while self._preroll and self._preroll_len - len(self._preroll[0]) >= self._preroll_samples:
            self._preroll_len -= len(self._preroll.popleft())

    def _take_preroll(self) -> list[np.ndarray]:
        blocks = []
        if self._preroll:
            blocks = [np.concatenate(list(self._preroll))[-self._preroll_samples:]]
        self._preroll.clear()
        self._preroll_len = 0
        return blocks

    def _append_hold(self, block: np.ndarray) -> None:
        """Neues Audio in den Hold-Back-Puffer; was zu alt ist, wird geschrieben."""
        self._hold.append(block)
        self._hold_len += len(block)
        while self._hold and self._hold_len - len(self._hold[0]) >= self._hold_samples:
            old = self._hold.popleft()
            self._hold_len -= len(old)
            self._write(old)

    def _hold_array(self) -> np.ndarray:
        if not self._hold:
            return np.zeros((0, OUT_CHANNELS), dtype=np.float32)
        return np.concatenate(list(self._hold))

    # == Track-Dateien =====================================================
    def _start_track(self, initial_blocks: list[np.ndarray], lead: bool) -> None:
        self._wav_path = self.temp_dir / f"track_{self.track_no:03d}_{int(time.time() * 1000)}.wav"
        writer = wave.open(str(self._wav_path), "wb")
        writer.setnchannels(OUT_CHANNELS)
        writer.setsampwidth(2)
        writer.setframerate(self.rate)
        self._writer = writer
        self._written = 0
        self._lead = sum(len(b) for b in initial_blocks) if lead else 0
        self._hold.clear()
        self._hold_len = 0
        self._had_track = True
        self._track_meta = self._latest_meta
        self._preroll.clear()
        self._preroll_len = 0
        for block in initial_blocks:
            if len(block):
                self._append_hold(block)
        self._set_state(SessionState.RECORDING)

    def _write(self, block: np.ndarray) -> None:
        assert self._writer is not None
        self._writer.writeframesraw(float_to_pcm16(block))
        self._written += len(block)

    def _finish_track(
        self,
        reason: str,
        trim_silence: bool = False,
        cut: Optional[int] = None,
        audio: Optional[np.ndarray] = None,
    ) -> np.ndarray:
        """Schreibt den Puffer bis zum Schnittpunkt, schließt die WAV-Datei,
        meldet den Track (oder verwirft ihn) und gibt den Rest zurück."""
        if audio is None:
            audio = self._hold_array()
        tail_kept = 0
        if cut is None:
            if trim_silence and self._silence_run > 0:
                silence_start = max(0, len(audio) - self._silence_run)
                tail_kept = min(self._tail_samples, len(audio) - silence_start)
                cut = silence_start + tail_kept
            else:
                cut = len(audio)
        if cut > 0:
            self._write(audio[:cut])
        remainder = audio[cut:]
        self._hold.clear()
        self._hold_len = 0

        assert self._writer is not None and self._wav_path is not None
        self._writer.close()  # schreibt den korrekten WAV-Header
        self._writer = None
        path, self._wav_path = self._wav_path, None

        duration_s = self._written / self.rate
        content_s = (self._written - self._lead - tail_kept) / self.rate
        if content_s < self.settings.min_track_s:
            log.info("Track %03d verworfen (%.2f s Inhalt, %s)", self.track_no, content_s, reason)
            _safe_unlink(path)
            self.listener.on_track_discarded(self.track_no, content_s, reason)
        else:
            log.info("Track %03d fertig (%.2f s, %s)", self.track_no, duration_s, reason)
            self.listener.on_track_finished(
                FinishedTrack(self.track_no, path, duration_s, self._track_meta, reason)
            )
            self.track_no += 1
        return remainder

    def _abort_track(self) -> None:
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception:  # noqa: BLE001
                pass
            self._writer = None
        if self._wav_path is not None:
            _safe_unlink(self._wav_path)
            self._wav_path = None
        self._hold.clear()
        self._hold_len = 0

    def _fail(self, exc: Exception) -> None:
        log.exception("Schreibfehler")
        self.listener.on_error(f"Fehler beim Schreiben der temporären Datei: {exc}")
        self._abort_track()
        self.state = SessionState.WAITING_NEXT  # damit stop() nichts mehr schreibt
        self.stop(StopReason.ERROR)

    # == Status ============================================================
    def _set_state(self, state: SessionState) -> None:
        if state != self.state:
            self.state = state
            self._emit_status(force=True)

    def _emit_status(self, force: bool = False) -> None:
        if not force and self._clock - self._last_status_clock < STATUS_INTERVAL_S * self.rate:
            return
        self._last_status_clock = self._clock
        silence_s = self._silence_run / self.rate
        autostop_in = None
        if self._had_track and self.state == SessionState.WAITING_NEXT:
            autostop_in = max(0.0, self.settings.autostop_s - silence_s)
        recording = self.state == SessionState.RECORDING
        self.listener.on_status(
            StatusUpdate(
                state=self.state,
                track_no=self.track_no,
                track_seconds=(self._written + self._hold_len) / self.rate if recording else 0.0,
                silence_seconds=silence_s,
                autostop_in=autostop_in,
                meta=self._track_meta if recording else self._latest_meta,
            )
        )


def _safe_unlink(path: Path) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Hardware + Threads
# ---------------------------------------------------------------------------
class LoopbackRecorder:
    """Verbindet PyAudioWPatch, Worker-Thread und ``TrackSegmenter``.

    ::

        rec = LoopbackRecorder(listener)
        rec.open_device(device)                     # Pegelanzeige läuft
        rec.start_session(settings, tmp, 1, meta)   # Aufnahme scharf schalten
        rec.request_split(meta, SplitReason.SMTC)   # z. B. aus dem SMTC-Monitor
        rec.stop_session()                          # oder Auto-Stopp
        rec.close()                                 # beim Programmende
    """

    def __init__(self, listener: RecorderListener) -> None:
        self.listener = listener
        self.device: Optional[LoopbackDevice] = None
        self._pa = None
        self._stream = None
        self._audio_q: "queue.Queue[bytes]" = queue.Queue()
        self._cmd_q: "queue.Queue[tuple]" = queue.Queue()
        self._stop_evt = threading.Event()
        self._worker: Optional[threading.Thread] = None
        self._channels = 2
        self._rate = 48000
        self._session_active = threading.Event()

    # -- Gerät -------------------------------------------------------------
    def open_device(self, device: LoopbackDevice) -> None:
        """Öffnet den Loopback-Stream und startet den Worker. Ein zuvor
        geöffnetes Gerät wird geschlossen (eine laufende Session endet)."""
        if pyaudio is None:
            raise RuntimeError("PyAudioWPatch ist nicht installiert.")
        self.close()

        self._pa = pyaudio.PyAudio()
        self._channels = device.channels
        self._rate = device.sample_rate
        try:
            self._stream = self._pa.open(
                format=pyaudio.paFloat32,
                channels=self._channels,
                rate=self._rate,
                input=True,
                input_device_index=device.index,
                frames_per_buffer=max(64, int(self._rate * STREAM_BUFFER_S)),
                stream_callback=self._audio_callback,
                start=False,
            )
        except Exception as exc:
            self._pa.terminate()
            self._pa = None
            raise RuntimeError(f"Gerät konnte nicht geöffnet werden:\n{exc}") from exc

        self.device = device
        self._audio_q = queue.Queue()
        self._cmd_q = queue.Queue()
        self._stop_evt.clear()
        self._worker = threading.Thread(target=self._worker_loop, name="AudioWorker", daemon=True)
        self._worker.start()
        self._stream.start_stream()
        log.info("Gerät geöffnet: %s (%d Hz, %d Kanäle)", device.name, self._rate, self._channels)

    def close(self) -> None:
        """Stoppt Stream und Worker. Eine laufende Session wird sauber beendet
        (der aktuelle Track wird noch abgeschlossen und gemeldet)."""
        if self._stream is not None:
            try:
                self._stream.stop_stream()
            except Exception:  # noqa: BLE001
                log.exception("Fehler beim Stoppen des Streams")
        if self._worker is not None:
            self._stop_evt.set()
            self._worker.join(timeout=10.0)
            self._worker = None
        if self._stream is not None:
            try:
                self._stream.close()
            except Exception:  # noqa: BLE001
                log.exception("Fehler beim Schließen des Streams")
            self._stream = None
        if self._pa is not None:
            self._pa.terminate()
            self._pa = None
        self.device = None
        self._session_active.clear()

    @property
    def is_open(self) -> bool:
        return self._worker is not None

    # -- Session-Befehle (thread-sicher, aus der GUI aufrufbar) ------------
    def start_session(
        self,
        settings: SessionSettings,
        temp_dir: Path,
        first_track_no: int,
        initial_meta: Optional[TrackMeta] = None,
    ) -> None:
        if not self.is_open:
            raise RuntimeError("Kein Audiogerät geöffnet.")
        self._session_active.set()
        self._cmd_q.put(("start", settings, Path(temp_dir), int(first_track_no), initial_meta))

    def request_split(self, meta: Optional[TrackMeta], reason: str) -> None:
        self._cmd_q.put(("split", meta, reason))

    def stop_session(self) -> None:
        self._cmd_q.put(("stop",))

    @property
    def session_active(self) -> bool:
        return self._session_active.is_set()

    # -- Threads -----------------------------------------------------------
    def _audio_callback(self, in_data, frame_count, time_info, status):
        """PortAudio-Echtzeit-Thread: nur einreihen, nichts Langsames tun!"""
        self._audio_q.put(in_data)
        return (None, pyaudio.paContinue)

    def _worker_loop(self) -> None:
        segmenter: Optional[TrackSegmenter] = None
        last_feed = time.monotonic()
        last_level = 0.0
        peak = np.zeros(OUT_CHANNELS, dtype=np.float32)

        def session_running() -> bool:
            return segmenter is not None and not segmenter.finished

        def handle_commands() -> None:
            nonlocal segmenter
            while True:
                try:
                    cmd = self._cmd_q.get_nowait()
                except queue.Empty:
                    return
                kind = cmd[0]
                if kind == "start":
                    if session_running():
                        segmenter.stop(StopReason.USER)
                    _, settings, temp_dir, first_no, meta = cmd
                    segmenter = TrackSegmenter(settings, self._rate, temp_dir, first_no, self.listener, meta)
                elif kind == "split":
                    if session_running():
                        segmenter.split(cmd[1], cmd[2])
                elif kind == "stop":
                    if session_running():
                        segmenter.stop(StopReason.USER)
                    else:
                        self.listener.on_session_ended(StopReason.USER)
                if not session_running():
                    self._session_active.clear()

        try:
            while not self._stop_evt.is_set():
                handle_commands()
                try:
                    raw = self._audio_q.get(timeout=0.05)
                    frames = np.frombuffer(raw, dtype=np.float32).reshape(-1, self._channels)
                    block = downmix_to_stereo(frames)
                    last_feed = time.monotonic()
                except queue.Empty:
                    # Keine Daten -> Windows spielt nichts ab: Lücke mit Stille füllen.
                    now = time.monotonic()
                    gap = now - last_feed
                    if gap < GAP_FILL_AFTER_S:
                        continue
                    block = np.zeros((int(gap * self._rate), OUT_CHANNELS), dtype=np.float32)
                    last_feed = now

                if len(block):
                    np.maximum(peak, np.abs(block).max(axis=0), out=peak)
                now = time.monotonic()
                if now - last_level >= LEVEL_INTERVAL_S:
                    self.listener.on_level(amplitude_to_db(float(peak[0])), amplitude_to_db(float(peak[1])))
                    peak[:] = 0.0
                    last_level = now

                if session_running():
                    segmenter.feed(block)
                    if not session_running():
                        self._session_active.clear()
        except Exception as exc:  # noqa: BLE001 - Worker darf nie still sterben
            log.exception("Fehler im Audio-Worker")
            self.listener.on_error(f"Unerwarteter Fehler bei der Aufnahme: {exc}")
        finally:
            # Restliches Audio aus der Queue noch verarbeiten, dann sauber beenden.
            try:
                handle_commands()
                while session_running():
                    raw = self._audio_q.get_nowait()
                    frames = np.frombuffer(raw, dtype=np.float32).reshape(-1, self._channels)
                    segmenter.feed(downmix_to_stereo(frames))
            except (queue.Empty, Exception):  # noqa: BLE001
                pass
            if session_running():
                segmenter.stop(StopReason.DEVICE_CLOSED)
            self._session_active.clear()
