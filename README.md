<p align="center">
  <img src="droidops/resources/icons/droidops.png" width="96" alt="DroidOps icon">
</p>

<h1 align="center">DroidOps</h1>

<p align="center">
  <b>Windows desktop app that debloats, speeds up and audits office Android phones over ADB — no root, fully reversible.</b><br>
  Built for IT support teams that manage a fleet of company phones. Interface and reports in Spanish.
</p>

<p align="center">
  <a href="#quick-method"><b>⚡ Quick method</b></a> ·
  <a href="https://github.com/harrigonsa/DroidOps/releases/latest"><b>⬇ Download DroidOps.exe</b></a> ·
  <a href="docs/MANUAL_DE_USUARIO.md">User manual (Spanish)</a> ·
  <a href="docs/DESARROLLO.md">Developer notes (Spanish)</a>
</p>

---

![Packages view](docs/screenshots/02_paquetes.png)

## Features

- **⚡ Quick method:** one PowerShell line downloads, verifies and runs DroidOps — and removes every trace
  when you close it. See [Quick method](#quick-method).
- **One file, nothing to install.** `DroidOps.exe` ships with its own `adb`. Copy it to any Windows 10/11
  PC, plug in a phone with USB debugging enabled and it works.
- **🛡 Protect company apps — and give them priority.** Mark your company's apps (payroll, sales, CRM,
  MDM, banking, messaging) once: nothing in DroidOps — buttons, profiles or Claude's proposals — can
  uninstall, disable or restrict them. **Give priority** does what *Battery › Unrestricted* does on the
  phone: removes battery optimization, allows background work and sets the standby bucket to *active*,
  so the app keeps running and gets its notifications. Reversible from History.
- **Step-by-step connection guides** per brand (Samsung, Xiaomi, Motorola, Oppo/Realme/OnePlus,
  Huawei/Honor, Pixel), with text mock-ups of each phone screen and troubleshooting. DroidOps also tells
  you *why* Windows sees the phone but adb doesn't (missing driver, debugging off, charge-only cable).
- **Package explorer** with risk level (Recommended, Advanced, Expert, Unsafe), state, filters and
  descriptions — in Spanish for the most common Samsung, Xiaomi, Motorola and Google apps.
- **Reversible actions only:** uninstall for user 0, disable (freeze), restrict background, standby
  bucket, animation scale. Every action goes through a **mandatory preview**.
- **Guardrails that can't be bypassed:** a "never touch" list (system, phone, settings, Play Services,
  package installer…), the phone's active keyboard, launcher, SMS and dialer apps, and brand-critical
  packages. Unsafe packages need an explicit expert mode (type `EXPERTO` twice).
- **Full history with undo:** undo one action, a whole session, or restore the phone to its first scan.
  Batches interrupted by an unplugged cable can be resumed or undone.
- **Battery:** top consumers since last charge, apps unused for N days, frozen and restricted apps,
  batch actions.
- **Security audit:** accessibility services, device admins, notification listeners, overlay apps,
  sideloaded apps, unknown sources, VPN / private DNS, default apps, outdated security patch, known
  suspicious packages.
- **Fleet management:** inventory (owner, department, asset tag), reusable **profiles** you can export and
  import as JSON, "save session as profile", and alerts when a vendor update brings back removed apps.
- **AI analysis with Claude:** export an exhaustive report of the connected phone (every app with state,
  risk, full description with its warnings and protection flag, plus a security audit run on the spot) that
  already contains the prompt.
  Attach it in Claude, get back a DroidOps profile JSON, import it and apply it — always through the
  preview and the guardrails. Claude never connects to the phone; serial numbers and owner data are not
  exported.
- **Reports:** per-device PDF/HTML (before vs. after, actions, findings, test checklist) and a fleet
  **Excel** report.
- Dark and light themes; the UI never freezes and long tasks can be cancelled.
- Also usable from the command line (`DroidOps.exe --help`).

## Screenshots

| | |
|---|---|
| ![Protect company app](docs/screenshots/10_proteger_app.png) | ![Protect dialog](docs/screenshots/11_proteger_dialogo.png) |
| **Protect company apps:** shield, green panel and *Protect and give priority* | **Pick the company apps** and give them priority in one step |
| ![Device](docs/screenshots/01_dispositivo.png) | ![Security](docs/screenshots/04_seguridad.png) |
| **Device:** connection status, phone details and per-brand USB debugging guide | **Security:** findings grouped by severity with recommendations |
| ![History](docs/screenshots/05_historial.png) | ![Fleet](docs/screenshots/06_flota.png) |
| **History:** sessions, undo and post-optimization test checklist | **Fleet and profiles:** inventory and profile editor |
| ![AI analysis](docs/screenshots/09_analisis_ia.png) | ![Battery](docs/screenshots/03_bateria.png) |
| **AI analysis:** export for Claude and import its proposal as a profile | **Battery:** consumption ranking and unused apps |
| ![Reports](docs/screenshots/07_reportes.png) | ![Light theme](docs/screenshots/08_paquetes_claro.png) |
| **Reports:** device PDF preview and fleet Excel | **Light theme** |

*Screenshots use a simulated phone.*

## Usage

