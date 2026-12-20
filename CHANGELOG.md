# Changelog

## v0.3.0 — quick method (one PowerShell line, no traces)

### New
- **Quick method:** `irm https://raw.githubusercontent.com/harrigonsa/DroidOps/main/run.ps1 | iex` downloads the latest release, **verifies its SHA-256**, runs DroidOps from its own
  temporary folder and, when you close it, removes everything it created — program, data, history, its
  `adb` copy and server, temporary files (including PyInstaller's) and any adb key created during the
  session. Tested: TEMP, LOCALAPPDATA, APPDATA, `.android` and the Desktop are left exactly as before.
- Launcher options: `-ConservarDatos` (keep history in `%LOCALAPPDATA%\DroidOps`), `-Version`, and
  `-Desde` (USB stick or other server, for offline PCs). Leftovers from an interrupted run are cleaned
  the next time.
- **Portable mode in the app:** "modo portátil" in the title and status bar, a warning on the Device view,
  and a confirmation before closing if changes were applied (the history is deleted on close). Reports
  default to the Desktop.
- Each release now includes `DroidOps.exe.sha256`.

## v0.2.0 — protect company apps and give them priority

### New
- **🛡 Protect company apps**, now front and center: a green panel in *Device* and *Packages* with a
  **Protect company apps…** picker (search, mark, save). Protected apps show a shield, can be filtered
  with **Solo protegidas**, and are **BLOCKED** in every preview — buttons, profiles and Claude's
  proposals alike (only expert mode can touch them).
- **Give priority** (*Dar prioridad*), a new reversible action: removes battery optimization (Doze
  whitelist), allows background work and sets the standby bucket to *active* — the same as
  *Battery › Unrestricted* in the phone settings. Only what is missing is changed, so *Undo* restores
  exactly the previous state. Available in Packages, in profiles and to the AI analysis.
- Package detail: **¿Es una app de la empresa?** panel with **Protect and give priority** and
  **Remove protection**.
- Command line: `proteger [PACKAGE…] [--nota] [--quitar]` and `apply --prioritize PACKAGE…`.
- AI analysis: the export marks company apps (`"empresa": true`) and the prompt asks Claude to give them
  priority and never remove or restrict them.

### Changed
- A profile item **Conservar** (keep) now blocks only removing or restricting actions, so the same profile
  can keep an app and give it priority.
- The Packages view keeps the selected app after applying actions.

## v0.1.0 — first public release

First version of DroidOps, by Harrison González Santa (Colombia).

**Download:** `DroidOps.exe` (Windows 10/11 x64, single file, `adb` included). No installation and no
Python needed.

### Included
- Automatic phone detection, per-brand USB debugging guides with text mock-ups and troubleshooting, and a
  diagnosis of why Windows sees the phone but adb doesn't (driver, debugging, cable).
- Full and quick scans; the first scan is kept as the baseline.
- Package explorer with UAD-ng risk levels (catalog downloaded at runtime) and Spanish descriptions for
  177 common Samsung, Xiaomi, Motorola, Google and third-party preinstalled apps.
- Reversible actions with mandatory preview: uninstall (user 0), disable, restrict background, standby
  bucket, animation scale. Never-touch guardrails and expert mode.
- History with undo per action, per session or back to the first scan; resume interrupted batches.
- Battery view, 11-check security audit, fleet inventory, JSON profiles and 4 example profiles.
- AI analysis with Claude (Settings › Análisis con IA): exhaustive device export with the prompt included,
  import of Claude's answer as a profile, applied with preview and guardrails.
- Per-device PDF/HTML report and fleet Excel report.
- Dark and light themes; command-line interface (`DroidOps.exe --help`).

### Known limitations
- Interface and reports are in Spanish.
- The executable is not code-signed, so Windows SmartScreen may warn on first run.
- Tested on a real Xiaomi (MIUI 14, Android 13); Samsung support is covered by tests with recorded
  outputs but not yet on a physical Samsung.
