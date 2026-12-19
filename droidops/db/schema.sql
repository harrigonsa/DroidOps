-- DroidOps: esquema inicial (versión 1).
-- Las migraciones siguientes van en migrations/00N_descripcion.sql (ver migrations/README.md).
-- PRAGMA foreign_keys = ON lo activa db/database.py en cada conexión
-- (dentro de una transacción ese PRAGMA no tendría efecto).
-- Todas las fechas se guardan en UTC, formato ISO 8601.

CREATE TABLE schema_version (version INTEGER NOT NULL, applied_at TEXT NOT NULL);

CREATE TABLE devices (
  id            INTEGER PRIMARY KEY,
  serial        TEXT NOT NULL UNIQUE,
  manufacturer  TEXT, model TEXT, brand_family TEXT,      -- samsung, xiaomi, motorola, oppo, huawei, other
  android_release TEXT, sdk INTEGER, security_patch TEXT, rom_display TEXT,
  owner_name TEXT, area TEXT, asset_tag TEXT, notes TEXT,
  first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'nuevo'                    -- nuevo, optimizado, con_alertas, pendiente
);

CREATE TABLE scans (
  id INTEGER PRIMARY KEY,
  device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  started_at TEXT NOT NULL, finished_at TEXT,
  kind TEXT NOT NULL,                                     -- inicial, previo, posterior, reescaneo
  battery_level INTEGER, battery_health TEXT, battery_temp REAL,
  storage_free_mb INTEGER, storage_total_mb INTEGER, ram_total_mb INTEGER,
  is_baseline INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE scan_packages (
  scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
  package TEXT NOT NULL,
  state TEXT NOT NULL,                                    -- enabled, disabled, uninstalled_user0
  is_system INTEGER NOT NULL, installer TEXT, version_name TEXT,
  first_install TEXT, last_update TEXT, apk_path TEXT,
  PRIMARY KEY (scan_id, package)
);

CREATE TABLE catalog_sources (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, url TEXT NOT NULL,
  etag TEXT, last_modified TEXT, fetched_at TEXT, entries INTEGER
);

CREATE TABLE catalog_entries (
  package TEXT PRIMARY KEY,
  -- Ajuste sobre la especificación: ON DELETE CASCADE para que borrar una fuente limpie sus entradas.
  source_id INTEGER REFERENCES catalog_sources(id) ON DELETE CASCADE,
  list TEXT, removal TEXT, description TEXT,              -- texto libre: se toleran valores nuevos
  dependencies TEXT, needed_by TEXT, labels TEXT          -- JSON
);

CREATE TABLE catalog_overrides (
  package TEXT PRIMARY KEY,
  description_es TEXT, removal_override TEXT, keep_always INTEGER NOT NULL DEFAULT 0,
  notes TEXT, updated_at TEXT NOT NULL
);

CREATE TABLE profiles (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT,
  brand_family TEXT, model_pattern TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE profile_items (
  profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  target TEXT NOT NULL,                                   -- paquete, paquete/componente o clave de ajuste
  action TEXT NOT NULL,                                   -- uninstall, disable, restrict_bg, standby_restricted, keep, setting
  value TEXT,
  PRIMARY KEY (profile_id, target, action)
);

CREATE TABLE sessions (
  id INTEGER PRIMARY KEY,
  device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  -- Ajuste sobre la especificación: ON DELETE SET NULL para poder borrar un perfil
  -- sin perder el historial de las sesiones que lo usaron.
  profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL,
  windows_user TEXT, started_at TEXT NOT NULL, finished_at TEXT,
  status TEXT NOT NULL                                    -- en_curso, completa, incompleta, revertida
);

CREATE TABLE actions_log (
  id INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  target TEXT NOT NULL, action TEXT NOT NULL,
  previous_value TEXT, new_value TEXT,
  command TEXT NOT NULL, exit_code INTEGER, output TEXT,
  executed_at TEXT NOT NULL,
  reverted_at TEXT, revert_command TEXT
);

CREATE TABLE audit_findings (
  id INTEGER PRIMARY KEY,
  scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
  check_code TEXT NOT NULL, severity TEXT NOT NULL,       -- alta, media, baja, info
  target TEXT, detail TEXT, recommendation TEXT
);

CREATE TABLE checklists (
  session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  item TEXT NOT NULL, ok INTEGER, note TEXT, checked_at TEXT,
  PRIMARY KEY (session_id, item)
);

CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);

CREATE INDEX ix_scans_device ON scans(device_id, started_at);
CREATE INDEX ix_actions_session ON actions_log(session_id);
CREATE INDEX ix_findings_scan ON audit_findings(scan_id);
