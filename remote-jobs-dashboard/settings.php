<?php
declare(strict_types=1);
require __DIR__ . '/lib/bootstrap.php';
require_login();

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    check_csrf();
    $action = $_POST['action'] ?? '';
    try {
        switch ($action) {
            case 'profile':
                foreach (['keywords', 'exclude', 'home_countries'] as $k) {
                    set_setting($k, trim((string)($_POST[$k] ?? '')));
                }
                set_setting('search_description', !empty($_POST['search_description']) ? '1' : '0');
                $langs = array_values(array_intersect((array)($_POST['languages'] ?? []), ['de', 'en', 'es']));
                set_setting('languages', implode(',', $langs ?: ['de', 'en', 'es']));
                $n = reclassify_all();
                flash("Suchprofil gespeichert, $n Jobs neu bewertet. Neue Suchbegriffe greifen beim nächsten Abruf.");
                break;

            case 'requirements':
                set_setting('req_rules', trim(str_replace("\r", '', (string)($_POST['req_rules'] ?? ''))));
                $y = trim((string)($_POST['max_years'] ?? ''));
                set_setting('max_years', $y === '' ? '' : (string)max(0, min(30, (int)$y)));
                $n = reclassify_all();
                flash("Anforderungs-Filter gespeichert, $n Jobs neu bewertet.");
                break;

            case 'sources':
                $sel = array_values(array_intersect((array)($_POST['sources'] ?? []), array_keys(SOURCES)));
                set_setting('sources', implode(',', $sel));
                set_setting('adzuna_app_id', trim((string)$_POST['adzuna_app_id']));
                set_setting('adzuna_app_key', trim((string)$_POST['adzuna_app_key']));
                set_setting('adzuna_countries', trim((string)$_POST['adzuna_countries']));
                set_setting('himalayas_pages', (string)max(1, min(50, (int)$_POST['himalayas_pages'])));
                $feeds = array_filter(array_map('trim', preg_split('/\R/', (string)$_POST['custom_feeds'])), fn($u) => filter_var($u, FILTER_VALIDATE_URL) && preg_match('#^https?://#', $u));
                set_setting('custom_feeds', implode("\n", $feeds));
                flash('Quellen gespeichert.');
                break;

            case 'sub_add':
                $email = trim((string)$_POST['email']);
                if (!filter_var($email, FILTER_VALIDATE_EMAIL)) throw new InvalidArgumentException('Ungültige E-Mail-Adresse.');
                db()->prepare('INSERT INTO subscriptions(email, label, keywords, min_verdict, frequency, token, active, created_at, last_sent_at)
                               VALUES(?,?,?,?,?,?,1,?,?)')
                    ->execute([$email, trim((string)$_POST['label']), trim((string)$_POST['keywords']),
                        $_POST['min_verdict'] === 'check' ? 'check' : 'remote',
                        $_POST['frequency'] === 'instant' ? 'instant' : 'daily',
                        bin2hex(random_bytes(16)), time(), time()]);
                flash("Benachrichtigung für $email angelegt. Ab jetzt neu gefundene Jobs werden gemeldet.");
                break;

            case 'sub_toggle':
                db()->prepare('UPDATE subscriptions SET active = 1 - active WHERE id = ?')->execute([(int)$_POST['id']]);
                break;

            case 'sub_delete':
                db()->prepare('DELETE FROM subscriptions WHERE id = ?')->execute([(int)$_POST['id']]);
                flash('Benachrichtigung gelöscht.');
                break;

            case 'sub_test':
                $st = db()->prepare('SELECT * FROM subscriptions WHERE id = ?');
                $st->execute([(int)$_POST['id']]);
                $sub = $st->fetch();
                if (!$sub) break;
                $jobs = jobs_for_subscription($sub, time() - 7 * 86400, 10);
                if (!$jobs) {
                    $jobs = [['title' => 'Beispiel: IT Project Manager (100% remote, EU)', 'company' => 'Beispiel GmbH', 'location' => 'Europe',
                        'source' => 'remotive', 'url' => rtrim((string)config('base_url'), '/') . '/index.php', 'verdict' => 'remote',
                        'manual_verdict' => null, 'salary' => '', 'reasons' => '[]']];
                }
                [$subject, $html, $text] = render_digest($sub, $jobs);
                send_mail($sub['email'], '[Test] ' . $subject, $html, $text);
                flash('Test-Mail an ' . $sub['email'] . ' verschickt (' . count($jobs) . ' Jobs der letzten 7 Tage).');
                break;

            case 'fetch':
                @set_time_limit(600);
                $errors = 0;
                $new = run_fetch(function ($m) use (&$errors) { if (str_contains($m, 'FEHLER')) $errors++; });
                flash("Abruf fertig: $new neue Jobs." . ($errors ? " ⚠️ $errors Quelle(n) mit Fehler – Details unter „Status“." : ''));
                break;

            case 'reclassify':
                flash(reclassify_all() . ' Jobs neu bewertet.');
                break;
        }
    } catch (Throwable $e) {
        flash('Fehler: ' . $e->getMessage());
    }
    header('Location: settings.php' . (isset($_POST['anchor']) ? '#' . preg_replace('/\W/', '', (string)$_POST['anchor']) : ''));
    exit;
}

