# Changelog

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
