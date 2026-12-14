"""
main_gui.py
===========

hörbert-Recorder – Hauptprogramm (PySide6-Oberfläche).

Start:  ``python main_gui.py``

Die GUI enthält selbst keine Audio- oder FFmpeg-Logik. Sie verbindet drei
Hintergrund-Komponenten über Qt-Signale (thread-sicher, "queued"):

* ``LoopbackRecorder`` (audio_recorder.py) – Mitschnitt + Track-Trennung
* ``SmtcMonitor``      (smtc_monitor.py)   – Titel/Interpret aus Windows
* ``Mp3Exporter``      (mp3_exporter.py)   – MP3-Konvertierung per FFmpeg

Jede dieser Komponenten ruft ihren "Listener" aus einem eigenen Thread auf.
Die Bridge-Klassen unten machen daraus Qt-Signale; Qt stellt sie automatisch
im GUI-Thread zu. Die Oberfläche bleibt dadurch jederzeit bedienbar.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Optional

import time

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from audio_recorder import (
    FinishedTrack,
    LoopbackDevice,
    LoopbackRecorder,
    SessionSettings,
    SessionState,
    SplitReason,
    StatusUpdate,
    StopReason,
    backend_available,
    list_loopback_devices,
    pick_virtual_device,
)
from hoerbert_utils import (
    HOERBERT_FOLDERS,
    NAMING_SCHEMES,
    TrackMeta,
    build_track_filename,
    format_duration,
    format_size,
    list_removable_drives,
    looks_like_ad,
    next_free_track_number,
    unique_path,
)
from level_meter import LevelMeter
from mp3_exporter import (
    ExportJob,
    ExportResult,
    Mp3Exporter,
    MP3_BITRATE,
    LOUDNORM_I,
    ffmpeg_has_libmp3lame,
    ffmpeg_version,
    find_ffmpeg,
)
from smtc_monitor import (
    MediaInfo,
    SmtcMonitor,
    friendly_app_name,
    smtc_available,
    smtc_backend_name,
    smtc_unavailable_reason,
)

APP_NAME = "hörbert-Recorder"
APP_VERSION = "1.0"
log = logging.getLogger("hoerbert")

# Farben der Schnellwahl-Tasten 0–8 (frei gewählt, gut unterscheidbar)
FOLDER_COLORS = ["#e74c3c", "#e67e22", "#f1c40f", "#2ecc71", "#1abc9c",
                 "#3498db", "#9b59b6", "#e84393", "#7f8c8d"]

COL_NO, COL_TITLE, COL_FILE, COL_DURATION, COL_SIZE, COL_STATUS = range(6)

SPOTIFY_FILTER = "Spotify"
VBCABLE_URL = "https://vb-audio.com/Cable/"
MIXER_URI = "ms-settings:apps-volume"   # Windows: Lautstärkemixer / App-Geräteeinstellungen
ROUTING_WARN_AFTER_S = 6.0              # Spotify spielt, aber am Kabel kommt nichts an


class SpotifySetupDialog(QDialog):
    """Schritt-für-Schritt-Anleitung: Spotify auf ein virtuelles Kabel umleiten."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nur Spotify aufnehmen – unhörbar")
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        text = QLabel(
            "<h3>Nur Spotify aufnehmen, ohne dass es aus den Lautsprechern kommt</h3>"
            "<p>Spotify gibt seinen Ton auf ein <b>virtuelles Audiokabel</b> aus, das man nicht hört. "
            "Dieses Programm nimmt nur dieses Kabel auf. Systemklänge, Spiele, YouTube usw. laufen "
            "weiter ganz normal über deine Lautsprecher und landen <b>nicht</b> in der Aufnahme.</p>"
            "<ol>"
            "<li><b>VB-CABLE installieren</b> (kostenlos): ZIP laden, entpacken, "
            "<code>VBCABLE_Setup_x64.exe</code> per Rechtsklick <i>als Administrator</i> ausführen, "
            "„Install Driver“ klicken, danach den PC neu starten.</li>"
            "<li>Prüfen, dass unter <i>Einstellungen → System → Sound</i> weiterhin deine "
            "<b>Lautsprecher bzw. dein Kopfhörer</b> als Ausgabe eingestellt sind, "
            "<b>nicht</b> „CABLE Input“. Der Installer stellt das Kabel manchmal als Standard ein.</li>"
            "<li>Spotify starten und kurz etwas abspielen, damit es im Lautstärkemixer erscheint.</li>"
            "<li><b>Lautstärkemixer öffnen</b> (Button unten). Bei Windows 11 heißt er "
            "<i>System → Sound → Lautstärkemixer</i>, bei Windows 10 <i>App-Lautstärke- und "
            "Geräteeinstellungen</i>. Dort bei <b>Spotify</b> als Ausgabegerät "
            "<b>„CABLE Input (VB-Audio Virtual Cable)“</b> wählen.</li>"
            "<li><b>Spotify einmal komplett beenden</b> (auch im Infobereich) und neu starten. "
            "Erst dann wird die Umleitung zuverlässig übernommen.</li>"
            "<li>Hier <b>„Nur Spotify aufnehmen“</b> anhaken. Das Programm wählt das Kabel "
            "automatisch. Spielt Spotify, schlägt die Pegelanzeige aus, die Lautsprecher bleiben aber "
            "stumm. Dann ist alles richtig eingestellt.</li>"
            "</ol>"
            "<p><b>Empfohlene Spotify-Einstellungen:</b> Songs überblenden (Crossfade) <i>aus</i>, "
            "Automix <i>aus</i>, Spotify-Lautstärke auf <i>100 %</i>, Audioqualität „Sehr hoch“ "
            "(Premium). „Lautstärke normalisieren“ in Spotify darf aus sein, weil dieses Programm selbst "
            "normalisiert.</p>"
            "<p><b>Hinweise:</b> Aufgenommen wird in Echtzeit, eine Stunde Musik dauert also eine "
            "Stunde. Während der Aufnahme nicht vorspulen, sonst wird der Song unvollständig "
            "gespeichert. Um Spotify wieder normal zu hören, im Lautstärkemixer bei Spotify "
            "„Standard“ einstellen.</p>"
        )
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(text)

        buttons = QHBoxLayout()
        dl = QPushButton("1. VB-CABLE-Downloadseite öffnen")
        dl.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(VBCABLE_URL)))
        mixer = QPushButton("4. Lautstärkemixer öffnen")
        mixer.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(MIXER_URI)))
        buttons.addWidget(dl)
        buttons.addWidget(mixer)
        lay.addLayout(buttons)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(self.reject)
        box.accepted.connect(self.accept)
        lay.addWidget(box)


# ===========================================================================
# Bridges: Listener-Aufrufe aus Hintergrund-Threads -> Qt-Signale
# ===========================================================================
class RecorderBridge(QObject):
    level = Signal(float, float)
    status = Signal(object)                 # StatusUpdate
    track_finished = Signal(object)         # FinishedTrack
    track_discarded = Signal(int, float, str)
    session_ended = Signal(str)
    error = Signal(str)

    # Listener-Schnittstelle (wird vom Audio-Worker-Thread aufgerufen)
    def on_level(self, left_db, right_db): self.level.emit(left_db, right_db)
    def on_status(self, status): self.status.emit(status)
    def on_track_finished(self, track): self.track_finished.emit(track)
    def on_track_discarded(self, no, secs, reason): self.track_discarded.emit(no, secs, reason)
    def on_session_ended(self, reason): self.session_ended.emit(reason)
    def on_error(self, message): self.error.emit(message)


