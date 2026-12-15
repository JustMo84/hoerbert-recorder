<?php
/** Füllt die Datenbank mit Beispiel-Jobs, um das Dashboard ohne Internet auszuprobieren: php tools/seed_demo.php */
declare(strict_types=1);
require dirname(__DIR__) . '/lib/bootstrap.php';
$ctx = fetch_context();
$demo = [
    ['remotive', 'IT Project Manager – Payments', 'Finly', 'Europe', 'We are a fully remote company with team members across Europe. You will lead cross-functional projects using agile and hybrid methodologies.', '€70k–85k'],
    ['himalayas', 'Technical Program Manager', 'Cloudmesh', 'EMEA, Worldwide', 'Remote-first team, async culture. Work from anywhere in CET ± 2 hours. Team retreats once a year.', ''],
    ['arbeitnow', 'Projektmanager IT (m/w/d) – 100% Remote', 'Datenwerk GmbH', 'Berlin', 'Die Stelle ist zu 100% remote. Du arbeitest vollständig aus dem Homeoffice, von wo du möchtest. Wir haben keine Präsenzpflicht.', '65.000 €'],
    ['jobicy', 'Scrum Master', 'Andes Software', 'Spain', 'Buscamos un Scrum Master para nuestro equipo. Trabajo 100% remoto desde España. Ofrecemos horario flexible y formación.', ''],
    ['remoteok', 'Senior Project Manager', 'Yonder', 'Germany (excluding Canary Islands)', 'Fully remote role for candidates based in Spain or Germany, excluding Canary Islands for tax reasons. You will run delivery for enterprise customers.', ''],
    ['arbeitnow', 'Projektleiter Digitalisierung (m/w/d)', 'Stadtwerke Nord', 'Hamburg', 'Wir bieten ein hybrides Arbeitsmodell mit bis zu 60% Homeoffice. Du arbeitest 2 Tage pro Woche im Büro in Hamburg.', ''],
    ['remotive', 'Program Manager', 'Acme Corp', 'USA', 'Fully remote within the US. Must be located in the United States. Working hours EST.', '$140k'],
    ['adzuna', 'Delivery Manager', 'Northwind', 'Amsterdam, Netherlands', 'Remote role. Candidates must live within commuting distance of our Amsterdam HQ. Fluent Dutch is required.', ''],
    ['wwr', 'Product Owner', 'Mosaic', 'Europe', 'Nous recherchons un product owner pour notre équipe. Vous serez responsable des projets avec nos clients et du poste.', ''],
    ['arbeitsagentur', 'IT-Projektmanager SAP (m/w/d)', 'Logistik AG', 'Köln, Deutschland', 'Homeoffice möglich nach Absprache. Flexible Arbeitszeiten und ein modernes Büro in Köln erwarten Sie.', ''],
    ['workingnomads', 'Agile Coach', 'Teamflow', 'Anywhere', 'Join our distributed company. Help teams improve delivery. You have experience coaching Scrum teams in a remote setup.', ''],
];
$n = 0;
foreach ($demo as $i => [$src, $title, $company, $loc, $desc, $sal]) {
    $n += store_job(['source' => $src, 'external_id' => 'demo-' . $i, 'title' => $title, 'company' => $company,
        'url' => 'https://example.com/job/' . $i, 'location' => $loc, 'description' => $desc, 'tags' => '',
        'salary' => $sal, 'published_at' => time() - $i * 7200], $ctx) ? 1 : 0;
}
echo "$n Demo-Jobs angelegt.\n";
foreach (db()->query("SELECT title, COALESCE(manual_verdict, verdict) v, language, lang_ok FROM jobs") as $r) {
    printf("  %-7s %-3s lang_ok=%d  %s\n", $r['v'], $r['language'] ?? '-', $r['lang_ok'], $r['title']);
}
