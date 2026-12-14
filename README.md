# hörbert-Recorder

Windows-Programm, das den Ton des PCs (WASAPI-Loopback, **ohne Stereomix**) mitschneidet,
automatisch in einzelne Tracks aufteilt und direkt als hörbert-taugliche MP3 speichert.

* **Track-Trennung (Hybrid):** Windows-Medien-Session (SMTC: Titel/Interpret ändert sich)
  **und/oder** Stille-Erkennung, dazu ein Button „Manueller Split“
* **Verzögerungsausgleich:** Die letzten 2,5 s Audio werden zurückgehalten. Kommt ein
  SMTC-Trackwechsel verspätet an, wird an der leisesten Stelle in diesem Puffer geschnitten.
  So wird kein Song-Anfang abgeschnitten.
* **MP3 für den hörbert:** 192 kbit/s CBR, 44,1 kHz, Stereo, ID3v2.3 (TIT2, TPE1, TALB, TRCK),
  optional normalisiert auf -16 LUFS (EBU R128, Zwei-Pass-`loudnorm`)
* **Dateinamen wählbar:** `Interpret - Titel.mp3` (im Spotify-Modus Standard) oder nummeriert
  wie `001_Kapitel_01.mp3`. Alle Varianten sind FAT32-sicher (Umlaute werden umgeschrieben).
* **Nummerierte Namen:** ohne Umlaute und
  Sonderzeichen; die Nummerierung setzt bestehende Dateien im Ordner fort
* **Schnellwahl** der hörbert-Ordner `0`–`8` auf der SD-Karte

---

## 1. Installation (Windows 10/11)

### 1.1 Python installieren
Python **3.11, 3.12 oder 3.13** (64 Bit) von <https://www.python.org/downloads/windows/> installieren.
Im Installer **„Add python.exe to PATH“** anhaken.

### 1.2 Pakete installieren
Eingabeaufforderung (`cmd`) im Programmordner öffnen:

