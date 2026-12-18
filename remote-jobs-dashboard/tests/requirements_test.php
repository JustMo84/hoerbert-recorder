<?php
// Aufruf: php tests/requirements_test.php
declare(strict_types=1);
define('APP_ROOT', dirname(__DIR__));
require APP_ROOT . '/lib/text.php';
require APP_ROOT . '/lib/classifier.php';
require APP_ROOT . '/lib/requirements.php';

$rules = parse_requirement_rules("# Kommentar, mit Komma\nkanzlei\nlaw firm\n!steuerkanzlei\nsap fi/co");
$cases = [
    // [ok erwartet, maxYears, Beschreibung (HTML wie von den Portalen)]
    [false, null, '<h3>Dein Profil</h3><ul><li>Mindestens drei Jahre Erfahrung in Kanzleien</li><li>Gute Englischkenntnisse</li></ul>'],
    [false, null, 'You have 3+ years of experience as a project manager in a law firm.'],
    [true,  null, '<h3>Requirements</h3><ul><li>5 years in IT project management</li></ul><h3>Nice to have</h3><ul><li>Experience working with law firms</li></ul>'],
    [true,  null, 'We build software for law firms across Europe. You lead our delivery team. Experience with Scrum is required.'],
    [true,  null, 'Idealerweise hast du schon einmal mit Kanzleien gearbeitet, das ist aber kein Muss.'],
    [false, null, 'Wir sind eine Steuerkanzlei und suchen eine IT-Projektleitung.'],
    [false, 5,    '<ul><li>At least 8 years of experience in program management</li></ul>'],
    [true,  5,    '<ul><li>3-5 years of experience in IT project management</li></ul>'],
    [false, 5,    'Sie bringen mindestens sieben Jahre Berufserfahrung im Projektmanagement mit.'],
    [true,  5,    'We were founded 12 years ago. You have 4 years of experience managing projects.'],
    [true,  5,    '<h3>Bonus</h3><ul><li>10+ years of experience in banking</li></ul>'],
    [false, 3,    'Buscamos un PM con al menos 5 años de experiencia en proyectos IT.'],
    [false, null, 'Requirements: Deep knowledge of SAP FI/CO.'],
];
$fail = 0;
foreach ($cases as $i => [$exp, $max, $d]) {
    $r = requirement_check(['title' => 'Project Manager', 'description' => $d], $rules, $max);
    $ok = $r['ok'] === $exp;
    $fail += $ok ? 0 : 1;
    printf("%s #%02d ok=%-5s %s\n", $ok ? 'OK  ' : 'FAIL', $i, var_export($r['ok'], true), mb_strimwidth(strip_tags($d), 0, 70, '…'));
    foreach ($r['reasons'] as $x) echo "        - {$x['type']}: {$x['label']}\n";
}
echo $fail ? "\n$fail Fehler\n" : "\nAlle Tests bestanden\n";
exit($fail ? 1 : 0);
