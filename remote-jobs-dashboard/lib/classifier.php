<?php
declare(strict_types=1);

/**
 * Bewertet eine Stellenanzeige:
 *   remote  = 100 % remote, von DE/ES/Europa aus machbar
 *   check   = keine klaren Hybrid-Hinweise, aber auch keine klare 100-%-Aussage → kurz prüfen
 *   hybrid  = Hinweise auf Büro-/Präsenzpflicht, Hybrid-Modell, Pendelentfernung …
 *   region  = nur für Länder/Regionen außerhalb der Wohnorte (z. B. „US only“)
 *
 * Jede Entscheidung wird mit Fundstellen (Textausschnitten) begründet,
 * damit man im Dashboard sofort sieht, WARUM ein Job aussortiert wurde.
 */

const VERDICTS = [
    'remote' => '100 % remote',
    'check'  => 'Prüfen',
    'hybrid' => 'Hybrid / Vor Ort',
    'region' => 'Region passt nicht',
];

/** Jobbörsen, auf denen ausschließlich Remote-Jobs stehen */
const REMOTE_BOARDS = ['remotive', 'remoteok', 'wwr', 'himalayas', 'jobicy', 'workingnomads'];

const RX_NUM = '(?:\d(?:\s*[-–]\s*\d)?|one|two|three|four|ein(?:en|em)?|zwei|drei|vier|uno|dos|tres|cuatro)';
const RX_NEG = '/(?:\b(?:no|not|non|kein\w*|nicht|ohne|without|never|zero|nie|sin|ningún|ninguna)\b)[^.\n;]{0,22}$/u';
const RX_SOFT = '/(?:gelegentlich|bei bedarf|selten|vereinzelt|occasional\w*|rare\w*|ab und zu|quartal\w*|quarterly|yearly|annual\w*|jährlich|once a year|team[- ]?(?:events?|meet-?ups?|retreats?|offsites?)|retreats?|offsites?|kick-?offs?|onboarding|company (?:events?|gatherings?)|travel|reise\w*)/u';

const RX_COUNTRY_EU = 'germany|deutschland|spain|spanien|españa|austria|österreich|switzerland|schweiz|netherlands|niederlande|holland|belgium|belgien|france|frankreich|italy|italien|portugal|poland|polen|czech(?:ia| republic)?|tschechien|slovakia|slowakei|hungary|ungarn|romania|rumänien|bulgaria|bulgarien|croatia|kroatien|slovenia|slowenien|greece|griechenland|ireland|irland|united kingdom|uk|u\.k\.|england|scotland|great britain|großbritannien|denmark|dänemark|sweden|schweden|norway|norwegen|finland|finnland|estonia|estland|latvia|lettland|lithuania|litauen|luxembourg|luxemburg|malta|cyprus|zypern|serbia|serbien|ukraine|iceland|island|albania|bosnia|montenegro|north macedonia|moldova';
const RX_REGION_EU = 'europe|european|europa|europäisch\w*|emea|eu|eea|ewr|cet|cest|mez|central european|schengen|dach|gmt\s*\+\s*[0-2]|utc\s*\+\s*[0-2]';
const RX_WORLDWIDE = 'worldwide|world-wide|anywhere|global(?:ly)?|weltweit|international|any location|everywhere';
const RX_NON_EU = 'usa|u\.s\.a?\.?|us|united states|america|americas|north america|nordamerika|canada|kanada|mexico|latam|latin america|south america|brazil|brasil|argentina|colombia|chile|peru|india|philippines|pakistan|bangladesh|asia|apac|australia|new zealand|japan|singapore|china|hong kong|africa|south africa|nigeria|kenya|egypt|israel|uae|dubai|middle east|new york|san francisco|california|texas|toronto|vancouver';

