"""Split songs into stems, one folder per song, with a REAPER project.

For each song:
  1. name it after its file, with any trailing " (something)" removed ("Song (Remastered).mp3" -> "Song")
  2. make a folder with that name in the output folder, wherever the song itself is
  3. copy the song into that folder
  4. run the separation models and write "<Song> - <Stem>.flac" (24-bit FLAC, source sample rate) there
  5. write a REAPER project with one track per stem, plus a short text report

Modes:
  vocals  Vocals + instrumental. Vocal ensemble, then a bleed-removing second vocal pass.
  full    Every instrument (the studio recipe): vocals, drums, bass, guitar, keys, other (an instrument the
          song doesn't have is folded into other), plus "00 Instrumental (no vocals)".

Optional extras, which split a stem further into parts that sum back to it:
  lead/backing  the vocals stem -> lead vocals + backing vocals (karaoke ensemble)
  drum pieces   the drums stem -> kick, snare, toms, hi-hat, ride, crash, drums other (full mode only)
In REAPER a split stem becomes a folder track holding its parts, plus the whole stem muted for comparison.

Every split keeps an exact complement (input - extracted), so the stems sum back to the source; the null
test at the end checks that. Temporary files go to %LOCALAPPDATA%\\StemSplitter\\work and are deleted
after a successful run; after a failure they are kept, and rerunning the same song resumes from them.

Correctness rules the pipeline keeps:
  - work at 44.1 kHz float32 (models are trained at 44.1k); resample with soxr VHQ, back to source rate at the end
  - --use_soundfile (the default writer truncates to 16-bit)
  - --normalization 1.0 rescales any input or output that peaks above 1.0, which breaks the complements:
    hot masters are pre-gained in prep and restored in finalize; outputs at full scale are rerun quieter
  - BS-Roformer SW stems don't sum exactly: the reconstruction residual is folded into "other"
  - outputs are sample-aligned to the decoded source
  - never run the CLI with the working directory inside another audio tool's install folder (its bundled
    Python files can shadow the environment's)

Usage:
  python stemsplit.py [--mode vocals|full] [--lead-backing] [--drum-parts] [--force] [--no-reaper]
                      [--out-root FOLDER] [--model-dir FOLDER] [PATH ...]
PATH is an audio file or a folder (its top-level audio files are processed). With no PATH, the audio files at
the top of the output folder and in its "Inbox" subfolder (if there is one) are processed. Songs that already
have a report for the chosen mode and extras are skipped unless --force is given.

Settings, highest priority first: command-line flag, environment variable (STEMSPLIT_OUT_ROOT,
STEMSPLIT_MODEL_DIR, STEMSPLIT_FFMPEG_DIR, STEMSPLIT_WORK), settings.json in the data folder
(%LOCALAPPDATA%\\StemSplitter), built-in default.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback

import numpy as np
import soundfile as sf
import soxr

# ---------- configuration ----------

# Per-user data folder: settings.json, the default model folder, work files and logs.
LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
DATA_ROOT = os.path.join(LOCAL, "StemSplitter")
SETTINGS_PATH = os.environ.get("STEMSPLIT_SETTINGS") or os.path.join(DATA_ROOT, "settings.json")
DEFAULT_OUT_ROOT = os.path.join(os.path.expanduser("~"), "Music", "Stem Splitter")
DEFAULT_MODEL_DIR = os.path.join(DATA_ROOT, "models")


def load_settings():
    """The saved settings (a dict); empty if the file is missing or unreadable."""
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(**changes):
    """Merge the changes into settings.json, keeping every other key (the installer writes some of its own)."""
    data = load_settings()
    data.update(changes)
    os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
    tmp = SETTINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, SETTINGS_PATH)


def setting(env_name, key, default):
    """Environment variable, then settings.json, then the default (a command-line flag overrides all three)."""
    return os.environ.get(env_name) or load_settings().get(key) or default


def find_ffmpeg_dir():
    """The folder holding ffmpeg: STEMSPLIT_FFMPEG_DIR, <install>/ffmpeg/bin (next to this app folder), the
    legacy <venv>/ffmpeg, then whatever is on PATH. None if there is none."""
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    if os.environ.get("STEMSPLIT_FFMPEG_DIR"):
        return os.environ["STEMSPLIT_FFMPEG_DIR"]
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(os.path.dirname(here), "ffmpeg", "bin"),
              os.path.join(os.path.dirname(VENV_SCRIPTS), "ffmpeg")):
        if os.path.exists(os.path.join(d, exe)):
            return d
    found = shutil.which("ffmpeg")
    return os.path.dirname(found) if found else None


VENV_SCRIPTS = os.path.dirname(os.path.abspath(sys.executable))
CLI = os.environ.get("STEMSPLIT_CLI") or os.path.join(VENV_SCRIPTS, "audio-separator.exe")
MODEL_DIR = setting("STEMSPLIT_MODEL_DIR", "model_folder", DEFAULT_MODEL_DIR)
# The audio-separator CLI refuses to start without ffmpeg on PATH.
FFMPEG_DIR = find_ffmpeg_dir()
WORK_ROOT = os.environ.get("STEMSPLIT_WORK") or os.path.join(DATA_ROOT, "work")
LOG_ROOT = os.path.join(os.path.dirname(WORK_ROOT), "logs")
# Song folders go here, wherever the song came from.
OUT_ROOT = setting("STEMSPLIT_OUT_ROOT", "output_folder", DEFAULT_OUT_ROOT)

SR = 44100
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".aif", ".aiff", ".ogg", ".opus", ".wma"}

VOCAL_PRESET = "vocal_balanced"  # bs_roformer_vocals_resurrection_unwa + melband_roformer_big_beta6x, averaged
CLEAN_PRESET = "vocal_clean"     # bs_roformer_vocals_revive_v2_unwa + mel_band_roformer_kim_ft2_bleedless_unwa
SW_MODEL = "BS-Roformer-SW.ckpt"
SW_STEMS = ["drums", "bass", "guitar", "piano", "other", "vocals"]
EMPTY_STEM_DB = -60  # an instrument stem quieter than this (RMS vs the mix) has no real part: fold it into Other
NULL_FAIL_DB = -90   # stems must sum back to the source at least this closely

MODES = {
    "vocals": {
        "label": "Vocals + instrumental",
        "tag": "vocal split",
        "stages": ["prep", "vocals", "clean", "assemble", "finalize", "verify"],
        "models": [
            f"vocals: --ensemble_preset {VOCAL_PRESET} (bs_roformer_vocals_resurrection_unwa + melband_roformer_big_beta6x)",
            f"second vocal pass: --ensemble_preset {CLEAN_PRESET} (bs_roformer_vocals_revive_v2_unwa + "
            "mel_band_roformer_kim_ft2_bleedless_unwa); the bleed it removes goes to the instrumental",
        ],
    },
    "full": {
        "label": "Every instrument",
        "tag": "full split",
        "stages": ["prep", "vocals", "instruments", "clean", "bleedsplit", "assemble", "finalize", "verify"],
        "models": [
            f"vocals: --ensemble_preset {VOCAL_PRESET} (bs_roformer_vocals_resurrection_unwa + melband_roformer_big_beta6x)",
            f"instruments: {SW_MODEL} on the instrumental (drums, bass, guitar, piano, other, leftover vocals)",
            f"second vocal pass: --ensemble_preset {CLEAN_PRESET} (bs_roformer_vocals_revive_v2_unwa + "
            "mel_band_roformer_kim_ft2_bleedless_unwa) on vocals + leftover vocals",
            f"bleed routing: {SW_MODEL} on what the second pass removed, so each part returns to its own stem",
        ],
    },
}

KARAOKE_PRESET = "karaoke"  # 3 karaoke models averaged; on a vocals stem its "vocals" output is the lead
DRUM_MODEL = "MDX23C-DrumSep-aufr33-jarredou.ckpt"
DRUM_PIECES = [("kick", "Kick"), ("snare", "Snare"), ("toms", "Toms"), ("hh", "Hi-hat"), ("ride", "Ride"), ("crash", "Crash")]

EXTRAS = {
    "leadback": {
        "label": "Lead + backing vocals",
        "short": "lead/backing vocals",
        "model": f"lead/backing vocals: --ensemble_preset {KARAOKE_PRESET} (mel_band_roformer_karaoke_aufr33_viperx + "
                 "mel_band_roformer_karaoke_gabox_v2 + mel_band_roformer_karaoke_becruily) on the vocals stem; "
                 "backing = vocals - lead",
    },
    "drums": {
        "label": "Drum kit pieces",
        "short": "drum kit pieces",
        "full_only": True,
        "model": f"drum kit pieces: {DRUM_MODEL} on the drums stem (kick, snare, toms, hi-hat, ride, crash); "
                 "what the pieces don't cover goes to Drums other",
    },
}

# Files each model needs in the model folder (checkpoint + config), by what uses them. The CLI would download any
# missing one on its own; we check up front so a wrong folder fails with a clear message instead.
MODEL_FILES = {
    "vocal_balanced": ["bs_roformer_vocals_resurrection_unwa.ckpt", "config_bs_roformer_vocals_resurrection_unwa.yaml",
                       "melband_roformer_big_beta6x.ckpt", "config_melbandroformer_big_beta6x.yaml"],
    "vocal_clean": ["bs_roformer_vocals_revive_v2_unwa.ckpt", "config_bs_roformer_vocals_revive_unwa.yaml",
                    "mel_band_roformer_kim_ft2_bleedless_unwa.ckpt", "config_mel_band_roformer_kim_ft_unwa.yaml"],
    "sw": [SW_MODEL, "BS-Roformer-SW.yaml"],
    "karaoke": ["mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt",
                "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956_config.yaml",
                "mel_band_roformer_karaoke_gabox_v2.ckpt", "config_mel_band_roformer_karaoke_gabox.yaml",
                "mel_band_roformer_karaoke_becruily.ckpt", "config_mel_band_roformer_karaoke_becruily.yaml"],
    "drums": [DRUM_MODEL, "config_drumsep_mdx23c.yaml"],
}
# mdx_model_data.json / vr_model_data.json are only read for models without a YAML config; every model here has one.
MODEL_METADATA = ["download_checks.json"]


def required_model_files(mode, extras):
    groups = ["vocal_balanced", "vocal_clean"] + (["sw"] if mode == "full" else [])
    groups += [{"leadback": "karaoke", "drums": "drums"}[e] for e in extras]
    return MODEL_METADATA + [f for g in groups for f in MODEL_FILES[g]]


def missing_models(mode, extras):
    """Names of required model files that are absent (or empty) in MODEL_DIR."""
    def ok(n):
        p = os.path.join(MODEL_DIR, n)
        return os.path.isfile(p) and os.path.getsize(p) > 0
    return [n for n in required_model_files(mode, extras) if not ok(n)]


LOG = None  # per-song log file; the CLI's own output goes only there


def log(msg=""):
    print(msg, flush=True)
    if LOG:
        LOG.write(msg + "\n")
        LOG.flush()


# ---------- helpers ----------

def db(x):
    return 20 * np.log10(max(float(x), 1e-12))


def rms(a):
    return float(np.sqrt(np.mean(np.square(a, dtype=np.float64))))


def read(path):
    return sf.read(path, dtype="float32", always_2d=True)


def w(work, name):
    return os.path.join(work, name)


def load(work, name):
    return read(w(work, name))[0]


def save(work, name, data):
    sf.write(w(work, name), data, SR, subtype="FLOAT")


def have(work, *names):
    return all(os.path.exists(w(work, n)) for n in names)


def match_len(a, n):
    if len(a) >= n:
        return a[:n]
    return np.pad(a, ((0, n - len(a)), (0, 0)))


def level(name, data, ref_rms=None):
    r = rms(data)
    extra = f"  ({db(r / ref_rms):+.1f} dB vs input)" if ref_rms else ""
    return f"   {name:30s} peak {db(np.abs(data).max()):6.1f} dBFS   rms {db(r):6.1f} dBFS{extra}"


def child_env():
    if not FFMPEG_DIR:
        return dict(os.environ)
    return dict(os.environ, PATH=FFMPEG_DIR + os.pathsep + os.environ.get("PATH", ""))


def no_window():
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def decode_source(src, work):
    """Decode the source at its own sample rate. soundfile reads MP3/FLAC/WAV/OGG directly (identical to
    ffmpeg for MP3); anything else (M4A, AAC, WMA...) is decoded once with ffmpeg."""
    try:
        return read(src)
    except Exception:
        dec = w(work, "src_decoded.wav")
        if not os.path.exists(dec):
            ffmpeg = os.path.join(FFMPEG_DIR, "ffmpeg.exe" if os.name == "nt" else "ffmpeg") if FFMPEG_DIR else "ffmpeg"
            subprocess.run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-i", src, "-vn", "-c:a", "pcm_f32le", dec],
                           check=True, cwd=work, creationflags=no_window())
        return read(dec)


def run_cli(input_path, out_dir, extra_args):
    in_peak = float(np.abs(read(input_path)[0]).max())
    if in_peak > 1.0:
        raise RuntimeError(f"{input_path} peaks at {in_peak:.4f}; the CLI would rescale it and break the complement")
    os.makedirs(out_dir, exist_ok=True)
    cmd = [
        CLI, input_path,
        "--model_file_dir", MODEL_DIR,
        "--output_dir", out_dir,
        "--output_format", "WAV",
        "--use_soundfile",         # default pydub writer truncates to 16-bit
        "--normalization", "1.0",  # only rescales if a peak exceeds 1.0; separate() checks the outputs
        *extra_args,
    ]
    if LOG:
        LOG.write(">> " + " ".join(cmd) + "\n")
        LOG.flush()
    t = time.time()
    # cwd must not be another audio tool's install folder (its bundled Python files could shadow the venv's)
    r = subprocess.run(cmd, cwd=out_dir, env=child_env(), stdout=LOG or subprocess.DEVNULL,
                       stderr=subprocess.STDOUT, creationflags=no_window())
    if r.returncode != 0:
        raise RuntimeError(f"audio-separator failed (exit {r.returncode}); see the log: {LOG.name if LOG else ''}")
    log(f"   model run took {time.time() - t:.0f}s")


def wavs(d):
    """WAV files in a folder. Not glob: song names can contain [brackets], which glob treats as a pattern."""
    return [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(".wav")]


def find_stem(out_dir, stem):
    hits = [p for p in wavs(out_dir) if f"({stem.lower()})" in os.path.basename(p).lower()]
    if len(hits) != 1:
        raise RuntimeError(f"expected 1 '{stem}' output in {out_dir}, found {hits}")
    return hits[0]


def separate(input_path, out_dir, args, stems):
    """Run the CLI; return the requested stems at the input's scale, length-matched to the input.

    The CLI rescales any output that would exceed full scale, which silently breaks the exact
    complements. If an output lands at full scale, rerun with the input turned down and undo it."""
    x = read(input_path)[0]
    in_peak = float(np.abs(x).max())
    g0 = 1.0 if in_peak <= 0.99 else 0.9 / in_peak  # summed stems can exceed full scale; the CLI would rescale them
    for gain in (g0, g0 * 0.5, g0 * 0.25):
        inp = input_path
        if gain != 1.0:
            att_dir = out_dir + "_in"
            os.makedirs(att_dir, exist_ok=True)
            inp = os.path.join(att_dir, os.path.basename(input_path))  # same basename -> same output names
            sf.write(inp, x * gain, SR, subtype="FLOAT")
            log(f"   running with input at {db(gain):+.1f} dB")
        os.makedirs(out_dir, exist_ok=True)
        for f in wavs(out_dir):
            os.remove(f)
        run_cli(inp, out_dir, args)
        outs = {s: read(find_stem(out_dir, s))[0] for s in stems}
        clipped = [s for s, d in outs.items() if np.abs(d).max() >= 0.9999]
        if not clipped:
            return {s: match_len(d, len(x)) / gain for s, d in outs.items()}
        log(f"   {clipped} reached full scale and were rescaled by the CLI; rerunning quieter")
    raise RuntimeError(f"outputs still at full scale after attenuating {input_path}")


def sw_split(work, in_name, out_sub, prefix):
    """BS-Roformer-SW on a stem; reconstruction residual folded into 'other' so the set sums exactly."""
    x = load(work, in_name)
    ref = rms(x)
    stems = separate(w(work, in_name), w(work, out_sub), ["-m", SW_MODEL], SW_STEMS)
    resid = x - sum(stems.values())
    log(level("reconstruction residual", resid, ref))
    stems["other"] = stems["other"] + resid
    for s, d in stems.items():
        log(level(f"{prefix}{s}", d, ref))
        save(work, f"{prefix}{s}.wav", d)


# ---------- stages ----------

def stage_prep(o):
    work = o["work"]
    if have(work, "00_mix.wav", "meta.json"):
        return log("   cached")
    data, sr = decode_source(o["src"], work)
    channels = data.shape[1]
    if channels > 2:
        raise RuntimeError(f"{channels}-channel source; only mono and stereo are supported")
    log(f"   source: {sr} Hz, {'mono' if channels == 1 else 'stereo'}, {len(data) / sr:.1f}s")
    src_peak = float(np.abs(data).max())
    if channels == 1:
        data = np.repeat(data, 2, axis=1)
    out = soxr.resample(data, sr, SR, quality="VHQ") if sr != SR else data
    # The CLI rescales any input peaking above 1.0, which would break the exact complements.
    # Loud masters decode above full scale, so pull them down here and undo it in finalize.
    peak = float(np.abs(out).max())
    pre_gain = 0.95 / peak if peak > 0.95 else 1.0
    if pre_gain != 1.0:
        log(f"   input peaks at {db(peak):+.2f} dBFS -> pre-gain {db(pre_gain):+.2f} dB (undone in finalize)")
    save(work, "00_mix.wav", out * pre_gain)
    with open(w(work, "meta.json"), "w") as f:
        json.dump({"src": o["src"], "src_sr": sr, "src_frames": len(data), "src_channels": channels,
                   "src_peak": src_peak, "pre_gain": pre_gain}, f)


def stage_vocals(o):
    work = o["work"]
    if have(work, "S_vocals.wav", "02_inst.wav"):
        return log("   cached")
    mix = load(work, "00_mix.wav")
    vocals = separate(w(work, "00_mix.wav"), w(work, "2_vocals"), ["--ensemble_preset", VOCAL_PRESET], ["vocals"])["vocals"]
    save(work, "S_vocals.wav", vocals)
    save(work, "02_inst.wav", mix - vocals)
    log(level("vocals", vocals, rms(mix)))


def stage_instruments(o):
    work = o["work"]
    if have(work, *[f"S_inst_{s}.wav" for s in SW_STEMS]):
        return log("   cached")
    sw_split(work, "02_inst.wav", "3_instruments", "S_inst_")


def stage_clean(o):
    work = o["work"]
    if have(work, "S_vocals_clean.wav", "04_bleed.wav"):
        return log("   cached")
    merged = load(work, "S_vocals.wav")
    if o["mode"] == "full":  # vocal leftovers the instrument model found in the instrumental
        merged = merged + load(work, "S_inst_vocals.wav")
    save(work, "03_vocals_merged.wav", merged)
    clean = separate(w(work, "03_vocals_merged.wav"), w(work, "4_clean"), ["--ensemble_preset", CLEAN_PRESET], ["vocals"])["vocals"]
    save(work, "S_vocals_clean.wav", clean)
    save(work, "04_bleed.wav", merged - clean)
    ref = rms(merged)
    log(level("vocals (before second pass)", merged))
    log(level("vocals (after second pass)", clean, ref))
    log(level("bleed removed", merged - clean, ref))


def stage_bleedsplit(o):
    work = o["work"]
    if have(work, *[f"S_bleed_{s}.wav" for s in SW_STEMS]):
        return log("   cached")
    sw_split(work, "04_bleed.wav", "5_bleed", "S_bleed_")


def stage_assemble(o):
    work = o["work"]
    if o["mode"] == "vocals":
        a = {"vocals": load(work, "S_vocals_clean.wav"),
             "inst": load(work, "02_inst.wav") + load(work, "04_bleed.wav")}
    else:
        i = {s: load(work, f"S_inst_{s}.wav") for s in SW_STEMS}
        b = {s: load(work, f"S_bleed_{s}.wav") for s in SW_STEMS}
        a = {
            "vocals": load(work, "S_vocals_clean.wav") + b["vocals"],
            "drums": i["drums"] + b["drums"],
            "bass": i["bass"] + b["bass"],
            "keys": i["piano"] + b["piano"],
            "guitar": i["guitar"] + b["guitar"],
            "other": i["other"] + b["other"],
        }
    mix = load(work, "00_mix.wav")
    ref = rms(mix)
    log(f"   sum-vs-mix residual {db(rms(mix - sum(a.values())) / ref):.1f} dB")
    for k, d in a.items():
        save(work, f"A_{k}.wav", d)
        log(level(k, d, ref))


def stage_leadback(o):
    """Optional: the vocals stem -> lead + backing. Backing is the exact complement, so the two sum to the vocals."""
    work = o["work"]
    if have(work, "P_lead.wav", "P_backing.wav"):
        return log("   cached")
    v = load(work, "A_vocals.wav")
    lead = separate(w(work, "A_vocals.wav"), w(work, "6_leadback"), ["--ensemble_preset", KARAOKE_PRESET], ["vocals"])["vocals"]
    save(work, "P_lead.wav", lead)
    save(work, "P_backing.wav", v - lead)
    log(level("lead vocals", lead, rms(v)))
    log(level("backing vocals", v - lead, rms(v)))


def drums_empty(work):
    return db(rms(load(work, "A_drums.wav")) / rms(load(work, "00_mix.wav"))) < EMPTY_STEM_DB


def stage_drumparts(o):
    """Optional: the drums stem -> kit pieces. The model's pieces don't sum to their input (about -15 dB off on a
    test song: room sound, percussion), so the remainder becomes its own "Drums other" part."""
    work = o["work"]
    if drums_empty(work):
        return log("   the song has no drum part; skipped")
    names = [f"P_drum_{k}.wav" for k, _ in DRUM_PIECES] + ["P_drum_rest.wav"]
    if have(work, *names):
        return log("   cached")
    x = load(work, "A_drums.wav")
    ref = rms(x)
    pieces = separate(w(work, "A_drums.wav"), w(work, "7_drumparts"), ["-m", DRUM_MODEL], [k for k, _ in DRUM_PIECES])
    for k, d in pieces.items():
        save(work, f"P_drum_{k}.wav", d)
        log(level(f"drums: {k}", d, ref))
    rest = x - sum(pieces.values())
    save(work, "P_drum_rest.wav", rest)
    log(level("drums: other (remainder)", rest, ref))


def final_layout(o):
    """The output layout: (main, parts, notes).

    main:  [(name, [work files summed])] in track order. These sum to the source (the null test).
    parts: {main name: [(part name, [work files summed])]} for the optional extras. Each list sums to its main stem.
    notes: sentences for the report about what was folded or skipped."""
    work, extras = o["work"], o["extras"]
    mix_rms = rms(load(work, "00_mix.wav"))
    notes, parts = [], {}
    if o["mode"] == "vocals":
        main = [("Vocals", ["A_vocals.wav"]), ("Instrumental", ["A_inst.wav"])]
        if "leadback" in extras:
            parts["Vocals"] = [("Lead Vocals", ["P_lead.wav"]), ("Backing Vocals", ["P_backing.wav"])]
        return main, parts, notes
    # An instrument with no real part in the song would ship as a silent track: fold it into Other instead.
    t, folded = [("Vocals", ["A_vocals.wav"])], []
    for name, f in [("Drums", "A_drums.wav"), ("Bass", "A_bass.wav"), ("Guitar", "A_guitar.wav"), ("Keys", "A_keys.wav")]:
        lvl = db(rms(load(work, f)) / mix_rms)
        if lvl < EMPTY_STEM_DB:
            folded.append((name, f, lvl))
        else:
            t.append((name, [f]))
    t.append(("Other", ["A_other.wav"] + [f for _, f, _ in folded]))
    if folded:
        notes.append("this song has no real " + ", ".join(f"{n.lower()} part ({lvl:.0f} dB vs the mix)" for n, _, lvl in folded)
                     + ", so " + ("that stem was" if len(folded) == 1 else "those stems were") + " folded into Other")
    main = [(f"{n:02d} {name}", files) for n, (name, files) in enumerate(t, 1)]
    if "leadback" in extras:
        parts[main[0][0]] = [("01a Lead Vocals", ["P_lead.wav"]), ("01b Backing Vocals", ["P_backing.wav"])]
    if "drums" in extras:
        drums = next((nm for nm, _ in main if nm.endswith(" Drums")), None)
        if drums is None:
            notes.append("drum kit pieces were skipped because the song has no drum part")
        else:
            pieces, rest, silent = [], ["P_drum_rest.wav"], []
            for k, label in DRUM_PIECES:
                f = f"P_drum_{k}.wav"
                if db(rms(load(work, f)) / mix_rms) < EMPTY_STEM_DB:  # e.g. no ride cymbal in the song
                    rest.append(f)
                    silent.append(label.lower())
                else:
                    pieces.append((label, [f]))
            pieces.append(("Drums other", rest))
            num = drums[:2]
            parts[drums] = [(f"{num}{chr(ord('a') + i)} {label}", files) for i, (label, files) in enumerate(pieces)]
            if silent:
                notes.append(f"no {', '.join(silent)} in the drums, so {'that piece was' if len(silent) == 1 else 'those pieces were'} "
                             "folded into Drums other")
    return main, parts, notes


def stem_path(o, name):
    return os.path.join(o["out"], f"{o['song']} - {name}.flac")


def stage_finalize(o):
    work = o["work"]
    meta = json.load(open(w(work, "meta.json")))
    sr, n = meta["src_sr"], meta["src_frames"]
    pre_gain = meta.get("pre_gain", 1.0)
    main, parts, notes = final_layout(o)

    def render(files):
        d = sum(load(work, f) for f in files) / pre_gain
        d = soxr.resample(d, SR, sr, quality="VHQ") if sr != SR else d
        return match_len(d, n)

    outs = {name: render(files) for name, files in main}
    hf_db = None
    if sr != SR:
        # The models only see the 44.1 kHz copy, so whatever the round trip sr -> 44.1k -> sr loses (content
        # above ~20 kHz, e.g. on 48 kHz files) is in no stem. Fold it into the catch-all stem so the set still
        # sums to the source exactly, the same way the SW reconstruction residual goes into "other".
        src = decode_source(meta["src"], work)[0]
        if src.shape[1] == 1:
            src = np.repeat(src, 2, axis=1)
        rt = soxr.resample(soxr.resample(src, sr, SR, quality="VHQ"), SR, sr, quality="VHQ")
        hf = src - match_len(rt, n)
        target = next(k for k, _ in main if k.endswith(("Other", "Instrumental")))
        outs[target] = outs[target] + hf
        hf_db = db(rms(hf) / rms(src))
        log(f"   content the 44.1 kHz models can't see: {hf_db:.1f} dB vs the source, added to {target}")
    order = [nm for nm, _ in main]
    if o["mode"] == "full":
        # before the extras' parts are added, which would count their stems twice
        outs["00 Instrumental (no vocals)"] = sum(d for k, d in outs.items() if "Vocals" not in k)
        order.insert(0, "00 Instrumental (no vocals)")
    for plist in parts.values():
        for name, files in plist:
            outs[name] = render(files)
    tree = [(nm, [p for p, _ in parts.get(nm, [])]) for nm in order]  # track order, each with its parts
    peak = float(max(np.abs(d).max() for d in outs.values()))
    gain = 0.98 / peak if peak > 0.999 else 1.0  # same gain on every stem keeps the balance
    log(f"   loudest stem peaks at {db(peak):.2f} dBFS -> uniform gain {db(gain):+.2f} dB")
    # A redo can change the layout (e.g. a part now folded into Other, or extras dropped): remove this tool's
    # stems from an earlier run of this mode that the new layout doesn't write, so no stale track is left.
    keep = {os.path.basename(stem_path(o, nm)).lower() for nm in outs}
    pre = f"{o['song']} - ".lower()
    for f in os.listdir(o["out"]):
        fl = f.lower()
        if not fl.startswith(pre) or not fl.endswith(".flac") or fl in keep:
            continue
        rest = f[len(pre):-5]
        ours = re.match(r"\d\d[a-z]? ", rest) if o["mode"] == "full" else rest in ("Lead Vocals", "Backing Vocals")
        if ours:
            os.remove(os.path.join(o["out"], f))
            log(f"   removed stale stem from an earlier run: {f}")
    levels = []
    for name in [x for nm, kids in tree for x in [nm, *kids]]:
        d = outs[name]
        sf.write(stem_path(o, name), d * gain, sr, subtype="PCM_24")
        levels.append((name, db(np.abs(d * gain).max()), db(rms(d * gain))))
        log(level(name, d * gain))
    with open(w(work, "final.json"), "w") as f:
        json.dump({"gain": gain, "levels": levels, "notes": notes, "hf_db": hf_db, "tree": tree,
                   "tracks": list(outs), "null_tracks": [nm for nm, _ in main],
                   "parts": {nm: [p for p, _ in pl] for nm, pl in parts.items()}}, f)


def stage_verify(o):
    work = o["work"]
    meta = json.load(open(w(work, "meta.json")))
    fin = json.load(open(w(work, "final.json")))
    src = decode_source(meta["src"], work)[0]
    if src.shape[1] == 1:
        src = np.repeat(src, 2, axis=1)
    total = 0
    for name in fin["null_tracks"]:
        d = read(stem_path(o, name))[0]
        if len(d) != len(src):
            raise RuntimeError(f"{name}: {len(d)} frames, source has {len(src)}")
        total = total + d
    diff = src - total / fin["gain"]
    null_db = db(rms(diff) / rms(src))
    log(f"   null test: residual {null_db:.1f} dB relative to the source (peak residual {db(np.abs(diff).max()):.1f} dBFS)")
    fin["null_db"] = null_db
    # each split stem's parts must sum back to that stem
    parts_db = None
    for parent, kids in fin["parts"].items():
        p = read(stem_path(o, parent))[0]
        s = sum(read(stem_path(o, k))[0] for k in kids)
        r = db(rms(p - s) / max(rms(p), 1e-12))
        log(f"   parts of {parent} vs the stem: residual {r:.1f} dB")
        parts_db = r if parts_db is None else max(parts_db, r)
    fin["parts_db"] = parts_db
    with open(w(work, "final.json"), "w") as f:
        json.dump(fin, f)
    if null_db > NULL_FAIL_DB:
        raise RuntimeError(f"null test failed: stems sum back to the source only within {null_db:.1f} dB")
    if parts_db is not None and parts_db > NULL_FAIL_DB:
        raise RuntimeError(f"parts test failed: parts sum back to their stem only within {parts_db:.1f} dB")


STAGES = {name: globals()[f"stage_{name}"] for name in
          ["prep", "vocals", "instruments", "clean", "bleedsplit", "assemble", "leadback", "drumparts",
           "finalize", "verify"]}

# ---------- REAPER project ----------

# Originals REAPER decodes sample-aligned with the stems (MP3 checked: zero offset). M4A/AAC is left out:
# REAPER loads it (<SOURCE VIDEO>) but decodes it 1023 samples earlier than ffmpeg (encoder-delay handling,
# which varies by encoder), so it would sit ~23 ms off the stems.
REAPER_SOURCE = {".mp3": "MP3", ".flac": "FLAC", ".wav": "WAVE"}


def rpp_track(name, file, length, muted, folder=(0, 0)):
    """folder: REAPER's ISBUS pair. (1, 1) opens a folder, (2, -1) marks the last track inside it."""
    lines = [
        "  <TRACK",
        f'    NAME "{name}"',
        f"    MUTESOLO {1 if muted else 0} 0 0",
        f"    ISBUS {folder[0]} {folder[1]}",
    ]
    if file:
        lines += [
            "    <ITEM",
            "      POSITION 0",
            f"      LENGTH {length:.12f}",
            f'      NAME "{file}"',
            f"      <SOURCE {REAPER_SOURCE[os.path.splitext(file)[1].lower()]}",
            f'        FILE "{file}"',  # relative to the project folder
            "      >",
            "    >",
        ]
    lines.append("  >")
    return "\n".join(lines)


