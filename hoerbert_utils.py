"""
hoerbert_utils.py
=================

Kleine, GUI-unabhängige Hilfsfunktionen:

* Dateinamen FAT32-/hörbert-sicher machen (keine Umlaute, keine Sonderzeichen)
* fortlaufende Track-Nummer in einem Zielordner ermitteln
* Wechseldatenträger (SD-Karten) unter Windows finden
* Formatierung von Dauer und Dateigröße
* Programmordner ermitteln (funktioniert auch in einer PyInstaller-.exe)
"""

from __future__ import annotations

import os
import re
import string
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

# Ordner 0 bis 8 entsprechen den neun Wiedergabelisten-Tasten des hörbert.
HOERBERT_FOLDERS = [str(i) for i in range(9)]

# Maximale Länge des Titel-Anteils im Dateinamen. FAT32 erlaubt zwar 255
# Zeichen, kurze Namen sind aber robuster und auf dem PC besser lesbar.
MAX_TITLE_LEN = 40

_UMLAUT_MAP = str.maketrans({
    "ä": "ae", "ö": "oe", "ü": "ue",
    "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
    "ß": "ss", "ẞ": "SS",
})


# ---------------------------------------------------------------------------
# Dateinamen
# ---------------------------------------------------------------------------
def sanitize_filename_part(text: str, fallback: str = "Track") -> str:
    """Wandelt beliebigen Text in einen sicheren Dateinamen-Bestandteil um.

    Beispiele::

        "Die drei ??? – Folge 12"  ->  "Die_drei_Folge_12"
        "Bibi & Tina: Pferdeglück" ->  "Bibi_Tina_Pferdeglueck"

    Erlaubt sind danach nur noch ``A-Z a-z 0-9 _ -``.
    """
    text = (text or "").strip().translate(_UMLAUT_MAP)
    # Akzente entfernen (é -> e, ñ -> n, ...), alles Nicht-ASCII verwerfen.
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    # Alles außer Buchstaben, Ziffern, '-' und '_' wird zu '_'.
    text = re.sub(r"[^A-Za-z0-9\-]+", "_", text)
    # Mehrfache/umgebende Unterstriche und Bindestriche aufräumen.
    text = re.sub(r"_+", "_", text).strip("_-")
    text = text[:MAX_TITLE_LEN].rstrip("_-")
    return text or fallback


def sanitize_readable(text: str, max_len: int = 60) -> str:
    """Lesbare Variante für "Interpret - Titel": Leerzeichen bleiben erhalten.

    Umlaute werden umgeschrieben, Akzente entfernt. Erlaubt sind danach nur
    ``A-Z a-z 0-9``, Leerzeichen, ``-``, ``,`` und ``( )``. Alle diese
    Zeichen sind auf FAT32 zulässig.

    Beispiele::

        "Der Löwe schläft heut' Nacht" ->  "Der Loewe schlaeft heut Nacht"
        "AC/DC"                        ->  "AC DC"
        "Song (feat. Max & Moritz)"    ->  "Song (feat Max Moritz)"
    """
    text = (text or "").strip().translate(_UMLAUT_MAP)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"['`]", "", text)                      # heut' -> heut
    text = re.sub(r"[^A-Za-z0-9 ,()\-]+", " ", text)     # Rest -> Leerzeichen
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\(\s*\)", "", text)                   # leere Klammern
    text = re.sub(r"\s+,", ",", text).strip(" ,-")
    if len(text) > max_len:
        text = text[:max_len].rsplit(" ", 1)[0] if " " in text[:max_len] else text[:max_len]
    # Windows mag keine Namen, die mit Leerzeichen/Punkt enden.
    return text.strip(" ,-(")


@dataclass(frozen=True)
class TrackMeta:
    """Metadaten eines Tracks (aus SMTC oder leer)."""
    title: str = ""
    artist: str = ""
    album: str = ""
    app_id: str = ""

    @property
    def is_empty(self) -> bool:
        return not (self.title or self.artist)

    @property
    def display(self) -> str:
        if self.artist and self.title:
            return f"{self.artist} – {self.title}"
        return self.title or self.artist


