<?php
declare(strict_types=1);

/**
 * Jede Quelle liefert eine Liste einheitlicher Job-Arrays:
 *   external_id, title, company, url, location, description, tags, salary, published_at
 *
 * Bewusst nur offizielle, frei nutzbare Schnittstellen (APIs/RSS).
 * LinkedIn, StepStone, Indeed, XING usw. verbieten automatisches Auslesen –
 * deren Anzeigen kommen teilweise indirekt über Adzuna (Aggregator) herein.
 */
const SOURCES = [
    'remotive'       => ['name' => 'Remotive',                 'region' => 'weltweit, Remote-Jobbörse'],
    'remoteok'       => ['name' => 'Remote OK',                'region' => 'weltweit, Remote-Jobbörse'],
    'wwr'            => ['name' => 'We Work Remotely',         'region' => 'weltweit, Remote-Jobbörse'],
    'himalayas'      => ['name' => 'Himalayas',                'region' => 'weltweit, Remote-Jobbörse'],
    'jobicy'         => ['name' => 'Jobicy',                   'region' => 'Europa-Filter, Remote-Jobbörse'],
    'workingnomads'  => ['name' => 'Working Nomads',           'region' => 'weltweit, Remote-Jobbörse'],
    'arbeitnow'      => ['name' => 'Arbeitnow',                'region' => 'Deutschland/Europa'],
    'arbeitsagentur' => ['name' => 'Bundesagentur für Arbeit', 'region' => 'Deutschland (Homeoffice-Filter)'],
    'adzuna'         => ['name' => 'Adzuna',                   'region' => 'DE, ES, NL, AT, FR, IT, PL, BE, UK … (Aggregator, API-Key nötig)'],
    'custom'         => ['name' => 'Eigene RSS-Feeds',         'region' => 'frei konfigurierbar'],
];

/** Liefert true, wenn ein Titel zu den Suchbegriffen passt (für Quellen ohne Suchfunktion) */
function matches_keywords(string $title, string $desc, array $keywords, array $exclude, bool $searchDesc): bool
{
    $t = norm($title);
    foreach ($exclude as $ex) {
        if ($ex !== '' && str_contains($t, $ex)) return false;
    }
    if (!$keywords) return true;
    $hay = $searchDesc ? $t . ' ' . norm(html_to_text($desc)) : $t;
    foreach ($keywords as $kw) {
        if ($kw !== '' && str_contains($hay, $kw)) return true;
    }
    return false;
}

/* ------------------------------------------------------------------ */

function src_remotive(array $ctx): array
{
    // Doku: https://remotive.com/api/remote-jobs – bitte max. ein paar Abrufe pro Tag
    $data = http_json('https://remotive.com/api/remote-jobs');
    $out = [];
    foreach ($data['jobs'] ?? [] as $j) {
        $out[] = [
            'external_id'  => (string)$j['id'],
            'title'        => $j['title'] ?? '',
            'company'      => $j['company_name'] ?? '',
            'url'          => $j['url'] ?? '',
            'location'     => $j['candidate_required_location'] ?? '',
            'description'  => $j['description'] ?? '',
            'tags'         => implode(', ', array_merge([$j['category'] ?? ''], (array)($j['tags'] ?? []))),
            'salary'       => $j['salary'] ?? '',
            'published_at' => to_ts($j['publication_date'] ?? null),
        ];
    }
    return $out;
}

function src_remoteok(array $ctx): array
{
    // Doku: https://remoteok.com/api – Nutzungsbedingung: Link zurück auf Remote OK (steht im Footer)
    $data = http_json('https://remoteok.com/api');
    $out = [];
    foreach ($data as $j) {
        if (!isset($j['id'], $j['position'])) continue; // erstes Element = Rechtshinweis
        $out[] = [
            'external_id'  => (string)$j['id'],
            'title'        => $j['position'],
            'company'      => $j['company'] ?? '',
            'url'          => $j['url'] ?? ('https://remoteok.com/remote-jobs/' . $j['id']),
            'location'     => $j['location'] ?? '',
            'description'  => $j['description'] ?? '',
            'tags'         => implode(', ', (array)($j['tags'] ?? [])),
            'salary'       => !empty($j['salary_min']) ? ($j['salary_min'] . '–' . ($j['salary_max'] ?? '') . ' USD') : '',
            'published_at' => to_ts($j['epoch'] ?? $j['date'] ?? null),
        ];
    }
    return $out;
}

