# Models

Stem Splitter does not include any model weights. The installer downloads them at install
time, using the same file list and sources as `audio-separator` 0.48.0 (mostly the
`model-configs` release of [nomadkaraoke/python-audio-separator](https://github.com/nomadkaraoke/python-audio-separator/releases/tag/model-configs),
which mirrors files originally published by the UVR community). The exact files, sizes and
SHA-256 hashes are in [`installer/downloads.json`](installer/downloads.json).

Licenses: for most of these models the authors have not published a license in the places
`audio-separator` links to. "Not stated" below means exactly that: we did not find one, and
you should not assume permissive terms. Check the original author's page before using stems
commercially.

| Model file | Author / trainer | Source | License | Used by |
|---|---|---|---|---|
| `bs_roformer_vocals_resurrection_unwa.ckpt` | unwa | model-configs release (above) | Not stated | Vocal pass 1 (`vocal_balanced` preset), all modes |
| `melband_roformer_big_beta6x.ckpt` | unwa | model-configs release | Not stated | Vocal pass 1 (`vocal_balanced`), all modes |
| `bs_roformer_vocals_revive_v2_unwa.ckpt` | unwa | model-configs release | Not stated | Second vocal pass (`vocal_clean` preset), all modes |
| `mel_band_roformer_kim_ft2_bleedless_unwa.ckpt` | unwa (fine-tune of the Kim MelBand Roformer vocal model) | model-configs release | Not stated | Second vocal pass (`vocal_clean`), all modes |
| `BS-Roformer-SW.ckpt` | jarredou | model-configs release | Not stated | Instrument split (drums, bass, guitar, piano, other), full mode |
| `mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt` | aufr33 and viperx | model-configs release; also UVR `all_public_uvr_models` | Not stated | Lead/backing vocals (`karaoke` preset) |
| `mel_band_roformer_karaoke_gabox_v2.ckpt` | Gabox | model-configs release | Not stated | Lead/backing vocals (`karaoke` preset) |
| `mel_band_roformer_karaoke_becruily.ckpt` | becruily | model-configs release | Not stated | Lead/backing vocals (`karaoke` preset) |
| `MDX23C-DrumSep-aufr33-jarredou.ckpt` | aufr33 and jarredou | model-configs release | Not stated | Drum kit pieces (full mode extra) |

Each checkpoint comes with a YAML config of the same author (listed in `downloads.json`),
and `download_checks.json` (UVR's model list, from
[TRvlvr/application_data](https://github.com/TRvlvr/application_data)), which
`audio-separator` reads on every model load.

Ensemble presets are defined in `audio-separator`, credited there to the community guide by
deton24: `vocal_balanced` (resurrection + big beta6x, averaged), `vocal_clean` (revive v2 +
FT2 bleedless, min FFT), `karaoke` (the three karaoke models above, averaged).
