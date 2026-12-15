<?php
/**
 * Holt neue Jobs und verschickt Benachrichtigungen.
 *  Per Konsole:  php /pfad/zu/cron.php
 *  Per URL:      https://deine-domain.de/jobs/cron.php?key=CRON_KEY
 * Empfehlung: alle 2–3 Stunden (manche Quellen wünschen nur wenige Abrufe pro Tag).
 */
declare(strict_types=1);
require __DIR__ . '/lib/bootstrap.php';

$cli = PHP_SAPI === 'cli';
if (!$cli) {
    $key = (string)config('cron_key');
    if ($key === '' || str_starts_with($key, 'bitte-') || !hash_equals($key, (string)($_GET['key'] ?? ''))) {
        http_response_code(403);
        exit('Zugriff verweigert');
    }
    header('Content-Type: text/plain; charset=utf-8');
}
@set_time_limit(600);
ignore_user_abort(true);

$lock = fopen(DATA_DIR . '/cron.lock', 'c');
if (!flock($lock, LOCK_EX | LOCK_NB)) {
    exit("Läuft bereits.\n");
}

$log = function (string $m) {
    $line = date('Y-m-d H:i:s') . '  ' . $m . "\n";
    echo $line;
    @file_put_contents(DATA_DIR . '/cron.log', $line, FILE_APPEND);
};

$log('--- Abruf gestartet');
$new = run_fetch($log);
$log("Neue Jobs gesamt: $new");
$sent = run_notifications($log);
$log("Benachrichtigungen verschickt: $sent");

// Log klein halten
$logFile = DATA_DIR . '/cron.log';
if (is_file($logFile) && filesize($logFile) > 500000) {
    file_put_contents($logFile, substr(file_get_contents($logFile), -200000));
}
flock($lock, LOCK_UN);
