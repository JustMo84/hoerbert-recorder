<?php
// Aufruf: php tests/classifier_test.php
declare(strict_types=1);
define('APP_ROOT', dirname(__DIR__));
require APP_ROOT . '/lib/text.php';
require APP_ROOT . '/lib/classifier.php';

$home = ['germany', 'deutschland', 'spain', 'spanien', 'españa'];
$cases = [
    // [erwartet, source, title, location, description]
    ['remote', 'remotive', 'IT Project Manager', 'Europe', 'We are a fully remote company. You will lead projects with our distributed team across Europe.'],
    ['remote', 'arbeitnow', 'Projektmanager IT (m/w/d)', 'Berlin', 'Die Stelle ist zu 100% remote, du arbeitest vollständig aus dem Homeoffice. Kein Büro, keine Präsenzpflicht.'],
    ['remote', 'himalayas', 'Technical Project Manager', 'EMEA', 'Lead delivery using agile and hybrid project management methodologies. Experience with hybrid cloud is a plus.'],
    ['hybrid', 'remotive', 'Project Manager', 'Europe', 'This is a remote role, but we expect you to be in our Berlin office 2 days per week.'],
    ['hybrid', 'arbeitnow', 'Projektleiter Digitalisierung', 'München', 'Wir bieten ein hybrides Arbeitsmodell mit bis zu 60% Homeoffice.'],
    ['hybrid', 'adzuna', 'Program Manager (Remote)', 'Madrid, Spain', 'Remote role. Candidates must live within commuting distance of our Madrid HQ.'],
    ['hybrid', 'arbeitsagentur', 'IT-Projektmanager', 'Hamburg, Deutschland', 'Sie arbeiten 3 Tage im Büro und 2 Tage mobil. Wir freuen uns auf Sie.'],
    ['hybrid', 'remoteok', 'Delivery Manager', 'Worldwide', 'Remote-first culture. Note: this position is not fully remote.'],
    ['hybrid', 'adzuna', 'Scrum Master', 'Barcelona', 'Modalidad híbrida: 2 días en la oficina de Barcelona.'],
    ['region', 'remotive', 'Senior Project Manager', 'USA', 'Fully remote. Must be located in the US. EST hours.'],
    ['region', 'remoteok', 'Project Manager', '', '100% remote, US only. Benefits include 401k.'],
    ['region', 'wwr', 'Program Manager', 'Anywhere', 'Fully remote. Applicants must be authorized to work in the United States; US citizens only due to security clearance.'],
    ['check', 'arbeitnow', 'Projektmanager', 'Köln', 'Homeoffice möglich. Flexible Arbeitszeiten.'],
    ['check', 'remotive', 'Project Manager', 'Netherlands', 'Join our remote team.'],
    ['remote', 'jobicy', 'IT Project Manager', 'Spain', 'Remote position, work with clients in Germany. Occasional team retreats once a year.'],
    ['remote', 'adzuna', 'IT Projektmanager (m/w/d)', 'Deutschland', 'Keine Präsenzpflicht – du arbeitest von überall in Europa.'],
];
$fail = 0;
foreach ($cases as $i => [$exp, $src, $t, $l, $d]) {
    $res = classify_job(['source' => $src, 'title' => $t, 'location' => $l, 'description' => $d], $home);
    $ok = $res['verdict'] === $exp;
    $fail += $ok ? 0 : 1;
    printf("%s #%02d %-7s (erw. %-6s) %s\n", $ok ? 'OK  ' : 'FAIL', $i, $res['verdict'], $exp, $t);
    if (!$ok) foreach ($res['reasons'] as $r) echo "        - {$r['type']}: {$r['label']} | {$r['snippet']}\n";
}

$langCases = [
    [true,  'We are looking for an experienced project manager to join our team and work with you on the roadmap. You will have experience with agile.'],
    [true,  'Wir suchen eine erfahrene Projektleitung für unser Team. Du bist verantwortlich für die Planung und arbeitest mit den Fachbereichen.'],
    [true,  'Buscamos un project manager con experiencia para nuestro equipo. Trabajo 100% remoto desde cualquier lugar de España y de la UE.'],
    [false, 'Nous recherchons un chef de projet pour notre équipe. Vous serez responsable des projets avec nos clients dans le poste.'],
    [false, 'Wij zoeken een projectmanager voor ons team. Je bent verantwoordelijk voor de planning en werk met onze klanten, ervaring is een plus.'],
    [false, 'We are looking for a project manager to join our team. Fluent Dutch is required for this role and you will work with our clients.'],
    [true,  'We are looking for a project manager to join our team. French is a plus but not required for this role and you will work with our clients.'],
];
foreach ($langCases as $i => [$exp, $d]) {
    $res = language_check(['title' => '', 'description' => $d], ['de', 'en', 'es']);
    $ok = $res['ok'] === $exp;
    $fail += $ok ? 0 : 1;
    printf("%s L%02d lang=%s ok=%s\n", $ok ? 'OK  ' : 'FAIL', $i, $res['lang'] ?? '-', var_export($res['ok'], true));
}
echo $fail ? "\n$fail Fehler\n" : "\nAlle Tests bestanden\n";
exit($fail ? 1 : 0);
