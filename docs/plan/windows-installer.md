# Plan: open-source repo + Windows installer (v0.1.0)

Self-contained brief for any session or agent working on this. Read this file and
`docs/plan/LOCAL.md` (machine paths, git-ignored) before starting a task. Update the
**Status** section when a task starts, finishes, or stops part-way.

## Status

| Task | State | Notes |
|---|---|---|
| 1. Port the app into the repo | done | app/, README, THIRD-PARTY done; full+extras clip output bit-identical to original (below -200 dB), null -129.1 dB |
| 2. Download manifest (models, ffmpeg, uv, Python) | done | 19 model files (8.15 GB) in installer/downloads.json, URLs verified by range request; ffmpeg zip not downloaded (blocked), package dry-run resolves |
| 3. Installer (Inno Setup) + build | partly done | written, compiles, wizard pages checked up to Ready; all download-dependent acceptance checks pending download approval (checklist in Task 3 notes) |
| 4. Review, hand the built installer to the owner | in progress | .iss reviewed; fixed /DELETEMODELS switch (HasSwitch) and softened old-driver wording; dev build rebuilt. Waiting on the owner's approval for downloads, then run the Task 3 checklist, then the owner's interactive install |
| Ticket: non-NVIDIA, macOS, Linux | filed | GitHub issue #1 |

Tasks 1 and 2 run in parallel. Only Task 1 and Task 3 run GPU splits (never two at once).

## Ground rules for every task

- **No git commits or pushes.** Leave changes in the working tree; the owner decides when
  to commit and publish (the repo is public).
- **Nothing personal in tracked files:** no user names, machine paths, drive letters or
  song titles. Machine-specific facts live only in `docs/plan/LOCAL.md`.
- **Never modify the original tool** (its location is in LOCAL.md); copy from it.
- **Never write into, or delete from, the shared model folder** named in LOCAL.md. Tests
  that need models use a scratch folder of hard links (`mklink /H`) to those files.
- Report back to the orchestrator in 10 lines or fewer, file:line first; detail goes here.

## What the tool is

A Windows tool that splits songs into studio stems. Per song it:
1. Cleans the name (strips trailing ` (anything)` groups), makes `<output>/<song>/`, copies
   the song in.
2. Runs separation models through the `audio-separator` CLI (0.48.0), one subprocess per
   stage, with caching in a work folder so a stopped run resumes.
3. Writes stems as 24-bit FLAC named `<song> - <stem>.flac`, a `<song> - report.txt`, and a
   REAPER project (`.rpp` written as plain text; no REAPER install needed).

Modes: `vocals` (Vocals + Instrumental) and `full` (Vocals, Drums, Bass, Guitar, Keys,
Other, plus `00 Instrumental (no vocals)`). Extras: lead/backing vocals (karaoke ensemble)
and drum kit pieces (DrumSep, full mode only).

Correctness rules the pipeline enforces (do not change behavior while porting):
- Stems are exact complements: they sum back to the source. A null test runs at the end;
  typical result about -125 dB or better, failure if worse than -90 dB.
- 44.1 kHz float32 internally, soxr VHQ resampling; for 48 kHz sources the resampling loss
  is folded into Other/Instrumental.
- `--use_soundfile`, `--normalization 1.0`; hot masters get pre-gain and a -6 dB rerun.
- Empty instrument stems (below -60 dB RMS vs the mix) fold into Other.
- One uniform output gain (0.98 / peak) on all stems so the sum stays exact.
- M4A is not referenced from the REAPER project (REAPER decodes it 1023 samples early);
  the project uses the decoded/converted source instead.

Files today (in the original location, see LOCAL.md): `stemsplit.py` (pipeline + CLI, ~850
lines), `stemsplit_gui.py` (Tkinter queue window, runs one `stemsplit.py` subprocess per
song and parses `STAGE`/`DONE`/`SKIP` lines), `requirements.lock.txt` (pinned freeze:
torch 2.11.0+cu128, audio-separator 0.48.0, onnxruntime-gpu, …), `README.md`, `.bat`
launchers and `setup_venv.bat` (machine-specific; not ported).