function src_wwr(array $ctx): array
{
    $feeds = [
        'https://weworkremotely.com/categories/remote-management-and-finance-jobs.rss',
        'https://weworkremotely.com/categories/remote-product-jobs.rss',
        'https://weworkremotely.com/remote-jobs.rss',
    ];
    $out = [];
    foreach ($feeds as $feed) {
        foreach (parse_rss(http_xml($feed)) as $item) {
            // Titel-Format: "Firma: Jobtitel"
            $company = '';
            $title = $item['title'];
            if (str_contains($title, ':')) {
                [$company, $title] = array_map('trim', explode(':', $title, 2));
            }
            $item['title'] = $title;
            $item['company'] = $company;
            $out[$item['external_id']] = $item;
        }
    }
    return array_values($out);
}

function src_himalayas(array $ctx): array
{
    // Doku: https://himalayas.app/api – max. 20 Jobs pro Abruf
    $out = [];
    $pages = max(1, min(50, (int)$ctx['himalayas_pages']));
    for ($p = 0; $p < $pages; $p++) {
        $data = http_json('https://himalayas.app/jobs/api?limit=20&offset=' . ($p * 20));
        $jobs = $data['jobs'] ?? [];
        foreach ($jobs as $j) {
            $out[] = [
                'external_id'  => (string)($j['guid'] ?? $j['applicationLink'] ?? md5(json_encode($j))),
                'title'        => $j['title'] ?? '',
                'company'      => $j['companyName'] ?? '',
                'url'          => $j['applicationLink'] ?? $j['guid'] ?? '',
                'location'     => implode(', ', (array)($j['locationRestrictions'] ?? [])) ?: 'Worldwide',
                'description'  => $j['description'] ?? $j['excerpt'] ?? '',
                'tags'         => implode(', ', array_merge((array)($j['categories'] ?? []), (array)($j['timezoneRestrictions'] ?? []))),
                'salary'       => !empty($j['minSalary']) ? ($j['minSalary'] . '–' . ($j['maxSalary'] ?? '') . ' ' . ($j['currency'] ?? '')) : '',
                'published_at' => to_ts($j['pubDate'] ?? null),
            ];
        }
        if (count($jobs) < 20) break;
        usleep(400000);
    }
    return $out;
}

function src_jobicy(array $ctx): array
{
    // Doku: https://jobicy.com/jobs-rss-feed – geo-Filter direkt in der API
    $out = [];
    $ok = 0;
    $lastError = null;
    foreach (['europe', 'emea', 'germany', 'spain'] as $geo) {
        try {
            $data = http_json('https://jobicy.com/api/v2/remote-jobs?count=100&geo=' . $geo);
            $ok++;
        } catch (Throwable $e) {
            $lastError = $e; // unbekannter geo-Wert o. Ä. – nur schlimm, wenn alle scheitern
            continue;
        }
        foreach ($data['jobs'] ?? [] as $j) {
            $out[(string)$j['id']] = [
                'external_id'  => (string)$j['id'],
                'title'        => html_to_text($j['jobTitle'] ?? ''),
                'company'      => $j['companyName'] ?? '',
                'url'          => $j['url'] ?? '',
                'location'     => $j['jobGeo'] ?? '',
                'description'  => $j['jobDescription'] ?? $j['jobExcerpt'] ?? '',
                'tags'         => implode(', ', array_merge((array)($j['jobIndustry'] ?? []), (array)($j['jobType'] ?? []))),
                'salary'       => !empty($j['annualSalaryMin']) ? ($j['annualSalaryMin'] . '–' . ($j['annualSalaryMax'] ?? '') . ' ' . ($j['salaryCurrency'] ?? '')) : '',
                'published_at' => to_ts($j['pubDate'] ?? null),
            ];
        }
    }
    if ($ok === 0 && $lastError) throw $lastError;
    return array_values($out);
}

