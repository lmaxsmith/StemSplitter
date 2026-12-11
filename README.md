# Stem Splitter

Turns a song (MP3, M4A, FLAC, WAV, ...) into separate studio stems: vocals, drums, bass, guitar, keys and the rest, plus an instrumental mix with no vocals. Each song also gets a ready-to-open REAPER project with one track per stem.

It runs entirely on your own computer. Nothing is uploaded anywhere.

The stems add back up to the original song exactly (every split keeps the exact remainder), and every run ends with a null test that checks this and reports how closely. A residual around -125 dB means the stems match the original sample for sample.

## What you need

- Windows 10 or 11, 64-bit.
- An NVIDIA graphics card with a recent driver (one that supports CUDA 12.8) is strongly recommended. Without one the tool still works, but splitting a song can take many times longer than the song itself.
- About 16 GB of free disk space for the program, its Python packages and the models, plus room for your stems (about 10 files per song, 24-bit FLAC).
- An internet connection while installing. After that it works offline.

## Install (Windows installer)

Download `StemSplitter-Setup-<version>.exe` from the project's Releases page and run it. It installs for your user only (no administrator rights) and downloads everything the tool needs from the original sources: Python, the Python packages (about 3 GB), ffmpeg, and the separation models (about 7.8 GB). Models are fetched from the places their authors published them, and each one is credited in [MODELS.md](MODELS.md).

The installer is not code-signed, so Windows SmartScreen may warn you when you run it. Choose "More info", then "Run anyway".

## Run from source