$enabled = setting_list('sources');
$langs = setting_list('languages');
$subs = db()->query('SELECT * FROM subscriptions ORDER BY id')->fetchAll();
$runs = db()->query('SELECT r.* FROM runs r JOIN (SELECT source, MAX(id) mid FROM runs GROUP BY source) x ON r.id = x.mid ORDER BY r.source')->fetchAll();
$cronUrl = rtrim((string)config('base_url'), '/') . '/cron.php?key=' . config('cron_key');

page_header('Einstellungen', 'settings.php');
?>
<div class="grid">

<section class="card" id="profile">
  <h2>🔎 Suchprofil</h2>
  <form method="post">
    <?= csrf_field() ?><input type="hidden" name="action" value="profile"><input type="hidden" name="anchor" value="profile">
    <label>Suchbegriffe <small>(einer pro Zeile – ein Job passt, wenn einer davon im Titel vorkommt)</small>
      <textarea name="keywords" rows="9"><?= h(setting('keywords')) ?></textarea></label>
    <label>Ausschließen <small>(Titel mit diesen Wörtern ignorieren)</small>
      <textarea name="exclude" rows="3"><?= h(setting('exclude')) ?></textarea></label>
    <label class="chk"><input type="checkbox" name="search_description" value="1"<?= setting('search_description') === '1' ? ' checked' : '' ?>>
      Suchbegriffe auch im Anzeigentext suchen (mehr Treffer, aber ungenauer)</label>
    <label>Wohnländer <small>(Jobs, die nur für diese Länder ausgeschrieben sind, gelten als passend)</small>
      <textarea name="home_countries" rows="3"><?= h(setting('home_countries')) ?></textarea></label>
    <fieldset><legend>Anzeigensprachen</legend>
      <?php foreach (['de' => 'Deutsch', 'en' => 'Englisch', 'es' => 'Spanisch'] as $c => $n): ?>
        <label class="chk"><input type="checkbox" name="languages[]" value="<?= $c ?>"<?= in_array($c, $langs, true) ? ' checked' : '' ?>> <?= $n ?></label>
      <?php endforeach ?>
      <small>Anzeigen in anderen Sprachen – oder solche, die z. B. fließend Französisch/Niederländisch verlangen – landen im Tab „Andere Sprache“.</small>
    </fieldset>
    <button class="btn primary">Speichern &amp; neu bewerten</button>
  </form>
</section>

