# 🛰️ Remote-Job-Radar

Kleines, selbst gehostetes Dashboard, das europäische Jobbörsen nach **100 % Remote-Jobs**
durchsucht (Standard: IT-Projektmanagement – frei anpassbar), **Hybrid-Stellen aussortiert**
und per **E-Mail** über neue Treffer informiert.

- Wohnort Berlin **oder** Kanarische Inseln → Jobs müssen von Deutschland/Spanien/überall in Europa aus machbar sein
- Nur Anzeigen auf **Deutsch, Englisch, Spanisch** (Anzeigen, die z. B. fließend Niederländisch verlangen, fliegen raus)
- Läuft auf praktisch jedem Webspace: **PHP 8 + SQLite**, keine Datenbank einrichten, kein Composer, keine Fremd-Bibliotheken

## Was das Dashboard kann

| Tab | Inhalt |
|---|---|
| ✅ 100 % remote | Eindeutig vollständig remote und für DE/ES/Europa offen |
| 🔍 Prüfen | Keine Hybrid-Hinweise, aber auch keine klare 100-%-Aussage |
| 🏢 Hybrid / Vor Ort | Aussortiert (z. B. „2 Tage im Büro“, „bis zu 60 % Homeoffice“, „Pendelentfernung“) |
| 🌍 Region passt nicht | z. B. „US only“, „must be located in the UK“, US-Staatsbürgerschaft |
| 🗣️ Andere Sprache | Anzeige auf Französisch/Niederländisch/… oder andere Sprache wird verlangt |
| 🎓 Anforderungen passen nicht | verlangt z. B. „3 Jahre Erfahrung in Kanzleien“ oder mehr Berufsjahre als eingestellt |
| ★ Merkliste / 🙈 Ausgeblendet | eigene Markierungen |

Bei jedem Job zeigt **„Warum?“** die genaue Fundstelle aus der Anzeige – man sieht also sofort,
*weshalb* ein Job als hybrid erkannt wurde. Fehleinschätzungen korrigiert man mit einem Klick
(✅ / 🏢), das Dashboard merkt sich das.

Besonderheit Kanaren: Viele Firmen schließen die Kanarischen Inseln aus (eigenes Steuergebiet,
außerhalb des EU-Mehrwertsteuerraums). Solche Anzeigen bekommen ein rotes **„⚠️ Kanaren ausgeschlossen“**.

### Anforderungs-Filter (Einstellungen → 🎓)
Sortiert Jobs aus, die etwas **voraussetzen**, das nicht passt. Frei anpassbar:
- **Ausschluss-Begriffe**, einer pro Zeile (voreingestellt: Kanzlei, law firm, legal industry, Rechtsanwalt, Steuerberatung …).
  Ein Job fliegt nur raus, wenn der Begriff bei den *Anforderungen* steht („3+ years of experience in a law firm“,
  Abschnitt „Dein Profil“/„Requirements“). Steht er unter „Nice to have“/„von Vorteil“/„idealerweise“,
  bleibt der Job drin und bekommt nur einen Hinweis. „Wir entwickeln Software für Kanzleien“ zählt nicht.
- `!begriff` = jede Erwähnung zählt (z. B. `!steuerkanzlei`, um solche Arbeitgeber ganz auszuschließen).
- **Maximal verlangte Berufserfahrung** (optional): erkennt „mindestens sieben Jahre Berufserfahrung“,
  „8+ years of experience“, „5 años de experiencia“; bei „3–5 Jahre“ zählt die 3.

Mit ✅ holt man einen aussortierten Job trotzdem in die Liste.

### So erkennt es „versteckte“ Hybrid-Jobs
Der Anzeigentext wird auf Deutsch, Englisch und Spanisch nach Mustern durchsucht, z. B.:
- „hybrid work model“, „hybrides Arbeitsmodell“, „modalidad híbrida“, „Remote/Hybrid“
- „3 days per week in the office“, „2 Tage im Büro“, „once a month on-site“, „2 días en la oficina“
- „bis zu 60 % Homeoffice“, „2 Tage Homeoffice“, „teilweise remote“, „Präsenzpflicht“, „vor Ort beim Kunden“
- „within commuting distance“, „Pendelentfernung“, „relocation required“
- „not fully remote“ (Verneinungen werden erkannt – „keine Präsenzpflicht“ zählt positiv)
- „gelegentliche Team-Events vor Ort“ / „annual retreat“ gilt **nicht** als hybrid
- „agile und hybride Projektmethoden“ oder „Hybrid Cloud“ gilt **nicht** als hybrid (wichtig für PM-Jobs!)

Es bleibt eine automatische Einschätzung – vor einer Bewerbung kurz die Fundstellen ansehen.

## Quellen