/** große Städte, damit z. B. „Berlin“ als Deutschland erkannt wird */
const CITY_COUNTRY = [
    'berlin' => 'germany', 'hamburg' => 'germany', 'münchen' => 'germany', 'munich' => 'germany',
    'köln' => 'germany', 'cologne' => 'germany', 'frankfurt' => 'germany', 'stuttgart' => 'germany',
    'düsseldorf' => 'germany', 'leipzig' => 'germany', 'dresden' => 'germany', 'hannover' => 'germany',
    'nürnberg' => 'germany', 'bremen' => 'germany', 'essen' => 'germany', 'dortmund' => 'germany',
    'karlsruhe' => 'germany', 'mannheim' => 'germany', 'bonn' => 'germany', 'potsdam' => 'germany',
    'madrid' => 'spain', 'barcelona' => 'spain', 'valencia' => 'spain', 'sevilla' => 'spain', 'seville' => 'spain',
    'málaga' => 'spain', 'malaga' => 'spain', 'bilbao' => 'spain', 'las palmas' => 'spain', 'tenerife' => 'spain',
    'gran canaria' => 'spain', 'palma' => 'spain', 'canary islands' => 'spain', 'kanaren' => 'spain',
];

/**
 * @param array $job  title, location, description, source
 * @param array $homeCountries kleingeschriebene Ländernamen (z. B. germany, spain)
 * @return array{verdict:string, reasons:array}
 */
