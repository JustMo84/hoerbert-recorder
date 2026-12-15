<?php
declare(strict_types=1);
require __DIR__ . '/lib/bootstrap.php';
require_login();
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    header('Location: index.php');
    exit;
}
check_csrf();

$id = (int)($_POST['id'] ?? 0);
$sql = [
    'star'   => 'UPDATE jobs SET starred = 1 - starred WHERE id = ?',
    'hide'   => 'UPDATE jobs SET hidden = 1 WHERE id = ?',
    'unhide' => 'UPDATE jobs SET hidden = 0 WHERE id = ?',
    'remote' => "UPDATE jobs SET manual_verdict = 'remote', lang_ok = 1 WHERE id = ?",
    'hybrid' => "UPDATE jobs SET manual_verdict = 'hybrid' WHERE id = ?",
    'reset'  => 'UPDATE jobs SET manual_verdict = NULL WHERE id = ?',
][$_POST['a'] ?? ''] ?? null;

if ($sql && $id) {
    db()->prepare($sql)->execute([$id]);
}
$back = (string)($_POST['back'] ?? 'index.php');
if (!preg_match('#^/?(?!/)[\w./-]*\.php(\?[^\s\\\\]*)?$#', $back)) $back = 'index.php';
header('Location: ' . $back);
