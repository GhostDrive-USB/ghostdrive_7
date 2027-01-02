# GhostDrive

GhostDrive is a portable, offline-first desktop app built with PySide6 (Qt for Python). It's designed to run from a USB drive. It combines an encrypted file vault, local LLM chat through `llama.cpp`, and a set of personal tools (projects, inventory, health, games, coding help) behind one passphrase-protected login.

All user data stays on the drive. Data is encrypted with keys derived from your passphrase and a per-user salt file stored next to the vault.

## Features

| Page | What it does |
|------|--------------|
| **My Drive** | Encrypted file store. Files are encrypted with Fernet and stored as `ghost_<uuid>.dat` files, tracked in an encrypted manifest. |
| **Chat** | Local LLM chat with switchable personas and an "AI Council" mode where several expert models debate a question. Also runs operator *protocols* (see below). |
| **Vault** | Encrypted password and secret store. |
| **Projects / Inventory** | Encrypted project tracking and spreadsheet-style inventories with CSV import and export. |
| **Ollie** | Meeting recorder: records audio, transcribes it with Whisper, and summarizes it with a local model. |
| **Sync** | Peer-to-peer sync over LAN/UDP using X25519 key exchange and Ed25519 identities. |
| **Agents** | Builds and deploys background agents (Telegram bot, RSS, weather, market data, web search, document tools). |
| **Health / Games / Coding / Profile** | Health tracking with charts, built-in games, a coding assistant, and profile settings. |

## Requirements

- Python **3.12**. This is the version CI builds with. Newer versions such as 3.14 may not have wheels for `torch` or `llama-cpp-python` yet.
- macOS, Windows or Linux.
- About 5 GB of disk space for dependencies, plus space for any GGUF models you add.

## Setup

```bash
# With uv (recommended)
uv venv --python 3.12 .venv
CMAKE_ARGS="-DGGML_METAL=on" uv pip install --python .venv/bin/python -r requirements.txt   # Metal GPU build on Apple Silicon

# Or with pip
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On Windows and Linux, CI installs CPU wheels first to avoid a long source build:

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu
```

## Running

```bash
.venv/bin/python main.py              # Login window, then the main app
.venv/bin/python main.py --daemon     # Background agent daemon
.venv/bin/python main.py --daemon --config path/to/agent.json
```

The first login with a new username creates that user's vault.

### Packaged builds

Each package is one self-contained `GhostDrive` folder: the app, the agents runtime and the data files they need. Download it from the repo's Releases page, or from a successful **Build GhostDrive** workflow run, and follow the `README.txt` inside.

| Computer | Package |
|----------|---------|
| Windows | `GhostDrive-Setup.exe`, or `GhostDrive-Windows-x64.zip` |
| Mac with Apple Silicon | `GhostDrive-macOS-AppleSilicon.zip` |
| Mac with Intel | `GhostDrive-macOS-Intel.zip` |
| Linux, `uname -m` prints `x86_64` (including Fedora) | `GhostDrive-Linux-x64.tar.gz` |
| Linux, `uname -m` prints `aarch64` | `GhostDrive-Linux-ARM64.tar.gz` |

On Linux, extract the archive on your computer, **not directly on the USB drive**. It contains symbolic links, which FAT32 and exFAT drives can't store. Then copy it with `cp -rL GhostDrive "$DRIVE/"`, which copies the real files instead.

**Upgrading.** Don't copy a new package over an existing drive: it would overwrite files such as `models.yaml`. Instead:

1. Back up the drive.
2. Replace the folder that holds the executable and its `_internal` directory (`app` in current packages). Both must come from the same build.
3. Replace `core/Everything_else/agents/runtime_<w|m|l>` with the new package's copy.
4. Leave everything else in `core` alone. It holds your vault and other data.
5. Redeploy any agents deployed from the old runtime.

To check that a release file was built by this repo's workflow:

```bash
gh attestation verify GhostDrive-Linux-x64.tar.gz --repo GhostDrive-USB/ghostdrive_7
```

### Models

Model weights are **not** included in the repo. The app opens without them, but the Chat, Council, Coding and Ollie features need GGUF files in:

```
core/Everything_else/models/
```

`core/Everything_else/models/models.yaml` maps each persona to a GGUF filename, system prompt and sampling settings. The default persona uses `mistral-7b-instruct-v0.2.Q4_K_M.gguf`. Ollie transcription uses `whisper-large-v3-turbo-q4_0.gguf`.

**GPU acceleration:** if your `llama-cpp-python` build supports GPU offload (Metal on Apple Silicon, or CUDA), models automatically load onto the detected GPU: all layers on Apple Silicon with 8 GB+ of memory, and a VRAM-based number of layers on NVIDIA. CPU-only builds stay on the CPU. To override this for one model, set `n_gpu_layers` on it in `models.yaml` (`0` forces CPU, `-1` puts every layer on the GPU). Run `python core/platform_utils.py` to see what was detected.

> `llama-cpp-python` must import successfully. If it doesn't, `model_registry.py` exits the app when the Chat page loads.

## Data layout

| Location | Contents |
|----------|----------|
| `core/Everything_else/vault/` | Per-user salt (`salt_<user>.bin`), secret vault (`ghostvault_<user>.enc`), file manifest and encrypted files. **Never commit this folder.** |
| `core/Everything_else/inventory/<user>/` | Encrypted inventory sheets (`inv_<name>.enc`) |
| `core/Everything_else/projects/`, `health/`, `journal/` | Other per-feature data |
| `~/.ghostdrive/` | Host-side data: agent configs and runtimes, `.master.key` |