<section class="card" id="requirements">
  <h2>🎓 Anforderungs-Filter</h2>
  <p class="hint">Sortiert Jobs aus, die etwas <strong>voraussetzen</strong>, das nicht passt – z. B. „3 Jahre Erfahrung in Kanzleien“.
    Steht derselbe Begriff nur unter „Nice to have“ / „von Vorteil“, bleibt der Job drin (mit Hinweis).
    Aussortierte Jobs findest du im Tab „🎓 Anforderungen passen nicht“.</p>
  <form method="post">
    <?= csrf_field() ?><input type="hidden" name="action" value="requirements"><input type="hidden" name="anchor" value="requirements">
    <label>Ausschluss-Begriffe <small>(einer pro Zeile · findet auch Wortformen: „kanzlei“ → „Kanzleien“ · <code>!begriff</code> = jede Erwähnung zählt · <code>#</code> = Kommentar)</small>
      <textarea name="req_rules" rows="12"><?= h(setting('req_rules')) ?></textarea></label>
    <label>Höchstens so viele Jahre Berufserfahrung verlangt <small>(leer = egal; z. B. 5 → „mind. 7 Jahre Erfahrung“ fliegt raus)</small>
      <input type="number" name="max_years" min="0" max="30" value="<?= h(setting('max_years')) ?>" placeholder="egal"></label>
    <p class="hint">Ideen: <code>sap fi/co</code>, <code>pmp certification</code>, <code>medizinprodukte</code>, <code>banking</code>,
      <code>versicherung</code>, <code>security clearance</code>, <code>c1 französisch</code></p>
    <button class="btn primary">Speichern &amp; neu bewerten</button>
  </form>
</section>

<section class="card" id="notify">
  <h2>✉️ E-Mail-Benachrichtigungen</h2>
  <?php if ($subs): ?>
  <table class="subs">
    <tr><th>E-Mail</th><th>Filter</th><th>Rhythmus</th><th></th></tr>
    <?php foreach ($subs as $s): ?>
    <tr class="<?= $s['active'] ? '' : 'inactive' ?>">
      <td><?= h($s['email']) ?><?= $s['label'] ? '<br><small>' . h($s['label']) . '</small>' : '' ?></td>
      <td><small><?= $s['min_verdict'] === 'check' ? '100 % remote + prüfen' : 'nur 100 % remote' ?><br><?= $s['keywords'] ? h(str_replace("\n", ', ', $s['keywords'])) : 'Suchprofil' ?></small></td>
      <td><small><?= $s['frequency'] === 'instant' ? 'sofort' : 'täglich' ?><br>zuletzt: <?= fmt_date((int)$s['last_sent_at']) ?></small></td>
      <td class="nowrap">
        <form method="post"><?= csrf_field() ?><input type="hidden" name="id" value="<?= (int)$s['id'] ?>"><input type="hidden" name="anchor" value="notify">
          <button name="action" value="sub_test" class="icon" title="Test-Mail senden">📨</button>
          <button name="action" value="sub_toggle" class="icon" title="<?= $s['active'] ? 'Pausieren' : 'Aktivieren' ?>"><?= $s['active'] ? '⏸' : '▶' ?></button>
          <button name="action" value="sub_delete" class="icon" title="Löschen" onclick="return confirm('Wirklich löschen?')">🗑</button>
        </form>
      </td>
    </tr>
    <?php endforeach ?>
  </table>
  <?php else: ?><p class="hint">Noch keine Benachrichtigung eingerichtet.</p><?php endif ?>

  <form method="post" class="subform">
    <?= csrf_field() ?><input type="hidden" name="action" value="sub_add"><input type="hidden" name="anchor" value="notify">
    <h3>Neue Benachrichtigung</h3>
    <label>E-Mail-Adresse<input type="email" name="email" required></label>
    <label>Bezeichnung <small>(optional)</small><input type="text" name="label" placeholder="z. B. PM-Jobs"></label>
    <label>Eigene Stichwörter <small>(optional, eins pro Zeile – leer = Suchprofil von links)</small><textarea name="keywords" rows="3"></textarea></label>
    <label>Welche Jobs?
      <select name="min_verdict"><option value="remote">Nur sicher 100 % remote</option><option value="check">100 % remote + „prüfen“</option></select></label>
    <label>Wie oft?
      <select name="frequency"><option value="daily">Einmal täglich (Sammel-Mail)</option><option value="instant">Sofort bei jedem Abruf</option></select></label>
    <button class="btn primary">Hinzufügen</button>
  </form>
</section>

<section class="card" id="sources">
  <h2>📡 Quellen</h2>
  <form method="post">
    <?= csrf_field() ?><input type="hidden" name="action" value="sources"><input type="hidden" name="anchor" value="sources">
    <?php foreach (SOURCES as $k => $s): ?>
      <label class="chk"><input type="checkbox" name="sources[]" value="<?= $k ?>"<?= in_array($k, $enabled, true) ? ' checked' : '' ?>>
        <strong><?= h($s['name']) ?></strong> <small><?= h($s['region']) ?></small></label>
    <?php endforeach ?>
    <details<?= setting('adzuna_app_id') === '' ? ' open' : '' ?>><summary>Adzuna (empfohlen – deckt viele europäische Portale ab)</summary>
      <p class="hint">Kostenlos registrieren auf <a href="https://developer.adzuna.com/signup" target="_blank" rel="noopener">developer.adzuna.com</a> und App-ID + Key hier eintragen.</p>
      <label>App-ID<input type="text" name="adzuna_app_id" value="<?= h(setting('adzuna_app_id')) ?>"></label>
      <label>App-Key<input type="text" name="adzuna_app_key" value="<?= h(setting('adzuna_app_key')) ?>"></label>
      <label>Länder <small>(Kürzel: de, es, nl, at, fr, it, pl, be, gb, ch)</small><input type="text" name="adzuna_countries" value="<?= h(setting('adzuna_countries')) ?>"></label>
    </details>
    <label>Himalayas: Seiten pro Abruf <small>(je 20 Jobs)</small><input type="number" name="himalayas_pages" min="1" max="50" value="<?= h(setting('himalayas_pages')) ?>"></label>
    <label>Eigene RSS-Feeds <small>(eine URL pro Zeile, z. B. gespeicherte Suchen anderer Jobportale)</small>
      <textarea name="custom_feeds" rows="3" placeholder="https://…/jobs.rss"><?= h(setting('custom_feeds')) ?></textarea></label>
    <button class="btn primary">Speichern</button>
  </form>
</section>

<section class="card" id="status">
  <h2>⚙️ Status &amp; Cronjob</h2>
  <?php if ($runs): ?>
  <table class="runs">
    <tr><th>Quelle</th><th>Letzter Abruf</th><th>Gefunden</th><th>Neu</th></tr>
    <?php foreach ($runs as $r): ?>
    <tr<?= $r['error'] ? ' class="err"' : '' ?>><td><?= h(SOURCES[$r['source']]['name'] ?? $r['source']) ?></td><td><?= fmt_date((int)$r['started_at']) ?></td>
      <td><?= (int)$r['fetched'] ?></td><td><?= (int)$r['new_jobs'] ?></td></tr>
    <?php if ($r['error']): ?><tr class="err"><td colspan="4"><small>⚠️ <?= h($r['error']) ?></small></td></tr><?php endif ?>
    <?php endforeach ?>
  </table>
  <?php else: ?><p class="hint">Noch kein Abruf gelaufen.</p><?php endif ?>
  <form method="post" class="row">
    <?= csrf_field() ?><input type="hidden" name="anchor" value="status">
    <button name="action" value="fetch" class="btn primary" onclick="this.textContent='Läuft … (bis zu 2 Min.)'">Jetzt abrufen</button>
    <button name="action" value="reclassify" class="btn">Alle Jobs neu bewerten</button>
  </form>
  <h3>Automatischer Abruf</h3>
  <p class="hint">Im Kundenmenü des Webhosters einen Cronjob anlegen (alle 3 Stunden), der diese Adresse aufruft – oder kostenlos über <a href="https://cron-job.org" target="_blank" rel="noopener">cron-job.org</a>:</p>
  <input type="text" readonly value="<?= h($cronUrl) ?>" onclick="this.select()">
  <p class="hint">Alternativ per Konsole: <code>php <?= h(APP_ROOT) ?>/cron.php</code></p>
</section>

</div>
<?php page_footer();