function classify_job(array $job, array $homeCountries): array
{
    $title = norm((string)($job['title'] ?? ''));
    $loc   = norm((string)($job['location'] ?? ''));
    $desc  = norm(html_to_text((string)($job['description'] ?? '')));
    $tags  = norm((string)($job['tags'] ?? ''));
    $text  = $title . ' . ' . $desc . ' . ' . $tags;
    $isRemoteBoard = in_array($job['source'] ?? '', REMOTE_BOARDS, true);

    $r = [];
    $add = function (string $type, string $label, string $snip = '') use (&$r) {
        foreach ($r as $x) {
            if ($x['type'] === $type && $x['label'] === $label) return; // nur einmal pro Muster
        }
        $r[] = ['type' => $type, 'label' => $label, 'snippet' => $snip];
    };

    /* ---------------- 1. Hybrid- / Präsenz-Hinweise ---------------- */
    $N = RX_NUM;
    $strong = [
        'Hybrid-Arbeitsmodell' => [
            '/\bhybrid(?:e[snmr]?)?[\s-]*(?:work\w*|role|position|job|model\w*|set-?up|arrangement|schedule|policy|office|arbeit\w*|stelle|kultur|culture|team)\b/u',
            '/\b(?:work\w*|arbeite[nt]?|arbeitsweise)\s+(?:in a |im |in einem |is |ist )?hybrid\b/u',
            '/\bremote\s*(?:\/|or|oder|\||&|and|und)\s*hybrid\b|\bhybrid\s*(?:\/|or|oder|\||&)\s*(?:remote|on-?site|office)\b/u',
            '/\(\s*hybrid\s*\)|\bhybrid\s*[-–:]\s*(?:\d|one|two|three|ein|zwei|drei)/u',
            '/\bh[ií]brid[oa]\b|\bmodalidad h[ií]brida\b/u',
        ],
        'Bestimmte Tage im Büro / vor Ort' => [
            '/\b' . $N . '\s*(?:x\s*)?(?:days?|tage?n?|d[ií]as?)\b[^.\n]{0,45}?\b(?:office|büro|on-?site|vor ort|in[- ]person|präsen\w*|campus|hq|headquarters|oficina|standort)\b/u',
            '/\b(?:office|büro|vor ort|on-?site|in[- ]person|oficina)\b[^.\n]{0,30}?\b(?:' . $N . '\s*(?:x\s*)?(?:days?|tage?|times?|mal|d[ií]as?)|once|twice|einmal|zweimal)\s*(?:a|per|pro|in der|im|\/|each|every|al|por)?\s*(?:week|woche|month|monat|semana|mes)\b/u',
            '/\b(?:once|twice|einmal|zweimal)\s+(?:a|per|pro|in der|im)\s+(?:week|woche|month|monat)[^.\n]{0,35}\b(?:office|büro|vor ort|on-?site|in[- ]person)\b/u',
        ],
        'Arbeit im Büro / Präsenzpflicht' => [
            '/\bin-office\b|\boffice[- ](?:based|first)\b|\boffice (?:presence|attendance)\b|\bpresence in (?:the |our )?office\b/u',
            '/\b(?:based|located|work(?:ing)?) (?:in|at|from|out of) (?:our|the) (?:\p{L}+\s)?(?:office|offices|hq|headquarters)\b/u',
            '/\bpräsenz(?:pflicht|tage?|zeit\w*|arbeit|anteil)\b|\bpräsenz im büro\b/u',
            '/\b(?:im|in unserem|in unserer|an unserem|am) (?:\p{L}+\s)?(?:büro|office|hauptsitz|headquarter|firmensitz)\b(?! (?:ist|sind) optional)/u',
            '/\bpresencial\b|\ben (?:la|nuestra) oficina\b/u',
        ],
        'Vor Ort / On-site' => [
            '/(?<!off)(?<!off-)\bon-?site\b/u',
            '/\bvor ort\b/u',
        ],
        'Pendelentfernung / Wohnort nahe Büro' => [
            '/\bcommut(?:e|able|ing)\b/u',
            '/\bpendel(?:entfernung|distanz|bereich|nähe|bar)\b|\beinzugsgebiet\b|\bin der nähe (?:von |unseres )?(?:büro|standort)/u',
            '/\bwithin (?:a )?(?:reasonable |easy )?(?:distance|reach|travel(?:l?ing)? distance) (?:of|from|to) (?:our|the) (?:\p{L}+\s)?(?:office|hq|headquarters)\b/u',
        ],
        'Umzug erforderlich' => [
            '/\brelocat(?:e|ion)\b[^.\n]{0,25}\b(?:required|mandatory|necessary|needed|must)\b|\bmust (?:be willing to )?relocate\b/u',
            '/\bumzug\w*\b[^.\n]{0,20}\b(?:erforderlich|notwendig|vorausgesetzt|pflicht)\b/u',
        ],
        'Nur anteilig remote (Prozentangabe)' => [
            '/\b(?:bis zu|up to|max(?:imal|\.)?|zu)\s*(?<!\d)[1-9]\d?\s*%\s*(?:\p{L}+[\s-]){0,2}?(?:remote|home ?-?office|mobil\w*|from home|wfh|teletrabajo)/u',
            '/(?<![\d.,])[1-9]\d?\s*%\s*(?:remote|home ?-?office|mobil\w*|wfh|teletrabajo|remoto)\b/u',
        ],
        'Nur einzelne Remote-Tage' => [
            '/\b' . $N . '\s*(?:x\s*)?(?:days?|tage?n?|d[ií]as?)\s*(?:per week |pro woche |die woche |a week |in der woche |wöchentlich |por semana )?(?:remote|home ?-?office|mobil\w*|from home|wfh|teletrabajo)\b/u',
            '/\b(?:remote|home ?-?office|mobil\w*)[- ]?(?:tage?|days?)\b[^.\n]{0,15}\b(?:pro|per|a|in der) (?:woche|week)/u',
        ],
        'Nur teilweise remote' => [
            '/\b(?:teilweise|anteilig\w*|partially|partly|partial|part of the time|partly) (?:remote|home ?-?office|mobil\w*)\b/u',
            '/\b(?:remote|home ?-?office|mobil\w*)[- ]?(?:anteil|regelung)\b/u',
        ],
    ];

    $weak = [
        '„Hybrid“ erwähnt' => ['/\bhybrid\w*\b/u'],
        '„Mobiles Arbeiten“ (oft nur anteilig)' => ['/\bmobile[sn]? arbeiten\b/u'],
        'Remote nur als Option' => [
            '/\bhome ?-?office[- ]?(?:möglich\w*|option\w*)\b|\bmöglichkeit (?:zum|zu|für|auf) (?:homeoffice|home office|mobile\w* arbeiten|remote)/u',
            '/\bremote (?:work )?(?:is )?(?:possible|optional|option)\b|\bremote (?:ist )?möglich\b|\bremote[- ]friendly\b/u',
            '/\bflexib(?:le|les|ler) (?:working|work|arbeiten|arbeitsort)\b/u',
        ],
        'Reisen zum Büro' => ['/\b(?:travel\w*|reise\w*) (?:to|zum|zu unserem|in unser) (?:the |our )?(?:\p{L}+\s)?(?:office|hq|headquarters|büro|standort)/u'],
    ];

    $hybridStrong = false;
    $hybridWeak = false;
    $negatedPresence = false;

    foreach ($strong as $label => $patterns) {
        foreach ($patterns as $rx) {
            foreach (rx_matches($rx, $text) as [$m, $off]) {
                if (is_negated($text, $off)) {
                    $negatedPresence = true;
                    continue;
                }
                $isSoft = ($label === 'Vor Ort / On-site' || $label === 'Arbeit im Büro / Präsenzpflicht')
                    && preg_match(RX_SOFT, window($text, $off, 45));
                if ($isSoft) {
                    $add('hybrid_weak', $label . ' (nur gelegentlich?)', snippet($text, $off, strlen($m)));
                    $hybridWeak = true;
                } else {
                    $add('hybrid', $label, snippet($text, $off, strlen($m)));
                    $hybridStrong = true;
                }
            }
        }
    }

    // „Hybrid“ im Ort oder Titel ist eindeutig (z. B. „Berlin (Hybrid)“)
    if (preg_match('/\bhybrid\b/u', $loc)) {
        $add('hybrid', 'Ort als „Hybrid“ angegeben', $job['location']);
        $hybridStrong = true;
    }
    if (preg_match('/\bhybrid\b(?![\s-]*(?:cloud|it\b|infra|app|system|platform|plattform|solution|lösung))/u', $title)) {
        $add('hybrid', '„Hybrid“ im Titel', $job['title']);
        $hybridStrong = true;
    }

    foreach ($weak as $label => $patterns) {
        foreach ($patterns as $rx) {
            foreach (rx_matches($rx, $text) as [$m, $off]) {
                if (is_negated($text, $off)) continue;
                if ($label === '„Hybrid“ erwähnt' && is_technical_hybrid($text, $off, strlen($m))) continue;
                if ($label === '„Hybrid“ erwähnt' && $hybridStrong) continue;
                $add('hybrid_weak', $label, snippet($text, $off, strlen($m)));
                $hybridWeak = true;
            }
        }
    }

    /* ---------------- 2. Eindeutige 100-%-Remote-Aussagen ---------------- */
    $remotePatterns = [
        '/\b100\s*%\s*(?:remote|home ?-?office|mobil\w*|teletrabajo|remoto)\b|\b100 percent remote\b/u',
        '/\b(?:fully|full|completely|entirely|totally|truly|genuinely)[\s-]+remote\b|\bremote[\s-]only\b|\ball[\s-]remote\b/u',
        '/\b(?:vollständig|komplett|ausschließlich|rein|voll|zu 100 ?%)\s*(?:remote|im home ?-?office|aus dem home ?-?office|mobil)\b|\bvollremote\b/u',
        '/\bwork (?:from )?anywhere\b|\bremote[\s-]first\b|\bdistributed (?:team|company|workforce)\b|\bremote company\b/u',
        '/\bwe (?:don\'t|do not) have (?:an |any )?offices?\b|\bno (?:physical )?offices?\b/u',
        '/\btotalmente remoto\b|\bteletrabajo (?:total|completo|100)/u',
    ];
    $remoteStrong = false;
    foreach ($remotePatterns as $rx) {
        foreach (rx_matches($rx, $text) as [$m, $off]) {
            if (is_negated($text, $off)) {
                $add('hybrid', '„Nicht 100 % remote“', snippet($text, $off, strlen($m)));
                $hybridStrong = true;
                continue;
            }
            $add('remote', 'Ausdrücklich 100 % remote', snippet($text, $off, strlen($m)));
            $remoteStrong = true;
        }
    }
    if ($negatedPresence) {
        $add('remote', 'Keine Präsenzpflicht genannt');
        $remoteStrong = true;
    }

    /* ---------------- 3. Region ---------------- */
    $scope = location_scope($loc, $homeCountries);
    $regionStrong = false;
    $regionWeak = false;
    $textEurope = (bool)preg_match('/\b(?:' . RX_REGION_EU . '|' . RX_WORLDWIDE . ')\b/u', $text)
        || preg_match('/\b(?:' . implode('|', array_map('preg_quote', $homeCountries)) . ')\b/u', $text);

    // „US only“, „UK only“, „Canada only“ …
    foreach (rx_matches('/\b(' . RX_NON_EU . '|' . RX_COUNTRY_EU . ')\s*(?:\)|-|based)?\s*(?:residents? |candidates? |applicants? )?only\b/u', $text) as [$m, $off]) {
        if (!is_home($m, $homeCountries)) {
            $add('region', 'Nur für bestimmtes Land', snippet($text, $off, strlen($m)));
            $regionStrong = true;
        }
    }
    // „must be located in the US“, „eligible to work in the US“
    $rxPlace = '(?:the )?((?:' . RX_NON_EU . '|' . RX_COUNTRY_EU . '|' . RX_REGION_EU . ')\b(?:\s*(?:or|oder|,|and|\/)\s*(?:the )?(?:' . RX_NON_EU . '|' . RX_COUNTRY_EU . '|' . RX_REGION_EU . ')\b)*)';
    foreach ([
        '/\bmust (?:currently )?(?:be )?(?:located|based|resid\w+|liv\w+) in ' . $rxPlace . '/u',
        '/\b(?:candidates?|applicants?|you) (?:must|need to|should) (?:be )?(?:located|based|resid\w+|liv\w+) in ' . $rxPlace . '/u',
        '/\b(?:authori[sz]ed|eligible|legally (?:able|allowed)|permission|right|work permit) (?:to work )?(?:in|for) ' . $rxPlace . '/u',
        '/\b(?:wohnsitz|wohnort) (?:in|innerhalb) ' . $rxPlace . '/u',
    ] as $rx) {
        foreach (rx_matches($rx, $text, 1) as [$place, $off]) {
            if (is_home($place, $homeCountries) || preg_match('/\b(?:' . RX_REGION_EU . ')\b/u', $place)) {
                $add('europe', 'Standortvorgabe passt', snippet($text, $off, strlen($place)));
            } else {
                $add('region', 'Wohnsitz in anderem Land verlangt', snippet($text, $off, strlen($place)));
                $regionStrong = true;
            }
        }
    }
    foreach (rx_matches('/\b(?:u\.?s\.? citizens?(?:hip)?|green card|security clearance|w-?2 (?:employee|only|contract)|1099)\b/u', $text) as [$m, $off]) {
        $add('region', 'US-spezifische Voraussetzung', snippet($text, $off, strlen($m)));
        $regionStrong = true;
    }
    foreach (rx_matches('/\b(?:(?:est|edt|pst|pdt|cst|cdt|mst|eastern|pacific|mountain) (?:standard )?(?:time|time ?zone|hours)|us (?:time ?zones?|hours|business hours)|(?:est|pst|edt|pdt)\b)/u', $text) as [$m, $off]) {
        $add('region_weak', 'US-Zeitzone erwähnt', snippet($text, $off, strlen($m)));
        $regionWeak = true;
    }

    if ($scope === 'non_europe') {
        $add('region', 'Ort außerhalb Europas', (string)$job['location']);
        $regionStrong = true;
    } elseif ($scope === 'other_europe') {
        $add('region_weak', 'Nur anderes europäisches Land angegeben', (string)$job['location']);
        $regionWeak = true;
    } elseif (in_array($scope, ['home', 'europe', 'worldwide'], true)) {
        $add('europe', ['home' => 'Wohnland passt', 'europe' => 'Europa / EMEA', 'worldwide' => 'Weltweit'][$scope], (string)$job['location']);
    }

    /* ---------------- 4. Kanaren-Check ---------------- */
    foreach (rx_matches('/\b(?:canary islands|kanarische\w* inseln|kanaren|canarias|islas canarias)\b/u', $text) as [$m, $off]) {
        $ctx = window($text, $off, 50);
        if (preg_match('/\b(?:except\w*|exclud\w*|not (?:eligible|available|possible)|ausgenommen|außer|ohne|ausgeschlossen|excepto|excluid\w*|no incluye)\b/u', $ctx)) {
            $add('canary', 'Kanarische Inseln ausgeschlossen!', snippet($text, $off, strlen($m)));
        } else {
            $add('info', 'Kanarische Inseln erwähnt', snippet($text, $off, strlen($m)));
        }
    }

    /* ---------------- 5. Urteil ---------------- */
    if ($regionStrong && !($scope === 'home' || $scope === 'europe' || $scope === 'worldwide') ) {
        $verdict = 'region';
    } elseif ($regionStrong && $scope !== 'home' && !$textEurope) {
        $verdict = 'region';
    } elseif ($hybridStrong) {
        $verdict = 'hybrid';
    } elseif ($regionStrong || $regionWeak) {
        $verdict = 'check';
    } elseif ($remoteStrong) {
        $verdict = 'remote';
    } elseif ($hybridWeak) {
        $verdict = 'check';
    } elseif ($isRemoteBoard && (in_array($scope, ['home', 'europe', 'worldwide'], true) || ($scope === 'unknown' && $textEurope))) {
        $add('remote', 'Reine Remote-Jobbörse, Region passt');
        $verdict = 'remote';
    } else {
        if ($isRemoteBoard) {
            $add('info', 'Remote-Jobbörse, aber keine Region angegeben');
        } else {
            $add('info', 'Keine eindeutige 100-%-Remote-Aussage gefunden');
        }
        $verdict = 'check';
    }

    return ['verdict' => $verdict, 'reasons' => $r];
}