For developers. You need Windows, an NVIDIA GPU with CUDA 12.8-capable drivers, [uv](https://docs.astral.sh/uv/) (or Python 3.12 and pip), and ffmpeg.

```
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe --index-strategy unsafe-best-match -r requirements\windows-cuda.txt
```

You also need the models in one folder (see [MODELS.md](MODELS.md) for each file and where it comes from; the installer's download list is `installer\downloads.json`), and ffmpeg: put `ffmpeg.exe` on your PATH or point `STEMSPLIT_FFMPEG_DIR` at its folder. Then:

```
.venv\Scripts\python.exe app\stemsplit_gui.py
.venv\Scripts\python.exe app\stemsplit.py --model-dir D:\models --out-root D:\stems "C:\music\some song.mp3"
```

## How to use it

**Window (queue):** start **Stem Splitter** from the Start menu.

1. Pick a mode:
   - **Vocals + instrumental**: two stems. Faster.
   - **Every instrument**: vocals, drums, bass, guitar, keys, other, plus an instrumental mix with no vocals. An instrument the song doesn't have (no guitar, no keys, ...) is folded into Other rather than shipped as a silent track.
2. Optionally tick extras, which split a stem further:
   - **Lead + backing vocals**: the vocals split into lead and backing (either mode).
   - **Drum kit pieces**: the drums split into kick, snare, toms, hi-hat, ride and crash, plus "Drums other" for whatever the pieces don't cover (room sound, percussion). Every instrument only.
3. Click **Add songs...** or **Add folder...**.
4. Click **Start**. The songs run one after another. You can keep adding songs while it runs, and double-clicking a song opens its folder.

Each song gets the mode and extras that were selected when you added it, so one queue can mix them.

The window shows where song folders go, with a **Change...** button. The first time you open it, it asks where you want them (the suggestion is `Music\Stem Splitter` in your user folder).

**Command line:**

```
python app\stemsplit.py [--mode vocals|full] [--lead-backing] [--drum-parts] [--force] [--no-reaper]
                        [--out-root FOLDER] [--model-dir FOLDER] [songs or folders]
```

With no songs or folders given, it splits every audio file at the top of the output folder and in an `Inbox` folder inside it (if you made one). That makes the output folder a handy drop zone: put new songs in `Inbox`, run the command, and the stems appear next to it.

## What you get

Every song gets a folder in the output folder, wherever the song itself is. The original file is left where it is.

The song's name is its file name with any trailing " (something)" removed: `Some Song (Official Audio).mp3` becomes `Some Song`. If two different songs end up with the same name (say `Some Song.mp3` and `Some Song (Live).mp3`), the second one keeps its full name instead.

The folder `Some Song` contains:

- a copy of the song, named `Some Song.mp3`,
- the stems, as 24-bit FLAC at the song's own sample rate:
  - Every instrument: `Some Song - 01 Vocals.flac`, then `Drums`, `Bass`, `Guitar`, `Keys` (each only when the song has that part, numbered in that order), `Other` last, and `00 Instrumental (no vocals)`;
  - Vocals + instrumental: `Some Song - Vocals.flac` and `Some Song - Instrumental.flac`;
  - with extras: the parts next to their stem, e.g. `01a Lead Vocals`, `01b Backing Vocals`, `02a Kick` ... `02g Drums other`. The parts of a stem add back up to that stem exactly;
- a REAPER project (no REAPER installation is needed to create it):
  - `Some Song.rpp` for Every instrument, or `Some Song (vocal split).rpp` for Vocals + instrumental;
  - it has one track per stem, all lined up at zero;
  - a stem with parts becomes a folder track holding the parts, plus the whole stem muted so you can compare;
  - the original song and the instrumental mix start **muted**, because they duplicate the stems (an M4A/AAC original is left out: REAPER decodes M4A slightly earlier than the stems were built from, so it wouldn't line up. The stems themselves are fine, and they line up with each other);
  - a project that already exists is never overwritten, so your edits are safe. If a redo changes which stems exist, a new `... (redo <date>).rpp` is written next to it;
- a short report, `Some Song - report (full split).txt` or `Some Song - report (vocal split).txt`, with the models used, the time taken, each stem's level, the null test, and any level change.

**Levels:** loud masters often decode louder than 0 dBFS, and a FLAC file can't go above 0 dBFS. When that happens, every stem is turned down by the **same** amount, so the balance between them is unchanged. The report gives that amount if you want to match the original's level.

**48 kHz songs:** the models work at 44.1 kHz, so they never see the very top of a 48 kHz file (above about 20 kHz, inaudible). That sliver is added unchanged to Other (or Instrumental), so the stems still add back up exactly.

**Skipping finished songs:** a song that already has a report for the chosen mode, with at least the chosen extras, is skipped. Asking for an extra a song doesn't have yet runs it again. Tick **Redo songs already split**, or pass `--force`, to run it again.

**Time:** on a fast NVIDIA card, Every instrument takes roughly as long as the song itself, and Vocals + instrumental takes about half that. A stopped or failed run keeps its progress and resumes where it left off.

## Where things live

| What | Where |
|---|---|
| The program | `%LOCALAPPDATA%\Programs\Stem Splitter\` (when installed with the installer) |
| Song folders (output) | your choice; default `%USERPROFILE%\Music\Stem Splitter` |
| Settings | `%LOCALAPPDATA%\StemSplitter\settings.json` |
| Models | `%LOCALAPPDATA%\StemSplitter\models` by default; the installer lets you pick another folder |
| Temporary files | `%LOCALAPPDATA%\StemSplitter\work\` (deleted after a successful song; kept after a failure so a rerun resumes) |
| Detailed logs | `%LOCALAPPDATA%\StemSplitter\logs\` |

Uninstalling never touches your output folder.

### Settings

Each setting is resolved in this order, first match wins: command-line flag, environment variable, `settings.json`, built-in default.

| Setting | Flag | Environment variable | `settings.json` key |
|---|---|---|---|
| Output folder | `--out-root` | `STEMSPLIT_OUT_ROOT` | `output_folder` |
| Model folder | `--model-dir` | `STEMSPLIT_MODEL_DIR` | `model_folder` |
| ffmpeg folder | | `STEMSPLIT_FFMPEG_DIR` | |
| Work folder | | `STEMSPLIT_WORK` | |

ffmpeg is looked up in `STEMSPLIT_FFMPEG_DIR`, then `ffmpeg\bin` next to the program's `app` folder, then a legacy `ffmpeg` folder beside the Python environment, then your PATH.

## How the split works

**Every instrument:**

1. The vocal ensemble (`vocal_balanced`) separates the vocals from the rest.
2. BS-Roformer SW splits the instrumental into drums, bass, guitar, piano, other, and any vocals left behind.
3. The leftover vocals are merged back into the vocals.
4. A second, bleed-removing vocal pass (`vocal_clean`) runs on the merged vocals.
5. BS-Roformer SW splits whatever that pass removed, so each part goes back to its own stem.

**Vocals + instrumental:** steps 1 and 4 only. What the second pass removes goes to the instrumental.

**Extras:** lead/backing runs the `karaoke` ensemble (three karaoke models averaged) on the finished vocals stem; backing is the vocals minus the lead. Drum kit pieces run MDX23C DrumSep on the finished drums stem; the pieces don't add up to the drums on their own, so the remainder becomes "Drums other". A drum piece the song doesn't use (no ride, say) is folded into "Drums other".

The models are run through the [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) command-line tool. Every split keeps the exact remainder (input minus extracted part), so the stems always add back up to the original.

## Troubleshooting

- **"The model folder is missing or incomplete":** the message names the folder and the missing files. Run the installer again (it skips files that are already there and downloads the rest), or point the tool at a complete folder with `--model-dir`, `STEMSPLIT_MODEL_DIR`, or `model_folder` in `settings.json`.
- **"ffmpeg was not found":** reinstall, or set `STEMSPLIT_FFMPEG_DIR` to the folder containing `ffmpeg.exe`.
- **Very slow splitting:** the tool is using the CPU. It needs an NVIDIA GPU and a driver that supports CUDA 12.8; update the graphics driver.
- **A song failed:** the window's log pane shows why, and the full log is in `%LOCALAPPDATA%\StemSplitter\logs\`. Starting the same song again resumes from the kept work files.
- **Windows SmartScreen warns about the installer:** the installer is unsigned. Choose "More info", then "Run anyway".

## License

The code in this repository is MIT licensed (see [LICENSE](LICENSE)). The program installs third-party software and downloads third-party models, each under its own terms; see [THIRD-PARTY.md](THIRD-PARTY.md) and [MODELS.md](MODELS.md). In particular, one Python dependency (`diffq-fixed`, pulled in by audio-separator) is licensed CC BY-NC 4.0, which restricts commercial use. Nothing third-party is stored in this repository; the installer fetches everything from its original source onto your computer.
