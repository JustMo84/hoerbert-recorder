<?php
declare(strict_types=1);

function fetch_context(): array
{
    return [
        'keywords'          => setting_list('keywords'),
        'exclude'           => setting_list('exclude'),
        'search_description'=> setting('search_description') === '1',
        'home_countries'    => setting_list('home_countries'),
        'languages'         => setting_list('languages'),
        'adzuna_app_id'     => trim(setting('adzuna_app_id')),
        'adzuna_app_key'    => trim(setting('adzuna_app_key')),
        'adzuna_countries'  => setting_list('adzuna_countries'),
        'himalayas_pages'   => (int)setting('himalayas_pages'),
        'req_rules'         => parse_requirement_rules(setting('req_rules')),
        'max_years'         => trim(setting('max_years')) === '' ? null : max(0, (int)setting('max_years')),
        'custom_feeds'      => array_values(array_filter(array_map('trim', preg_split('/\R/', setting('custom_feeds'))))),
    ];
}

/**
 * Alle aktivierten Quellen abrufen, neue Jobs bewerten und speichern.
 * @param callable|null $log  Ausgabe für Fortschrittsmeldungen
 * @return int Anzahl neuer Jobs
 */
function run_fetch(?callable $log = null, ?array $onlySources = null): int
{
    $log ??= fn(string $m) => null;
    $ctx = fetch_context();
    $enabled = $onlySources ?? setting_list('sources');
    $totalNew = 0;

    foreach (array_keys(SOURCES) as $src) {
        if (!in_array($src, $enabled, true)) continue;
        if ($src === 'adzuna' && $onlySources === null && ($ctx['adzuna_app_id'] === '' || $ctx['adzuna_app_key'] === '')) continue;
        if ($src === 'custom' && !$ctx['custom_feeds']) continue;

        $started = time();
        $fetched = 0;
        $new = 0;
        $error = null;
        try {
            $jobs = ('src_' . $src)($ctx);
            $fetched = count($jobs);
            foreach ($jobs as $job) {
                $job['source'] = $src;
                if (!matches_keywords($job['title'], (string)$job['description'], $ctx['keywords'], $ctx['exclude'], $ctx['search_description'])) {
                    continue;
                }
                if (store_job($job, $ctx)) $new++;
            }
        } catch (Throwable $e) {
            $error = $e->getMessage();
        }
        db()->prepare('INSERT INTO runs(started_at, source, fetched, new_jobs, error) VALUES(?,?,?,?,?)')
            ->execute([$started, $src, $fetched, $new, $error]);
        $log(sprintf('%-15s %4d abgerufen, %3d neu%s', SOURCES[$src]['name'], $fetched, $new, $error ? "  FEHLER: $error" : ''));
        $totalNew += $new;
    }

    // Aufräumen
    $keep = (int)(config('keep_days') ?: 60);
    db()->prepare('DELETE FROM jobs WHERE last_seen < ? AND starred = 0')->execute([time() - $keep * 86400]);
    db()->prepare('DELETE FROM runs WHERE started_at < ?')->execute([time() - 30 * 86400]);

    return $totalNew;
}

/** Speichert/aktualisiert einen Job. Gibt true zurück, wenn er neu ist. */
function store_job(array $job, array $ctx): bool
{
    $uid = $job['source'] . ':' . $job['external_id'];
    $now = time();
    $st = db()->prepare('SELECT id FROM jobs WHERE uid = ?');
    $st->execute([$uid]);
    if ($id = $st->fetchColumn()) {
        db()->prepare('UPDATE jobs SET last_seen = ? WHERE id = ?')->execute([$now, $id]);
        return false;
    }

    if (!empty($job['_needs_detail']) && $job['source'] === 'arbeitsagentur') {
        $job['description'] = arbeitsagentur_detail((string)$job['external_id']);
        usleep(200000);
    }

    $e = evaluate_job($job, $ctx);

    $key = dedup_key($job['title'], $job['company']);
    $dup = db()->prepare('SELECT id FROM jobs WHERE dedup_key = ? AND duplicate_of IS NULL AND first_seen > ? LIMIT 1');
    $dup->execute([$key, $now - 45 * 86400]);
    $dupOf = $dup->fetchColumn() ?: null;

    db()->prepare('INSERT INTO jobs(uid, source, title, company, url, location, description, tags, salary, published_at,
            first_seen, last_seen, dedup_key, duplicate_of, verdict, reasons, language, lang_ok, req_ok)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)')
        ->execute([
            $uid, $job['source'], mb_substr(trim($job['title']), 0, 300), mb_substr(trim((string)$job['company']), 0, 200),
            $job['url'], mb_substr(trim((string)$job['location']), 0, 300), mb_substr((string)$job['description'], 0, 60000),
            mb_substr((string)$job['tags'], 0, 500), (string)$job['salary'], $job['published_at'] ?: $now,
            $now, $now, $key, $dupOf, $e['verdict'], json_encode($e['reasons'], JSON_UNESCAPED_UNICODE), $e['lang'], (int)$e['lang_ok'], (int)$e['req_ok'],
        ]);
    return $dupOf === null;
}

function evaluate_job(array $job, array $ctx): array
{
    $c = classify_job($job, $ctx['home_countries']);
    $l = language_check($job, $ctx['languages'] ?: ['de', 'en', 'es']);
    $q = requirement_check($job, $ctx['req_rules'], $ctx['max_years']);
    return [
        'verdict' => $c['verdict'],
        'reasons' => array_merge($c['reasons'], $l['reasons'], $q['reasons']),
        'lang'    => $l['lang'],
        'lang_ok' => $l['ok'],
        'req_ok'  => $q['ok'],
    ];
}

/** Alle gespeicherten Jobs neu bewerten (z. B. nach geänderten Einstellungen) */
function reclassify_all(): int
{
    $ctx = fetch_context();
    $rows = db()->query('SELECT id, source, title, location, description, tags FROM jobs')->fetchAll();
    $up = db()->prepare('UPDATE jobs SET verdict = ?, reasons = ?, language = ?, lang_ok = ?, req_ok = ? WHERE id = ?');
    db()->beginTransaction();
    foreach ($rows as $row) {
        $e = evaluate_job($row, $ctx);
        $up->execute([$e['verdict'], json_encode($e['reasons'], JSON_UNESCAPED_UNICODE), $e['lang'], (int)$e['lang_ok'], (int)$e['req_ok'], $row['id']]);
    }
    db()->commit();
    return count($rows);
}