Keys are derived with PBKDF2-HMAC-SHA256 (100,000 iterations) from the passphrase and a 16-byte random salt. Peer identities are derived from SHA-256(salt + username + passphrase) and used as Ed25519 (signing) and X25519 (sync) keys. See `core/identity.py`.

## Chat protocols

Chat can run operator commands, either from a dropdown or when the model replies with `Activating <name> protocol`. Examples include `status_report`, `scan_networks`, `blackout_mode` (turns Wi-Fi off), `sweep`, `wipe` and `shred`. They're defined in `core/Everything_else/jynx_operator_ui.py`, and several are **destructive**: `shred` overwrites and permanently deletes the files you select.

## Project structure

```
main.py                    Entry point: sets import paths, then shows the login window or daemon
core/
  paths.py                 Every filesystem location (portable and host)
  identity.py              Passphrase + salt → Ed25519/X25519 identity
  storage.py               Crash-safe, encrypted writes for user data
  platform_utils.py        OS and GPU detection
  ui/                      One module per page, plus login, main window and style_config
  Everything_else/
    ghostvault.py          Secret vault and user creation
    encryption_engine.py   GhostEngine: encrypted file store
    manifest_manager.py    Encrypted index of stored files and folders
    model_registry.py      Loads and unloads llama.cpp models from models.yaml
    jynx_operator_ui.py    Chat protocols (system commands)
    agents/                Agent daemon, Telegram bot, tools
tests/                     pytest suite
GhostDrive*.spec           PyInstaller build specs
```

`main.py` adds the repo root, `core/` and `core/Everything_else/` to `sys.path`. Modules import each other in all three styles (`core.Everything_else.x`, `Everything_else.x`, `x`), so run the app through `main.py`.

## Tests

```bash
uv pip install --python .venv/bin/python -r requirements-dev.txt   # or: pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The suite covers the parts that don't need a GUI or models: key derivation, the vault, file encryption, identities and shared secrets, the inventory and manifest stores, paths, and chat-protocol parsing. Every test runs in a temporary directory, never touches real vault data, and stubs out the real system commands.

GitHub Actions runs the suite on Linux, macOS and Windows for every pull request and every push to `main` (`.github/workflows/tests.yml`). CI installs `requirements-dev.txt`, not the full `requirements.txt`, and also runs `ruff check`. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Building

`.github/workflows/build.yml` runs on pushes to `main`, weekly, on `v*` tags, and on pull requests that change packaging or dependencies. You can also start it by hand from the Actions tab. For each target (Windows x64, macOS Apple Silicon, macOS Intel, Linux x64 and Linux ARM64) it:

1. Installs dependencies and runs the test suite and `main.py --self-test` from source.
2. Builds both executables with PyInstaller (`GhostDrive.spec`, `GhostDriveAgents.spec`).
3. Assembles a ready-to-run package with `packaging/package.py`.
4. Extracts that package into a new folder and runs both executables with `--self-test` in a stripped environment: no Python on `PATH`, no virtualenv, a throwaway home folder. A package that depends on anything outside itself fails here.
5. On Windows, also builds `GhostDrive-Setup.exe` with Inno Setup, installs it silently, and runs the same test on the installed copy.

Each run's packages are attached to the workflow run as artifacts for 14 days. `requirements-build.txt` pins the llama.cpp and PyInstaller versions.

### Releasing

```bash
git switch main && git pull
git tag v1.2.0 && git push origin v1.2.0
```

Once all five builds pass, the workflow publishes a GitHub release with the packages, `SHA256SUMS.txt`, the exact dependency versions and a signed provenance attestation. It refuses tags that aren't on `main`. A tag with a hyphen, such as `v1.2.0-rc1`, becomes a pre-release.

### Package layout

The frozen app finds its data in the folder above its executable's folder (see `core/paths.py`), so every package has the same layout:

```
GhostDrive/
  app/                          GhostDrive executable + _internal/ (GhostDrive.app on macOS)
  core/Everything_else/
    models/models.yaml          put .gguf weights here
    games/, vault/, ...         data folders
    agents/runtime_<w|m|l>/     GhostDriveAgents runtime
  README.txt                    install steps for users
  GhostDrive.bat | GhostDrive.sh + install-linux-deps.sh | Open GhostDrive.command
```

On Windows the executable must stay next to `_internal/`, which holds `python312.dll`. Running `GhostDrive.exe` from inside the zip, or copying it out of its folder, causes "Failed to load Python DLL". `GhostDrive.bat` and the installer both prevent that.

### Building locally

```bash
pip install -r requirements-build.txt
pyinstaller --noconfirm --clean GhostDrive.spec
pyinstaller --noconfirm --clean GhostDriveAgents.spec
python packaging/package.py --target local
python packaging/smoke_test.py --archive release/GhostDrive-local.zip   # .tar.gz on Linux
```

Any build, frozen or from source, can check itself with `--self-test`:

```bash
.venv/bin/python main.py --self-test
```

### macOS signing

The macOS builds are ad-hoc signed, not notarized, so macOS quarantines them after download. `Open GhostDrive.command` clears the quarantine flag on the package folder. To remove that step, sign with a Developer ID certificate and notarize in CI. That needs an Apple Developer account and its certificate stored as repository secrets.