function src_workingnomads(array $ctx): array
{
    $data = http_json('https://www.workingnomads.com/api/exposed_jobs/');
    $out = [];
    foreach ($data as $j) {
        $out[] = [
            'external_id'  => (string)($j['url'] ?? md5(json_encode($j))),
            'title'        => $j['title'] ?? '',
            'company'      => $j['company_name'] ?? '',
            'url'          => $j['url'] ?? '',
            'location'     => $j['location'] ?? '',
            'description'  => $j['description'] ?? '',
            'tags'         => trim(($j['category_name'] ?? '') . ', ' . ($j['tags'] ?? ''), ', '),
            'salary'       => '',
            'published_at' => to_ts($j['pub_date'] ?? null),
        ];
    }
    return $out;
}

function src_arbeitnow(array $ctx): array
{
    // Doku: https://www.arbeitnow.com/blog/job-board-api – nur Einträge mit remote=true
    $out = [];
    for ($page = 1; $page <= 5; $page++) {
        $data = http_json('https://www.arbeitnow.com/api/job-board-api?page=' . $page);
        foreach ($data['data'] ?? [] as $j) {
            if (empty($j['remote'])) continue;
            $out[] = [
                'external_id'  => (string)$j['slug'],
                'title'        => $j['title'] ?? '',
                'company'      => $j['company_name'] ?? '',
                'url'          => $j['url'] ?? '',
                'location'     => $j['location'] ?? '',
                'description'  => $j['description'] ?? '',
                'tags'         => implode(', ', array_merge((array)($j['tags'] ?? []), (array)($j['job_types'] ?? []))),
                'salary'       => '',
                'published_at' => to_ts($j['created_at'] ?? null),
            ];
        }
        if (empty($data['links']['next'])) break;
    }
    return $out;
}

function src_arbeitsagentur(array $ctx): array
{
    // Offizielle Jobsuche-API der BA (https://jobsuche.api.bund.dev). arbeitszeit=ho = Homeoffice.
    // Die Trefferliste enthält keinen Anzeigentext – für neue Jobs wird er einzeln nachgeladen.
    $headers = ['X-API-Key: jobboerse-jobsuche'];
    $out = [];
    foreach (array_slice($ctx['keywords'], 0, 12) as $kw) {
        $url = 'https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobs?'
            . http_build_query(['was' => $kw, 'arbeitszeit' => 'ho', 'size' => 100, 'page' => 1, 'veroeffentlichtseit' => 14]);
        $data = http_json($url, $headers);
        foreach ($data['stellenangebote'] ?? [] as $j) {
            $ref = (string)($j['refnr'] ?? '');
            if ($ref === '' || isset($out[$ref])) continue;
            $ort = $j['arbeitsort'] ?? [];
            $out[$ref] = [
                'external_id'  => $ref,
                'title'        => $j['titel'] ?? $j['beruf'] ?? '',
                'company'      => $j['arbeitgeber'] ?? '',
                'url'          => !empty($j['externeUrl']) ? $j['externeUrl'] : 'https://www.arbeitsagentur.de/jobsuche/jobdetail/' . rawurlencode($ref),
                'location'     => trim(($ort['ort'] ?? '') . ', ' . ($ort['land'] ?? 'Deutschland'), ', '),
                'description'  => '',
                'tags'         => $j['beruf'] ?? '',
                'salary'       => '',
                'published_at' => to_ts($j['aktuelleVeroeffentlichungsdatum'] ?? $j['eintrittsdatum'] ?? null),
                '_needs_detail'=> true,
            ];
        }
        usleep(300000);
    }
    return array_values($out);
}

