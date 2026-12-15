<?php
declare(strict_types=1);

function http_get(string $url, array $headers = [], int $timeout = 30): string
{
    $ch = curl_init($url);
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_FOLLOWLOCATION => true,
        CURLOPT_MAXREDIRS      => 5,
        CURLOPT_TIMEOUT        => $timeout,
        CURLOPT_CONNECTTIMEOUT => 15,
        CURLOPT_ENCODING       => '',
        CURLOPT_USERAGENT      => 'Mozilla/5.0 (compatible; RemoteJobRadar/1.0; private job dashboard)',
        CURLOPT_HTTPHEADER     => array_merge(['Accept: application/json, application/rss+xml, application/xml;q=0.9, */*;q=0.8'], $headers),
    ]);
    $body = curl_exec($ch);
    $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $err  = curl_error($ch);
    curl_close($ch);
    if ($body === false) {
        throw new RuntimeException("Verbindungsfehler: $err");
    }
    if ($code >= 400) {
        throw new RuntimeException("HTTP $code von " . parse_url($url, PHP_URL_HOST));
    }
    return (string)$body;
}

function http_json(string $url, array $headers = []): array
{
    $data = json_decode(http_get($url, $headers), true);
    if (!is_array($data)) {
        throw new RuntimeException('Ungültige JSON-Antwort von ' . parse_url($url, PHP_URL_HOST));
    }
    return $data;
}

function http_xml(string $url): SimpleXMLElement
{
    $prev = libxml_use_internal_errors(true);
    $xml = simplexml_load_string(http_get($url), SimpleXMLElement::class, LIBXML_NOCDATA);
    libxml_use_internal_errors($prev);
    if ($xml === false) {
        throw new RuntimeException('Ungültiger RSS-Feed: ' . parse_url($url, PHP_URL_HOST));
    }
    return $xml;
}
