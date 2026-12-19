"""config.py, ajustes persistidos y logging rotativo."""

import json
import logging

from droidops import config
from droidops.core.logging_setup import setup_logging, shutdown_logging
from droidops.db.settings_store import SettingsStore


# --- config ---------------------------------------------------------------

def test_home_defaults_to_localappdata(monkeypatch, tmp_path):
    monkeypatch.delenv(config.ENV_HOME, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config.data_home() == tmp_path / "DroidOps"


def test_home_override(app_home, tmp_path):
    assert app_home.home == tmp_path / "DroidOps"
    assert app_home.db_file == app_home.home / "droidops.db"
    assert app_home.log_file == app_home.home / "logs" / "droidops.log"
    assert app_home.managed_adb == app_home.home / "platform-tools" / "adb.exe"


def test_ensure_creates_folders_but_not_platform_tools(app_home):
    app_home.ensure()
    for folder in (app_home.logs_dir, app_home.cache_dir, app_home.reports_dir, app_home.backups_dir):
        assert folder.is_dir()
    assert not app_home.platform_tools_dir.exists()


def test_resources_are_packaged():
    data = json.loads(config.resource_path("suspicious.json").read_text(encoding="utf-8"))
    assert data["paquetes"] == []
    assert "_formato" in data
    assert config.resource_path("never_remove").is_dir()


# --- settings -------------------------------------------------------------

def test_settings_defaults_and_roundtrip(db):
    store = SettingsStore(db)
    assert store.get("theme") == "oscuro"
    assert store.get("catalog_max_age_days") == 7
    assert store.get("no_existe") is None
    assert store.get("no_existe", "x") == "x"

    store.set("theme", "claro")
    store.set("adb_path", r"C:\Herramientas\adb.exe")
    store.set("catalog_max_age_days", 3)
    reopened = SettingsStore(db)
    assert reopened.get("theme") == "claro"
    assert reopened.get("adb_path") == r"C:\Herramientas\adb.exe"
    assert reopened.get("catalog_max_age_days") == 3
    assert reopened.all()["theme"] == "claro"

    reopened.reset("theme")
    assert reopened.get("theme") == "oscuro"


def test_settings_corrupt_value_falls_back(db):
    db.execute("INSERT INTO settings (key, value) VALUES ('theme', '{roto')")
    db.commit()
    assert SettingsStore(db).get("theme") == "oscuro"


# --- logging --------------------------------------------------------------

def test_logging_writes_utf8_file(app_home):
    log = setup_logging(app_home.log_file)
    log.info("Celular conectado: Señal ñandú")
    shutdown_logging()
    text = app_home.log_file.read_text(encoding="utf-8")
    assert "Celular conectado: Señal ñandú" in text
    assert "INFO" in text


def test_logging_is_idempotent_and_rotates(app_home):
    setup_logging(app_home.log_file, max_bytes=500, backup_count=2)
    setup_logging(app_home.log_file, max_bytes=500, backup_count=2)
    ours = [h for h in logging.getLogger().handlers if getattr(h, "_droidops_handler", False)]
    assert len(ours) == 1

    log = logging.getLogger("droidops.prueba")
    for i in range(50):
        log.info("línea de relleno número %03d para forzar la rotación", i)
    shutdown_logging()
    files = sorted(p.name for p in app_home.logs_dir.iterdir())
    assert files == ["droidops.log", "droidops.log.1", "droidops.log.2"]