```bat
cd C:\Pfad\zu\hoerbert_recorder
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

`requirements.txt` installiert:

| Paket | Zweck |
|---|---|
| `PySide6` | Oberfläche |
| `numpy` | Pegel- und Audioberechnung |
| `PyAudioWPatch` | WASAPI-Loopback-Aufnahme |
| `winrt-runtime`, `winrt-Windows.Foundation`, `winrt-Windows.Foundation.Collections`, `winrt-Windows.Media.Control` | SMTC: Titel/Interpret/Album aus Windows |

> **SMTC und die Python-Version:** Das alte Paket `winsdk` gibt es nur bis etwa Python 3.12.
> Die modularen `winrt-*`-Pakete (PyWinRT 2.x) laufen auch unter 3.13. Das Programm versucht
> zuerst `winrt`, dann `winsdk`. Ist keins von beiden verfügbar, zeigt es beim Start eine
> Meldung mit Python-Version und Installationsbefehl. Die Stille-Erkennung funktioniert dann
> trotzdem.

### 1.3 FFmpeg besorgen
1. <https://www.gyan.dev/ffmpeg/builds/> öffnen und **„ffmpeg-release-essentials.zip“** laden
   (alternativ die Builds von <https://github.com/BtbN/FFmpeg-Builds/releases>, `win64-gpl`).
2. ZIP entpacken und **`bin\ffmpeg.exe`** in den Programmordner kopieren (neben `main_gui.py`
   bzw. neben die gebaute `.exe`).
   *Oder:* den `bin`-Ordner in den Windows-`PATH` aufnehmen.

Beim Start prüft das Programm, ob `ffmpeg.exe` im Programmordner (auch `bin\` und
`ffmpeg\bin\`) oder im `PATH` liegt und einen MP3-Encoder (libmp3lame) enthält. Unten rechts
in der Statusleiste steht dann „FFmpeg ✓“. Über **Hilfe → FFmpeg erneut prüfen** lässt sich das
ohne Neustart wiederholen.

### 1.4 Starten
```bat
.venv\Scripts\activate
python main_gui.py
```

---

## 2. Bedienung

1. **Audioquelle:** Ausgabegerät wählen (★ = Windows-Standard). Die Pegelanzeige läuft sofort.
   Die orange Linie zeigt die Stille-Schwelle.
2. **Medien-Session:** „Automatisch“ nimmt die Session, die Windows gerade als aktiv führt.
   Alternativ eine App wählen oder einen Teil ihres Namens eintippen, z. B. `Spotify`.
3. **Ziel:** Präfix und Benennungs-Schema wählen. Die Vorschau zeigt den Dateinamen.
   SD-Karte einlegen; sie wird automatisch erkannt (bei vorhandenen Ordnern `0`–`8` mit ✓).
   Dann eine der farbigen Tasten **0–8** anklicken.
4. **Track-Erkennung:**

   | Einstellung | Standard | Bedeutung |
   |---|---|---|
   | SMTC-Trackwechsel nutzen | an | neuer Track, sobald Titel oder Interpret wechselt |
   | Stille-Split als Fallback | an | neuer Track nach einer Pause (z. B. Browser ohne Media Session, Hörspiel-CDs, Werbung) |
   | Stille-Schwelle | -50 dBFS | darunter gilt Audio als Stille |
   | Pausenlänge | 1,5 s | so lange Stille beendet einen Track |
   | Auto-Stopp | 15 s | so lange ohne Audio beendet die ganze Session |
   | Mindestlänge | 3 s | kürzere Schnipsel werden verworfen |
   | SMTC-Vorlauf | 2,5 s | Puffer für verspätete SMTC-Meldungen |

5. **„Aufnahme starten“** und danach die Wiedergabe starten. Das Programm wartet, bis Audio über
   der Schwelle liegt, und erzeugt deshalb keine Stille am Anfang.
6. Die Tabelle zeigt jeden Track mit Titel, Dateiname, Dauer, Größe und Status. Die
   MP3-Konvertierung läuft im Hintergrund, während schon der nächste Track aufgenommen wird.
   Ein Doppelklick auf eine Zeile öffnet die MP3.
7. Ende per **„Aufnahme stoppen“** oder automatisch per Auto-Stopp. Der laufende Track wird
   sauber abgeschlossen.

**Tipps**
* Windows-Systemklänge (Benachrichtigungen) während der Aufnahme ausschalten, sonst landen sie mit im Track.
* Die Wiedergabelautstärke des Players auf 100 % lassen. Die Windows-Lautstärke selbst beeinflusst
  den Loopback-Mitschnitt nicht.
* Für eine reine Spotify-Aufnahme ohne Ton aus den Lautsprechern: siehe Abschnitt 2a.
* Bei Musik mit Übergängen ohne Pause (Live-Alben, DJ-Mixe) den Stille-Split ausschalten und nur
  SMTC verwenden.
* Bitte nur aufnehmen, was du privat kopieren darfst. Die Nutzungsbedingungen mancher
  Streamingdienste verbieten den Mitschnitt.

---

## 2a. Nur Spotify aufnehmen, unhörbar (Spotify-Modus)

Ziel: Es wird **nur Spotify** aufgenommen, ohne Systemklänge, Spiele oder Browser, und über die
Lautsprecher ist **nichts zu hören**. Der PC bleibt nebenbei normal nutzbar.

Das funktioniert mit einem **virtuellen Audiokabel**. Spotify gibt seinen Ton dorthin aus statt
auf die Lautsprecher, und das Programm nimmt nur dieses Kabel auf. Alle anderen Programme laufen
weiter normal über die Lautsprecher.

1. **VB-CABLE** installieren (kostenlos): <https://vb-audio.com/Cable/>. ZIP entpacken,
   `VBCABLE_Setup_x64.exe` **als Administrator** ausführen, „Install Driver“ klicken, PC neu starten.
2. Unter *Einstellungen → System → Sound* prüfen, dass die **Lautsprecher** weiterhin die
   Standardausgabe sind, **nicht** „CABLE Input“.
3. Spotify starten und kurz abspielen. Dann *Lautstärkemixer* öffnen (Windows 11: *System → Sound →
   Lautstärkemixer*, Windows 10: *App-Lautstärke- und Geräteeinstellungen*) und bei **Spotify** als
   Ausgabegerät **„CABLE Input (VB-Audio Virtual Cable)“** wählen.
4. Spotify **komplett beenden und neu starten**. Erst dann greift die Umleitung zuverlässig.
5. Im Programm **„Nur Spotify aufnehmen“** anhaken. Das Kabel wird automatisch gewählt und die
   Medien-Quelle fest auf Spotify gestellt.
   Das Namensschema springt auf **`Interpret - Titel.mp3`**, z. B.
   `Rolf Zuckowski - Wie schoen, dass du geboren bist.mp3`. Umlaute werden umgeschrieben,
   Sonderzeichen wie `/ : ? * & '` entfernt. Fehlt der Titel, heißt die Datei `Praefix 003.mp3`.
   Gibt es den Namen schon, wird `_2` angehängt.

   *Hinweis zur Reihenfolge:* Ohne Nummer vorne sortieren Dateimanager die Tracks alphabetisch
   statt in Aufnahme-Reihenfolge. Ist die Reihenfolge auf dem hörbert wichtig (Hörspiele),
   das Schema `001_Praefix_Titel.mp3` wählen.

