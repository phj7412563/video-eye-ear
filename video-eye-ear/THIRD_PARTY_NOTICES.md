# Third-party notices

This repository contains only its own code. It includes no model and no library. `scripts/prepare.py` downloads the items below from their publishers onto the user's machine, and each stays under its own license.

| Item | Used for | Source | License |
|---|---|---|---|
| sherpa-onnx | runs the models | https://github.com/k2-fsa/sherpa-onnx | Apache-2.0 |
| SenseVoiceSmall (converted by the sherpa-onnx project) | light speech model and word times | https://github.com/FunAudioLLM/SenseVoice | FunASR Model Open Source License Agreement 1.1: https://github.com/modelscope/FunASR/blob/main/MODEL_LICENSE |
| Whisper large-v3-turbo (converted by the sherpa-onnx project) | accurate speech model | https://github.com/openai/whisper | MIT |
| CED-tiny (converted by the sherpa-onnx project) | naming sounds | https://github.com/RicherMans/CED | GPL-3.0 (license of the source repository) |
| Silero VAD | finding speech | https://github.com/snakers4/silero-vad | MIT |
| NumPy | arithmetic | https://github.com/numpy/numpy | BSD-3-Clause |
| ffmpeg | reading video and sound | https://ffmpeg.org | LGPL or GPL, depending on the build |
| imageio-ffmpeg (only when ffmpeg is missing) | supplies ffmpeg | https://github.com/imageio/imageio-ffmpeg | BSD-2-Clause, with a GPL build of ffmpeg |
| yt-dlp (only with `--youtube`) | reading YouTube links | https://github.com/yt-dlp/yt-dlp | Unlicense |

SenseVoiceSmall is by the FunAudioLLM team and FunASR, Alibaba Group. Its license asks users to credit the source and authors and to keep the model name.

Anyone who bundles the models or ffmpeg into their own product should read those licenses first.
