"""
smtc_monitor.py
===============

Liest die Windows-Medien-Sessions (SMTC = *System Media Transport Controls*)
aus – also das, was Windows auch im Lautstärke-Overlay anzeigt: App, Titel,
Interpret, Album, Wiedergabestatus.

Backends (es wird das erste verfügbare genutzt):

1. ``winrt``  – aktuelles PyWinRT, modular installierbar, Python 3.9 – 3.13+::

       pip install winrt-runtime winrt-Windows.Foundation ^
                   winrt-Windows.Foundation.Collections winrt-Windows.Media.Control

2. ``winsdk`` – älteres Komplettpaket (nur bis etwa Python 3.12)::

       pip install winsdk

Threading
---------
Die WinRT-Aufrufe sind ``async``. Der Monitor betreibt deshalb einen eigenen
Thread mit eigener asyncio-Event-Loop und fragt die Sessions zyklisch ab
(Polling, Standard 0,25 s). Polling ist robuster als WinRT-Events (die je nach
App unzuverlässig feuern und aus fremden COM-Threads kommen); die kleine
zusätzliche Latenz gleicht der Hold-Back-Puffer des Recorders aus.

Alle Ereignisse gehen an einen ``SmtcListener`` (in der GUI: Qt-Signale).
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from dataclasses import dataclass
from typing import Optional

from hoerbert_utils import TrackMeta

log = logging.getLogger(__name__)

# GlobalSystemMediaTransportControlsSessionPlaybackStatus
_PLAYBACK_NAMES = {
    0: "Geschlossen",
    1: "Geöffnet",
    2: "Wechselt",
    3: "Gestoppt",
    4: "Wiedergabe",
    5: "Pausiert",
}

_manager_cls = None
_backend_name = ""
_import_error = ""


def _load_backend() -> None:
    """Versucht einmalig, ein WinRT-Backend zu importieren."""
    global _manager_cls, _backend_name, _import_error
    if _manager_cls is not None or _import_error:
        return
    errors = []
    if sys.platform != "win32":
        _import_error = "SMTC gibt es nur unter Windows 10/11."
        return
    try:
        from winrt.windows.media.control import (  # type: ignore
            GlobalSystemMediaTransportControlsSessionManager as manager,
        )
        _manager_cls, _backend_name = manager, "winrt"
        return
    except Exception as exc:  # noqa: BLE001 - ImportError, DLL-Fehler, ...
        errors.append(f"winrt: {exc}")
    try:
        from winsdk.windows.media.control import (  # type: ignore
            GlobalSystemMediaTransportControlsSessionManager as manager,
        )
        _manager_cls, _backend_name = manager, "winsdk"
        return
    except Exception as exc:  # noqa: BLE001
        errors.append(f"winsdk: {exc}")
    _import_error = "; ".join(errors)


def smtc_available() -> bool:
    _load_backend()
    return _manager_cls is not None


def smtc_backend_name() -> str:
    _load_backend()
    return _backend_name


def smtc_unavailable_reason() -> str:
    """Verständliche Fehlermeldung inkl. Python-Version und Installationshinweis."""
    _load_backend()
    if _manager_cls is not None:
        return ""
    py = f"{sys.version_info.major}.{sys.version_info.minor}"
    if sys.platform != "win32":
        return _import_error
    return (
        f"Weder 'winrt' noch 'winsdk' ist für Python {py} verfügbar.\n"
        "Installation (empfohlen):\n"
        "  pip install winrt-runtime winrt-Windows.Foundation "
        "winrt-Windows.Foundation.Collections winrt-Windows.Media.Control\n"
        "Alternativ (nur bis Python 3.12): pip install winsdk\n"
        f"Details: {_import_error}\n"
        "Ohne SMTC funktioniert die Stille-Erkennung weiterhin."
    )


def friendly_app_name(app_id: str) -> str:
    """``SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify`` -> ``Spotify``,
    ``chrome.exe`` -> ``chrome``, ``Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic`` -> ``ZuneMusic``."""
    if not app_id:
        return ""
    name = app_id.split("!")[-1]
    if name.lower().endswith(".exe"):
        name = name[:-4]
    name = name.split("_")[0]
    return name.split(".")[-1] or app_id


@dataclass(frozen=True)
class MediaInfo:
    app_id: str
    title: str
    artist: str
    album: str
    playback: str

    @property
    def app_name(self) -> str:
        return friendly_app_name(self.app_id)

    @property
    def key(self) -> tuple[str, str]:
        """Woran ein Trackwechsel erkannt wird: Titel + Interpret."""
        return (self.title.strip(), self.artist.strip())

    def to_meta(self) -> TrackMeta:
        return TrackMeta(self.title.strip(), self.artist.strip(), self.album.strip(), self.app_id)


class SmtcListener:
    """Ereignis-Schnittstelle (Aufrufe kommen aus dem Monitor-Thread)."""

    def on_sessions(self, app_ids: list[str]) -> None: ...
    def on_media(self, info: Optional[MediaInfo]) -> None: ...
    def on_track_changed(self, info: MediaInfo) -> None: ...
    def on_error(self, message: str) -> None: ...


class SmtcMonitor:
    """Überwacht die Medien-Sessions in einem Hintergrund-Thread.

    ``source_filter``: ``None`` = die von Windows als "aktuell" geführte Session,
    sonst ein Teilstring der App-ID (z. B. ``"Spotify"``).
    """

    def __init__(self, listener: SmtcListener, poll_interval: float = 0.25) -> None:
        self.listener = listener
        self.poll_interval = poll_interval
        self._filter: Optional[str] = None
        self._filter_lock = threading.Lock()
        self._filter_changed = False
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._current: Optional[MediaInfo] = None
        self._current_lock = threading.Lock()

    # -- API ---------------------------------------------------------------
    def start(self) -> bool:
        if not smtc_available():
            return False
        if self._thread is not None:
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._thread_main, name="SmtcMonitor", daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    def set_source_filter(self, source_filter: Optional[str]) -> None:
        with self._filter_lock:
            self._filter = source_filter or None
            self._filter_changed = True

    def current(self) -> Optional[MediaInfo]:
        with self._current_lock:
            return self._current

    # -- Thread ------------------------------------------------------------
    def _thread_main(self) -> None:
        _init_com_apartment()
        try:
            asyncio.run(self._main())
        except Exception as exc:  # noqa: BLE001
            log.exception("SMTC-Monitor beendet")
            self.listener.on_error(f"SMTC-Monitor ausgefallen: {exc}")

    async def _main(self) -> None:
        manager = None
        last_apps: list[str] = []
        last_info: Optional[MediaInfo] = None
        last_key: Optional[tuple[str, str]] = None  # letzter *nicht leerer* Titel
        error_reported = False

        while not self._stop.is_set():
            with self._filter_lock:
                source_filter = self._filter
                if self._filter_changed:
                    # Quelle gewechselt -> kein "Trackwechsel" auslösen.
                    self._filter_changed = False
                    last_key = None
            try:
                if manager is None:
                    manager = await _manager_cls.request_async()
                apps, info = await self._poll(manager, source_filter)
                error_reported = False
            except Exception as exc:  # noqa: BLE001 - WinRT wirft OSError/RuntimeError
                if not error_reported:
                    log.warning("SMTC-Abfrage fehlgeschlagen: %s", exc)
                    error_reported = True
                manager = None
                apps, info = last_apps, None

            if apps != last_apps:
                last_apps = apps
                self.listener.on_sessions(list(apps))

            if info != last_info:
                last_info = info
                with self._current_lock:
                    self._current = info
                self.listener.on_media(info)

            if info is not None and info.title.strip():
                if last_key is not None and info.key != last_key:
                    log.info("SMTC-Trackwechsel: %s -> %s", last_key, info.key)
                    self.listener.on_track_changed(info)
                last_key = info.key

            await asyncio.sleep(self.poll_interval)

    async def _poll(self, manager, source_filter: Optional[str]) -> tuple[list[str], Optional[MediaInfo]]:
        sessions = list(manager.get_sessions())
        apps = [s.source_app_user_model_id for s in sessions]

        target = None
        if source_filter:
            needle = source_filter.lower()
            for session in sessions:
                if needle in session.source_app_user_model_id.lower():
                    target = session
                    break
        else:
            target = manager.get_current_session()
        if target is None:
            return apps, None

        props = await target.try_get_media_properties_async()
        try:
            status = _PLAYBACK_NAMES.get(int(target.get_playback_info().playback_status), "?")
        except Exception:  # noqa: BLE001
            status = "?"
        info = MediaInfo(
            app_id=target.source_app_user_model_id or "",
            title=(props.title or "") if props else "",
            artist=(props.artist or props.album_artist or "") if props else "",
            album=(props.album_title or "") if props else "",
            playback=status,
        )
        return apps, info


def _init_com_apartment() -> None:
    """Initialisiert COM (MTA) für diesen Thread, falls das Backend es verlangt."""
    try:
        import winrt._winrt as _w  # type: ignore

        _w.init_apartment(_w.MTA)
    except Exception:  # noqa: BLE001 - schon initialisiert / anderes Backend
        pass
