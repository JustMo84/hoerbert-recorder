<?php
declare(strict_types=1);

/**
 * Anforderungs-Filter: sortiert Jobs aus, die etwas voraussetzen, das nicht passt
 * (z. B. „3 Jahre Erfahrung in Kanzleien“ oder „mindestens 8 Jahre Berufserfahrung“).
 *
 * Regeln (eine pro Zeile, in den Einstellungen änderbar):
 *   kanzlei      → nur Treffer, wenn der Begriff bei den Anforderungen steht
 *   !kanzlei     → Treffer überall in der Anzeige (z. B. um Kanzleien als Arbeitgeber auszuschließen)
 *   # Kommentar  → wird ignoriert
 * Begriffe passen auch auf Wortanfänge: „kanzlei“ findet „Kanzleien“ und „Kanzleierfahrung“.
 */

/** Wörter, die zeigen: dieser Satz ist eine Anforderung */
const RX_REQ_CUE = '/\b(?:experience[ds]?|erfahrung\w*|berufserfahrung|berufspraxis|experiencia|background|track record|knowledge|kenntnisse|required|requirements?|must|need to have|vorausgesetzt|voraussetzung\w*|erforderlich|zwingend|mindestens|at least|proven|you have|you bring|du hast|du bringst|sie haben|sie bringen|mitbring\w*|bringst|qualifi\w*|ausbildung|studium|degree|abschluss|certifi\w*|zertifi\w*|requisitos?|imprescindible|necesario|se requiere|años de)\b/u';

/** Wörter, die zeigen: nur „schön zu haben“ */
const RX_NICE_CUE = '/\b(?:nice[ -]to[ -]have|a plus|is a plus|bonus|plus(?:punkt)?|von vorteil|vorteilhaft|wünschenswert|idealerweise|ideally|preferred|preferably|advantage|advantageous|desirable|optional|wäre schön|gerne gesehen|deseable|valorable|se valorará|no es imprescindible|not required|kein muss)\b/u';

/** Überschriften, die einen Anforderungs-Abschnitt einleiten */
const RX_REQ_HEADING = '/\b(?:requirements?|qualifications?|must[ -]haves?|what you (?:bring|need|have)|who you are|your profile|about you|you have|anforderungen|dein profil|ihr profil|das bringst du mit|was du mitbringst|was sie mitbringen|qualifikation\w*|voraussetzungen|requisitos|perfil|qué buscamos|lo que necesitas)\b/u';

const NUM_WORDS = [
    'one' => 1, 'two' => 2, 'three' => 3, 'four' => 4, 'five' => 5, 'six' => 6, 'seven' => 7, 'eight' => 8, 'nine' => 9, 'ten' => 10,
    'ein' => 1, 'einem' => 1, 'zwei' => 2, 'drei' => 3, 'vier' => 4, 'fünf' => 5, 'sechs' => 6, 'sieben' => 7, 'acht' => 8, 'neun' => 9, 'zehn' => 10,
    'uno' => 1, 'un' => 1, 'dos' => 2, 'tres' => 3, 'cuatro' => 4, 'cinco' => 5, 'seis' => 6, 'siete' => 7, 'ocho' => 8, 'nueve' => 9, 'diez' => 10,
];

/** Regeln aus dem Einstellungs-Text lesen */
function parse_requirement_rules(string $raw): array
{
    $rules = [];
    foreach (preg_split('/\R/u', mb_strtolower($raw)) as $line) {
        $line = trim($line);
        if ($line === '' || str_starts_with($line, '#')) continue;
        $anywhere = str_starts_with($line, '!');
        $term = trim(ltrim($line, '!'));
        if ($term !== '') $rules[] = ['term' => $term, 'anywhere' => $anywhere];
    }
    return $rules;
}

/**
 * Text in Sätze/Zeilen zerlegen und jeder Zeile zuordnen, ob sie in einem
 * Anforderungs- oder „Nice to have“-Abschnitt steht.
 * @return array<array{text:string, section:string}> section: req | nice | other
 */
function split_requirement_sentences(string $plain): array
{
    $out = [];
    $section = 'other';
    foreach (preg_split('/\n+/u', mb_strtolower($plain)) as $line) {
        $line = trim($line);
        if ($line === '') continue;
        $isBullet = (bool)preg_match('/^[•\-*–·]/u', $line);
        // kurze Zeile ohne Aufzählungszeichen = Überschrift → Abschnitt wechseln
        if (!$isBullet && mb_strlen($line) <= 70) {
            if (preg_match(RX_NICE_CUE, $line)) { $section = 'nice'; }
            elseif (preg_match(RX_REQ_HEADING, $line)) { $section = 'req'; }
            elseif (str_ends_with($line, ':')) { $section = 'other'; }
        }
        foreach (preg_split('/(?<=[.!?;])\s+(?=\p{Lu}|\p{Ll})/u', $line) as $sentence) {
            $out[] = ['text' => trim($sentence), 'section' => $section];
        }
    }
    return $out;
}