/* ---------------- Hilfsfunktionen ---------------- */

/** @return array<array{0:string,1:int}> Treffer und Byte-Offset */
function rx_matches(string $rx, string $text, int $group = 0): array
{
    if (!preg_match_all($rx, $text, $mm, PREG_OFFSET_CAPTURE)) return [];
    $out = [];
    foreach ($mm[$group] as $m) {
        if ($m[1] >= 0 && $m[0] !== '') $out[] = [$m[0], $m[1]];
    }
    return $out;
}

function is_negated(string $text, int $off): bool
{
    $before = substr($text, max(0, $off - 40), min(40, $off));
    return (bool)preg_match(RX_NEG, $before);
}

/** „hybrid cloud“, „agile und hybride Projektmethoden“ usw. sind kein Arbeitsmodell */
function is_technical_hybrid(string $text, int $off, int $len): bool
{
    $after = substr($text, $off + $len, 40);
    $before = substr($text, max(0, $off - 35), min(35, $off));
    if (preg_match('/^[\s-]*(?:cloud|it\b|infra\w*|apps?\b|mobile|systems?|architektur|architecture|solutions?|lösung\w*|vehicle|fahrzeug\w*|antrieb\w*|engine|approach\w*|ansatz|ansätze|methodolog\w*|method\w*|projekt\w*|project\w*|vorgehen\w*|pm\b|environment\w*|umgebung\w*|landscape|integration|events?|veranstaltung\w*|meetings?|workshops?|data|kubernetes|deploy\w*|operations|edge|ai\b|ki\b|energy|power|modell(?:e|en)? (?:der|des|im) projekt|delivery|frameworks?|sales|vertrieb|work-?flows?)/u', $after)) {
        return true;
    }
    return (bool)preg_match('/(?:agil\w*|wasserfall|waterfall|classic\w*|klassisch\w*|traditional\w*|predictive|prädiktiv\w*|scrum|kanban)\s*(?:,|\/|&|and|und|or|oder|sowie|as well as)?\s*(?:\p{L}+\s*(?:,|\/|&|and|und|or|oder)\s*)?$/u', $before);
}