> [!WARNING]
> DroidOps only makes reversible changes and every action goes through a preview, but you change the phone at
> your own risk. Test the phone (calls, SMS, data, camera, company apps) before handing it back. Please report
> problems in [Issues](https://github.com/harrigonsa/DroidOps/issues).

### Quick method

Download and run DroidOps with one PowerShell line — **nothing is installed and nothing is left behind** when
you close it.

1. Open **PowerShell** or **Terminal** (no administrator rights needed).
2. Copy and paste this command into PowerShell:

   ```powershell
   irm https://raw.githubusercontent.com/harrigonsa/DroidOps/main/run.ps1 | iex
   ```

3. Wait while the script downloads the latest `DroidOps.exe`, **checks its SHA-256** and opens it.
4. Use DroidOps. When you close it, the script removes everything DroidOps created on the PC: the program,
   its data and history, its copy of `adb` (the adb server it started is stopped first), temporary files
   and any adb key created during the session. Files that already existed are never touched.

In this portable mode the history only lives while DroidOps is open: undo whatever you need **before**
closing, and save the report wherever you want (the Desktop is suggested). Parameters:

| Parameter | What it does |
|---|---|
| `-ConservarDatos` | Keep the database and history in `%LOCALAPPDATA%\DroidOps` so you can undo on another day (the program itself is still removed). |
| `-Version v0.3.0` | Run a specific version instead of the latest. |
| `-Desde <folder or URL>` | Take `DroidOps.exe` and `DroidOps.exe.sha256` from a USB stick or another server (offline PCs). |

To pass parameters, use the scriptblock form:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/harrigonsa/DroidOps/main/run.ps1))) -ConservarDatos
```

You can [read the script](run.ps1) before running it. Windows itself still keeps its usual records (for
example Prefetch and the PowerShell command history); the phone keeps the PC's key only if you tick
*Always allow* in the USB debugging prompt.

### Traditional method

1. Download `DroidOps.exe` from the [latest release](https://github.com/harrigonsa/DroidOps/releases/latest).
2. Run it (no installation). Its data lives in `%LOCALAPPDATA%\DroidOps`, so history and undo are kept
   between sessions.

### Preparing the phone

1. On the phone: **Settings › About phone**, tap **Build number** 7 times, then enable **USB debugging**
   in **Developer options** (Xiaomi: also **USB debugging (Security settings)**).
2. Open DroidOps (quick or traditional method), plug in the phone and accept the "Allow USB debugging?" prompt.
3. **Scan** → **🛡 Protect company apps** (green button) → review **Packages** → apply with preview. The first scan is kept as a baseline you can always
   go back to.

With the traditional method, Windows SmartScreen may warn because the executable is not code-signed:
choose *More info › Run anyway*.
Samsung phones usually need the [Samsung USB driver](https://developer.samsung.com/android-usb-driver).

The full user manual (Spanish) is in [docs/MANUAL_DE_USUARIO.md](docs/MANUAL_DE_USUARIO.md).

## Build from source

Requirements: Windows 10/11 x64 and Python 3.11.

```powershell
tools\instalar_dependencias.bat     # creates .venv, installs dependencies, runs the tests
.\droidops.bat                      # runs the app from source
tools\build.bat                     # tests + PyInstaller -> dist\DroidOps.exe (downloads platform-tools)
```

Stack: Python 3.11, PySide6 (Qt), SQLite, httpx, Jinja2, openpyxl, PyInstaller. 250+ unit tests run
against a simulated `adb` (`FakeAdb`) with recorded outputs. See [docs/DESARROLLO.md](docs/DESARROLLO.md).

## Data and privacy

DroidOps runs locally. Everything it stores (database, logs, reports) stays in
`%LOCALAPPDATA%\DroidOps` on your PC. The only network requests are downloading the package catalog from
GitHub and, if you ask for it, Google's platform-tools. No telemetry.

## Author

**Harrison González Santa**
Systems Engineer (Ingeniero de Sistemas) · Specialist in Management Information Systems
Made in Colombia 🇨🇴

## Credits and third-party content

DroidOps is original code written from scratch. It takes **ideas** (not code) from these open-source
projects, which are worth checking out:
[Universal Android Debloater Next Generation](https://github.com/Universal-Debloater-Alliance/universal-android-debloater-next-generation),
[Canta](https://github.com/samolego/Canta),
[Hail](https://github.com/aistra0528/Hail),
[Blocker](https://github.com/lihenggui/blocker),
[App Manager](https://github.com/MuntashirAkon/AppManager) and
[SD Maid SE](https://github.com/d4rken-org/sdmaid-se).

- **Package catalog:** the debloat lists of
  [UAD-ng](https://github.com/Universal-Debloater-Alliance/universal-android-debloater-next-generation)
  (GPL-3.0). They are **downloaded at runtime** from the UAD-ng repository and are not included in this
  repository or in the executable.
- **adb:** [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools) by
  Google, bundled inside the release executable under Google's terms (see `NOTICE.txt` from platform-tools).
- Spanish package descriptions, connection guides, never-touch lists, example profiles and the icon were
  written for DroidOps.

## License

DroidOps is licensed under the [Apache License 2.0](LICENSE). Copyright © 2026 Harrison González Santa.
Redistributions must keep the [NOTICE](NOTICE) file with the author credit.