/** Ist dieser Satz eine echte Anforderung (und nicht nur „von Vorteil“)? */
function sentence_kind(array $s): string
{
    if ($s['section'] === 'nice' || preg_match(RX_NICE_CUE, $s['text'])) return 'nice';
    if ($s['section'] === 'req' || preg_match(RX_REQ_CUE, $s['text'])) return 'req';
    return 'other';
}

/** Kleinste verlangte Jahreszahl in einem Satz (bei „3–5 Jahre“ zählt 3) */
function required_years(string $sentence): ?int
{
    if (!preg_match('/\b(?:experience|erfahrung\w*|berufserfahrung|berufspraxis|experiencia|track record|background)\b/u', $sentence)) {
        return null;
    }
    $num = '(\d{1,2}|' . implode('|', array_keys(NUM_WORDS)) . ')';
    $rx = '/(?<![\d.,])' . $num . '\s*\+?\s*(?:(?:-|–|bis|to|a|or|oder)\s*\d{1,2}\s*\+?\s*)?(?:\(\s*\d+\s*\)\s*)?(?:years?|yrs?|jahre?n?|años)\b(?! old| alt)/u';
    if (!preg_match_all($rx, $sentence, $m)) return null;
    $years = [];
    foreach ($m[1] as $n) {
        $v = is_numeric($n) ? (int)$n : (NUM_WORDS[$n] ?? 0);
        if ($v > 0 && $v <= 30) $years[] = $v;
    }
    return $years ? min($years) : null;
}

/**
 * @return array{ok:bool, reasons:array}
 */
function requirement_check(array $job, array $rules, ?int $maxYears): array
{
    $plain = html_to_text((string)($job['description'] ?? ''));
    $title = mb_strtolower((string)($job['title'] ?? ''));
    $reasons = [];
    $ok = true;
    $sentences = split_requirement_sentences($plain);
    $all = $title . "\n" . mb_strtolower($plain);

    foreach ($rules as $rule) {
        $rx = '/(?<![\p{L}\p{N}])' . preg_quote($rule['term'], '/') . '/u';
        if ($rule['anywhere']) {
            if (preg_match($rx, $all, $m, PREG_OFFSET_CAPTURE)) {
                $reasons[] = ['type' => 'req', 'label' => '„' . $rule['term'] . '“ in der Anzeige', 'snippet' => snippet(str_replace("\n", ' ', $all), $m[0][1], strlen($m[0][0]))];
                $ok = false;
            }
            continue;
        }
        if (preg_match($rx, $title)) {
            $reasons[] = ['type' => 'req', 'label' => '„' . $rule['term'] . '“ im Titel', 'snippet' => (string)$job['title']];
            $ok = false;
            continue;
        }
        foreach ($sentences as $s) {
            if (!preg_match($rx, $s['text'])) continue;
            $kind = sentence_kind($s);
            if ($kind === 'req') {
                $reasons[] = ['type' => 'req', 'label' => 'Verlangt: „' . $rule['term'] . '“', 'snippet' => mb_strimwidth($s['text'], 0, 220, '…')];
                $ok = false;
                break;
            }
            if ($kind === 'nice') {
                $reasons[] = ['type' => 'info', 'label' => '„' . $rule['term'] . '“ nur von Vorteil', 'snippet' => mb_strimwidth($s['text'], 0, 220, '…')];
                break;
            }
        }
    }

    // Berufserfahrung in Jahren
    $maxFound = null;
    $maxSentence = '';
    foreach ($sentences as $s) {
        if (sentence_kind($s) === 'nice') continue;
        $y = required_years($s['text']);
        if ($y !== null && ($maxFound === null || $y > $maxFound)) {
            $maxFound = $y;
            $maxSentence = $s['text'];
        }
    }
    if ($maxFound !== null) {
        if ($maxYears !== null && $maxFound > $maxYears) {
            $reasons[] = ['type' => 'req', 'label' => "$maxFound Jahre Erfahrung verlangt (dein Maximum: $maxYears)", 'snippet' => mb_strimwidth($maxSentence, 0, 220, '…')];
            $ok = false;
        } else {
            $reasons[] = ['type' => 'info', 'label' => "$maxFound Jahre Erfahrung verlangt", 'snippet' => mb_strimwidth($maxSentence, 0, 220, '…')];
        }
    }

    return ['ok' => $ok, 'reasons' => $reasons];
}
