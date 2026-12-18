<?php
declare(strict_types=1);

/**
 * Verschickt E-Mails mit neuen passenden Jobs an alle aktiven Abos.
 *  - instant: bei jedem Cron-Lauf, sobald etwas Neues da ist
 *  - daily:   höchstens einmal pro Tag (Sammel-Mail)
 */
function run_notifications(?callable $log = null): int
{
    $log ??= fn(string $m) => null;
    $sent = 0;
    $subs = db()->query('SELECT * FROM subscriptions WHERE active = 1')->fetchAll();
    foreach ($subs as $sub) {
        if ($sub['frequency'] === 'daily' && time() - (int)$sub['last_sent_at'] < 20 * 3600) {
            continue;
        }
        $jobs = jobs_for_subscription($sub, (int)$sub['last_sent_at']);
        if (!$jobs) continue;
        try {
            [$subject, $html, $text] = render_digest($sub, $jobs);
            send_mail($sub['email'], $subject, $html, $text);
            db()->prepare('UPDATE subscriptions SET last_sent_at = ? WHERE id = ?')->execute([time(), $sub['id']]);
            $sent++;
            $log('Mail an ' . $sub['email'] . ': ' . count($jobs) . ' Jobs');
        } catch (Throwable $e) {
            $log('Mail an ' . $sub['email'] . ' fehlgeschlagen: ' . $e->getMessage());
        }
    }
    return $sent;
}

function jobs_for_subscription(array $sub, int $since, int $limit = 50): array
{
    $verdicts = $sub['min_verdict'] === 'check' ? ['remote', 'check'] : ['remote'];
    $sql = "SELECT * FROM jobs WHERE duplicate_of IS NULL AND hidden = 0 AND " . SQL_PASSES_FILTERS . "
            AND first_seen > ? AND COALESCE(manual_verdict, verdict) IN (" . implode(',', array_fill(0, count($verdicts), '?')) . ")
            ORDER BY COALESCE(manual_verdict, verdict) = 'remote' DESC, first_seen DESC";
    $st = db()->prepare($sql);
    $st->execute(array_merge([$since], $verdicts));
    $rows = $st->fetchAll();

    $kw = array_values(array_filter(array_map('trim', preg_split('/[\n,;]+/', mb_strtolower((string)$sub['keywords'])))));
    if ($kw) {
        $rows = array_values(array_filter($rows, function ($j) use ($kw) {
            $t = norm($j['title']);
            foreach ($kw as $k) if (str_contains($t, $k)) return true;
            return false;
        }));
    }
    return array_slice($rows, 0, $limit);
}

function render_digest(array $sub, array $jobs): array
{
    $base = rtrim((string)config('base_url'), '/');
    $n = count($jobs);
    $subject = $n === 1
        ? 'Neuer Remote-Job: ' . $jobs[0]['title']
        : "$n neue Remote-Jobs" . ($sub['label'] ? ' – ' . $sub['label'] : '');

    $html = '<div style="font-family:Arial,sans-serif;max-width:640px;margin:auto;color:#1d2433">'
        . '<h2 style="margin:0 0 4px">🛰️ ' . h($subject) . '</h2>'
        . '<p style="color:#667;margin:0 0 16px">Gefiltert: nur 100 % remote' . ($sub['min_verdict'] === 'check' ? ' + „prüfen“' : '')
        . ', keine Hybrid-Stellen, Sprache DE/EN/ES.</p>';
    $text = $subject . "\n\n";
    foreach ($jobs as $j) {
        $v = $j['manual_verdict'] ?: $j['verdict'];
        $badge = $v === 'remote'
            ? '<span style="background:#dcfce7;color:#166534;padding:2px 6px;border-radius:4px;font-size:12px">100 % remote</span>'
            : '<span style="background:#fef3c7;color:#92400e;padding:2px 6px;border-radius:4px;font-size:12px">prüfen</span>';
        $canary = str_contains((string)$j['reasons'], '"canary"')
            ? ' <span style="background:#fee2e2;color:#991b1b;padding:2px 6px;border-radius:4px;font-size:12px">Kanaren ausgeschlossen</span>' : '';
        $html .= '<div style="border:1px solid #e3e6ee;border-radius:8px;padding:12px;margin-bottom:10px">'
            . '<a href="' . h($j['url']) . '" style="font-size:16px;font-weight:bold;color:#2348d8;text-decoration:none">' . h($j['title']) . '</a><br>'
            . '<span style="color:#445">' . h($j['company']) . ' · ' . h($j['location'] ?: 'Remote') . ' · ' . h(SOURCES[$j['source']]['name'] ?? $j['source']) . '</span><br>'
            . $badge . $canary
            . ($j['salary'] ? ' <span style="color:#667;font-size:12px">' . h($j['salary']) . '</span>' : '')
            . '</div>';
        $text .= "- {$j['title']} – {$j['company']} ({$j['location']})\n  {$j['url']}\n";
    }
    $html .= '<p><a href="' . h($base) . '/index.php" style="color:#2348d8">Alle Jobs im Dashboard ansehen</a></p>'
        . '<p style="color:#99a;font-size:12px">Abmelden: <a href="' . h($base) . '/unsubscribe.php?t=' . h($sub['token']) . '" style="color:#99a">diese Benachrichtigung abbestellen</a></p></div>';
    $text .= "\nDashboard: $base/index.php\nAbbestellen: $base/unsubscribe.php?t={$sub['token']}\n";
    return [$subject, $html, $text];
}