def write_reaper_project(o, path, sr, frames, song_copy):
    """One track per stem. The original song and the instrumental sum start muted (they duplicate the stems).
    A stem split into parts becomes a folder track: the whole stem (muted, for comparison), then its parts."""
    length = frames / sr
    fin = json.load(open(w(o["work"], "final.json")))
    f = lambda nm: os.path.basename(stem_path(o, nm))
    tracks = []
    if os.path.splitext(song_copy)[1].lower() in REAPER_SOURCE:
        tracks.append(rpp_track("Original", os.path.basename(song_copy), length, True))
    for name, kids in fin["tree"]:
        if not kids:
            tracks.append(rpp_track(name, f(name), length, name.startswith("00 ")))
            continue
        tracks.append(rpp_track(name, None, length, False, (1, 1)))
        tracks.append(rpp_track(f"{name} (whole)", f(name), length, True))
        for i, k in enumerate(kids):
            tracks.append(rpp_track(k, f(k), length, False, (2, -1) if i == len(kids) - 1 else (0, 0)))
    text = "\n".join([f'<REAPER_PROJECT 0.1 "7.0" {int(time.time())} 0', f"  SAMPLERATE {sr} 0 0", *tracks, ">", ""])
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)


# ---------- report ----------

def write_report(o, path, took, rpp_note):
    meta = json.load(open(w(o["work"], "meta.json")))
    fin = json.load(open(w(o["work"], "final.json")))
    mode = MODES[o["mode"]]
    dur = meta["src_frames"] / meta["src_sr"]
    gain_db = db(fin["gain"])
    lines = [
        f"Stem split: {o['song']}",
        f"Mode: {mode['label']}",
        # read back by is_done() to decide whether a song needs to run again
        f"Extras: {', '.join(EXTRAS[e]['short'] for e in o['extras']) or 'none'}",
        f"Source: {meta['src']} ({meta['src_sr']} Hz, "
        f"{'mono, stems written as stereo' if meta['src_channels'] == 1 else 'stereo'}, "
        f"{int(dur // 60)}:{dur % 60:04.1f}, peaks at {db(meta['src_peak']):+.2f} dBFS)",
        f"Finished: {time.strftime('%Y-%m-%d %H:%M')}, took {int(took // 60)}m {int(took % 60)}s",
        "",
        "Models:",
        *[f"  - {m}" for m in mode["models"]],
        *[f"  - {EXTRAS[e]['model']}" for e in o["extras"]],
        "",
        f"Null test: the stems sum back to the source within {fin['null_db']:.1f} dB.",
    ]
    if fin.get("parts_db") is not None:
        lines.append(f"Parts test: each split stem's parts sum back to that stem within {fin['parts_db']:.1f} dB.")
    if fin["gain"] != 1.0:
        lines.append(f"Level: every stem was turned down by the same {-gain_db:.2f} dB so none clip. "
                     f"Turn them up {-gain_db:.2f} dB to match the original song's level.")
    else:
        lines.append("Level: no gain change; the stems are at the original song's level.")
    for note in fin["notes"]:
        lines.append(f"Missing parts: {note}.")
    if fin.get("hf_db") is not None:
        target = "Instrumental" if o["mode"] == "vocals" else "Other"
        lines.append(f"Sample rate: the models run at 44.1 kHz, so the top end they can't see (above about 20 kHz, "
                     f"{fin['hf_db']:.0f} dB vs the source) was added to {target} unchanged.")
    lines += ["", "Stems (peak / RMS, dBFS):"]
    parts = {k for kids in fin["parts"].values() for k in kids}
    lines += [f"  {('  ' if name in parts else '') + name:32s} {pk:6.1f}  {r:6.1f}" for name, pk, r in fin["levels"]]
    lines += ["", f"REAPER project: {rpp_note}", ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


# ---------- per song ----------

def clean_name(stem):
    """The song's name: its file name with any trailing " (something)" removed, repeatedly:
    "Song (Remastered) (1)" -> "Song". A name that is only a parenthetical is kept."""
    while True:
        m = re.match(r"^(.*\S)\s+\([^()]*\)\s*$", stem)
        if not m:
            return stem
        stem = m.group(1)


def same_file(a, b):
    if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
        return True
    return os.path.getsize(a) == os.path.getsize(b)


def resolve(src):
    """(song name, output folder, path of the song's copy) for a source file.

    The folder is OUT_ROOT/<clean name>, wherever the source is. If that folder already holds a different song
    under the same clean name (e.g. "Song.mp3" and "Song (Live).mp3"), the full file name is used instead,
    then "<name> (2)", "(3)"... A song that is itself the copy inside its folder resolves to that folder."""
    stem, ext = os.path.splitext(os.path.basename(src))
    base = clean_name(stem)
    candidates = [base] + ([stem] if stem != base else []) + [f"{base} ({i})" for i in range(2, 100)]
    for name in candidates:
        out = os.path.join(OUT_ROOT, name)
        copy = os.path.join(out, name + ext)
        if not os.path.exists(copy) or same_file(copy, src):
            return name, out, copy
    raise RuntimeError(f"no free output folder name for {src}")


def report_name(name, mode):
    return f"{name} - report ({MODES[mode]['tag']}).txt"


def existing_report(src, mode):
    """The report of an earlier run of this song and mode, if any. Also finds runs from before the name
    cleanup (folder named after the full file name), in the output folder or next to the song."""
    name, out, _ = resolve(src)
    stem = os.path.splitext(os.path.basename(src))[0]
    for n, d in [(name, out), (stem, os.path.join(OUT_ROOT, stem)), (stem, os.path.join(os.path.dirname(src), stem))]:
        p = os.path.join(d, report_name(n, mode))
        if os.path.exists(p):
            return p
    return None


def is_done(src, mode, extras=()):
    """Already split in this mode with at least these extras?"""
    p = existing_report(src, mode)
    if not p:
        return False
    done = set()
    for ln in open(p, encoding="utf-8", errors="replace"):
        if ln.startswith("Extras:"):
            done = {e for e, x in EXTRAS.items() if x["short"] in ln}
            break
    return set(extras) <= done


def valid_extras(mode, extras):
    return [e for e in EXTRAS if e in extras and not (EXTRAS[e].get("full_only") and mode != "full")]


def process(src, mode, extras=(), force=False, reaper=True):
    """Returns 'done', 'skipped' or 'failed'."""
    global LOG
    src = os.path.abspath(src)
    dropped = [e for e in extras if e not in valid_extras(mode, extras)]
    extras = valid_extras(mode, extras)
    song, out, song_copy = resolve(src)
    if not force and is_done(src, mode, extras):
        log(f"SKIP {song}: already split ({MODES[mode]['label']}); use --force to redo")
        return "skipped"
    rep = os.path.join(out, report_name(song, mode))
    key = hashlib.sha1(f"{src}|{mode}".encode("utf-8")).hexdigest()[:8]
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in song).strip()[:60]
    work = os.path.join(WORK_ROOT, f"{safe} ({mode}) {key}")
    os.makedirs(work, exist_ok=True)
    os.makedirs(LOG_ROOT, exist_ok=True)
    LOG = open(os.path.join(LOG_ROOT, f"{safe} ({mode}) {key}.log"), "a", encoding="utf-8")
    t0 = time.time()
    try:
        log(f"SONG {song}  ({MODES[mode]['label']}{''.join(' + ' + EXTRAS[e]['short'] for e in extras)})")
        log(f"   source: {src}")
        log(f"   output folder: {out}")
        for e in dropped:
            log(f"   {EXTRAS[e]['label']} needs the Every instrument mode; skipped")
        os.makedirs(out, exist_ok=True)
        if not os.path.exists(song_copy):
            shutil.copy2(src, song_copy)
            log(f"   copied the song into the folder as {os.path.basename(song_copy)}")
        o = {"src": src, "work": work, "out": out, "song": song, "mode": mode, "extras": extras}
        stages = list(MODES[mode]["stages"])
        at = stages.index("finalize")
        stages[at:at] = [s for e, s in (("leadback", "leadback"), ("drums", "drumparts")) if e in extras]
        for i, name in enumerate(stages, 1):
            log(f"STAGE {i}/{len(stages)} {name}")
            t = time.time()
            STAGES[name](o)
            log(f"   {name} done in {time.time() - t:.0f}s")
        meta = json.load(open(w(work, "meta.json")))
        rpp_note = "not requested"
        if reaper:
            rpp = os.path.join(out, f"{song}.rpp" if mode == "full" else f"{song} ({MODES[mode]['tag']}).rpp")
            fin = json.load(open(w(work, "final.json")))
            names = [os.path.basename(stem_path(o, nm)) for nm in fin["tracks"]]
            if os.path.exists(rpp):
                # Never overwrite a project: it may hold your edits. If it doesn't reference exactly this
                # run's stems (a redo changed the layout), write a new dated project next to it.
                old = open(rpp, encoding="utf-8", errors="replace").read()
                refs = {ln.strip()[6:-1] for ln in old.splitlines() if ln.strip().startswith('FILE "')}
                pre = f"{song} - "
                ours = {r for r in refs if r.startswith(pre) and r.endswith(".flac")}
                if ours == set(names):
                    rpp_note = f"{os.path.basename(rpp)} already existed and was left untouched (it already uses these stems)"
                    rpp = None
                else:
                    rpp = rpp[:-4] + time.strftime(" (redo %Y-%m-%d %H%M).rpp")
            if rpp:
                write_reaper_project(o, rpp, meta["src_sr"], meta["src_frames"], song_copy)
                rpp_note = os.path.basename(rpp)
            log(f"   REAPER project: {rpp_note}")
        took = time.time() - t0
        write_report(o, rep, took, rpp_note)
        LOG.close()
        LOG = None
        shutil.rmtree(work, ignore_errors=True)
        log(f"DONE {song} in {int(took // 60)}m {int(took % 60)}s")
        return "done"
    except Exception as e:
        log(traceback.format_exc())
        log(f"FAILED {song}: {e}")
        log(f"   temporary files kept for resume: {work}")
        return "failed"
    finally:
        if LOG:
            LOG.close()
            LOG = None


