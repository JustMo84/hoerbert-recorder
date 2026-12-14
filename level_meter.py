"""
level_meter.py
==============

Stereo-Pegelanzeige (VU-/Peak-Meter) als eigenes Qt-Widget.

* Bereich -60 dBFS bis 0 dBFS, Farbverlauf grün -> gelb -> rot
* sanftes Abfallen der Balken und Peak-Hold-Markierung
* orange Linie für den eingestellten Stille-Schwellenwert – so sieht man
  sofort, ob das Signal "laut genug" für die Aufnahme ist
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

MIN_DB = -60.0
MAX_DB = 0.0
FALL_DB_PER_SEC = 24.0     # so schnell fallen die Balken ab
PEAK_HOLD_SEC = 1.2        # so lange bleibt die Spitzenmarke stehen


class LevelMeter(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(62)
        self._levels = [MIN_DB, MIN_DB]       # aktuell angezeigt
        self._peaks = [MIN_DB, MIN_DB]        # Peak-Hold
        self._peak_age = [0.0, 0.0]
        self._threshold = -50.0
        self._active = True

        self._timer = QTimer(self)
        self._timer.setInterval(33)           # ~30 fps
        self._timer.timeout.connect(self._decay)
        self._timer.start()

    # -- API ---------------------------------------------------------------
    def set_levels(self, left_db: float, right_db: float) -> None:
        for i, value in enumerate((left_db, right_db)):
            value = max(MIN_DB, min(MAX_DB, value))
            if value >= self._levels[i]:
                self._levels[i] = value
            if value >= self._peaks[i]:
                self._peaks[i] = value
                self._peak_age[i] = 0.0
        self.update()

    def set_threshold(self, db: float) -> None:
        self._threshold = db
        self.update()

    def set_active(self, active: bool) -> None:
        """Ausgegraut darstellen, wenn kein Gerät geöffnet ist."""
        self._active = active
        if not active:
            self._levels = [MIN_DB, MIN_DB]
            self._peaks = [MIN_DB, MIN_DB]
        self.update()

    def current_db(self) -> float:
        return max(self._levels)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt-API)
        return QSize(420, 62)

    # -- intern ------------------------------------------------------------
    def _decay(self) -> None:
        dt = self._timer.interval() / 1000.0
        changed = False
        for i in range(2):
            if self._levels[i] > MIN_DB:
                self._levels[i] = max(MIN_DB, self._levels[i] - FALL_DB_PER_SEC * dt)
                changed = True
            self._peak_age[i] += dt
            if self._peak_age[i] > PEAK_HOLD_SEC and self._peaks[i] > MIN_DB:
                self._peaks[i] = max(self._levels[i], self._peaks[i] - FALL_DB_PER_SEC * 2 * dt)
                changed = True
        if changed:
            self.update()

    def _x_for_db(self, db: float, rect: QRectF) -> float:
        frac = (max(MIN_DB, min(MAX_DB, db)) - MIN_DB) / (MAX_DB - MIN_DB)
        return rect.left() + frac * rect.width()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt-API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        label_w = 16
        scale_h = 16
        bar_h = (self.height() - scale_h - 6) / 2
        area = QRectF(label_w, 0, self.width() - label_w - 2, self.height() - scale_h)

        gradient = QLinearGradient(area.left(), 0, area.right(), 0)
        if self._active:
            gradient.setColorAt(0.0, QColor("#2e9d57"))
            gradient.setColorAt(0.70, QColor("#5cc46b"))
            gradient.setColorAt(0.85, QColor("#f2c230"))
            gradient.setColorAt(1.0, QColor("#e5483b"))
        else:
            gradient.setColorAt(0.0, QColor("#9aa1a9"))
            gradient.setColorAt(1.0, QColor("#9aa1a9"))

        small = QFont(self.font())
        small.setPointSizeF(max(7.0, small.pointSizeF() - 1.5))
        painter.setFont(small)

        for i, name in enumerate(("L", "R")):
            top = area.top() + i * (bar_h + 6)
            bar = QRectF(area.left(), top, area.width(), bar_h)

            painter.setPen(QColor("#5b6470"))
            painter.drawText(QRectF(0, top, label_w - 4, bar_h), Qt.AlignmentFlag.AlignCenter, name)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#e7eaee"))
            painter.drawRoundedRect(bar, 4, 4)

            level_x = self._x_for_db(self._levels[i], bar)
            if level_x > bar.left():
                filled = QRectF(bar.left(), bar.top(), level_x - bar.left(), bar.height())
                painter.setBrush(gradient)
                painter.drawRoundedRect(filled, 4, 4)

            peak_x = self._x_for_db(self._peaks[i], bar)
            if self._peaks[i] > MIN_DB:
                painter.setPen(QPen(QColor("#33393f"), 2))
                painter.drawLine(int(peak_x), int(bar.top() + 2), int(peak_x), int(bar.bottom() - 2))

        # Schwellenwert-Linie
        thr_x = self._x_for_db(self._threshold, area)
        painter.setPen(QPen(QColor("#ff8c1a"), 2, Qt.PenStyle.DashLine))
        painter.drawLine(int(thr_x), int(area.top()), int(thr_x), int(area.bottom()))

        # Skala
        painter.setPen(QColor("#6b737c"))
        for db in range(int(MIN_DB), int(MAX_DB) + 1, 10):
            x = self._x_for_db(db, area)
            painter.drawLine(int(x), int(area.bottom() + 1), int(x), int(area.bottom() + 4))
            text_rect = QRectF(x - 20, area.bottom() + 3, 40, scale_h - 2)
            align = Qt.AlignmentFlag.AlignCenter
            if db == int(MAX_DB):
                text_rect.moveRight(x + 1)
                align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            painter.drawText(text_rect, align, f"{db}")
        painter.end()
