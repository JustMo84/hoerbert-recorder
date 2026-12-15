<?php
declare(strict_types=1);
require __DIR__ . '/lib/bootstrap.php';
start_session();

if (isset($_GET['logout'])) {
    $_SESSION = [];
    session_destroy();
    header('Location: login.php');
    exit;
}

$error = '';
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    // einfache Bremse gegen Passwort-Raten
    $_SESSION['tries'] = ($_SESSION['tries'] ?? 0) + 1;
    if ($_SESSION['tries'] > 5) sleep(min(10, $_SESSION['tries']));
    if (password_verify((string)($_POST['password'] ?? ''), (string)config('password_hash'))) {
        session_regenerate_id(true);
        $_SESSION['auth'] = true;
        $_SESSION['tries'] = 0;
        // nur lokale Weiterleitungen zulassen (kein //andere-domain.de)
        $next = (string)($_GET['next'] ?? 'index.php');
        if (!preg_match('#^/?(?!/)[\w./-]*\.php(\?[^\s\\\\]*)?$#', $next)) $next = 'index.php';
        header('Location: ' . $next);
        exit;
    }
    $error = 'Falsches Passwort.';
}
?><!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Anmelden · Remote-Job-Radar</title><link rel="stylesheet" href="assets/style.css"></head>
<body class="center"><form method="post" class="card login">
<h1>🛰️ Remote-Job-Radar</h1>
<?php if ($error): ?><div class="flash err"><?= h($error) ?></div><?php endif ?>
<label>Passwort<input type="password" name="password" autofocus required></label>
<button class="btn primary">Anmelden</button>
</form></body></html>
