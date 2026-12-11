# Third-party software

Stem Splitter's own code is MIT licensed (see [LICENSE](LICENSE)). It depends on other software, which this repository does not contain. The Windows installer downloads each piece from its original source onto the user's computer and, apart from `uv`, does not redistribute it. This file lists what matters; licenses of the full package set are those published by each package, and the installed copies carry their own license files.

The separation models are covered separately in [MODELS.md](MODELS.md).

## Python packages

Installed from PyPI and `download.pytorch.org` by `uv`, pinned in `requirements/windows-cuda.txt`.

| Package | License | Notes |
|---|---|---|
| [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) 0.48.0 | MIT | Runs the models; Stem Splitter calls its command-line tool. |
| `diffq-fixed` | CC BY-NC 4.0 | Pulled in by audio-separator. **Non-commercial license.** Using Stem Splitter commercially (for example, selling the stems it makes as part of a paid service, or bundling it in a product) needs this dependency to be reviewed first. Credit: DiffQ by Meta AI Research, packaged as `diffq-fixed`. |
| `soxr` (python-soxr) | LGPL-2.1 or later | High-quality resampling. Installed as an ordinary package, so it can be replaced by the user. |
| PyTorch (`torch`, `torchaudio`) | BSD-3-Clause | The CUDA build from `download.pytorch.org`. |
| NVIDIA CUDA and cuDNN libraries (inside the PyTorch and onnxruntime wheels) | NVIDIA's software license | Downloaded with the wheels under NVIDIA's terms; not redistributed by this project. |
| `onnxruntime-gpu` | MIT | |
| NumPy, SoundFile, librosa, einops, PyYAML, requests, and other dependencies | BSD, MIT, ISC or Apache-2.0 | Each under its own license. |

## Programs downloaded or bundled by the installer

| Program | License | How it is used |
|---|---|---|
| ffmpeg | LGPL (the LGPL build only; a GPL build is never used) | Downloaded at install time from the FFmpeg-Builds project and unpacked into the install folder. Used to decode formats such as M4A. |
| [uv](https://github.com/astral-sh/uv) | MIT or Apache-2.0 | Bundled in the installer with its license files; builds the Python environment. |
| Python (python-build-standalone, via uv) | PSF License and bundled components | Downloaded by uv at install time. |

## Models

Model weights are never stored in this repository or in the installer. They are downloaded from the same URLs audio-separator uses. Most models state no license; see [MODELS.md](MODELS.md) for authors and sources, and check a model's terms yourself before using its output commercially.