function window(string $text, int $off, int $radius): string
{
    $start = max(0, $off - $radius);
    return substr($text, $start, $radius * 2);
}

function snippet(string $text, int $off, int $len, int $ctx = 60): string
{
    $start = max(0, $off - $ctx);
    $s = substr($text, $start, $len + 2 * $ctx);
    $s = mb_convert_encoding($s, 'UTF-8', 'UTF-8'); // abgeschnittene Multibyte-Zeichen bereinigen
    $s = trim(str_replace("\n", ' ', $s));
    return ($start > 0 ? '…' : '') . $s . (($off + $len + $ctx) < strlen($text) ? '…' : '');
}

function is_home(string $place, array $homeCountries): bool
{
    foreach ($homeCountries as $c) {
        if ($c !== '' && preg_match('/\b' . preg_quote($c, '/') . '\b/u', $place)) return true;
    }
    return false;
}

/** home | europe | worldwide | other_europe | non_europe | unknown */
function location_scope(string $loc, array $homeCountries): string
{
    $loc = trim($loc);
    if ($loc === '' || preg_match('/^(?:remote|remote job|anywhere \(remote\)|n\/a|-)$/u', $loc)) {
        return $loc === '' ? 'unknown' : 'worldwide';
    }
    foreach (CITY_COUNTRY as $city => $country) {
        if (str_contains($loc, $city)) $loc .= ' ' . $country;
    }
    if (is_home($loc, $homeCountries)) return 'home';
    if (preg_match('/\b(?:' . RX_REGION_EU . ')\b/u', $loc)) return 'europe';
    if (preg_match('/\b(?:' . RX_WORLDWIDE . ')\b/u', $loc)) return 'worldwide';
    if (preg_match('/\b(?:' . RX_COUNTRY_EU . ')\b/u', $loc)) return 'other_europe';
    if (preg_match('/\b(?:' . RX_NON_EU . ')\b/u', $loc)) return 'non_europe';
    return 'unknown';
}

