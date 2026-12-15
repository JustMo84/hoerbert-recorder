<?php
declare(strict_types=1);

/** Sendet eine HTML-Mail (mit Text-Alternative) per PHP mail() oder SMTP. */
function send_mail(string $to, string $subject, string $html, string $text): void
{
    $cfg = config('mail') ?? [];
    $from = (string)($cfg['from'] ?? 'noreply@localhost');
    $fromName = (string)($cfg['from_name'] ?? 'Remote-Job-Radar');
    if (!filter_var($to, FILTER_VALIDATE_EMAIL)) {
        throw new InvalidArgumentException("Ungültige E-Mail-Adresse: $to");
    }

    $boundary = 'b' . bin2hex(random_bytes(12));
    $encSubject = '=?UTF-8?B?' . base64_encode($subject) . '?=';
    $headers = [
        'From: =?UTF-8?B?' . base64_encode($fromName) . "?= <$from>",
        'MIME-Version: 1.0',
        "Content-Type: multipart/alternative; boundary=\"$boundary\"",
        'Date: ' . date(DATE_RFC2822),
        'Message-ID: <' . bin2hex(random_bytes(10)) . '@' . (explode('@', $from)[1] ?? 'localhost') . '>',
    ];
    $body = "--$boundary\r\nContent-Type: text/plain; charset=UTF-8\r\nContent-Transfer-Encoding: base64\r\n\r\n"
        . chunk_split(base64_encode($text))
        . "--$boundary\r\nContent-Type: text/html; charset=UTF-8\r\nContent-Transfer-Encoding: base64\r\n\r\n"
        . chunk_split(base64_encode($html))
        . "--$boundary--\r\n";

    if (($cfg['method'] ?? 'mail') === 'smtp') {
        smtp_send($cfg['smtp'] ?? [], $from, $to, array_merge(["To: <$to>", "Subject: $encSubject"], $headers), $body);
        return;
    }
    if (!mail($to, $encSubject, $body, implode("\r\n", $headers), '-f' . $from)) {
        throw new RuntimeException('mail() fehlgeschlagen – ggf. SMTP in config.php einrichten.');
    }
}

/** Minimaler SMTP-Client (STARTTLS/SSL + AUTH LOGIN), ohne externe Bibliotheken */
function smtp_send(array $s, string $from, string $to, array $headers, string $body): void
{
    $secure = $s['secure'] ?? 'tls';
    $host = ($secure === 'ssl' ? 'ssl://' : 'tcp://') . $s['host'] . ':' . (int)($s['port'] ?? 587);
    $fp = stream_socket_client($host, $errno, $errstr, 20);
    if (!$fp) throw new RuntimeException("SMTP-Verbindung fehlgeschlagen: $errstr");
    stream_set_timeout($fp, 20);

    $read = function () use ($fp): string {
        $data = '';
        while (($line = fgets($fp, 515)) !== false) {
            $data .= $line;
            if (strlen($line) < 4 || $line[3] === ' ') break;
        }
        return $data;
    };
    $cmd = function (?string $c, array $ok) use ($fp, $read): string {
        if ($c !== null) fwrite($fp, $c . "\r\n");
        $resp = $read();
        if (!in_array((int)substr($resp, 0, 3), $ok, true)) {
            $shown = ($c !== null && str_starts_with($c, 'AUTH')) ? 'AUTH' : (string)$c;
            throw new RuntimeException('SMTP-Fehler bei „' . $shown . '“: ' . trim($resp));
        }
        return $resp;
    };

    $ehloHost = gethostname() ?: 'localhost';
    $cmd(null, [220]);
    $cmd("EHLO $ehloHost", [250]);
    if ($secure === 'tls') {
        $cmd('STARTTLS', [220]);
        if (!stream_socket_enable_crypto($fp, true, STREAM_CRYPTO_METHOD_TLS_CLIENT)) {
            throw new RuntimeException('STARTTLS fehlgeschlagen');
        }
        $cmd("EHLO $ehloHost", [250]);
    }
    if (!empty($s['user'])) {
        $cmd('AUTH LOGIN', [334]);
        $cmd(base64_encode((string)$s['user']), [334]);
        $cmd(base64_encode((string)$s['pass']), [235]);
    }
    $cmd("MAIL FROM:<$from>", [250]);
    $cmd("RCPT TO:<$to>", [250, 251]);
    $cmd('DATA', [354]);
    $data = implode("\r\n", $headers) . "\r\n\r\n" . $body;
    $data = preg_replace('/^\./m', '..', $data); // Dot-Stuffing
    $cmd($data . "\r\n.", [250]);
    $cmd('QUIT', [221]);
    fclose($fp);
}
