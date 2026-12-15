<?php
/**
 * Konfiguration – diese Datei nach config.php kopieren und anpassen.
 * Alles, was man im Alltag ändern möchte (Suchbegriffe, Quellen,
 * E-Mail-Empfänger), lässt sich später bequem im Dashboard unter
 * "Einstellungen" ändern. Hier stehen nur technische Grundlagen.
 */
return [
    // Passwort-Hash für den Login. Erzeugen mit:
    //   php -r "echo password_hash('MeinPasswort', PASSWORD_DEFAULT);"
    // oder im Browser: setup.php aufrufen (solange noch keine config.php existiert).
    'password_hash' => '',

    // Geheimer Schlüssel für den Cronjob-Aufruf per URL:
    //   https://deine-domain.de/jobs/cron.php?key=DIESER_WERT
    'cron_key' => 'bitte-durch-langen-zufallswert-ersetzen',

    // Öffentliche Adresse des Dashboards (für Links in den E-Mails), ohne / am Ende
    'base_url' => 'https://deine-domain.de/jobs',

    // Zeitzone für Anzeige
    'timezone' => 'Europe/Berlin',

    // E-Mail-Versand
    'mail' => [
        'from'      => 'jobs@deine-domain.de',
        'from_name' => 'Remote-Job-Radar',
        // 'mail' = PHP mail() des Webspaces (klappt bei den meisten Hostern)
        // 'smtp' = eigener SMTP-Server (zuverlässiger, landet seltener im Spam)
        'method'    => 'mail',
        'smtp' => [
            'host'   => 'smtp.deine-domain.de',
            'port'   => 587,
            'secure' => 'tls',   // 'tls' (STARTTLS, Port 587) oder 'ssl' (Port 465)
            'user'   => 'jobs@deine-domain.de',
            'pass'   => '',
        ],
    ],

    // Wie viele Tage alte Jobs behalten werden
    'keep_days' => 60,
];