Der Button **„Einrichtung …“** zeigt diese Anleitung mit Direktlinks (Download und Lautstärkemixer).

**Kontrolle:** Spielt Spotify, schlägt die Pegelanzeige aus, die Lautsprecher bleiben aber stumm.
Das Programm warnt automatisch, wenn …
* Spotify laut Windows spielt, am Kabel aber kein Ton ankommt (Routing fehlt oder Spotify wurde
  nicht neu gestartet),
* das Kabel versehentlich Windows-Standardgerät ist (dann landen wieder alle Sounds darauf),
* das normale Lautsprecher-Gerät gewählt ist (dann werden Systemklänge mit aufgenommen).

**Spotify-Werbung verwerfen (Free-Konto):** Tracks, die Spotify per SMTC als Werbung meldet
(„Advertisement“, „Spotify“ …), werden nicht gespeichert. Die Nummerierung bleibt trotzdem
lückenlos. Das ist eine Heuristik und setzt „SMTC-Trackwechsel nutzen“ voraus.

**Empfohlene Spotify-Einstellungen:** Songs überblenden (Crossfade) aus, Automix aus,
Spotify-Lautstärke 100 %. Aufgenommen wird in Echtzeit; während der Aufnahme nicht vorspulen.
Um Spotify später wieder normal zu hören, im Lautstärkemixer bei Spotify „Standard“ einstellen.

---

## 3. Eigenständige .exe bauen (PyInstaller)

```bat
.venv\Scripts\activate
pip install pyinstaller
build_exe.bat
```

Ergebnis: `dist\HoerbertRecorder\HoerbertRecorder.exe` (Ordner-Variante, startet schnell).
`ffmpeg.exe` muss im selben Ordner liegen. Liegt sie beim Build schon im Projektordner,
kopiert `build_exe.bat` sie automatisch mit. Den ganzen Ordner `dist\HoerbertRecorder` kann
man weitergeben.

Eine einzelne Datei statt eines Ordners ist mit `--onefile` möglich. Dann `--add-binary
"ffmpeg.exe;."` ergänzen; das Programm findet ffmpeg auch im Entpack-Ordner. Diese Variante
startet aber langsamer und wird häufiger von Virenscannern beanstandet.

---

## 4. Aufbau des Codes

| Datei | Inhalt |
|---|---|
| `main_gui.py` | PySide6-Oberfläche. Verbindet alle Komponenten über Qt-Signale. Einstellungen werden per `QSettings` gespeichert. |
| `audio_recorder.py` | Geräteliste, `LoopbackRecorder` (PortAudio-Callback → Queue → Worker-Thread) und `TrackSegmenter` (Zustandsautomat: Warten, Aufnahme, Pause, Auto-Stopp; Hold-Back-Puffer; Schnittpunktsuche). |
| `smtc_monitor.py` | Eigener Thread mit asyncio-Loop, fragt `GlobalSystemMediaTransportControlsSessionManager` ab (`winrt` oder `winsdk`) und erkennt Trackwechsel. |
| `mp3_exporter.py` | FFmpeg-Suche und Export-Warteschlange im Hintergrund-Thread: Zwei-Pass-`loudnorm`, MP3 mit CBR 192k, ID3-Tags, atomares Schreiben über `.part`. |
| `hoerbert_utils.py` | Dateinamen bereinigen, nächste freie Nummer finden, SD-Karten erkennen, Formatierung. |
| `level_meter.py` | VU-/Peak-Meter-Widget. |
| `tests/test_core.py` | Tests für Segmentierung, Dateinamen und FFmpeg-Export. Laufen auch ohne Windows: `python -m unittest discover -s tests -v` |

**Threads:**
PortAudio-Callback (legt nur Daten in eine Queue) → Audio-Worker → SMTC-Monitor →
MP3-Exporter. Jeder Thread meldet sich über Qt-Signale bei der GUI. Die GUI blockiert nie.
Beim Beenden fragt das Programm nach, falls noch aufgenommen oder konvertiert wird
(„Fertigstellen und beenden“ / „Sofort beenden“). Danach werden alle Threads geordnet gestoppt.

**WASAPI-Eigenheit:** Spielt Windows gar nichts ab, liefert der Loopback-Stream keine Daten.
Der Worker füllt solche Lücken mit Stille auf. Deshalb funktionieren Stille-Split und Auto-Stopp
auch dann, wenn der Player zwischen zwei Titeln komplett verstummt.

**Protokoll:** `%TEMP%\hoerbert_recorder.log` (auch über **Hilfe → Protokolldatei öffnen**).
Schlägt eine Konvertierung fehl, bleibt die WAV-Datei im Temp-Ordner erhalten. Der Pfad steht im
Tooltip der Statusspalte.
