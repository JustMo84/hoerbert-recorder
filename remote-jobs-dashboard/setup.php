<?php
/** Erst-Einrichtung: erzeugt config.php. Funktioniert nur, solange es noch keine config.php gibt. */
declare(strict_types=1);
$cfgFile = __DIR__ . '/config.php';
function e($s) { return htmlspecialchars((string)$s, ENT_QUOTES, 'UTF-8'); }

if (is_file($cfgFile)) {
    http_response_code(403);
    exit('Bereits eingerichtet. Zum Ändern config.php bearbeiten (oder löschen und setup.php erneut aufrufen).');
}
$checks = [
    'PHP ≥ 8.0'          => version_compare(PHP_VERSION, '8.0', '>='),
    'PDO SQLite'         => extension_loaded('pdo_sqlite'),
    'cURL'               => extension_loaded('curl'),
    'mbstring'           => extension_loaded('mbstring'),
    'SimpleXML'          => extension_loaded('simplexml'),
    'data/ beschreibbar' => is_writable(__DIR__ . '/data'),
    'Ordner beschreibbar (für config.php)' => is_writable(__DIR__),
];
$msg = '';
if ($_SERVER['REQUEST_METHOD'] === 'POST' && !in_array(false, $checks, true)) {
    $pw = (string)($_POST['password'] ?? '');
    if (strlen($pw) < 8) {
        $msg = 'Passwort bitte mit mindestens 8 Zeichen.';
    } else {
        $tpl = file_get_contents(__DIR__ . '/config.sample.php');
        $scheme = (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off') ? 'https' : 'http';
        $base = $scheme . '://' . $_SERVER['HTTP_HOST'] . rtrim(dirname($_SERVER['SCRIPT_NAME']), '/');
        $repl = [
            "'password_hash' => ''" => "'password_hash' => " . var_export(password_hash($pw, PASSWORD_DEFAULT), true),
            "'bitte-durch-langen-zufallswert-ersetzen'" => var_export(bin2hex(random_bytes(20)), true),
            "'https://deine-domain.de/jobs'" => var_export($base, true),
            "'from'      => 'jobs@deine-domain.de'" => "'from'      => " . var_export((string)($_POST['from'] ?? 'jobs@' . $_SERVER['HTTP_HOST']), true),
        ];
        file_put_contents($cfgFile, strtr($tpl, $repl));
        @chmod($cfgFile, 0640);
        header('Location: login.php');
        exit;
    }
}
?><!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Einrichtung · Remote-Job-Radar</title><link rel="stylesheet" href="assets/style.css"></head>
<body class="center"><form method="post" class="card login">
<h1>🛰️ Einrichtung</h1>
<ul class="checks"><?php foreach ($checks as $k => $ok): ?><li class="<?= $ok ? 'ok' : 'bad' ?>"><?= $ok ? '✓' : '✗' ?> <?= e($k) ?></li><?php endforeach ?></ul>
<?php if ($msg): ?><div class="flash err"><?= e($msg) ?></div><?php endif ?>
<?php if (!in_array(false, $checks, true)): ?>
<label>Passwort fürs Dashboard<input type="password" name="password" minlength="8" required></label>
<label>Absender-Adresse für E-Mails<input type="email" name="from" value="<?= e('jobs@' . preg_replace('/^www\./', '', $_SERVER['HTTP_HOST'] ?? 'example.com')) ?>" required></label>
<button class="btn primary">config.php anlegen</button>
<?php else: ?><p>Bitte zuerst die rot markierten Punkte beim Hoster beheben.</p><?php endif ?>
</form></body></html>
