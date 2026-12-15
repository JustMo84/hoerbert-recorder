<?php
declare(strict_types=1);

/** HTML in lesbaren Klartext umwandeln */
function html_to_text(?string $html): string
{
    if ($html === null || $html === '') return '';
    $s = html_entity_decode($html, ENT_QUOTES | ENT_HTML5, 'UTF-8');
    // Manche APIs liefern doppelt kodiertes HTML
    if (preg_match('/<\w+[^>]*>/', $s)) {
        $s = preg_replace('#<(br|/p|/li|/h\d|/div|/tr)\b[^>]*>#i', "\n", $s);
        $s = preg_replace('#<li\b[^>]*>#i', "\n• ", $s);
        $s = preg_replace('#<(script|style)\b.*?</\1>#is', ' ', $s);
        $s = strip_tags($s);
        $s = html_entity_decode($s, ENT_QUOTES | ENT_HTML5, 'UTF-8');
    }
    $s = str_replace("\u{a0}", ' ', $s);
    $s = preg_replace('/[ \t\r\f]+/u', ' ', $s);
    $s = preg_replace('/\n\s*\n+/u', "\n\n", $s);
    return trim($s);
}

/** Kleinbuchstaben, vereinheitlichte Leerzeichen – Grundlage für die Mustererkennung */
function norm(string $s): string
{
    $s = mb_strtolower($s, 'UTF-8');
    $s = str_replace(['–', '—', '‑'], '-', $s);
    return preg_replace('/\s+/u', ' ', $s);
}

/** Schlüssel, um dieselbe Stelle auf mehreren Portalen zu erkennen */
function dedup_key(string $title, ?string $company): string
{
    $t = norm($title . ' ' . (string)$company);
    $t = preg_replace('/\((m|w|d|f|x|\/)+\)|\b(remote|100%|fully|hybrid|europe|emea|eu)\b/u', ' ', $t);
    $t = preg_replace('/[^\p{L}\p{N}]+/u', '', $t);
    return mb_substr($t, 0, 120);
}

function to_ts($v): ?int
{
    if ($v === null || $v === '') return null;
    if (is_numeric($v)) {
        $n = (int)$v;
        return $n > 20000000000 ? (int)($n / 1000) : $n; // ms -> s
    }
    $t = strtotime((string)$v);
    return $t ?: null;
}
