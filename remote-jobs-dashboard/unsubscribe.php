<?php
declare(strict_types=1);
require __DIR__ . '/lib/bootstrap.php';
$t = (string)($_GET['t'] ?? '');
$done = false;
if ($t !== '' && $_SERVER['REQUEST_METHOD'] === 'POST') {
    $st = db()->prepare('UPDATE subscriptions SET active = 0 WHERE token = ?');
    $st->execute([$t]);
    $done = $st->rowCount() > 0;
}
?><!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Abbestellen</title><link rel="stylesheet" href="assets/style.css"></head>
<body class="center"><form method="post" class="card login">
<h1>Benachrichtigung abbestellen</h1>
<?php if ($done): ?><p>Erledigt – du bekommst keine Mails mehr von diesem Abo.</p>
<?php elseif ($_SERVER['REQUEST_METHOD'] === 'POST'): ?><p>Dieses Abo wurde nicht gefunden oder ist bereits abbestellt.</p>
<?php else: ?><button class="btn primary">Jetzt abbestellen</button><?php endif ?>
</form></body></html>
