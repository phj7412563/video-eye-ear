#!/usr/bin/env python3
"""Set up video-eye-ear. Standard library only, no API key, no root.

prepare.py               light set  (about 190 MB download)
prepare.py --accurate    also the larger speech model (about 560 MB more)
prepare.py --youtube     also yt-dlp, only needed for YouTube links
prepare.py --check       report what is there and what is missing, change nothing
"""
import argparse, hashlib, os, shutil, subprocess, sys, tarfile, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HOME = Path(os.environ.get("VIDEO_EYE_EAR_HOME") or Path.home() / ".cache" / "video-eye-ear")
MODELS = HOME / "models"
RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
PACKAGES = ["sherpa-onnx==2.0.4", "numpy>=1.26"]

# name: (group, address, sha256 of the download, files kept)
ASSETS = {
    "vad": ("light", "asr-models/silero_vad.onnx",
            "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6", ["silero_vad.onnx"]),
    "sense": ("light", "asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2",
              "7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e", ["model.int8.onnx", "tokens.txt"]),
    "ced": ("light", "audio-tagging-models/sherpa-onnx-ced-tiny-audio-tagging-2024-04-19.tar.bz2",
            "84baf315b57d61aa69480c4fee878dab54cbc7be3e877db334e65d8b087e23c3", ["model.int8.onnx", "class_labels_indices.csv"]),
    "turbo": ("accurate", "asr-models/sherpa-onnx-whisper-turbo.tar.bz2",
              "b11acbbcd660b44a8e0df33724feb5aaa709cf65668f2823d59f656312544f22",
              ["turbo-encoder.int8.onnx", "turbo-decoder.int8.onnx", "turbo-tokens.txt"]),
}
NEED_MB = {"light": 700, "accurate": 1900}


def python():
    """The interpreter that has the packages, or None."""
    p = HOME / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return p if p.exists() else None


def env():
    """Environment for a run, with the fallback package folder on the path."""
    e = dict(os.environ)
    if (HOME / "site").is_dir():
        e["PYTHONPATH"] = str(HOME / "site")
    return e


def has(module):
    p = python() or (sys.executable if (HOME / "site").is_dir() else None)
    return bool(p) and subprocess.run([str(p), "-c", f"import {module}"], env=env(), capture_output=True).returncode == 0


def ffmpeg():
    """ffmpeg on the machine, or the static one from the imageio-ffmpeg package."""
    p = shutil.which("ffmpeg")
    if p:
        return p
    for root in (HOME / "venv", HOME / "site"):
        for f in root.glob("**/imageio_ffmpeg/binaries/ffmpeg-*"):
            return str(f)
    return None


def node_major():
    try:
        v = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout
        return int(v.strip().lstrip("v").split(".")[0])
    except (OSError, ValueError):
        return 0


def js_runtime():
    """yt-dlp needs one of these to read YouTube."""
    if shutil.which("deno"):
        return "deno"
    return "node" if node_major() >= 22 else None


def ready(name):
    return all((MODELS / name / f).is_file() for f in ASSETS[name][3])


def stop(text):
    sys.exit("NOT READY: " + text)


def install(packages):
    HOME.mkdir(parents=True, exist_ok=True)
    if not python() and not (HOME / "site").is_dir():
        r = subprocess.run([sys.executable, "-m", "venv", str(HOME / "venv")], capture_output=True, text=True)
        if r.returncode:  # some systems ship Python without venv
            shutil.rmtree(HOME / "venv", ignore_errors=True)
            (HOME / "site").mkdir()
    if python():
        cmd = [str(python()), "-m", "pip", "install"]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "--target", str(HOME / "site"), "--upgrade"]
    r = subprocess.run(cmd + ["-q", "--disable-pip-version-check", *packages], capture_output=True, text=True)
    if r.returncode:
        if not any(HOME.glob("site/*")):
            shutil.rmtree(HOME / "site", ignore_errors=True)
        stop("pip could not install " + " ".join(packages) + ". This needs Python 3.9+ with pip, and network "
             "access to pypi.org and files.pythonhosted.org.\n" + r.stderr[-800:])