class SmtcBridge(QObject):
    sessions = Signal(list)
    media = Signal(object)                  # MediaInfo | None
    track_changed = Signal(object)          # MediaInfo
    error = Signal(str)

    def on_sessions(self, app_ids): self.sessions.emit(app_ids)
    def on_media(self, info): self.media.emit(info)
    def on_track_changed(self, info): self.track_changed.emit(info)
    def on_error(self, message): self.error.emit(message)


class ExportBridge(QObject):
    started = Signal(object)                # ExportJob
    finished = Signal(object)               # ExportResult
    failed = Signal(object, str)            # ExportJob, Fehlertext


# ===========================================================================
# Hauptfenster
# ===========================================================================
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} – Systemaudio für den hörbert aufnehmen")
        self.settings = QSettings("hoerbert-recorder", "HoerbertRecorder")

        # --- Hintergrund-Komponenten ----------------------------------------
        self.rec_bridge = RecorderBridge()
        self.recorder = LoopbackRecorder(self.rec_bridge)

        self.smtc_bridge = SmtcBridge()
        self.smtc = SmtcMonitor(self.smtc_bridge)
        self._smtc_info: Optional[MediaInfo] = None

        self.export_bridge = ExportBridge()
        self.exporter: Optional[Mp3Exporter] = None
        self.ffmpeg_path: Optional[str] = None

        # --- Session-Zustand -------------------------------------------------
        self._devices: list[LoopbackDevice] = []
        self._session_active = False
        self._stopping = False
        self._session_folder: Optional[Path] = None
        self._session_prefix = ""
        self._session_scheme = "nr_prefix"
        self._session_normalize = True
        self._session_temp: Optional[Path] = None
        self._session_saved = 0
        self._session_failed = 0
        self._session_end_reason = ""
        self._rows: dict[int, int] = {}       # Track-Nr. -> Tabellenzeile
        self._durations: dict[int, float] = {}  # Track-Nr. -> Dauer (s)
        self._quit_when_done = False
        self._force_quit = False
        self._card_root: Optional[str] = None
        self._last_signal_time = time.monotonic()   # zuletzt Pegel über der Schwelle
        self._next_file_no = 1                      # nächste Datei-Nummer der Session
        self._skipped = 0                           # verworfene Werbe-Tracks

        self._build_ui()
        self._connect_signals()
        self._load_settings()

        self.refresh_devices()
        self._check_ffmpeg(show_dialog=False)
        self._init_smtc()
        self.refresh_drives()

        self._drive_timer = QTimer(self)
        self._drive_timer.setInterval(4000)
        self._drive_timer.timeout.connect(self._auto_refresh_drives)
        self._drive_timer.start()

        # Prüft im Spotify-Modus, ob Spotify wirklich auf das Kabel ausgibt.
        self._routing_timer = QTimer(self)
        self._routing_timer.setInterval(1000)
        self._routing_timer.timeout.connect(self._update_route_hint)
        self._routing_timer.start()

        if getattr(self, "_spotify_mode_saved", False):
            self.spotify_check.setChecked(True)
        self._update_controls()
        self._set_status("Bereit – Gerät wählen, Ziel festlegen und „Aufnahme starten“ klicken.", "idle")
        QTimer.singleShot(300, self._startup_checks)

    # =======================================================================
    # Aufbau der Oberfläche
    # =======================================================================
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 8)
        root.setSpacing(10)

        columns = QHBoxLayout()
        columns.setSpacing(10)
        left = QVBoxLayout()
        right = QVBoxLayout()
        left.setSpacing(10)
        right.setSpacing(10)
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        root.addLayout(columns)

        left.addWidget(self._build_audio_group())
        left.addWidget(self._build_smtc_group())
        left.addStretch(1)
        right.addWidget(self._build_target_group())
        right.addWidget(self._build_detection_group())
        right.addStretch(1)

        root.addWidget(self._build_control_bar())
        root.addWidget(self._build_track_table(), 1)

        # Menü
        menu = self.menuBar().addMenu("&Hilfe")
        act_ffmpeg = QAction("FFmpeg erneut prüfen", self)
        act_ffmpeg.triggered.connect(lambda: self._check_ffmpeg(show_dialog=True))
        menu.addAction(act_ffmpeg)
        act_log = QAction("Protokolldatei öffnen", self)
        act_log.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG_FILE))))
        menu.addAction(act_log)
        act_about = QAction("Über …", self)
        act_about.triggered.connect(self._show_about)
        menu.addAction(act_about)

        self.ffmpeg_label = QLabel()
        self.statusBar().addPermanentWidget(self.ffmpeg_label)

    def _build_audio_group(self) -> QGroupBox:
        box = QGroupBox("Audioquelle (WASAPI-Loopback)")
        lay = QVBoxLayout(box)
        row = QHBoxLayout()
        self.device_combo = QComboBox()
        self.device_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.device_combo.setToolTip("Ausgabegerät, dessen Ton aufgenommen wird (★ = Windows-Standard)")
        self.device_refresh = QToolButton()
        self.device_refresh.setText("⟳")
        self.device_refresh.setToolTip("Geräteliste aktualisieren")
        row.addWidget(self.device_combo)
        row.addWidget(self.device_refresh)
        lay.addLayout(row)

        self.meter = LevelMeter()
        lay.addWidget(self.meter)
        self.level_label = QLabel("Pegel: – dBFS   (orange Linie = Stille-Schwelle)")
        self.level_label.setObjectName("hint")
        lay.addWidget(self.level_label)

        spotify_row = QHBoxLayout()
        self.spotify_check = QCheckBox("Nur Spotify aufnehmen (virtuelles Kabel, unhörbar)")
        self.spotify_check.setToolTip(
            "Nimmt nur das virtuelle Audiokabel auf, auf das Spotify ausgibt.\n"
            "Systemklänge und Spiele landen nicht in der Aufnahme, und über die Lautsprecher ist nichts zu hören."
        )
        self.spotify_help = QPushButton("Einrichtung …")
        self.spotify_help.setToolTip("Anleitung: VB-CABLE installieren und Spotify umleiten")
        spotify_row.addWidget(self.spotify_check, 1)
        spotify_row.addWidget(self.spotify_help)
        lay.addLayout(spotify_row)

        self.ad_check = QCheckBox("Spotify-Werbung verwerfen (Free-Konto)")
        self.ad_check.setToolTip(
            "Tracks, deren SMTC-Titel nach Werbung aussieht (\"Advertisement\", \"Spotify\" …),\n"
            "werden nicht gespeichert. Heuristik – setzt die SMTC-Trackwechsel-Erkennung voraus."
        )
        lay.addWidget(self.ad_check)

        self.route_label = QLabel()
        self.route_label.setWordWrap(True)
        self.route_label.hide()
        lay.addWidget(self.route_label)
        return box

    def _build_smtc_group(self) -> QGroupBox:
        box = QGroupBox("Medien-Session (Windows SMTC)")
        lay = QVBoxLayout(box)

        row = QHBoxLayout()
        row.addWidget(QLabel("Quelle:"))
        self.source_combo = QComboBox()
        self.source_combo.setEditable(True)
        self.source_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.source_combo.setToolTip(
            "„Automatisch“ = die von Windows als aktiv geführte Session.\n"
            "Oder eine App wählen bzw. einen Teil ihres Namens eintippen (z. B. Spotify)."
        )
        self.source_combo.addItem("Automatisch (aktive Session)", "")
        self.source_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row.addWidget(self.source_combo)
        lay.addLayout(row)

        grid = QFormLayout()
        grid.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.smtc_app = QLabel("–")
        self.smtc_artist = QLabel("–")
        self.smtc_album = QLabel("–")
        self.smtc_title = QLabel("–")
        self.smtc_title.setObjectName("smtcTitle")
        for lbl in (self.smtc_app, self.smtc_artist, self.smtc_album, self.smtc_title):
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lbl.setWordWrap(True)
        grid.addRow("App:", self.smtc_app)
        grid.addRow("Interpret:", self.smtc_artist)
        grid.addRow("Album:", self.smtc_album)
        grid.addRow("Titel:", self.smtc_title)
        lay.addLayout(grid)

        self.smtc_error = QLabel()
        self.smtc_error.setObjectName("error")
        self.smtc_error.setWordWrap(True)
        self.smtc_error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.smtc_error.hide()
        lay.addWidget(self.smtc_error)

        self.split_button = QPushButton("✂  Manueller Split")
        self.split_button.setToolTip("Aktuellen Track sofort beenden und einen neuen beginnen")
        lay.addWidget(self.split_button)
        return box

    def _build_target_group(self) -> QGroupBox:
        box = QGroupBox("Ziel && Dateinamen")
        lay = QVBoxLayout(box)
        form = QFormLayout()

        self.prefix_edit = QLineEdit()
        self.prefix_edit.setPlaceholderText("z. B. Kapitel oder Hoerspielname")
        self.prefix_edit.setMaxLength(60)
        form.addRow("Präfix:", self.prefix_edit)

        self.naming_combo = QComboBox()
        for key, text in NAMING_SCHEMES:
            self.naming_combo.addItem(text, key)
        form.addRow("Schema:", self.naming_combo)

        self.preview_label = QLabel()
        self.preview_label.setObjectName("hint")
        form.addRow("Vorschau:", self.preview_label)

        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("Zielordner wählen …")
        self.folder_browse = QPushButton("Durchsuchen …")
        self.folder_open = QToolButton()
        self.folder_open.setText("📂")
        self.folder_open.setToolTip("Zielordner im Explorer öffnen")
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(self.folder_browse)
        folder_row.addWidget(self.folder_open)
        form.addRow("Zielordner:", folder_row)
        lay.addLayout(form)

        # hörbert-Schnellauswahl
        card_box = QGroupBox("hörbert-SD-Karte – Schnellauswahl Ordner 0–8")
        card_box.setObjectName("subBox")
        card = QVBoxLayout(card_box)
        drive_row = QHBoxLayout()
        self.drive_combo = QComboBox()
        self.drive_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.drive_refresh = QToolButton()
        self.drive_refresh.setText("⟳")
        self.drive_refresh.setToolTip("Laufwerke neu suchen")
        self.drive_pick = QToolButton()
        self.drive_pick.setText("…")
        self.drive_pick.setToolTip("Kartenwurzel manuell wählen (z. B. wenn der Kartenleser nicht als Wechseldatenträger erscheint)")
        drive_row.addWidget(self.drive_combo, 1)
        drive_row.addWidget(self.drive_refresh)
        drive_row.addWidget(self.drive_pick)
        card.addLayout(drive_row)

        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        self.folder_buttons = QButtonGroup(self)
        self.folder_buttons.setExclusive(True)
        for i, name in enumerate(HOERBERT_FOLDERS):
            btn = QPushButton(name)
            btn.setCheckable(True)
            btn.setFixedSize(36, 36)
            btn.setObjectName("folderButton")
            btn.setStyleSheet(
                f"QPushButton#folderButton {{ background:{FOLDER_COLORS[i]}; color:white; font-weight:bold;"
                f" border-radius:18px; border:2px solid transparent; }}"
                f"QPushButton#folderButton:checked {{ border:3px solid #1d232a; }}"
                f"QPushButton#folderButton:disabled {{ background:#cfd4da; color:#f4f6f8; }}"
            )
            btn.setToolTip(f"Zielordner = <Karte>\\{name}")
            self.folder_buttons.addButton(btn, i)
            buttons.addWidget(btn)
        buttons.addStretch(1)
        card.addLayout(buttons)
        lay.addWidget(card_box)

        self.normalize_check = QCheckBox(f"Lautstärke normalisieren ({LOUDNORM_I:g} LUFS, EBU R128)")
        self.normalize_check.setToolTip(
            "Zwei-Pass-loudnorm: alle Tracks klingen auf dem hörbert gleich laut.\n"
            "Die Konvertierung dauert dadurch etwa doppelt so lange (läuft im Hintergrund)."
        )
        lay.addWidget(self.normalize_check)
        return box

    def _build_detection_group(self) -> QGroupBox:
        box = QGroupBox("Track-Erkennung")
        lay = QVBoxLayout(box)
        self.smtc_check = QCheckBox("SMTC-Trackwechsel nutzen (Titel/Interpret)")
        self.silence_check = QCheckBox("Stille-Split als Fallback (Hybrid-Modus)")
        lay.addWidget(self.smtc_check)
        lay.addWidget(self.silence_check)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)

        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(-90.0, -10.0)
        self.threshold_spin.setSingleStep(1.0)
        self.threshold_spin.setDecimals(0)
        self.threshold_spin.setSuffix(" dBFS")
        self.threshold_spin.setToolTip("Unterhalb dieses Pegels gilt Audio als Stille")

        self.pause_spin = QDoubleSpinBox()
        self.pause_spin.setRange(0.3, 30.0)
        self.pause_spin.setSingleStep(0.1)
        self.pause_spin.setDecimals(1)
        self.pause_spin.setSuffix(" s")
        self.pause_spin.setToolTip("So lange Stille beendet einen Track")

        self.autostop_spin = QSpinBox()
        self.autostop_spin.setRange(3, 3600)
        self.autostop_spin.setSuffix(" s")
        self.autostop_spin.setToolTip("So lange ohne Audio beendet die ganze Aufnahme-Session")

        self.minlen_spin = QDoubleSpinBox()
        self.minlen_spin.setRange(0.0, 120.0)
        self.minlen_spin.setSingleStep(0.5)
        self.minlen_spin.setDecimals(1)
        self.minlen_spin.setSuffix(" s")
        self.minlen_spin.setToolTip("Kürzere Schnipsel (Klicks, Werbe-Jingles …) werden verworfen")

        self.lookback_spin = QDoubleSpinBox()
        self.lookback_spin.setRange(0.5, 6.0)
        self.lookback_spin.setSingleStep(0.5)
        self.lookback_spin.setDecimals(1)
        self.lookback_spin.setSuffix(" s")
        self.lookback_spin.setToolTip(
            "Ringpuffer für verspätete SMTC-Ereignisse: Der Schnitt wird an der\n"
            "leisesten Stelle innerhalb dieser Zeitspanne gesetzt."
        )

        fields = [
            ("Stille-Schwelle:", self.threshold_spin),
            ("Pausenlänge:", self.pause_spin),
            ("Auto-Stopp nach:", self.autostop_spin),
            ("Mindestlänge:", self.minlen_spin),
            ("SMTC-Vorlauf:", self.lookback_spin),
        ]
        for i, (label, widget) in enumerate(fields):
            r, c = divmod(i, 2)
            grid.addWidget(QLabel(label), r, c * 2, Qt.AlignmentFlag.AlignRight)
            grid.addWidget(widget, r, c * 2 + 1)
        lay.addLayout(grid)
        return box

    def _build_control_bar(self) -> QWidget:
        bar = QWidget()
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(0, 0, 0, 0)
        self.start_button = QPushButton("●  Aufnahme starten")
        self.start_button.setObjectName("startButton")
        self.start_button.setMinimumHeight(48)
        self.start_button.setMinimumWidth(220)
        lay.addWidget(self.start_button)

        status_col = QVBoxLayout()
        self.status_label = QLabel()
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(30)
        self.export_label = QLabel()
        self.export_label.setObjectName("hint")
        status_col.addWidget(self.status_label)
        status_col.addWidget(self.export_label)
        lay.addLayout(status_col, 1)
        return bar

    def _build_track_table(self) -> QWidget:
        box = QGroupBox("Tracks dieser Session")
        lay = QVBoxLayout(box)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Nr.", "Titel", "Datei", "Dauer", "Größe", "Status"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NO, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_TITLE, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_FILE, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_DURATION, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_SIZE, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_STATUS, QHeaderView.ResizeMode.ResizeToContents)
        self.table.doubleClicked.connect(self._open_track_file)
        lay.addWidget(self.table)
        self.summary_label = QLabel()
        self.summary_label.setObjectName("hint")
        lay.addWidget(self.summary_label)
        return box

    # =======================================================================
    # Signale verbinden
    # =======================================================================
    def _connect_signals(self) -> None:
        # Bedienelemente
        self.device_combo.currentIndexChanged.connect(self._on_device_selected)
        self.device_refresh.clicked.connect(self.refresh_devices)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        self.source_combo.lineEdit().editingFinished.connect(self._on_source_changed)
        self.split_button.clicked.connect(self._on_manual_split)
        self.prefix_edit.textChanged.connect(self._update_preview)
        self.naming_combo.currentIndexChanged.connect(self._update_preview)
        self.folder_edit.textChanged.connect(self._on_folder_text_changed)
        self.folder_browse.clicked.connect(self._browse_folder)
        self.folder_open.clicked.connect(self._open_folder)
        self.drive_combo.currentIndexChanged.connect(self._on_drive_selected)
        self.drive_refresh.clicked.connect(self.refresh_drives)
        self.drive_pick.clicked.connect(self._pick_card_root)
        self.folder_buttons.idClicked.connect(self._on_folder_button)
        self.threshold_spin.valueChanged.connect(self.meter.set_threshold)
        self.spotify_check.toggled.connect(self._on_spotify_mode_toggled)
        self.spotify_help.clicked.connect(lambda: SpotifySetupDialog(self).exec())
        self.smtc_check.toggled.connect(self._update_controls)
        self.silence_check.toggled.connect(self._update_controls)
        self.start_button.clicked.connect(self._on_start_stop)

        # Recorder (Audio-Worker-Thread -> GUI)
        b = self.rec_bridge
        b.level.connect(self._on_level)
        b.status.connect(self._on_status)
        b.track_finished.connect(self._on_track_finished)
        b.track_discarded.connect(self._on_track_discarded)
        b.session_ended.connect(self._on_session_ended)
        b.error.connect(self._on_recorder_error)

        # SMTC (Monitor-Thread -> GUI)
        s = self.smtc_bridge
        s.sessions.connect(self._on_smtc_sessions)
        s.media.connect(self._on_smtc_media)
        s.track_changed.connect(self._on_smtc_track_changed)
        s.error.connect(lambda msg: self._show_smtc_error(msg))

        # Exporter (Export-Thread -> GUI)
        e = self.export_bridge
        e.started.connect(self._on_export_started)
        e.finished.connect(self._on_export_finished)
        e.failed.connect(self._on_export_failed)

    # =======================================================================
    # Einstellungen
    # =======================================================================
    def _load_settings(self) -> None:
        st = self.settings
        defaults = SessionSettings()
        self.prefix_edit.setText(st.value("prefix", "Hoerspiel"))
        idx = self.naming_combo.findData(st.value("naming", "nr_prefix"))
        self.naming_combo.setCurrentIndex(max(0, idx))
        self.folder_edit.setText(st.value("folder", str(Path.home() / "Music" / "hoerbert")))
        self.threshold_spin.setValue(float(st.value("threshold", defaults.threshold_db)))
        self.pause_spin.setValue(float(st.value("pause", defaults.split_silence_s)))
        self.autostop_spin.setValue(int(float(st.value("autostop", defaults.autostop_s))))
        self.minlen_spin.setValue(float(st.value("minlen", defaults.min_track_s)))
        self.lookback_spin.setValue(float(st.value("lookback", defaults.lookback_s)))
        self.normalize_check.setChecked(_to_bool(st.value("normalize", True)))
        self.smtc_check.setChecked(_to_bool(st.value("use_smtc", True)))
        self.ad_check.setChecked(_to_bool(st.value("skip_ads", True)))
        self._spotify_mode_saved = _to_bool(st.value("spotify_mode", False))
        self.silence_check.setChecked(_to_bool(st.value("use_silence", True)))
        source = st.value("smtc_source", "")
        if source:
            self.source_combo.addItem(source, source)
            self.source_combo.setCurrentIndex(self.source_combo.count() - 1)
        geometry = st.value("geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        else:
            self.resize(1080, 860)
        self.meter.set_threshold(self.threshold_spin.value())
        self._update_preview()

    def _save_settings(self) -> None:
        st = self.settings
        st.setValue("prefix", self.prefix_edit.text())
        st.setValue("naming", self.naming_combo.currentData())
        st.setValue("folder", self.folder_edit.text())
        st.setValue("threshold", self.threshold_spin.value())
        st.setValue("pause", self.pause_spin.value())
        st.setValue("autostop", self.autostop_spin.value())
        st.setValue("minlen", self.minlen_spin.value())
        st.setValue("lookback", self.lookback_spin.value())
        st.setValue("normalize", self.normalize_check.isChecked())
        st.setValue("use_smtc", self.smtc_check.isChecked())
        st.setValue("use_silence", self.silence_check.isChecked())
        st.setValue("smtc_source", self._source_filter() or "")
        dev = self._selected_device()
        if dev:
            st.setValue("device", dev.name)
        st.setValue("spotify_mode", self.spotify_check.isChecked())
        st.setValue("skip_ads", self.ad_check.isChecked())
        st.setValue("geometry", self.saveGeometry())

    # =======================================================================
    # Start-Prüfungen
    # =======================================================================
    def _startup_checks(self) -> None:
        problems = []
        if not backend_available():
            problems.append(
                "• PyAudioWPatch fehlt – ohne dieses Paket ist keine Aufnahme möglich.\n"
                "   pip install PyAudioWPatch"
            )
        if not self.ffmpeg_path:
            problems.append(
                "• ffmpeg.exe wurde weder im Programmordner noch im System-PATH gefunden.\n"
                "   Download: https://www.gyan.dev/ffmpeg/builds/ (\"release essentials\")\n"
                "   ffmpeg.exe aus dem Ordner bin\\ neben main_gui.py bzw. die .exe kopieren."
            )
        elif not ffmpeg_has_libmp3lame(self.ffmpeg_path):
            problems.append("• Das gefundene FFmpeg enthält keinen MP3-Encoder (libmp3lame).")
        if not smtc_available():
            problems.append("• SMTC (Titel-Erkennung) ist nicht verfügbar:\n   " +
                            smtc_unavailable_reason().replace("\n", "\n   "))
        if problems:
            QMessageBox.warning(self, f"{APP_NAME} – Hinweise beim Start", "\n\n".join(problems))

    def _check_ffmpeg(self, show_dialog: bool) -> None:
        self.ffmpeg_path = find_ffmpeg()
        if self.ffmpeg_path:
            version = ffmpeg_version(self.ffmpeg_path)
            self.ffmpeg_label.setText(f"FFmpeg ✓  {Path(self.ffmpeg_path).name}")
            self.ffmpeg_label.setToolTip(f"{self.ffmpeg_path}\n{version}")
            if self.exporter is None:
                self.exporter = Mp3Exporter(
                    self.ffmpeg_path,
                    on_started=self.export_bridge.started.emit,
                    on_finished=self.export_bridge.finished.emit,
                    on_failed=self.export_bridge.failed.emit,
                )
            if show_dialog:
                QMessageBox.information(self, "FFmpeg", f"FFmpeg gefunden:\n{self.ffmpeg_path}\n\n{version}")
        else:
            self.ffmpeg_label.setText("⚠ FFmpeg nicht gefunden")
            self.ffmpeg_label.setToolTip("ffmpeg.exe in den Programmordner legen oder in den PATH aufnehmen")
            if show_dialog:
                QMessageBox.warning(self, "FFmpeg", "ffmpeg.exe wurde nicht gefunden.")
        self._update_controls()

    def _init_smtc(self) -> None:
        if smtc_available():
            self.smtc.set_source_filter(self._source_filter())
            self.smtc.start()
            self.smtc_check.setToolTip(f"Backend: {smtc_backend_name()}")
        else:
            self.smtc_check.setChecked(False)
            self.smtc_check.setEnabled(False)
            self.source_combo.setEnabled(False)
            self._show_smtc_error(smtc_unavailable_reason())

    def _show_smtc_error(self, message: str) -> None:
        self.smtc_error.setText("⚠ " + message)
        self.smtc_error.show()

    # =======================================================================
    # Geräte
    # =======================================================================
    def refresh_devices(self) -> None:
        if self._session_active:
            return
        wanted = self.settings.value("device", "")
        current = self._selected_device()
        if current:
            wanted = current.name
        try:
            self._devices = list_loopback_devices()
        except RuntimeError as exc:
            self._devices = []
            self.device_combo.blockSignals(True)
            self.device_combo.clear()
            self.device_combo.addItem("Keine Aufnahme möglich – siehe Hinweis")
            self.device_combo.blockSignals(False)
            self.meter.set_active(False)
            self.level_label.setText(str(exc).splitlines()[0])
            self._update_controls()
            return

        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        select = 0
        for i, dev in enumerate(self._devices):
            self.device_combo.addItem(dev.display_name, dev.index)
            self.device_combo.setItemData(i, f"{dev.name}\n{dev.sample_rate} Hz, {dev.channels} Kanäle",
                                          Qt.ItemDataRole.ToolTipRole)
            if wanted and dev.name == wanted:
                select = i
        self.device_combo.blockSignals(False)
        if self._devices:
            self.device_combo.setCurrentIndex(select)
            self._on_device_selected(select)
        else:
            self.device_combo.addItem("Kein Loopback-Gerät gefunden")
            self.meter.set_active(False)
        self._update_controls()

    def _selected_device(self) -> Optional[LoopbackDevice]:
        i = self.device_combo.currentIndex()
        if 0 <= i < len(self._devices):
            return self._devices[i]
        return None

    def _on_device_selected(self, _index: int) -> None:
        dev = self._selected_device()
        if dev is None or self._session_active:
            return
        if self.recorder.device is not None and self.recorder.device.index == dev.index:
            return
        try:
            self.recorder.open_device(dev)
            self.meter.set_active(True)
            self.level_label.setText(f"{dev.sample_rate} Hz · {dev.channels} Kanäle   (orange Linie = Stille-Schwelle)")
        except RuntimeError as exc:
            self.meter.set_active(False)
            self.level_label.setText("Gerät konnte nicht geöffnet werden")
            QMessageBox.critical(self, "Audiogerät", str(exc))
        self._last_signal_time = time.monotonic()
        self._update_route_hint()
        self._update_controls()

    def _on_level(self, left_db: float, right_db: float) -> None:
        self.meter.set_levels(left_db, right_db)
        if max(left_db, right_db) > self.threshold_spin.value():
            self._last_signal_time = time.monotonic()

    # =======================================================================
    # Spotify-Modus (virtuelles Kabel)
    # =======================================================================
    def _on_spotify_mode_toggled(self, enabled: bool) -> None:
        if enabled:
            device = pick_virtual_device(self._devices)
            if device is None:
                self.refresh_devices()
                device = pick_virtual_device(self._devices)
            if device is None:
                self.spotify_check.blockSignals(True)
                self.spotify_check.setChecked(False)
                self.spotify_check.blockSignals(False)
                QMessageBox.information(
                    self, "Kein virtuelles Audiokabel gefunden",
                    "Für „Nur Spotify aufnehmen“ wird ein virtuelles Audiokabel benötigt "
                    "(z. B. das kostenlose VB-CABLE).\n\nDie folgende Anleitung zeigt die Einrichtung.",
                )
                SpotifySetupDialog(self).exec()
                return
            idx = self._devices.index(device)
            self.device_combo.setCurrentIndex(idx)
            # Medien-Quelle fest auf Spotify stellen
            found = self.source_combo.findText(SPOTIFY_FILTER, Qt.MatchFlag.MatchFixedString)
            if found < 0:
                self.source_combo.addItem(SPOTIFY_FILTER, SPOTIFY_FILTER)
                found = self.source_combo.count() - 1
            self.source_combo.setCurrentIndex(found)
            self._on_source_changed()
            # Spotify liefert Interpret + Titel -> lesbare Dateinamen
            scheme_idx = self.naming_combo.findData("artist_title")
            if scheme_idx >= 0:
                self.naming_combo.setCurrentIndex(scheme_idx)
        else:
            self.source_combo.setCurrentIndex(0)
            self._on_source_changed()
        self._last_signal_time = time.monotonic()
        self._update_route_hint()
        self._update_controls()

    def _update_route_hint(self) -> None:
        """Zeigt, was mit dem gewählten Gerät aufgenommen wird – und warnt bei
        falschem Routing."""
        dev = self._selected_device()
        if dev is None:
            self.route_label.hide()
            return
        warn = ok = ""
        if dev.is_virtual and dev.is_default:
            warn = (f"⚠ „{dev.clean_name}“ ist Windows-Standardgerät – dann landen ALLE Sounds auf dem Kabel. "
                    "In den Windows-Soundeinstellungen wieder die Lautsprecher als Ausgabe wählen.")
        elif self.spotify_check.isChecked():
            info = self._smtc_info
            spotify_playing = (info is not None and SPOTIFY_FILTER.lower() in info.app_id.lower()
                               and info.playback == "Wiedergabe")
            silent_for = time.monotonic() - self._last_signal_time
            if spotify_playing and silent_for > ROUTING_WARN_AFTER_S:
                warn = (f"⚠ Spotify spielt, aber auf „{dev.clean_name}“ kommt kein Ton an. Im Lautstärkemixer "
                        "bei Spotify das Ausgabegerät „CABLE Input“ wählen und Spotify neu starten "
                        "(„Einrichtung …“).")
            else:
                ok = (f"✓ Es wird nur aufgenommen, was auf „{dev.clean_name}“ ausgegeben wird (Spotify). "
                      "Über die Lautsprecher ist nichts zu hören.")
        elif dev.is_default:
            warn = ("⚠ Windows-Standardgerät: Systemklänge, Spiele, Browser usw. werden mit aufgenommen. "
                    "Für eine reine Spotify-Aufnahme „Nur Spotify aufnehmen“ verwenden.")
        text = warn or ok
        self.route_label.setObjectName("error" if warn else "okHint")
        self.route_label.style().unpolish(self.route_label)
        self.route_label.style().polish(self.route_label)
        self.route_label.setText(text)
        self.route_label.setVisible(bool(text))

    # =======================================================================
    # Zielordner / SD-Karte
    # =======================================================================
    def _update_preview(self) -> None:
        title = (self._smtc_info.title if self._smtc_info else "") or "Titel"
        artist = (self._smtc_info.artist if self._smtc_info else "") or "Interpret"
        name = build_track_filename(1, self.prefix_edit.text(), title,
                                    self.naming_combo.currentData() or "nr_prefix", artist=artist)
        self.preview_label.setText(name)

    def _browse_folder(self) -> None:
        start = self.folder_edit.text() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Zielordner wählen", start)
        if folder:
            self.folder_edit.setText(os.path.normpath(folder))

    def _open_folder(self) -> None:
        folder = Path(self.folder_edit.text())
        if folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:
            QMessageBox.information(self, "Zielordner", "Der Ordner existiert (noch) nicht.\n"
                                    "Er wird beim Start der Aufnahme angelegt.")

    def _on_folder_text_changed(self, text: str) -> None:
        # Schnellwahl-Taste nur markieren, wenn der Pfad genau <Karte>\N ist.
        checked = None
        if self._card_root:
            path = Path(text)
            for i, name in enumerate(HOERBERT_FOLDERS):
                if path == Path(self._card_root) / name:
                    checked = i
        self.folder_buttons.setExclusive(False)
        for btn in self.folder_buttons.buttons():
            btn.setChecked(self.folder_buttons.id(btn) == checked)
        self.folder_buttons.setExclusive(True)

    def refresh_drives(self) -> None:
        drives = list_removable_drives()
        current = self.drive_combo.currentData()
        self.drive_combo.blockSignals(True)
        self.drive_combo.clear()
        self.drive_combo.addItem("– keine Karte gewählt –", None)
        for drive in drives:
            self.drive_combo.addItem(drive.display_name, drive.root)
        manual = self.settings.value("card_root_manual", "")
        if manual and all(d.root != manual for d in drives) and Path(manual).is_dir():
            self.drive_combo.addItem(f"{manual}  (manuell)", manual)
        idx = self.drive_combo.findData(current) if current else -1
        if idx < 0:
            # Bevorzugt eine Karte mit hörbert-Struktur automatisch wählen.
            hoerbert = [d for d in drives if d.is_hoerbert]
            idx = self.drive_combo.findData(hoerbert[0].root) if hoerbert else 0
        self.drive_combo.setCurrentIndex(max(0, idx))
        self.drive_combo.blockSignals(False)
        self._on_drive_selected(self.drive_combo.currentIndex())
        self._drive_signature = [d.root for d in drives]

    def _auto_refresh_drives(self) -> None:
        if self._session_active:
            return
        roots = [d.root for d in list_removable_drives()]
        if roots != getattr(self, "_drive_signature", None):
            self.refresh_drives()

    def _pick_card_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Wurzelordner der SD-Karte wählen", "")
        if folder:
            folder = os.path.normpath(folder)
            self.settings.setValue("card_root_manual", folder)
            self.refresh_drives()
            idx = self.drive_combo.findData(folder)
            if idx >= 0:
                self.drive_combo.setCurrentIndex(idx)

    def _on_drive_selected(self, _index: int) -> None:
        self._card_root = self.drive_combo.currentData()
        enabled = bool(self._card_root) and not self._session_active
        for btn in self.folder_buttons.buttons():
            btn.setEnabled(enabled)
        self._on_folder_text_changed(self.folder_edit.text())

    def _on_folder_button(self, button_id: int) -> None:
        if self._card_root:
            self.folder_edit.setText(str(Path(self._card_root) / HOERBERT_FOLDERS[button_id]))

    # =======================================================================
    # SMTC
    # =======================================================================
    def _source_filter(self) -> Optional[str]:
        """``None`` = automatisch, sonst Teil des App-Namens (z. B. "Spotify")."""
        text = self.source_combo.currentText().strip()
        if not text or text == self.source_combo.itemText(0):
            return None
        return text

    def _on_source_changed(self, *_args) -> None:
        self.smtc.set_source_filter(self._source_filter())

    def _on_smtc_sessions(self, app_ids: list) -> None:
        # Gefundene Apps als Auswahl anbieten (vorhandene Einträge bleiben).
        for app_id in app_ids:
            name = friendly_app_name(app_id)
            if self.source_combo.findData(name) < 0:
                self.source_combo.addItem(name, name)

    def _on_smtc_media(self, info: Optional[MediaInfo]) -> None:
        self._smtc_info = info
        if info is None:
            for lbl in (self.smtc_app, self.smtc_artist, self.smtc_album, self.smtc_title):
                lbl.setText("–")
            self.smtc_app.setText("keine aktive Medien-Session")
        else:
            self.smtc_app.setText(f"{info.app_name}   ({info.playback})")
            self.smtc_app.setToolTip(info.app_id)
            self.smtc_artist.setText(info.artist or "–")
            self.smtc_album.setText(info.album or "–")
            self.smtc_title.setText(info.title or "–")
        self._update_preview()

    def _on_smtc_track_changed(self, info: MediaInfo) -> None:
        if self._session_active and not self._stopping and self.smtc_check.isChecked():
            self.recorder.request_split(info.to_meta(), SplitReason.SMTC)

    def _current_meta(self) -> Optional[TrackMeta]:
        if self.smtc_check.isChecked() and self._smtc_info is not None and self._smtc_info.title:
            return self._smtc_info.to_meta()
        return None

    def _on_manual_split(self) -> None:
        if self._session_active and not self._stopping:
            self.recorder.request_split(self._current_meta(), SplitReason.MANUAL)

    # =======================================================================
    # Aufnahme starten / stoppen
    # =======================================================================
    def _on_start_stop(self) -> None:
        if self._session_active:
            self._stop_session()
        else:
            self._start_session()

    def _collect_settings(self) -> SessionSettings:
        return SessionSettings(
            threshold_db=self.threshold_spin.value(),
            use_silence_split=self.silence_check.isChecked(),
            split_silence_s=self.pause_spin.value(),
            autostop_s=float(self.autostop_spin.value()),
            min_track_s=self.minlen_spin.value(),
            lookback_s=self.lookback_spin.value(),
        )

    def _start_session(self) -> None:
        if not self.recorder.is_open:
            QMessageBox.warning(self, APP_NAME, "Es ist kein Audiogerät geöffnet.")
            return
        if not self.ffmpeg_path or self.exporter is None:
            self._check_ffmpeg(show_dialog=False)
            if not self.ffmpeg_path:
                QMessageBox.critical(
                    self, "FFmpeg fehlt",
                    "ffmpeg.exe wurde nicht gefunden.\n\nBitte ffmpeg.exe in den Programmordner legen "
                    "oder in den System-PATH aufnehmen (Hilfe → FFmpeg erneut prüfen).",
                )
                return
        settings = self._collect_settings()
        if not settings.use_silence_split and not self.smtc_check.isChecked():
            answer = QMessageBox.question(
                self, APP_NAME,
                "Weder SMTC-Trackwechsel noch Stille-Split sind aktiv.\n"
                "Die gesamte Aufnahme wird dann zu einem einzigen Track (Trennung nur per "
                "„Manueller Split“).\n\nTrotzdem starten?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        if settings.autostop_s <= settings.split_silence_s:
            QMessageBox.warning(self, APP_NAME, "Auto-Stopp muss länger sein als die Pausenlänge.")
            return

        folder_text = self.folder_edit.text().strip()
        if not folder_text:
            QMessageBox.warning(self, APP_NAME, "Bitte einen Zielordner wählen.")
            return
        folder = Path(folder_text)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / ".hoerbert_write_test"
            probe.write_bytes(b"ok")
            probe.unlink()
        except OSError as exc:
            QMessageBox.critical(self, "Zielordner", f"Der Zielordner ist nicht beschreibbar:\n{folder}\n\n{exc}")
            return

        self._session_folder = folder
        self._session_prefix = self.prefix_edit.text().strip()
        self._session_scheme = self.naming_combo.currentData() or "nr_prefix"
        self._session_normalize = self.normalize_check.isChecked()
        self._session_temp = Path(tempfile.mkdtemp(prefix="hoerbert_rec_"))
        self._session_saved = 0
        self._session_failed = 0
        self._session_end_reason = ""
        self._rows.clear()
        self._durations.clear()
        self.table.setRowCount(0)
        first_no = next_free_track_number(folder)
        self._next_file_no = first_no
        self._skipped = 0

        self.recorder.start_session(settings, self._session_temp, first_no, self._current_meta())
        self._session_active = True
        self._stopping = False
        self._save_settings()
        self._update_controls()
        self._update_summary()
        log.info("Session gestartet: Ordner=%s, erste Nr.=%d, %s", folder, first_no, settings)

    def _stop_session(self) -> None:
        if not self._session_active or self._stopping:
            return
        self._stopping = True
        self.recorder.stop_session()
        self._set_status("Beende Aufnahme …", "busy")
        self._update_controls()

    # =======================================================================
    # Ereignisse des Recorders
    # =======================================================================
    def _on_status(self, st: StatusUpdate) -> None:
        if not self._session_active:
            return
        meta = f" – {st.meta.display}" if st.meta.display else ""
        if st.state == SessionState.WAITING_FIRST:
            self._set_status("Warte auf Audio … (Wiedergabe jetzt starten)" + meta, "waiting")
        elif st.state == SessionState.RECORDING:
            self._set_status(f"● Nehme Track {st.track_no - self._skipped:03d} auf ({format_duration(st.track_seconds)}){meta}",
                             "recording")
        elif st.state == SessionState.WAITING_NEXT:
            countdown = f" – Auto-Stopp in {st.autostop_in:.0f} s" if st.autostop_in is not None else ""
            self._set_status(f"Pause erkannt – warte auf nächsten Track …{countdown}", "waiting")
        self.split_button.setEnabled(st.state == SessionState.RECORDING and not self._stopping)

    def _on_track_finished(self, track: FinishedTrack) -> None:
        meta = track.meta
        if self.ad_check.isChecked() and looks_like_ad(meta):
            # Werbung: nicht exportieren, Nummer nicht verbrauchen.
            self._skipped += 1
            try:
                track.wav_path.unlink()
            except OSError:
                pass
            log.info("Werbung verworfen: %r (%.1f s)", meta.display, track.duration_s)
            self.statusBar().showMessage(f"Werbung verworfen ({format_duration(track.duration_s)})", 6000)
            return

        # Eigene Nummerierung: bleibt auch nach verworfener Werbung lückenlos.
        file_no = self._next_file_no
        self._next_file_no += 1
        track = FinishedTrack(file_no, track.wav_path, track.duration_s, meta, track.reason)
        prefix = self._session_prefix
        name = build_track_filename(track.track_no, prefix, meta.title, self._session_scheme,
                                    artist=meta.artist)
        mp3_path = unique_path(self._session_folder / name)

        id3_title = meta.title or (f"{prefix} {track.track_no:02d}".strip() if prefix else f"Track {track.track_no:02d}")
        id3_album = meta.album or prefix
        job = ExportJob(
            track_no=track.track_no,
            wav_path=track.wav_path,
            mp3_path=mp3_path,
            title=id3_title,
            artist=meta.artist,
            album=id3_album,
            normalize=self._session_normalize,
            duration_s=track.duration_s,
        )

        row = self.table.rowCount()
        self.table.insertRow(row)
        self._rows[track.track_no] = row
        self._durations[track.track_no] = track.duration_s
        self._set_cell(row, COL_NO, f"{track.track_no:03d}", align=Qt.AlignmentFlag.AlignCenter)
        title_text = meta.display or id3_title
        self._set_cell(row, COL_TITLE, title_text, tooltip=f"Getrennt durch: {track.reason}")
        self._set_cell(row, COL_FILE, mp3_path.name, tooltip=str(mp3_path))
        self._set_cell(row, COL_DURATION, format_duration(track.duration_s), align=Qt.AlignmentFlag.AlignRight)
        self._set_cell(row, COL_SIZE, "–", align=Qt.AlignmentFlag.AlignRight)
        self._set_cell(row, COL_STATUS, "⏳ In Warteschlange")
        self.table.scrollToBottom()

        if self.exporter is not None:
            self.exporter.submit(job)
        else:  # sollte nicht vorkommen – Start prüft FFmpeg
            self._set_cell(row, COL_STATUS, "✗ Kein FFmpeg")
        self._update_summary()

    def _on_track_discarded(self, track_no: int, content_s: float, reason: str) -> None:
        self.statusBar().showMessage(f"Kurzer Schnipsel verworfen ({content_s:.1f} s < Mindestlänge)", 5000)

    def _on_session_ended(self, reason: str) -> None:
        if not self._session_active:
            return
        self._session_active = False
        self._stopping = False
        self._session_end_reason = reason
        log.info("Session beendet (%s)", reason)
        self._update_controls()
        self._update_summary()
        self._check_all_done()

    def _on_recorder_error(self, message: str) -> None:
        log.error(message)
        QMessageBox.critical(self, "Aufnahmefehler", message)

    # =======================================================================
    # Ereignisse des Exporters
    # =======================================================================
    def _on_export_started(self, job: ExportJob) -> None:
        row = self._rows.get(job.track_no)
        if row is not None:
            text = "⚙ Normalisiere + konvertiere …" if job.normalize else "⚙ Konvertiere …"
            self._set_cell(row, COL_STATUS, text)
        self._update_summary()

    def _on_export_finished(self, result: ExportResult) -> None:
        job = result.job
        row = self._rows.get(job.track_no)
        self._session_saved += 1
        if row is not None:
            self._set_cell(row, COL_SIZE, format_size(result.size_bytes), align=Qt.AlignmentFlag.AlignRight)
            status = "✓ Gespeichert" + (" (normalisiert)" if result.normalized else "")
            self._set_cell(row, COL_STATUS, status, tooltip=result.note or str(job.mp3_path))
        self._update_summary()
        self._check_all_done()

    def _on_export_failed(self, job: ExportJob, error: str) -> None:
        log.error("Export Track %03d fehlgeschlagen: %s", job.track_no, error)
        self._session_failed += 1
        row = self._rows.get(job.track_no)
        if row is not None:
            self._set_cell(row, COL_STATUS, "✗ Fehler",
                           tooltip=f"{error}\n\nWAV bleibt erhalten:\n{job.wav_path}")
        self._update_summary()
        self._check_all_done()

    def _check_all_done(self) -> None:
        """Nach Session-Ende: warten, bis alle MP3s fertig sind, dann aufräumen."""
        if self._session_active:
            return
        pending = self.exporter.pending if self.exporter else 0
        if pending > 0:
            self._set_status(f"Speichere MP3 … ({pending} ausstehend)", "busy")
            return
        reason = {
            StopReason.AUTOSTOP: f"Auto-Stopp nach {self.autostop_spin.value()} s ohne Audio. ",
            StopReason.ERROR: "Abgebrochen wegen eines Fehlers. ",
            StopReason.DEVICE_CLOSED: "Audiogerät wurde geschlossen. ",
        }.get(self._session_end_reason, "")
        if self._session_end_reason:
            text = f"✓ Fertig. {reason}{self._session_saved} Track(s) gespeichert"
            if self._session_failed:
                text += f", {self._session_failed} fehlgeschlagen"
            self._set_status(text + ".", "done" if not self._session_failed else "error")
        if self._session_temp is not None:
            if self._session_failed == 0:
                shutil.rmtree(self._session_temp, ignore_errors=True)
            else:
                log.warning("Temporäre WAVs bleiben erhalten: %s", self._session_temp)
            self._session_temp = None
        self._update_summary()
        if self._quit_when_done:
            self._force_quit = True
            QTimer.singleShot(0, self.close)

    # =======================================================================
    # Anzeige-Helfer
    # =======================================================================
    def _set_status(self, text: str, state: str) -> None:
        self.status_label.setText(text)
        self.status_label.setProperty("state", state)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _set_cell(self, row: int, col: int, text: str, tooltip: str = "", align=None) -> None:
        item = QTableWidgetItem(text)
        if tooltip:
            item.setToolTip(tooltip)
        if align is not None:
            item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        self.table.setItem(row, col, item)

    def _update_summary(self) -> None:
        pending = self.exporter.pending if self.exporter else 0
        self.export_label.setText(f"MP3-Konvertierung: {pending} ausstehend" if pending else "")
        count = self.table.rowCount()
        total = sum(self._durations.values())
        folder = f" · Ziel: {self._session_folder}" if self._session_folder else ""
        self.summary_label.setText(
            f"{count} Track(s) · Gesamtdauer {format_duration(total)} · "
            f"MP3 {MP3_BITRATE.replace('k', ' kbit/s')} CBR, 44,1 kHz, Stereo{folder}"
        )

    def _update_controls(self) -> None:
        active = self._session_active
        can_record = self.recorder.is_open and bool(self.ffmpeg_path)
        if active:
            self.start_button.setText("■  Aufnahme stoppen")
            self.start_button.setProperty("recording", True)
            self.start_button.setEnabled(not self._stopping)
        else:
            self.start_button.setText("●  Aufnahme starten")
            self.start_button.setProperty("recording", False)
            self.start_button.setEnabled(can_record)
        self.start_button.style().unpolish(self.start_button)
        self.start_button.style().polish(self.start_button)

        for widget in (self.device_combo, self.device_refresh, self.prefix_edit, self.naming_combo,
                       self.folder_edit, self.folder_browse, self.drive_combo, self.drive_refresh,
                       self.drive_pick, self.threshold_spin, self.pause_spin, self.autostop_spin,
                       self.minlen_spin, self.lookback_spin, self.normalize_check, self.silence_check):
            widget.setEnabled(not active)
        self.smtc_check.setEnabled(not active and smtc_available())
        # Quelle darf auch während der Aufnahme wechseln – außer im Spotify-Modus.
        self.source_combo.setEnabled(smtc_available() and not self.spotify_check.isChecked())
        self.spotify_check.setEnabled(not active and backend_available())
        self.device_combo.setEnabled(not active and not self.spotify_check.isChecked())
        for btn in self.folder_buttons.buttons():
            btn.setEnabled(not active and bool(self._card_root))
        if not active:
            self.split_button.setEnabled(False)
        silence = self.silence_check.isChecked()
        self.pause_spin.setEnabled(not active and silence)

    def _open_track_file(self, index) -> None:
        item = self.table.item(index.row(), COL_FILE)
        if item and item.toolTip() and Path(item.toolTip()).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(item.toolTip()))

    def _show_about(self) -> None:
        QMessageBox.about(
            self, f"Über {APP_NAME}",
            f"<b>{APP_NAME} {APP_VERSION}</b><br><br>"
            "Nimmt das Windows-Systemaudio per WASAPI-Loopback auf, trennt Tracks per "
            "SMTC-Trackwechsel und/oder Stille und speichert hörbert-taugliche MP3s "
            "(192 kbit/s CBR, 44,1 kHz, Stereo).<br><br>"
            "Bitte nur Inhalte aufnehmen, für die eine private Kopie erlaubt ist."
            f"<br><br>Protokoll: {LOG_FILE}",
        )

    # =======================================================================
    # Beenden
    # =======================================================================
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt-API)
        pending = self.exporter.pending if self.exporter else 0
        if not self._force_quit and (self._session_active or pending):
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle(APP_NAME)
            box.setText("Es läuft noch eine Aufnahme oder MP3-Konvertierung.")
            box.setInformativeText(
                "„Fertigstellen“ beendet die Aufnahme, speichert alle Tracks und schließt danach.\n"
                "„Sofort beenden“ bricht ab – der laufende Track und ausstehende MP3s gehen verloren."
            )
            finish = box.addButton("Fertigstellen und beenden", QMessageBox.ButtonRole.AcceptRole)
            now = box.addButton("Sofort beenden", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is finish:
                self._quit_when_done = True
                if self._session_active:
                    self._stop_session()
                else:
                    self._check_all_done()
                event.ignore()
                return
            if clicked is not now:
                event.ignore()
                return
            self._force_quit = True

        self._save_settings()
        self._drive_timer.stop()
        self.smtc.stop()
        self.recorder.close()
        if self.exporter is not None:
            self.exporter.shutdown(cancel=self._force_quit and pending > 0)
        log.info("Programm beendet")
        event.accept()


# ===========================================================================
# Stil & Start
# ===========================================================================
STYLE = """
QMainWindow, QWidget { font-size: 10pt; }
QGroupBox {
    font-weight: 600; border: 1px solid #d5dae0; border-radius: 8px;
    margin-top: 12px; padding: 10px 8px 8px 8px; background: #ffffff;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #2b3440; }
QGroupBox#subBox { background: #f7f9fb; }
QLabel#hint { color: #6b737c; }
QLabel#error { color: #b3261e; background: #fdecea; border-radius: 6px; padding: 6px; }
QLabel#smtcTitle { font-weight: 600; }
QLabel#okHint { color: #1e6b34; background: #e3f6e8; border-radius: 6px; padding: 6px; }
QLabel#status { font-size: 12pt; font-weight: 600; padding: 4px 10px; border-radius: 6px; }
QLabel#status[state="idle"]      { color: #2b3440; background: #eef1f4; }
QLabel#status[state="waiting"]   { color: #7a4b00; background: #fff4d6; }
QLabel#status[state="recording"] { color: #ffffff; background: #d93025; }
QLabel#status[state="busy"]      { color: #0b4f8a; background: #e3f0fc; }
QLabel#status[state="done"]      { color: #1e6b34; background: #e3f6e8; }
QLabel#status[state="error"]     { color: #b3261e; background: #fdecea; }
QPushButton#startButton {
    font-size: 12pt; font-weight: 700; color: white; background: #2e7d32;
    border: none; border-radius: 8px; padding: 8px 18px;
}
QPushButton#startButton:hover { background: #388e3c; }
QPushButton#startButton[recording="true"] { background: #c62828; }
QPushButton#startButton[recording="true"]:hover { background: #d32f2f; }
QPushButton#startButton:disabled { background: #b0b7bf; }
QTableWidget { gridline-color: #e3e7eb; }
"""

LOG_FILE = Path(tempfile.gettempdir()) / "hoerbert_recorder.log"


def _to_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).lower() in ("1", "true", "yes", "on")


def setup_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        handlers.append(logging.FileHandler(LOG_FILE, encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=handlers,
    )


def main() -> int:
    setup_logging()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    font = QFont("Segoe UI", 10)
    app.setFont(font)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