/* ================= Sprache ================= */

const LANG_NAMES = ['de' => 'Deutsch', 'en' => 'Englisch', 'es' => 'Spanisch', 'fr' => 'Französisch',
    'nl' => 'Niederländisch', 'it' => 'Italienisch', 'pt' => 'Portugiesisch', 'pl' => 'Polnisch',
    'sv' => 'Schwedisch', 'da' => 'Dänisch', 'cs' => 'Tschechisch'];

/** Häufige Füllwörter je Sprache – einfache, robuste Spracherkennung ohne Zusatzbibliothek */
const LANG_STOPWORDS = [
    'de' => ['und', 'der', 'die', 'das', 'mit', 'für', 'wir', 'sie', 'ist', 'nicht', 'auf', 'dein', 'deine', 'ihre', 'bei', 'unser', 'eine', 'sind', 'werden', 'oder'],
    'en' => ['the', 'and', 'with', 'you', 'our', 'for', 'are', 'will', 'your', 'this', 'that', 'have', 'from', 'team', 'work', 'experience', 'we', 'is', 'of', 'to'],
    'es' => ['y', 'el', 'la', 'los', 'las', 'con', 'para', 'del', 'una', 'que', 'por', 'experiencia', 'trabajo', 'nuestro', 'equipo', 'somos', 'buscamos', 'como', 'en', 'tu'],
    'fr' => ['et', 'le', 'les', 'des', 'avec', 'pour', 'nous', 'vous', 'une', 'est', 'dans', 'sur', 'votre', 'notre', 'sont', 'être', 'expérience', 'du', 'au', 'poste'],
    'nl' => ['en', 'het', 'een', 'van', 'met', 'voor', 'wij', 'jij', 'je', 'zijn', 'onze', 'werk', 'ervaring', 'naar', 'ook', 'bij', 'wat', 'dat', 'niet', 'als'],
    'it' => ['e', 'il', 'di', 'con', 'per', 'una', 'gli', 'della', 'che', 'sono', 'nostro', 'esperienza', 'lavoro', 'nel', 'alla', 'delle', 'siamo', 'cerchiamo', 'non', 'anche'],
    'pt' => ['e', 'o', 'os', 'com', 'para', 'uma', 'que', 'não', 'nossa', 'nosso', 'experiência', 'trabalho', 'você', 'são', 'mais', 'na', 'no', 'da', 'do', 'equipe'],
    'pl' => ['i', 'w', 'z', 'na', 'do', 'się', 'jest', 'dla', 'oraz', 'nie', 'jako', 'pracy', 'doświadczenie', 'od', 'że', 'lub', 'będzie', 'naszego', 'zespołu', 'oferujemy'],
];

