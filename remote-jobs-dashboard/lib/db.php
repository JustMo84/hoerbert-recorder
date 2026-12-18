<?php
declare(strict_types=1);

function db(): PDO
{
    static $pdo = null;
    if ($pdo !== null) {
        return $pdo;
    }
    $file = getenv('RJD_DB') ?: DATA_DIR . '/jobs.sqlite';
    $pdo = new PDO('sqlite:' . $file);
    $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    $pdo->setAttribute(PDO::ATTR_DEFAULT_FETCH_MODE, PDO::FETCH_ASSOC);
    $pdo->exec('PRAGMA journal_mode = WAL; PRAGMA busy_timeout = 10000; PRAGMA foreign_keys = ON;');
    migrate($pdo);
    return $pdo;
}

function migrate(PDO $pdo): void
{
    $pdo->exec(<<<SQL
CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,          -- quelle:externe_id
    source        TEXT NOT NULL,
    title         TEXT NOT NULL,
    company       TEXT,
    url           TEXT,
    location      TEXT,
    description   TEXT,
    tags          TEXT,
    salary        TEXT,
    published_at  INTEGER,
    first_seen    INTEGER NOT NULL,
    last_seen     INTEGER NOT NULL,
    dedup_key     TEXT,
    duplicate_of  INTEGER,
    verdict       TEXT NOT NULL DEFAULT 'check', -- remote | check | hybrid | region
    reasons       TEXT,                          -- JSON
    language      TEXT,                          -- erkannte Anzeigensprache (de/en/es/…)
    lang_ok       INTEGER NOT NULL DEFAULT 1,    -- 0 = andere Sprache bzw. verlangt andere Sprache
    req_ok        INTEGER NOT NULL DEFAULT 1,    -- 0 = Anforderungs-Filter schlägt an
    manual_verdict TEXT,
    starred       INTEGER NOT NULL DEFAULT 0,
    hidden        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_jobs_verdict ON jobs(verdict);
CREATE INDEX IF NOT EXISTS idx_jobs_first_seen ON jobs(first_seen);
CREATE INDEX IF NOT EXISTS idx_jobs_dedup ON jobs(dedup_key);
CREATE INDEX IF NOT EXISTS idx_jobs_lang ON jobs(lang_ok);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    email        TEXT NOT NULL,
    label        TEXT,
    keywords     TEXT,          -- leer = Suchprofil aus den Einstellungen
    min_verdict  TEXT NOT NULL DEFAULT 'remote', -- remote | check
    frequency    TEXT NOT NULL DEFAULT 'daily',  -- instant | daily
    token        TEXT NOT NULL,
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   INTEGER NOT NULL,
    last_sent_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  INTEGER NOT NULL,
    source      TEXT NOT NULL,
    fetched     INTEGER NOT NULL DEFAULT 0,
    new_jobs    INTEGER NOT NULL DEFAULT 0,
    error       TEXT
);
SQL);
    // Spalten nachrüsten, falls die Datenbank aus einer älteren Version stammt
    $cols = array_column($pdo->query('PRAGMA table_info(jobs)')->fetchAll(PDO::FETCH_ASSOC), 'name');
    if (!in_array('req_ok', $cols, true)) {
        $pdo->exec('ALTER TABLE jobs ADD COLUMN req_ok INTEGER NOT NULL DEFAULT 1');
    }
}

/** Jobs, die alle Filter bestehen – oder von Hand als passend markiert wurden */
const SQL_PASSES_FILTERS = "(COALESCE(manual_verdict, '') = 'remote' OR (lang_ok = 1 AND req_ok = 1))";