_AD_TITLES = {"advertisement", "werbung", "anzeige", "spotify", "ad", "sponsored"}


def looks_like_ad(meta: TrackMeta) -> bool:
    """Heuristik für Werbeeinblendungen in Spotify Free.

    Spotify meldet Werbung per SMTC meist als Titel "Advertisement"/"Spotify"
    ohne oder mit Interpret "Spotify". Nicht 100 % zuverlässig – daher nur als
    abschaltbare Option.
    """
    title = meta.title.strip().lower()
    artist = meta.artist.strip().lower()
    if title in _AD_TITLES and artist in ("", "spotify"):
        return True
    return artist == "spotify" and not meta.album.strip()


# Benennungs-Schemata (Schlüssel, Anzeigetext)
NAMING_SCHEMES = [
    ("nr_prefix", "001_Praefix.mp3"),
    ("nr_prefix_nr", "001_Praefix_01.mp3"),
    ("nr_prefix_title", "001_Praefix_Titel.mp3"),
    ("nr_title", "001_Titel.mp3  (SMTC-Titel, sonst Präfix)"),
    ("artist_title", "Interpret - Titel.mp3"),
]

MAX_NAME_LEN = 90  # Gesamtlänge ohne Endung


def build_track_filename(
    track_no: int,
    prefix: str = "",
    title: str = "",
    scheme: str = "nr_prefix",
    ext: str = ".mp3",
    artist: str = "",
) -> str:
    """Baut einen FAT32-/hörbert-sicheren Dateinamen.

    >>> build_track_filename(3, "Hörspiel")
    '003_Hoerspiel.mp3'
    >>> build_track_filename(1, "Kapitel", scheme="nr_prefix_nr")
    '001_Kapitel_01.mp3'
    >>> build_track_filename(7, "Mix", "Über den Wolken", "nr_prefix_title")
    '007_Mix_Ueber_den_Wolken.mp3'
    >>> build_track_filename(4, "", "Der Löwe schläft heut' Nacht", "artist_title", artist="Kinderchor")
    'Kinderchor - Der Loewe schlaeft heut Nacht.mp3'
    """
    if scheme == "artist_title":
        a = sanitize_readable(artist, 40)
        t = sanitize_readable(title, 60)
        if a and t:
            return f"{a} - {t}{ext}"
        if t:
            return f"{t}{ext}"
        # Ohne SMTC-Titel (z. B. Browser): Präfix + Nummer, damit nichts kollidiert.
        return f"{sanitize_readable(prefix) or 'Track'} {track_no:03d}{ext}"

    p = sanitize_filename_part(prefix, fallback="")
    t = sanitize_filename_part(title, fallback="")
    parts = [f"{track_no:03d}"]
    if scheme == "nr_prefix_nr":
        parts += [p or "Track", f"{track_no:02d}"]
    elif scheme == "nr_prefix_title":
        parts += [x for x in (p, t) if x]
    elif scheme == "nr_title":
        parts.append(t or p)
    else:  # "nr_prefix"
        parts.append(p)
    parts = [x for x in parts if x]
    if len(parts) == 1:
        parts.append("Track")
    name = "_".join(parts)[:MAX_NAME_LEN].rstrip("_-")
    return name + ext


_LEADING_NUMBER = re.compile(r"^(\d+)(?=$|[_.\-\s])")


def next_free_track_number(folder: str | os.PathLike) -> int:
    """Liefert die nächste freie Nummer in *folder*.

    Liegen dort bereits ``001_...`` bis ``014_...``, wird 15 zurückgegeben.
    So kann man z. B. mehrere CDs nacheinander in denselben hörbert-Ordner
    aufnehmen, ohne dass Dateien überschrieben werden oder die Reihenfolge
    durcheinander gerät.
    """
    folder = Path(folder)
    highest = 0
    if folder.is_dir():
        for entry in folder.iterdir():
            if not entry.is_file():
                continue
            match = _LEADING_NUMBER.match(entry.stem)
            if match:
                highest = max(highest, int(match.group(1)))
    return highest + 1