/** Anzeigentext eines BA-Jobs nachladen (nur für neue Jobs) */
function arbeitsagentur_detail(string $refnr): string
{
    $url = 'https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobdetails/' . rtrim(base64_encode($refnr), '=');
    try {
        $d = http_json($url, ['X-API-Key: jobboerse-jobsuche']);
        return (string)($d['stellenangebotsBeschreibung'] ?? $d['stellenbeschreibung'] ?? '');
    } catch (Throwable $e) {
        return '';
    }
}

function src_adzuna(array $ctx): array
{
    // Kostenloser API-Key: https://developer.adzuna.com – sammelt Anzeigen vieler Portale je Land
    if ($ctx['adzuna_app_id'] === '' || $ctx['adzuna_app_key'] === '') {
        throw new RuntimeException('Kein Adzuna-API-Key hinterlegt (Einstellungen → Quellen).');
    }
    $remoteWord = ['de' => 'remote', 'at' => 'remote', 'es' => 'remoto', 'fr' => 'télétravail', 'it' => 'remoto',
        'nl' => 'remote', 'pl' => 'zdalna', 'be' => 'remote', 'gb' => 'remote', 'ch' => 'remote'];
    $out = [];
    foreach ($ctx['adzuna_countries'] as $cc) {
        foreach (array_slice($ctx['keywords'], 0, 8) as $kw) {
            $url = "https://api.adzuna.com/v1/api/jobs/$cc/search/1?" . http_build_query([
                'app_id' => $ctx['adzuna_app_id'], 'app_key' => $ctx['adzuna_app_key'],
                'what' => $kw, 'what_or' => trim('remote ' . ($remoteWord[$cc] ?? '') . ' homeoffice'),
                'results_per_page' => 50, 'max_days_old' => 14, 'content-type' => 'application/json',
            ]);
            $data = http_json($url);
            foreach ($data['results'] ?? [] as $j) {
                $id = (string)$j['id'];
                $area = (array)($j['location']['area'] ?? []);
                $out[$id] = [
                    'external_id'  => $id,
                    'title'        => html_to_text($j['title'] ?? ''),
                    'company'      => $j['company']['display_name'] ?? '',
                    'url'          => $j['redirect_url'] ?? '',
                    'location'     => trim(($j['location']['display_name'] ?? '') . ', ' . ($area[0] ?? ''), ', '),
                    'description'  => $j['description'] ?? '',
                    'tags'         => $j['category']['label'] ?? '',
                    'salary'       => !empty($j['salary_min']) ? round((float)$j['salary_min']) . '–' . round((float)($j['salary_max'] ?? 0)) : '',
                    'published_at' => to_ts($j['created'] ?? null),
                ];
            }
            usleep(250000);
        }
    }
    return array_values($out);
}

function src_custom(array $ctx): array
{
    $out = [];
    foreach ($ctx['custom_feeds'] as $feed) {
        foreach (parse_rss(http_xml($feed)) as $item) {
            $out[] = $item;
        }
    }
    return $out;
}

/** RSS 2.0 und Atom in einheitliche Jobs umwandeln */
function parse_rss(SimpleXMLElement $xml): array
{
    $out = [];
    $items = $xml->channel->item ?? $xml->entry ?? [];
    foreach ($items as $it) {
        $link = (string)($it->link['href'] ?? '') ?: (string)$it->link;
        $guid = (string)($it->guid ?? '') ?: (string)($it->id ?? '') ?: $link;
        $desc = (string)($it->description ?? '') ?: (string)($it->content ?? '') ?: (string)($it->summary ?? '');
        $content = $it->children('http://purl.org/rss/1.0/modules/content/');
        if (isset($content->encoded) && strlen((string)$content->encoded) > strlen($desc)) {
            $desc = (string)$content->encoded;
        }
        $out[] = [
            'external_id'  => $guid,
            'title'        => html_to_text((string)$it->title),
            'company'      => (string)($it->company ?? ''),
            'url'          => $link,
            'location'     => (string)($it->region ?? $it->location ?? ''),
            'description'  => $desc,
            'tags'         => (string)($it->category ?? ''),
            'salary'       => '',
            'published_at' => to_ts((string)($it->pubDate ?? $it->published ?? $it->updated ?? '')),
        ];
    }
    return $out;
}