def download(url, dest, sha):
    for attempt in range(3):
        h = hashlib.sha256()
        try:
            with urllib.request.urlopen(url, timeout=60) as r, open(dest, "wb") as f:
                while block := r.read(1 << 20):
                    f.write(block)
                    h.update(block)
        except urllib.error.HTTPError as e:
            stop(f"{url} answered {e.code}. The network settings must allow github.com and "
                 "release-assets.githubusercontent.com.")
        except OSError as e:
            if "403" in str(e) or attempt == 2:
                stop(f"could not download {url} ({e}). The network settings must allow github.com and "
                     "release-assets.githubusercontent.com.")
            time.sleep(2 ** attempt)
            continue
        if h.hexdigest() != sha:
            dest.unlink()
            stop(f"{url} does not match its known checksum, so it was deleted and not used.")
        return


def fetch(name):
    _, path, sha, keep = ASSETS[name]
    tmp = MODELS / (name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        got = tmp / path.rsplit("/", 1)[1]
        download(RELEASES + path, got, sha)
        if got.name.endswith(".tar.bz2"):
            with tarfile.open(got) as t:  # only the files that are used, by plain name
                for m in t:
                    base = m.name.rsplit("/", 1)[-1]
                    if m.isfile() and base in keep and m.name.count("/") == 1:
                        with t.extractfile(m) as src, open(tmp / base, "wb") as dst:
                            shutil.copyfileobj(src, dst, 1 << 20)
            got.unlink()
        shutil.rmtree(MODELS / name, ignore_errors=True)
        tmp.rename(MODELS / name)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def size_mb(path):
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink()) / 1e6


def report():
    ok = lambda v: "ok" if v else "missing"
    print("python packages :", ok(has("sherpa_onnx") and has("numpy")))
    print("ffmpeg          :", ffmpeg() or "missing")
    for n in ASSETS:
        print(f"model {n:<10}:", ok(ready(n)), f"({ASSETS[n][0]})")
    print("YouTube links   :", "ok" if has("yt_dlp") and js_runtime() else
          "missing yt-dlp" if js_runtime() else "need Node.js 22+ or deno, and yt-dlp")
    if HOME.exists():
        print(f"disk used       : {size_mb(HOME):.0f} MB in {HOME}")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--accurate", action="store_true")
    a.add_argument("--youtube", action="store_true")
    a.add_argument("--check", action="store_true")
    o = a.parse_args()
    if o.check:
        return report()
    if sys.version_info < (3, 9):
        stop("Python 3.9 or newer is required.")
    groups = {"light", "accurate"} if o.accurate else {"light"}
    todo = [n for n in ASSETS if ASSETS[n][0] in groups and not ready(n)]
    HOME.mkdir(parents=True, exist_ok=True)
    need = sum(NEED_MB[g] for g in {ASSETS[n][0] for n in todo})
    free = shutil.disk_usage(HOME).free / 1e6
    if free < need:
        stop(f"about {need} MB of free disk is needed and {free:.0f} MB is left.")
    want = [] if has("sherpa_onnx") and has("numpy") else list(PACKAGES)
    if not ffmpeg():
        want.append("imageio-ffmpeg")
    if o.youtube and not has("yt_dlp"):
        want.append("yt-dlp[default]")
    if want:
        print("installing", " ".join(want), flush=True)
        install(want)
    if not ffmpeg():
        stop("ffmpeg was not found and could not be installed.")
    if todo:
        print("downloading models:", ", ".join(todo), flush=True)
        with ThreadPoolExecutor(3) as pool:  # unpacking is the slow part, and it runs side by side
            list(pool.map(fetch, todo))
    if o.youtube and not js_runtime():
        print("NOTE: YouTube links need Node.js 22+ or deno. Video files work without it.")
    report()
    print("READY")


if __name__ == "__main__":
    main()
