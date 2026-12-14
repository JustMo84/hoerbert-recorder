@echo off
REM ============================================================
REM  hoerbert-Recorder als eigenstaendige Windows-Anwendung bauen
REM  Voraussetzung: pip install -r requirements.txt pyinstaller
REM  Ergebnis:      dist\HoerbertRecorder\HoerbertRecorder.exe
REM ============================================================
cd /d "%~dp0"

pyinstaller --noconfirm --clean --windowed ^
  --name HoerbertRecorder ^
  --collect-all pyaudiowpatch ^
  --collect-submodules winrt ^
  --hidden-import winrt.windows.media.control ^
  --hidden-import winrt.windows.foundation ^
  --hidden-import winrt.windows.foundation.collections ^
  main_gui.py
if errorlevel 1 goto :error

REM ffmpeg.exe neben die fertige .exe kopieren (falls im Projektordner vorhanden)
if exist ffmpeg.exe copy /y ffmpeg.exe dist\HoerbertRecorder\ >nul

echo.
echo Fertig:  dist\HoerbertRecorder\HoerbertRecorder.exe
if not exist dist\HoerbertRecorder\ffmpeg.exe echo HINWEIS: ffmpeg.exe noch nach dist\HoerbertRecorder\ kopieren!
goto :eof

:error
echo Build fehlgeschlagen.
exit /b 1