## Target

A public MIT repo containing only our code, and a Windows installer
(`StemSplitter-Setup-<version>.exe`) that a non-technical person can run. The installer
pulls every third-party piece from its original source at install time, so the repo and
the installer redistribute nothing with licensing strings attached.

### Licensing decisions (already made)

- Our code: MIT (LICENSE already in repo).
- Python packages: installed from PyPI and download.pytorch.org on the user's machine by
  `uv`, never bundled. Notable: `diffq-fixed` is CC BY-NC 4.0 (pulled in by
  audio-separator), `soxr` is LGPL-2.1+, CUDA libraries inside torch wheels are under
  NVIDIA's license. Document these in `THIRD-PARTY.md`.
- ffmpeg: download an **LGPL** Windows build at install time. Never ship the GPL build.
- Model weights: never in the repo or installer. Downloaded from the same URLs
  audio-separator uses. Credit each model and its source in `MODELS.md`; most state no
  license, say so plainly.
- `uv.exe` (MIT/Apache-2.0) may be bundled in the installer, with its license file.

### Installed layout (per-user, no admin)

```
%LOCALAPPDATA%\Programs\Stem Splitter\      {app}, removed on uninstall
    app\stemsplit.py, stemsplit_gui.py, stemsplit.ico
    tools\uv.exe (+ LICENSE files)
    python\        uv-managed CPython 3.12 (UV_PYTHON_INSTALL_DIR)
    env\           venv built from requirements/windows-cuda.txt
    ffmpeg\bin\ffmpeg.exe   (LGPL build)
%LOCALAPPDATA%\StemSplitter\                 data root
    settings.json  {"output_folder": ..., "model_folder": ..., "models_installed_by_setup": bool}
    models\        default model folder (user may choose another)
    work\, logs\
<output folder>  default %USERPROFILE%\Music\Stem Splitter; never touched by uninstall
```

Settings resolution in `stemsplit.py`, highest first: command-line flag, environment
variable (`STEMSPLIT_OUT_ROOT`, `STEMSPLIT_MODEL_DIR`, `STEMSPLIT_FFMPEG_DIR`,
`STEMSPLIT_WORK`), `settings.json`, default. ffmpeg lookup: env var, `{app}\ffmpeg\bin`
(parent of the `app` folder), legacy `<venv>\ffmpeg`, then PATH.

## Task 1: Port the app into the repo

Target files:
- `app/stemsplit.py`, `app/stemsplit_gui.py` (copied, then changed as below).
- `README.md` (for strangers: what it does, requirements, install, use, outputs, the REAPER
  project, where files live, troubleshooting, license summary; link `MODELS.md`, which
  Task 2 writes), `THIRD-PARTY.md`. `.gitignore` already exists.
- File ownership while Tasks 1 and 2 run in parallel: Task 1 owns `app/`, `README.md`,
  `THIRD-PARTY.md`; Task 2 owns `requirements/`, `installer/downloads.*`, `MODELS.md`.