def collect(paths):
    songs = []
    for p in paths:
        p = os.path.abspath(p)
        if os.path.isdir(p):
            songs += sorted(os.path.join(p, f) for f in os.listdir(p)
                            if os.path.splitext(f)[1].lower() in AUDIO_EXTS and os.path.isfile(os.path.join(p, f)))
        elif os.path.isfile(p) and os.path.splitext(p)[1].lower() in AUDIO_EXTS:
            songs.append(p)
        else:
            log(f"ignored (not an audio file or folder): {p}")
    return songs


def default_inputs():
    """What to process when no path is given: the output folder itself and its Inbox subfolder, if there is one."""
    inbox = os.path.join(OUT_ROOT, "Inbox")
    return [OUT_ROOT] + ([inbox] if os.path.isdir(inbox) else [])


def main():
    global OUT_ROOT, MODEL_DIR
    ap = argparse.ArgumentParser(description="Split songs into stems, one folder per song, with a REAPER project.")
    ap.add_argument("paths", nargs="*", help="audio files, or folders whose top-level audio files are processed "
                                             "(default: the output folder and its Inbox subfolder)")
    ap.add_argument("--mode", choices=list(MODES), default="full", help="vocals = vocals + instrumental; full = every instrument (default)")
    ap.add_argument("--lead-backing", action="store_true", help="also split the vocals into lead and backing vocals")
    ap.add_argument("--drum-parts", action="store_true", help="also split the drums into kit pieces (full mode only)")
    ap.add_argument("--force", action="store_true", help="redo songs that were already split in this mode")
    ap.add_argument("--no-reaper", action="store_true", help="don't write a REAPER project")
    ap.add_argument("--out-root", help=f"folder the song folders go in (default: {OUT_ROOT})")
    ap.add_argument("--model-dir", help=f"folder holding the separation models (default: {MODEL_DIR})")
    a = ap.parse_args()
    if a.out_root:
        OUT_ROOT = os.path.abspath(a.out_root)
    if a.model_dir:
        MODEL_DIR = os.path.abspath(a.model_dir)
    extras = [e for e, on in (("leadback", a.lead_backing), ("drums", a.drum_parts)) if on]
    needed = valid_extras(a.mode, extras)  # extras this mode can actually run
    if a.paths:
        songs = collect(a.paths)
    elif os.path.isdir(OUT_ROOT):
        songs = collect(default_inputs())
    else:
        log(f"ERROR: no songs given and the output folder does not exist yet: {OUT_ROOT}")
        sys.exit(2)
    log(f"{len(songs)} song(s), mode: {MODES[a.mode]['label']}{''.join(' + ' + EXTRAS[e]['short'] for e in extras)}")
    log(f"output folder: {OUT_ROOT}")
    if any(a.force or not is_done(s, a.mode, needed) for s in songs):
        missing = missing_models(a.mode, needed)
        if missing:
            log(f"ERROR: the model folder is missing or incomplete: {MODEL_DIR}")
            log(f"   missing: {', '.join(missing)}")
            log("   Run setup again to download the models, or point Stem Splitter at a complete folder "
                "(--model-dir, STEMSPLIT_MODEL_DIR, or model_folder in settings.json).")
            sys.exit(2)
        if not FFMPEG_DIR:
            log("ERROR: ffmpeg was not found. Install it, or set STEMSPLIT_FFMPEG_DIR to the folder that holds it.")
            sys.exit(2)
    results = {s: process(s, a.mode, extras, a.force, not a.no_reaper) for s in songs}
    log("")
    for s, r in results.items():
        log(f"  {r:8s} {os.path.basename(s)}")
    sys.exit(1 if "failed" in results.values() else 0)


if __name__ == "__main__":
    main()
