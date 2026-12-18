<?php
declare(strict_types=1);
require __DIR__ . '/lib/bootstrap.php';
require_login();

$tabs = [
    'remote'  => '✅ 100 % remote',
    'check'   => '🔍 Prüfen',
    'hybrid'  => '🏢 Hybrid / Vor Ort',
    'region'  => '🌍 Region passt nicht',
    'lang'    => '🗣️ Andere Sprache',
    'req'     => '🎓 Anforderungen passen nicht',
    'starred' => '★ Merkliste',
    'hidden'  => '🙈 Ausgeblendet',
];
$tab    = array_key_exists($_GET['tab'] ?? '', $tabs) ? $_GET['tab'] : 'remote';
$q      = trim((string)($_GET['q'] ?? ''));
$source = array_key_exists($_GET['source'] ?? '', SOURCES) ? $_GET['source'] : '';
$fresh  = !empty($_GET['fresh']);
$page   = max(1, (int)($_GET['page'] ?? 1));
$per    = 40;

$V = 'COALESCE(manual_verdict, verdict)';
$base = 'duplicate_of IS NULL';
$F = SQL_PASSES_FILTERS;
$tabWhere = [
    'remote'  => "hidden = 0 AND $F AND $V = 'remote'",
    'check'   => "hidden = 0 AND $F AND $V = 'check'",
    'hybrid'  => "hidden = 0 AND $F AND $V = 'hybrid'",
    'region'  => "hidden = 0 AND $F AND $V = 'region'",
    'lang'    => "hidden = 0 AND NOT $F AND lang_ok = 0",
    'req'     => "hidden = 0 AND NOT $F AND lang_ok = 1 AND req_ok = 0",
    'starred' => "starred = 1",
    'hidden'  => "hidden = 1",
];

// Zähler je Tab
$counts = [];
foreach ($tabWhere as $k => $w) {
    $counts[$k] = (int)db()->query("SELECT COUNT(*) FROM jobs WHERE $base AND $w")->fetchColumn();
}

$where = ["$base", $tabWhere[$tab]];
$params = [];
if ($q !== '') {
    foreach (preg_split('/\s+/', $q) as $word) {
        $where[] = '(title LIKE ? OR company LIKE ? OR description LIKE ? OR location LIKE ?)';
        array_push($params, "%$word%", "%$word%", "%$word%", "%$word%");
    }
}
if ($source !== '') {
    $where[] = '(source = ? OR id IN (SELECT duplicate_of FROM jobs WHERE source = ?))';
    array_push($params, $source, $source);
}
if ($fresh) {
    $where[] = 'first_seen > ?';
    $params[] = time() - 48 * 3600;
}
$whereSql = implode(' AND ', $where);

$st = db()->prepare("SELECT COUNT(*) FROM jobs WHERE $whereSql");
$st->execute($params);
$total = (int)$st->fetchColumn();
$pages = max(1, (int)ceil($total / $per));
$page = min($page, $pages);