Changes:
1. Settings: small helper in `stemsplit.py` that reads/writes
   `%LOCALAPPDATA%\StemSplitter\settings.json`, and the resolution order above. Defaults:
   output `%USERPROFILE%\Music\Stem Splitter`, models `%LOCALAPPDATA%\StemSplitter\models`,
   work/logs under `%LOCALAPPDATA%\StemSplitter\`. Remove the "parent of the script folder"
   output default. Keep `--out-root`; add `--model-dir`.
2. CLI with no paths: process audio files at the top of the output folder plus
   `<output>\Inbox` if it exists (same behavior as today's console launcher).
3. GUI: output folder shown with a **Change…** button (folder picker, saved to settings).
   On first run with no saved output folder, ask once, suggesting the default. Window icon
   from `app/stemsplit.ico` if present (Task 3 creates it). Keep `taskkill` /
   `os.startfile` (Windows-only is fine for v0.1; the ticket covers other platforms).
4. Model folder missing or incomplete: fail early with a clear message naming the folder,
   rather than letting audio-separator silently download.
5. Strip machine-specific comments and paths; keep the explanatory comments.

Task 1 notes (done):
- Extra env var `STEMSPLIT_SETTINGS` overrides the settings.json path (used for tests; also handy for portable setups).
- Model check (`MODEL_FILES` in `app/stemsplit.py`) lists checkpoint + config per preset and the three JSON metadata files, and only requires the groups the chosen mode/extras use. It runs only when some song actually needs processing. Task 2's manifest should be cross-checked against it: a hard-link folder of exactly those 21 files ran the full split and the CLI added nothing.
- First-run GUI dialog: "Use the suggestion" or closing it saves the default, so it asks once. The Change button is disabled while a queue runs.
- Default work/logs moved from `stem-splitter` to `StemSplitter` under the data root, as specified.
- ffmpeg not found anywhere: the CLI exits with an error before processing instead of failing in the model run.

Acceptance:
- With the owner's existing venv python (LOCAL.md) and a hard-link model folder,
  `app/stemsplit.py --mode full --lead-backing --drum-parts` on a 30 s clip produces stems
  identical to the original tool's output on the same clip (difference below -200 dB per
  stem), and the null test passes. Run the original with the same clip for the reference.
- GUI starts, shows the folder chooser on a fresh settings file, saves the choice.
- No personal strings: `rg -i` for the owner name, the user folder name and `My Drive`
  over tracked files finds nothing.

## Task 2: Download manifest

Create `requirements/windows-cuda.txt` from the original `requirements.lock.txt`, with the
index line at the top (`--extra-index-url https://download.pytorch.org/whl/cu128`) and a
header comment saying `uv pip install` needs `--index-strategy unsafe-best-match`.

Produce `installer/downloads.json` (and, if the installer task prefers, a generated
`installer/downloads.iss` include) listing every file the installer fetches:

- **Models:** every file audio-separator needs in the model folder for all presets the tool
  uses (`vocal_balanced`, `vocal_clean`, `karaoke`, `BS-Roformer-SW.ckpt`,
  `MDX23C-DrumSep-aufr33-jarredou.ckpt`): checkpoints, their YAML configs, and any JSON
  metadata it reads (`download_checks.json`, `mdx_model_data.json`, `vr_model_data.json`,
  …). For each: file name, URL (read the URL logic in audio-separator 0.48.0's
  `separator.py`; do not guess), size, SHA-256 (from the copies in the shared model folder;
  read-only). Confirm each URL with a HEAD/range request that the size matches.
  Mark which files are optional (karaoke = lead/backing extra, DrumSep = drum extra) so
  the installer could offer them; v0.1 installs all of them.