| Quelle | Abdeckung | Hinweis |
|---|---|---|
| Remotive, Remote OK, We Work Remotely, Himalayas, Jobicy, Working Nomads | große internationale Remote-Jobbörsen | frei, ohne Anmeldung |
| Arbeitnow | Deutschland/Europa, nur Einträge mit Remote-Flag | frei |
| Bundesagentur für Arbeit | Deutschland, Filter „Homeoffice“ | frei (offizielle API) – die meisten Treffer sind hybrid und werden aussortiert |
| **Adzuna** | Aggregator für DE, ES, NL, AT, FR, IT, PL, BE, UK … – sammelt Anzeigen vieler Portale | **kostenloser API-Key nötig**, sehr empfehlenswert |
| Eigene RSS-Feeds | alles, was einen RSS-Feed anbietet | in den Einstellungen eintragen |

**Ehrlicher Hinweis:** *Alle* europäischen Portale lassen sich nicht direkt abfragen. LinkedIn, StepStone,
Indeed, XING, InfoJobs & Co. bieten keine öffentliche Schnittstelle und verbieten automatisches
Auslesen in ihren Nutzungsbedingungen (und blockieren es technisch). Ein Teil dieser Anzeigen kommt
indirekt über **Adzuna** herein. Für LinkedIn lohnt zusätzlich ein eigener Job-Alert dort.

## Installation auf dem Webspace (ca. 10 Minuten)

Voraussetzung: PHP 8.0+ mit den Erweiterungen `pdo_sqlite`, `curl`, `mbstring`, `simplexml`
(bei IONOS, Strato, all-inkl, Hetzner, Netcup, HostEurope … standardmäßig vorhanden).

1. Den Ordner `remote-jobs-dashboard` per FTP hochladen, z. B. nach `/jobs`
   (ohne `tests/` und `tools/`, die braucht man online nicht).
2. Der Ordner `data/` muss für PHP beschreibbar sein (meist automatisch, sonst per FTP-Programm Rechte `755` bzw. `775`).
3. Im Browser `https://deine-domain.de/jobs/setup.php` öffnen → Passwort vergeben → fertig.
   Das legt die `config.php` an. (Alternativ `config.sample.php` von Hand nach `config.php` kopieren und ausfüllen.)
4. Einloggen → **Einstellungen**:
   - Suchbegriffe prüfen/anpassen
   - optional Adzuna-Key eintragen ([kostenlos registrieren](https://developer.adzuna.com/signup))
   - E-Mail-Benachrichtigung anlegen, mit 📨 eine Testmail schicken
   - **„Jetzt abrufen“** klicken für den ersten Abruf
5. **Cronjob** einrichten, damit automatisch abgerufen wird – alle 3 Stunden:
   - im Kundenmenü des Hosters (meist „Cronjobs“ / „Zeitgesteuerte Aufgaben“) die URL aus den Einstellungen eintragen
     (`https://deine-domain.de/jobs/cron.php?key=…`), **oder**
   - kostenlos über [cron-job.org](https://cron-job.org), **oder**
   - mit SSH: `0 */3 * * * php /pfad/zu/jobs/cron.php`

### E-Mails landen im Spam / kommen nicht an?
In `config.php` auf SMTP umstellen (`'method' => 'smtp'`) und die Zugangsdaten eines Postfachs
der eigenen Domain eintragen (bei IONOS z. B. `smtp.ionos.de`, Port 587, `tls`).
Die Absenderadresse sollte zur Domain des Webspaces passen.

### nginx statt Apache?
Die `.htaccess`-Dateien schützen `data/`, `lib/` und `config.php`. Bei nginx-Hostern diese Pfade
in der Server-Konfiguration sperren (`location ~ ^/jobs/(data|lib|tests|tools)/ { deny all; }`)
oder den Ordner `data/` außerhalb des Web-Verzeichnisses ablegen und `RJD_DB` setzen.

## Anpassen
- **Andere Berufe**: einfach in den Einstellungen andere Suchbegriffe eintragen (z. B. `ux designer`, `data engineer`).
- **Pro Person eigene Mails**: Jede Benachrichtigung kann eigene Stichwörter haben.
- **Erkennungsregeln**: `lib/classifier.php` – Muster sind nach Kategorien sortiert und kommentiert.
  Nach Änderungen in den Einstellungen „Alle Jobs neu bewerten“ klicken.

## Entwicklung / Tests
```bash
php tests/classifier_test.php          # Tests der Hybrid-/Region-/Spracherkennung
php tests/requirements_test.php        # Tests des Anforderungs-Filters
php tools/seed_demo.php                # Beispiel-Jobs anlegen (ohne Internet)
php -S localhost:8000                  # lokal starten
```