def unique_path(path: Path) -> Path:
    """Hängt ``_2``, ``_3`` ... an, falls *path* schon existiert."""
    if not path.exists():
        return path
    counter = 2
    while True:
        candidate = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


# ---------------------------------------------------------------------------
# Formatierung
# ---------------------------------------------------------------------------
def format_duration(seconds: float) -> str:
    """``83.4`` -> ``"01:23"``, ``3725`` -> ``"1:02:05"``."""
    seconds = max(0, int(round(seconds)))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_size(num_bytes: int) -> str:
    """Dateigröße menschenlesbar, deutsches Dezimalkomma."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    value = float(num_bytes)
    for unit in ("KB", "MB", "GB"):
        value /= 1024.0
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}".replace(".", ",")
    return f"{num_bytes} B"  # pragma: no cover


# ---------------------------------------------------------------------------
# Programmordner
# ---------------------------------------------------------------------------
def app_dir() -> Path:
    """Ordner, in dem das Programm liegt (Skript-Ordner bzw. Ordner der .exe)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundled_dir() -> Path | None:
    """Entpack-Ordner einer PyInstaller-``--onefile``-Exe (``sys._MEIPASS``)."""
    meipass = getattr(sys, "_MEIPASS", None)
    return Path(meipass) if meipass else None


# ---------------------------------------------------------------------------
# SD-Karten / Wechseldatenträger (nur Windows)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DriveInfo:
    root: str          # z. B. "E:\\"
    label: str         # Volume-Label, z. B. "HOERBERT"
    is_hoerbert: bool  # True, wenn die Ordner 0..8 bereits existieren

    @property
    def display_name(self) -> str:
        label = self.label or "Wechseldatenträger"
        suffix = "  ✓ hörbert-Struktur" if self.is_hoerbert else ""
        return f"{self.root.rstrip(os.sep)}  {label}{suffix}"


def looks_like_hoerbert_card(root: str | os.PathLike) -> bool:
    root = Path(root)
    try:
        return all((root / name).is_dir() for name in HOERBERT_FOLDERS)
    except OSError:
        return False


def list_removable_drives() -> list[DriveInfo]:
    """Findet Wechseldatenträger (SD-Karten, USB-Sticks) unter Windows.

    Auf anderen Systemen wird eine leere Liste zurückgegeben – die Zielordner-
    Auswahl funktioniert dann trotzdem manuell.
    """
    if sys.platform != "win32":
        return []

    import ctypes

    kernel32 = ctypes.windll.kernel32
    DRIVE_REMOVABLE = 2

    # Keine "Kein Datenträger im Laufwerk"-Dialoge bei leeren Kartenlesern.
    SEM_FAILCRITICALERRORS = 0x0001
    old_mode = kernel32.SetErrorMode(SEM_FAILCRITICALERRORS)
    drives: list[DriveInfo] = []
    try:
        bitmask = kernel32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            if not bitmask & (1 << i):
                continue
            root = f"{letter}:\\"
            if kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)) != DRIVE_REMOVABLE:
                continue
            label_buf = ctypes.create_unicode_buffer(261)
            fs_buf = ctypes.create_unicode_buffer(261)
            ok = kernel32.GetVolumeInformationW(
                ctypes.c_wchar_p(root), label_buf, 261, None, None, None, fs_buf, 261
            )
            if not ok:
                continue  # Kartenleser ohne eingelegte Karte
            drives.append(DriveInfo(root, label_buf.value, looks_like_hoerbert_card(root)))
    finally:
        kernel32.SetErrorMode(old_mode)
    return drives
