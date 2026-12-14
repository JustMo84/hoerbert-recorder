"""
mp3_exporter.py
===============

Wandelt fertig aufgenommene WAV-Tracks im Hintergrund per FFmpeg in
hörbert-taugliche MP3-Dateien um.

Zielformat (maximale Kompatibilität):
    MP3, CBR 192 kbit/s, 44,1 kHz, Stereo
    ID3v2.3-Tags: TIT2 (Titel), TPE1 (Interpret), TALB (Album), TRCK (Nummer)

Optionale Lautheits-Normalisierung nach EBU R128 (FFmpeg-Filter ``loudnorm``)
auf -16 LUFS. Es wird das empfohlene **Zwei-Pass-Verfahren** verwendet:

1. Pass: Lautheit des Tracks messen (``print_format=json``).
2. Pass: mit den Messwerten *linear* normalisieren – die Dynamik des Hörspiels
   bleibt erhalten, es wird nur die Gesamtlautstärke angepasst.

Schlägt die Messung fehl, wird auf den einfachen (dynamischen) Ein-Pass-Modus
zurückgefallen.

Die Jobs laufen nacheinander in genau einem Hintergrund-Thread. Das hält die
CPU-Last während der laufenden Aufnahme niedrig und die Reihenfolge stabil.
Die MP3 wird zunächst als ``.part`` geschrieben und erst nach Erfolg
umbenannt – auf der SD-Karte landen so nie halbe Dateien.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from hoerbert_utils import app_dir, bundled_dir

log = logging.getLogger(__name__)

MP3_BITRATE = "192k"
MP3_SAMPLE_RATE = 44100
MP3_CHANNELS = 2

LOUDNORM_I = -16.0    # Ziel-Lautheit in LUFS
LOUDNORM_TP = -1.5    # maximaler True Peak in dBTP
LOUDNORM_LRA = 11.0   # Ziel-Lautheitsumfang

# Unter Windows kein schwarzes Konsolenfenster pro FFmpeg-Aufruf öffnen.
_CREATIONFLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


# ---------------------------------------------------------------------------
# FFmpeg finden
# ---------------------------------------------------------------------------
def find_ffmpeg() -> Optional[str]:
    """Sucht ``ffmpeg(.exe)``: zuerst im Programmordner (und ``bin``-Unterordner),
    dann im Entpack-Ordner einer PyInstaller-Exe, zuletzt im System-PATH."""
    exe = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    candidates = [app_dir() / exe, app_dir() / "bin" / exe, app_dir() / "ffmpeg" / "bin" / exe]
    bundle = bundled_dir()
    if bundle:
        candidates.insert(0, bundle / exe)
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return shutil.which("ffmpeg")


def ffmpeg_version(ffmpeg: str) -> str:
    """Erste Zeile von ``ffmpeg -version`` (oder leerer String bei Fehler)."""
    try:
        out = subprocess.run(
            [ffmpeg, "-hide_banner", "-version"],
            capture_output=True, text=True, timeout=10, creationflags=_CREATIONFLAGS,
        )
        first = (out.stdout or "").splitlines()[0] if out.stdout else ""
        return first.strip()
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def ffmpeg_has_libmp3lame(ffmpeg: str) -> bool:
    try:
        out = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=10, creationflags=_CREATIONFLAGS,
        )
        return "libmp3lame" in (out.stdout or "")
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------
@dataclass
class ExportJob:
    track_no: int
    wav_path: Path
    mp3_path: Path
    title: str            # ID3 TIT2 – darf Umlaute enthalten (nur Tags, nicht Dateiname)
    artist: str           # ID3 TPE1
    album: str            # ID3 TALB
    normalize: bool
    duration_s: float
    delete_wav: bool = True


@dataclass
class ExportResult:
    job: ExportJob
    size_bytes: int
    normalized: bool       # tatsächlich normalisiert?
    note: str = ""         # z. B. "Ein-Pass-Normalisierung (Messung fehlgeschlagen)"


class ExportCancelled(Exception):
    pass


class Mp3Exporter:
    """Hintergrund-Warteschlange für MP3-Konvertierungen.

    Die Callbacks werden im Export-Thread aufgerufen (in der GUI werden sie
    deshalb an Qt-Signale weitergereicht).
    """

    def __init__(
        self,
        ffmpeg_path: str,
        on_started: Callable[[ExportJob], None] = lambda job: None,
        on_finished: Callable[[ExportResult], None] = lambda res: None,
        on_failed: Callable[[ExportJob, str], None] = lambda job, err: None,
    ) -> None:
        self.ffmpeg = ffmpeg_path
        self.on_started = on_started
        self.on_finished = on_finished
        self.on_failed = on_failed

        self._queue: "queue.Queue[Optional[ExportJob]]" = queue.Queue()
        self._lock = threading.Lock()
        self._pending = 0
        self._proc: Optional[subprocess.Popen] = None
        self._cancel = threading.Event()
        self._thread = threading.Thread(target=self._run, name="Mp3Exporter", daemon=True)
        self._thread.start()

    # -- API ---------------------------------------------------------------
    def submit(self, job: ExportJob) -> None:
        with self._lock:
            self._pending += 1
        self._queue.put(job)

    @property
    def pending(self) -> int:
        """Anzahl wartender + laufender Jobs."""
        with self._lock:
            return self._pending

    def shutdown(self, cancel: bool = False, timeout: float = 5.0) -> None:
        """Beendet den Export-Thread. Mit ``cancel=True`` wird ein laufender
        FFmpeg-Prozess abgebrochen und wartende Jobs werden verworfen."""
        if cancel:
            self._cancel.set()
            with self._lock:
                proc = self._proc
            if proc is not None and proc.poll() is None:
                proc.kill()
        self._queue.put(None)
        self._thread.join(timeout=timeout)

    # -- Thread ------------------------------------------------------------
    def _run(self) -> None:
        while True:
            job = self._queue.get()
            if job is None:
                return
            try:
                if self._cancel.is_set():
                    raise ExportCancelled()
                self.on_started(job)
                result = self._convert(job)
                self.on_finished(result)
            except ExportCancelled:
                self.on_failed(job, "Abgebrochen")
            except Exception as exc:  # noqa: BLE001
                log.exception("Export von Track %03d fehlgeschlagen", job.track_no)
                self.on_failed(job, str(exc))
            finally:
                with self._lock:
                    self._pending -= 1

    def _convert(self, job: ExportJob) -> ExportResult:
        job.mp3_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = job.mp3_path.with_name(job.mp3_path.name + ".part")

        audio_filter = None
        normalized = False
        note = ""
        if job.normalize:
            measured = self._measure_loudness(job.wav_path)
            if measured is None:
                audio_filter = loudnorm_filter()  # Fallback: Ein-Pass (dynamisch)
                normalized = True
                note = "Ein-Pass-Normalisierung (Messung fehlgeschlagen)"
            elif measured.get("input_i") in ("-inf", "inf") or _to_float(measured.get("input_i")) is None:
                note = "Track ist (nahezu) still – keine Normalisierung"
            else:
                audio_filter = loudnorm_filter(measured)
                normalized = True

        cmd = build_mp3_command(
            self.ffmpeg, job.wav_path, part_path, audio_filter,
            title=job.title, artist=job.artist, album=job.album, track_no=job.track_no,
        )
        returncode, stderr = self._run_ffmpeg(cmd)
        if returncode != 0:
            _safe_unlink(part_path)
            raise RuntimeError(_last_lines(stderr) or f"FFmpeg-Fehlercode {returncode}")

        os.replace(part_path, job.mp3_path)  # atomar: erst jetzt erscheint die .mp3
        size = job.mp3_path.stat().st_size
        if job.delete_wav:
            _safe_unlink(job.wav_path)
        return ExportResult(job=job, size_bytes=size, normalized=normalized, note=note)

    def _measure_loudness(self, wav_path: Path) -> Optional[dict]:
        """1. Pass von loudnorm: misst die Lautheit, liefert die JSON-Werte."""
        cmd = [
            self.ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-i", str(wav_path),
            "-af", f"loudnorm=I={LOUDNORM_I}:TP={LOUDNORM_TP}:LRA={LOUDNORM_LRA}:print_format=json",
            "-f", "null", "-",
        ]
        returncode, stderr = self._run_ffmpeg(cmd)
        if returncode != 0:
            log.warning("Lautheitsmessung fehlgeschlagen: %s", _last_lines(stderr))
            return None
        return parse_loudnorm_json(stderr)

    def _run_ffmpeg(self, cmd: list[str]) -> tuple[int, str]:
        if self._cancel.is_set():
            raise ExportCancelled()
        log.debug("FFmpeg: %s", " ".join(cmd))
        proc = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
            creationflags=_CREATIONFLAGS,
        )
        with self._lock:
            self._proc = proc
        try:
            _, err = proc.communicate()
        finally:
            with self._lock:
                self._proc = None
        if self._cancel.is_set():
            raise ExportCancelled()
        return proc.returncode, err.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Hilfsfunktionen (auch einzeln testbar)
# ---------------------------------------------------------------------------
def loudnorm_filter(measured: Optional[dict] = None) -> str:
    """Filter-String für den 2. Pass (mit Messwerten) bzw. Ein-Pass-Modus."""
    base = f"loudnorm=I={LOUDNORM_I}:TP={LOUDNORM_TP}:LRA={LOUDNORM_LRA}"
    if measured:
        base += (
            f":measured_I={measured['input_i']}"
            f":measured_TP={measured['input_tp']}"
            f":measured_LRA={measured['input_lra']}"
            f":measured_thresh={measured['input_thresh']}"
            f":offset={measured['target_offset']}"
            ":linear=true"
        )
    # loudnorm rechnet intern mit 192 kHz -> wieder auf 44,1 kHz bringen.
    return base + f",aresample={MP3_SAMPLE_RATE}"


def build_mp3_command(
    ffmpeg: str,
    wav_path: Path,
    out_path: Path,
    audio_filter: Optional[str],
    title: str = "",
    artist: str = "",
    album: str = "",
    track_no: Optional[int] = None,
) -> list[str]:
    """FFmpeg-Aufruf für den MP3-Export.

    Mit ``-id3v2_version 3`` schreibt FFmpeg die Metadaten als ID3v2.3-Frames:
    title -> TIT2, artist -> TPE1, album -> TALB, track -> TRCK.
    """
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", str(wav_path)]
    if audio_filter:
        cmd += ["-af", audio_filter]
    cmd += [
        "-vn",
        "-ar", str(MP3_SAMPLE_RATE),
        "-ac", str(MP3_CHANNELS),
        "-c:a", "libmp3lame",
        "-b:a", MP3_BITRATE,          # libmp3lame + -b:a = konstante Bitrate (CBR)
        "-id3v2_version", "3",        # ID3v2.3: von praktisch allen Playern gelesen
        "-write_id3v1", "1",
        "-map_metadata", "-1",        # keine Fremd-Metadaten aus der WAV übernehmen
    ]
    if title:
        cmd += ["-metadata", f"title={title}"]
    if artist:
        cmd += ["-metadata", f"artist={artist}"]
    if album:
        cmd += ["-metadata", f"album={album}"]
    if track_no is not None:
        cmd += ["-metadata", f"track={track_no}"]
    cmd += ["-f", "mp3", str(out_path)]
    return cmd


_JSON_BLOCK = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.S)


def parse_loudnorm_json(stderr: str) -> Optional[dict]:
    """Holt den JSON-Block aus der FFmpeg-Ausgabe des 1. loudnorm-Passes."""
    matches = _JSON_BLOCK.findall(stderr or "")
    if not matches:
        return None
    try:
        data = json.loads(matches[-1])
    except json.JSONDecodeError:
        return None
    needed = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    if not all(key in data for key in needed):
        return None
    return data


def _to_float(value) -> Optional[float]:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _last_lines(text: str, count: int = 4) -> str:
    lines = [line for line in (text or "").strip().splitlines() if line.strip()]
    return "\n".join(lines[-count:])


def _safe_unlink(path: Path) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