- **Completeness:** no GPU run in this task. Instead, from the audio-separator source, list
  every file it reads from or writes to the model folder when loading these models, and
  make sure each is in the manifest. (Task 3's install test proves it with a real run.)
- **ffmpeg:** an LGPL win64 build from an official, long-lived source (BtbN FFmpeg-Builds
  `...win64-lgpl...` is the likely choice). Prefer a pinned, permanent URL with SHA-256; if
  only a rolling "latest" URL is permanent, use it without a hash and record that. Verify
  `ffmpeg -version` shows no `--enable-gpl` and the bundled license is LGPL.
- **uv:** pinned release zip URL + SHA-256 (the build script downloads it once; the
  installer bundles `uv.exe`).
- **Python:** the version uv should install (3.12) and note that uv fetches it from
  python-build-standalone.
- **Packages:** in a clean scratch venv, `uv pip install --dry-run` (or `uv pip compile`)
  of `requirements/windows-cuda.txt` resolves today. Flag pins likely to vanish
  (e.g. dated `onnx-weekly` dev builds) and propose a stable replacement if one installs and
  imports cleanly; record total download size of the package set.

Also write `MODELS.md`: model, author/trainer where known, source URL, license as stated
or "not stated", and which mode or extra uses it.

### Task 2 notes (done)

- Models: URL logic from `separator.py`: mirror release `nomadkaraoke/python-audio-separator/releases/download/model-configs/<file>` first, UVR upstream as fallback. Upstream 404s for all but one file, so the manifest uses the mirror only. Sizes matched via range request for all 18 files; SHA-256 from the local copies and equal to audio-separator's `model-checksums.json`. Presets match the plan. 9 checkpoints + 9 YAMLs + `download_checks.json` (read on every model load). `vr_model_data.json`/`mdx_model_data.json` are only read for hash-identified (non-YAML) models, so they are not included; Task 3's run must confirm nothing else gets written. `download_checks.json` tracks a branch upstream (`mutable`); its upstream copy could not be re-fetched here.
- ffmpeg: BtbN `latest` tag, `n8.1 win64-lgpl-shared` (rolling URL, no pinned hash; autobuild tags are pruned). The name is the LGPL variant, but the zip was NOT downloaded here (download blocked in this session), so `ffmpeg -version` has no `--enable-gpl` check yet: Task 3 must verify after extraction (and the shared build needs its DLLs in `ffmpeg\bin`).
- uv 0.13.10 zip, size and SHA-256 from GitHub release metadata (not re-hashed locally).
- Packages: `uv pip install --dry-run --index-strategy unsafe-best-match` of `requirements/windows-cuda.txt` in a clean Python 3.12 venv resolves. `torchvision` resolves to `0.26.0+cu128`. `onnx-weekly==1.24.0.dev20261123` is the ephemeral pin, but audio-separator itself requires `onnx-weekly`, so no stable replacement exists; if the pin disappears, loosen to `onnx-weekly>=1.24.0.dev20261123` (resolves to 1.25.0.dev20261207 today, untested at runtime). Package download size not measured; keep ~3 GB.

## Task 3: Installer (Inno Setup) and build

Inno Setup 6.4 is installed (path in LOCAL.md). Upgrading it via winget is allowed if a
needed feature requires a newer 6.x; record the version used.

Files: `installer/StemSplitter.iss`, `installer/assets/` (images, icon, generator script),
`installer/build.ps1`. Output: `dist/StemSplitter-Setup-<version>.exe`.

Wizard (aesthetic matters: the owner wants it to look good):
- `WizardStyle=modern`, per-user (`PrivilegesRequired=lowest`), custom wizard images at all
  DPI scales and a multi-size `.ico`, generated by a script in `installer/assets/`
  (Pillow via `uv run --with pillow`). Visual idea: one mixed waveform fanning out into
  four coloured stem waveforms on a dark background. Tasteful, legible, not busy.
- Pages: Welcome → License (MIT) → "What will be downloaded" (sources and sizes: Python
  packages ~3 GB, models ~7.8 GB, ffmpeg, Python) → install folder → model folder (default
  data-root `models`; files already present with the right size are skipped, so an
  existing folder can be reused) → output folder → GPU check (no NVIDIA GPU, or driver too
  old for CUDA 12.8: warn that splitting will be very slow, allow continuing) → disk space
  check (~16 GB) → Ready → Install → Finish (with "Launch Stem Splitter").
- Install steps, each with visible progress:
  1. Copy app files and `uv.exe`.
  2. **Model downloads with a determinate progress bar** (file name, MB done / total, model
     N of M), SHA-256 verified. Download one file at a time and move it into the model
     folder right after, so temp use stays at one file. Rerunning setup resumes by skipping
     completed files.
  3. ffmpeg zip download (progress bar) and extraction into `{app}\ffmpeg`.
  4. `uv python install 3.12` and venv + `uv pip install` into `{app}\env`, with
     `UV_PYTHON_INSTALL_DIR`, `UV_CACHE_DIR` in a temp folder that is deleted afterwards,
     `--link-mode copy`. The page must never look frozen: show uv's output lines live
     (`ExecAndLogOutput` or equivalent) with a marquee bar.
  5. Write `settings.json`.
  6. Smoke test: env python imports torch and audio_separator and reports whether CUDA is
     available; show the result on the Finish page.
- Start-menu shortcut (desktop optional): `{app}\env\Scripts\pythonw.exe` running
  `{app}\app\stemsplit_gui.py`, with the icon.
- Uninstall: removes `{app}` and the data root's work/logs/settings; asks before deleting
  models, and then deletes only manifest files it installed (never a folder the user
  pointed at wholesale); never touches the output folder.
- Silent-install parameters for testing: `/MODELDIR=`, `/OUTDIR=` plus Inno's `/DIR=`.

`build.ps1`: downloads and verifies the pinned uv zip into `build/` (cached), stages files,
runs ISCC with the version, writes `dist/`. Unsigned; note in README that Windows
SmartScreen will warn ("More info" → "Run anyway").

Acceptance:
- Build succeeds from a clean checkout with `installer\build.ps1`.
- Silent install to a scratch `/DIR`, `/MODELDIR` = a hard-link copy of the model files
  (downloads skipped), `/OUTDIR` scratch: env builds, smoke test reports CUDA available,
  the installed shortcut target runs the GUI, and a CLI split of a 30 s clip with the
  installed env, `--lead-backing --drum-parts`, passes the null test. The hard-link model
  folder holds only manifest files; list it before and after the split: audio-separator
  must have added nothing (anything it added goes into the manifest).
- Silent uninstall removes `{app}`; the shared model folder's file count and sizes are
  unchanged.
- Screenshots of each wizard page saved to the scratch folder for the owner to review
  (interactive run, cancelled before the Install step).

### Task 3 notes (partly done)

Status: installer written and compiled (dev build, 12.0 MB); wizard screenshots taken; nothing past the Ready page has been run, because no downloads were approved.

Files:
- `installer/StemSplitter.iss`: Inno Setup 6.4.0 script. Per-user, `WizardStyle=modern`, custom images at 7 DPI scales, 64-bit mode (`x64compatible`).
- `installer/build.ps1`: normal mode downloads the pinned uv zip into `build/cache/`, verifies SHA-256, stages `uv.exe` and licences; `-UvExe <path>` uses a local uv.exe and downloads nothing (output is named `...-dev.exe`; do not publish). It also generates `build/manifest.inc` (Pascal arrays from `downloads.json`) and regenerates the artwork if missing.
- `installer/assets/make_assets.py`: Pillow script for the wizard bitmaps (`wizard-large-*`, `wizard-small-*`) and `stemsplit.ico` (also written to `app/stemsplit.ico`).

Inno 6.4 features used: `CreateDownloadPage` (determinate bar, SHA-256 check via `Add`, one file at a time, retries, cancel), `ExecAndLogOutput` (live uv output on a marquee page), `CreateInputDirPage`, `CreateOutputMsgMemoPage`, `CreateCustomPage`, `GetSHA256OfFile`, `UpdateReadyMemo`, `PrepareToInstall` (disk check also for silent installs). 6.4 has no `ExtractArchive` (that is Inno 7), so ffmpeg is unpacked with Windows `tar.exe` (`--strip-components=1 "*/bin/*" "*/LICENSE*"`, which keeps the DLLs next to ffmpeg.exe). No newer Inno feature is needed.

Design decisions:
- Order: Welcome, License (MIT), "What will be downloaded", install folder, model folder, output folder, tasks (desktop icon), system check (NVIDIA GPU via `nvidia-smi`, driver at least 570.65 for CUDA 12.8, warn but allow; free space per drive, blocks), Ready, install, Finish (shows the self-test result).
- Install steps run in `ssPostInstall`: models, ffmpeg, then one `cmd /C` chain with `UV_PYTHON_INSTALL_DIR={app}\python`, `UV_CACHE_DIR={app}\_uvcache` (deleted afterwards), `UV_NO_CONFIG=1`: `uv python install 3.12`, `uv venv --managed-python`, `uv pip install` with the manifest flags. A marker `env\.setup-complete` (SHA-256 of the requirements file) lets a rerun skip a finished environment. `settings.json` is written in the shape the app reads (`output_folder`, `model_folder`, `models_installed_by_setup`; non-ASCII escaped as `\uXXXX`). Then the smoke test: `ffmpeg -version` must not contain `--enable-gpl` or `--enable-nonfree` (otherwise ffmpeg is deleted and setup fails), then the env python imports torch and audio_separator and reports CUDA.
- Failure: the Finish page says what failed and that rerunning resumes; a silent install raises so the exit code is non-zero.
- Model files are downloaded to `{tmp}` one at a time and moved into the model folder immediately. A file is skipped when it exists with the manifest size (`download_checks.json`, mutable: any non-empty file). Every file Setup puts in the model folder is recorded (full path) in `{app}\installed-models.txt`.
- Uninstall safety: `[UninstallDelete]` lists only the subfolders Setup creates in `{app}` (never `{app}` itself or the output folder). Models: asks (silent: only with `/DELETEMODELS`), deletes only recorded files whose names are in the manifest, then `RemoveDir` (non-recursive) on the folder. Also removes the data root's `work`, `logs`, `settings.json`; the data root is removed only if empty.
- Silent options: `/DIR=`, `/MODELDIR=`, `/OUTDIR=`. Paths with `% & ^ ! "` are refused for the install folder (they go through cmd).
- The model size text says GB in binary units (19 files = 7.6 GB; 8.15 GB decimal).

Not verified (needs a real run): the download page's own progress labels versus my overall bar override in `OnDownloadProgress`; the uv `cmd` quoting; tar extraction; page text during install.

Checklist, pending download approval (do not start before the owner agrees to ~11 GB of downloads). Use scratch folders; never the shared model folder.
1. Build the real installer (downloads uv once): `powershell -File installer\build.ps1` -> `dist\StemSplitter-Setup-0.1.0.exe`.
2. Hard-link model folder: `cmd /c mklink /H <scratch>\models\<f> <shared>\<f>` for the 19 manifest files only. Note file count/sizes.
3. Silent install: `StemSplitter-Setup-0.1.0.exe /VERYSILENT /SUPPRESSMSGBOXES /DIR=<scratch>\app /MODELDIR=<scratch>\models /OUTDIR=<scratch>\out /LOG=<scratch>\setup.log` (check exit code 0 and the log: no model downloads).
4. ffmpeg licence: `<scratch>\app\ffmpeg\bin\ffmpeg.exe -version` shows no `--enable-gpl`; `<scratch>\app\ffmpeg\LICENSE*` is LGPL.
5. Env: `<scratch>\app\env\Scripts\python.exe -I -c "import torch,audio_separator;print(torch.cuda.is_available())"` is True; `settings.json` content matches the chosen folders.
6. Shortcut: run the Start-menu shortcut target (`env\Scripts\pythonw.exe app\stemsplit_gui.py`); the GUI opens with the icon.
7. Split: 30 s clip, `<scratch>\app\env\Scripts\python.exe <scratch>\app\app\stemsplit.py --mode full --lead-backing --drum-parts --out-root <scratch>\out2 clip.mp3`; null test passes. Compare the model folder listing before/after: nothing added (anything added goes into the manifest).
8. Silent uninstall: `<scratch>\app\unins000.exe /VERYSILENT` (add `/DELETEMODELS=1` for the second run): `{app}` subfolders gone, output folder untouched, the hard-link folder's count and sizes unchanged with the default, and with `/DELETEMODELS=1` only the recorded files (none here, since nothing was downloaded) are removed.
9. Interactive pass with real downloads (owner): empty model folder, watch the download page bars, resume by cancelling mid-way and rerunning.
10. Normal-mode build path of `build.ps1` (uv zip download and hash, licence files) has not been run.

## Task 4: Review and hand-off (orchestrator)

Review the diff, fix what's wrong, update README if needed, then give the owner the built
installer path and a test checklist. The owner then runs the full interactive install
(real ~11 GB of downloads) and decides on committing, pushing, and publishing a GitHub
Release with the installer attached.

## Later (not in v0.1)

- Non-NVIDIA performance, macOS, Linux: GitHub issue on this repo.
- Code signing; winget/Scoop manifest; optional model subsets at install time; an in-app
  updater.
