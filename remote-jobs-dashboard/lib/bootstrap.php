<?php
declare(strict_types=1);

define('APP_ROOT', dirname(__DIR__));
define('DATA_DIR', APP_ROOT . '/data');

require_once __DIR__ . '/db.php';
require_once __DIR__ . '/text.php';
require_once __DIR__ . '/classifier.php';
require_once __DIR__ . '/requirements.php';
require_once __DIR__ . '/http.php';
require_once __DIR__ . '/sources.php';
require_once __DIR__ . '/fetcher.php';
require_once __DIR__ . '/mailer.php';
require_once __DIR__ . '/notifier.php';

function config(?string $key = null)
{
    static $cfg = null;
    if ($cfg === null) {
        $file = getenv('RJD_CONFIG') ?: APP_ROOT . '/config.php';
        if (!is_file($file)) {
            if (PHP_SAPI !== 'cli') {
                header('Location: setup.php');
                exit;
            }
            fwrite(STDERR, "config.php fehlt – bitte config.sample.php kopieren.\n");
            exit(1);
        }
        $cfg = require $file;
    }
    return $key === null ? $cfg : ($cfg[$key] ?? null);
}

date_default_timezone_set((string)(config('timezone') ?: 'Europe/Berlin'));

/* ---------- Einstellungen (in der DB, im Dashboard änderbar) ---------- */

const DEFAULT_SETTINGS = [
    'keywords'        => "project manager\nprojektmanager\nprojektleiter\nproject lead\nprogram manager\nprogramme manager\ndelivery manager\ntechnical project manager\nit project\nscrum master\nagile coach\nproduct owner\npmo",
    'exclude'         => "intern\npraktik\nwerkstudent\njunior",
    'search_description' => '0',
    'languages'       => 'de,en,es',
    'home_countries'  => "germany\ndeutschland\nspain\nspanien\nespaña",
    'sources'         => 'remotive,remoteok,arbeitnow,jobicy,himalayas,wwr,workingnomads,arbeitsagentur',
    'adzuna_app_id'   => '',
    'adzuna_app_key'  => '',
    'adzuna_countries'=> 'de,es,nl,at,fr,it,pl,be,gb',
    'himalayas_pages' => '10',
    'custom_feeds'    => '',
    'req_rules'       => "# Ein Begriff pro Zeile. Treffer nur, wenn er bei den ANFORDERUNGEN steht,\n# z. B. „3 Jahre Erfahrung in Kanzleien“ – unter „von Vorteil“ zählt es nicht.\n# Mit ! davor zählt jede Erwähnung in der Anzeige (z. B. !kanzlei).\nkanzlei\nlaw firm\nlegal industry\nlegal sector\nrechtsanwalt\nsteuerberatung\nwirtschaftsprüfung\nbufete\ndespacho de abogados",
    'max_years'       => '',
];

function setting(string $key): string
{
    $row = db()->prepare('SELECT value FROM settings WHERE key = ?');
    $row->execute([$key]);
    $v = $row->fetchColumn();
    return $v === false ? (DEFAULT_SETTINGS[$key] ?? '') : (string)$v;
}

function set_setting(string $key, string $value): void
{
    db()->prepare('INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value')
        ->execute([$key, $value]);
}

/** Zeilenweise/kommagetrennte Liste aus einer Einstellung */
function setting_list(string $key): array
{
    $parts = preg_split('/[\n,;]+/', mb_strtolower(setting($key)));
    return array_values(array_filter(array_map('trim', $parts), fn($s) => $s !== ''));
}

/* ---------- Web-Helfer ---------- */

function h(?string $s): string
{
    return htmlspecialchars((string)$s, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

function start_session(): void
{
    if (session_status() === PHP_SESSION_NONE) {
        session_name('rjd');
        session_set_cookie_params(['httponly' => true, 'samesite' => 'Lax', 'secure' => !empty($_SERVER['HTTPS'])]);
        session_start();
    }
}

function require_login(): void
{
    start_session();
    if (empty($_SESSION['auth'])) {
        header('Location: login.php?next=' . urlencode($_SERVER['REQUEST_URI'] ?? 'index.php'));
        exit;
    }
}

function csrf_token(): string
{
    start_session();
    if (empty($_SESSION['csrf'])) {
        $_SESSION['csrf'] = bin2hex(random_bytes(16));
    }
    return $_SESSION['csrf'];
}

function csrf_field(): string
{
    return '<input type="hidden" name="csrf" value="' . h(csrf_token()) . '">';
}

function check_csrf(): void
{
    start_session();
    if (!hash_equals($_SESSION['csrf'] ?? '', (string)($_POST['csrf'] ?? ''))) {
        http_response_code(400);
        exit('Ungültiges Formular-Token – bitte Seite neu laden.');
    }
}

function flash(?string $msg = null): ?string
{
    start_session();
    if ($msg !== null) {
        $_SESSION['flash'] = $msg;
        return null;
    }
    $m = $_SESSION['flash'] ?? null;
    unset($_SESSION['flash']);
    return $m;
}

function fmt_date(?int $ts): string
{
    if (!$ts) return '–';
    $diff = time() - $ts;
    if ($diff < 3600) return 'vor ' . max(1, (int)($diff / 60)) . ' Min.';
    if ($diff < 86400) return 'vor ' . (int)($diff / 3600) . ' Std.';
    if ($diff < 7 * 86400) {
        $d = (int)($diff / 86400);
        return 'vor ' . $d . ($d > 1 ? ' Tagen' : ' Tag');
    }
    return date('d.m.Y', $ts);
}

function page_header(string $title, string $active = ''): void
{
    $nav = ['index.php' => 'Jobs', 'settings.php' => 'Einstellungen'];
    echo '<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">'
        . '<meta name="viewport" content="width=device-width, initial-scale=1">'
        . '<title>' . h($title) . ' · Remote-Job-Radar</title>'
        . '<link rel="stylesheet" href="assets/style.css"></head><body>'
        . '<header class="top"><a class="brand" href="index.php">🛰️ Remote-Job-Radar</a><nav>';
    foreach ($nav as $href => $label) {
        echo '<a href="' . $href . '"' . ($active === $href ? ' class="active"' : '') . '>' . $label . '</a>';
    }
    echo '<a href="login.php?logout=1">Abmelden</a></nav></header><main>';
    if ($m = flash()) {
        echo '<div class="flash' . (preg_match('/Fehler|⚠️/u', $m) ? ' err' : '') . '">' . h($m) . '</div>';
    }
}

function page_footer(): void
{
    echo '</main><footer>Daten von Remotive, Remote OK, Arbeitnow, Jobicy, Himalayas, We Work Remotely, '
        . 'Working Nomads, Bundesagentur für Arbeit und Adzuna. Bewertung „100 % remote“ ist eine automatische '
        . 'Einschätzung – Fundstellen bitte kurz prüfen.</footer></body></html>';
}