function detect_language(string $text): ?string
{
    $words = preg_split('/[^\p{L}]+/u', mb_strtolower(mb_substr($text, 0, 4000)), -1, PREG_SPLIT_NO_EMPTY);
    if (count($words) < 15) return null; // zu wenig Text für eine sichere Aussage
    $freq = array_count_values($words);
    $scores = [];
    foreach (LANG_STOPWORDS as $lang => $list) {
        $scores[$lang] = 0;
        foreach ($list as $w) $scores[$lang] += $freq[$w] ?? 0;
    }
    arsort($scores);
    $best = array_key_first($scores);
    return $scores[$best] >= 3 ? $best : null;
}

/**
 * Prüft Anzeigensprache und verlangte Sprachkenntnisse.
 * @return array{lang:?string, ok:bool, reasons:array}
 */
function language_check(array $job, array $allowed): array
{
    $plain = html_to_text((string)($job['description'] ?? ''));
    $lang = detect_language(($job['title'] ?? '') . ' ' . $plain);
    $reasons = [];
    $ok = $lang === null || in_array($lang, $allowed, true);
    if (!$ok) {
        $reasons[] = ['type' => 'lang', 'label' => 'Anzeige auf ' . (LANG_NAMES[$lang] ?? $lang), 'snippet' => ''];
    }

    // „fluent French required“, „verhandlungssicheres Niederländisch“, „francés nativo“
    $other = [
        'fr' => 'french|französisch\w*|francés|francese',
        'nl' => 'dutch|niederländisch\w*|holländisch\w*|neerlandés|flemish|flämisch',
        'it' => 'italian|italienisch\w*|italiano',
        'pt' => 'portuguese|portugiesisch\w*|portugués',
        'pl' => 'polish|polnisch\w*|polaco',
        'sv' => 'swedish|schwedisch\w*|sueco',
        'da' => 'danish|dänisch\w*|danés',
        'cs' => 'czech|tschechisch\w*|checo',
        'no' => 'norwegian|norwegisch\w*|noruego',
        'fi' => 'finnish|finnisch\w*|finlandés',
    ];
    $text = norm(($job['title'] ?? '') . ' . ' . $plain);
    $level = '(?:fluent|fluency|native|proficient|proficiency|business[- ]level|c1|c2|b2|excellent|strong|written and spoken|mother tongue|fließend\w*|verhandlungssicher\w*|muttersprach\w*|sehr gute\w*|nativo|nativa|fluido|alto nivel|dominio)';
    foreach ($other as $code => $rxLang) {
        if (in_array($code, $allowed, true)) continue;
        $rx = '/\b' . $level . '\b[^.\n]{0,40}?\b(?:' . $rxLang . ')\b|\b(?:' . $rxLang . ')\b[^.\n]{0,30}?\b(?:' . $level . '|required|is a must|mandatory|erforderlich|vorausgesetzt|zwingend|imprescindible|obligatorio)\b/u';
        foreach (rx_matches($rx, $text) as [$m, $off]) {
            $before = substr($text, max(0, $off - 40), min(40, $off));
            $after = substr($text, $off + strlen($m), 30);
            if (preg_match('/\b(?:plus|bonus|nice to have|wünschenswert|von vorteil|ein plus|is an asset|advantage|deseable|valorable|not required|nicht erforderlich|kein muss|optional)\b/u', $before . $m . $after)) {
                $reasons[] = ['type' => 'info', 'label' => (LANG_NAMES[$code] ?? $code) . ' von Vorteil', 'snippet' => snippet($text, $off, strlen($m))];
                continue;
            }
            $reasons[] = ['type' => 'lang', 'label' => (LANG_NAMES[$code] ?? strtoupper($code)) . ' wird verlangt', 'snippet' => snippet($text, $off, strlen($m))];
            $ok = false;
            break;
        }
    }
    return ['lang' => $lang, 'ok' => $ok, 'reasons' => $reasons];
}