$st = db()->prepare("SELECT *, (SELECT GROUP_CONCAT(DISTINCT d.source) FROM jobs d WHERE d.duplicate_of = jobs.id) AS also_on
    FROM jobs WHERE $whereSql ORDER BY starred DESC, COALESCE(published_at, first_seen) DESC LIMIT $per OFFSET " . (($page - 1) * $per));
$st->execute($params);
$jobs = $st->fetchAll();

$lastRun = db()->query('SELECT MAX(started_at) FROM runs')->fetchColumn();
$lastErrors = (int)db()->query('SELECT COUNT(*) FROM runs WHERE error IS NOT NULL AND started_at >= (SELECT MAX(started_at) - 900 FROM runs)')->fetchColumn();

function qs(array $over): string
{
    $p = array_merge($_GET, $over);
    return 'index.php?' . http_build_query(array_filter($p, fn($v) => $v !== '' && $v !== null && $v !== 0));
}

page_header('Jobs', 'index.php');
?>
<section class="toolbar">
  <form method="get" class="search">
    <input type="hidden" name="tab" value="<?= h($tab) ?>">
    <input type="search" name="q" value="<?= h($q) ?>" placeholder="Suchen in Titel, Firma, Text … (z. B. SAP, Scrum, Fintech)">
    <select name="source">
      <option value="">Alle Quellen</option>
      <?php foreach (SOURCES as $k => $s): ?><option value="<?= $k ?>"<?= $source === $k ? ' selected' : '' ?>><?= h($s['name']) ?></option><?php endforeach ?>
    </select>
    <label class="chk"><input type="checkbox" name="fresh" value="1"<?= $fresh ? ' checked' : '' ?>> nur neue (48 h)</label>
    <button class="btn">Filtern</button>
  </form>
  <div class="status">
    Letzter Abruf: <strong><?= $lastRun ? fmt_date((int)$lastRun) : 'noch nie' ?></strong>
    <?php if ($lastErrors): ?> · <a href="settings.php#status" class="warn"><?= $lastErrors ?> Quelle(n) mit Fehler</a><?php endif ?>
  </div>
</section>

<nav class="tabs">
  <?php foreach ($tabs as $k => $label): ?>
    <a href="<?= h(qs(['tab' => $k, 'page' => ''])) ?>" class="<?= $k === $tab ? 'active' : '' ?> t-<?= $k ?>"><?= $label ?> <span class="count"><?= $counts[$k] ?></span></a>
  <?php endforeach ?>
</nav>

<?php if ($tab === 'check'): ?>
  <p class="hint">Hier landen Jobs ohne Hybrid-Hinweise, aber auch ohne klare „100 % remote“-Aussage. Mit den Buttons kannst du sie einsortieren – das Dashboard merkt sich das.</p>
<?php elseif ($tab === 'req'): ?>
  <p class="hint">Diese Jobs verlangen etwas, das laut <a href="settings.php#requirements">Anforderungs-Filter</a> nicht passt (z. B. Kanzlei-Erfahrung oder zu viele Berufsjahre). Mit ✅ holst du einen Job trotzdem in die Liste.</p>
<?php elseif ($tab === 'hybrid' || $tab === 'region' || $tab === 'lang'): ?>
  <p class="hint">Aussortierte Jobs – nur zur Kontrolle. Unter „Warum?“ steht jeweils die Fundstelle aus der Anzeige.</p>
<?php endif ?>

<?php if (!$jobs): ?>
  <div class="empty">Keine Jobs gefunden.<?= $lastRun ? '' : ' Unter <a href="settings.php">Einstellungen</a> kannst du den ersten Abruf starten.' ?></div>
<?php endif ?>

<div class="jobs">
<?php foreach ($jobs as $j):
    $v = $j['manual_verdict'] ?: $j['verdict'];
    $reasons = json_decode((string)$j['reasons'], true) ?: [];
    $canary = array_filter($reasons, fn($r) => $r['type'] === 'canary');
    $sources = array_unique(array_merge([$j['source']], array_filter(explode(',', (string)$j['also_on']))));
    $isNew = $j['first_seen'] > time() - 48 * 3600;
?>
  <article class="job v-<?= h($v) ?>">
    <div class="job-head">
      <div>
        <a class="title" href="<?= h($j['url']) ?>" target="_blank" rel="noopener noreferrer"><?= h($j['title']) ?></a>
        <?php if ($isNew): ?><span class="badge new">NEU</span><?php endif ?>
        <div class="meta">
          <strong><?= h($j['company'] ?: '–') ?></strong>
          · <?= h($j['location'] ?: 'Remote') ?>
          · <?= fmt_date((int)($j['published_at'] ?: $j['first_seen'])) ?>
          <?php if ($j['salary']): ?> · 💶 <?= h($j['salary']) ?><?php endif ?>
        </div>
        <div class="badges">
          <span class="badge verdict v-<?= h($v) ?>"><?= h(VERDICTS[$v] ?? $v) ?><?= $j['manual_verdict'] ? ' (manuell)' : '' ?></span>
          <?php if ($canary): ?><span class="badge danger">⚠️ Kanaren ausgeschlossen</span><?php endif ?>
          <?php if (!$j['req_ok']): ?><span class="badge danger">🎓 Anforderung passt nicht</span><?php endif ?>
          <?php if ($j['language']): ?><span class="badge lang"><?= strtoupper(h($j['language'])) ?></span><?php endif ?>
          <?php foreach ($sources as $s): ?><span class="badge src"><?= h(SOURCES[$s]['name'] ?? $s) ?></span><?php endforeach ?>
        </div>
      </div>
      <form method="post" action="job_action.php" class="actions">
        <?= csrf_field() ?>
        <input type="hidden" name="id" value="<?= (int)$j['id'] ?>">
        <input type="hidden" name="back" value="<?= h($_SERVER['REQUEST_URI'] ?? 'index.php') ?>">
        <button name="a" value="star" class="icon<?= $j['starred'] ? ' on' : '' ?>" title="Merken">★</button>
        <?php if ($v !== 'remote' || (!$j['manual_verdict'] && (!$j['lang_ok'] || !$j['req_ok']))): ?><button name="a" value="remote" class="icon" title="Ist 100 % remote">✅</button><?php endif ?>
        <?php if ($v !== 'hybrid'): ?><button name="a" value="hybrid" class="icon" title="Ist hybrid / nicht passend">🏢</button><?php endif ?>
        <?php if ($j['manual_verdict']): ?><button name="a" value="reset" class="icon" title="Automatische Bewertung wiederherstellen">↺</button><?php endif ?>
        <button name="a" value="<?= $j['hidden'] ? 'unhide' : 'hide' ?>" class="icon" title="<?= $j['hidden'] ? 'Wieder einblenden' : 'Ausblenden' ?>"><?= $j['hidden'] ? '👁' : '✕' ?></button>
      </form>
    </div>
    <details class="why">
      <summary>Warum? <?= count($reasons) ? '(' . count($reasons) . ' Hinweise)' : '' ?></summary>
      <ul class="reasons">
        <?php foreach ($reasons as $r): ?>
          <li class="r-<?= h($r['type']) ?>"><span class="rl"><?= h($r['label']) ?></span>
            <?php if (!empty($r['snippet'])): ?><q><?= h($r['snippet']) ?></q><?php endif ?></li>
        <?php endforeach ?>
      </ul>
      <?php $plain = html_to_text((string)$j['description']); if ($plain !== ''): ?>
        <div class="desc"><?= nl2br(h(mb_strimwidth($plain, 0, 2500, ' …'))) ?></div>
      <?php endif ?>
    </details>
  </article>
<?php endforeach ?>
</div>

<?php if ($pages > 1): ?>
<nav class="pager">
  <?php if ($page > 1): ?><a class="btn" href="<?= h(qs(['page' => $page - 1])) ?>">← zurück</a><?php endif ?>
  <span>Seite <?= $page ?> von <?= $pages ?> (<?= $total ?> Jobs)</span>
  <?php if ($page < $pages): ?><a class="btn" href="<?= h(qs(['page' => $page + 1])) ?>">weiter →</a><?php endif ?>
</nav>
<?php endif ?>
<?php page_footer();
