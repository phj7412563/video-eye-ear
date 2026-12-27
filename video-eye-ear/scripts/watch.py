#!/usr/bin/env python3
"""Look at and listen to a video on this machine: frames, cuts, speech, music, effects.

watch.py FILE_OR_YOUTUBE_LINK OUT_FOLDER [options]
watch.py --clean OUT_FOLDER       delete the frames and any downloaded video

Run prepare.py once first. Nothing is sent to another service.
"""
import argparse, difflib, os, re, shlex, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prepare as P

if P.python() and Path(sys.prefix).resolve() != (P.HOME / "venv").resolve():
    sys.exit(subprocess.run([str(P.python()), *sys.argv]).returncode)
if (P.HOME / "site").is_dir():
    sys.path.insert(0, str(P.HOME / "site"))

RATE = 16000
MARK = ".video-eye-ear"      # marks folders this script made, so --clean touches nothing else
SENSE_LANGS = ("ko", "en", "ja", "zh", "yue")
YOUTUBE = re.compile(r"https://(www\.|m\.|music\.)?(youtube\.com/(watch\?|shorts/|live/|embed/)|youtu\.be/)", re.I)
VOICE = re.compile(r"speech|speak|sing|conversation|rapping|whisper|vocal|a capella|narration", re.I)
THREADS = min(4, os.cpu_count() or 1)


def options():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("source", nargs="?")
    a.add_argument("out", nargs="?")
    a.add_argument("--clean", metavar="OUT_FOLDER")
    a.add_argument("--from", dest="start", default="0", help="seconds, m:ss or h:mm:ss")
    a.add_argument("--to", dest="end", default="")
    a.add_argument("--hook", nargs="?", type=float, const=10.0, default=0, metavar="SECONDS",
                   help="line up picture, words and sound every half second (first 10 s)")
    a.add_argument("--audio", action="store_true", help="speech and sound only, no picture")
    a.add_argument("--accurate", action="store_true", help="larger speech model, and a check of every number")
    a.add_argument("--lang", default="auto", help="spoken languages, e.g. ko or ko,en (default: detect)")
    a.add_argument("--max", type=int, default=40, help="most frames to keep (default 40)")
    a.add_argument("--gap", type=float, default=3.0, help="longest time between frames in seconds")
    a.add_argument("--res", type=int, default=720, help="short side of frames and downloads in pixels")
    o = a.parse_args()
    if not o.clean and not (o.source and o.out):
        a.error("give a video and an output folder")
    if o.max < 1 or o.gap <= 0 or o.res < 100:
        a.error("--max, --gap and --res must be positive (--res at least 100)")
    return o


def seconds(text):
    if not re.fullmatch(r"\d+(\.\d+)?|\d+:[0-5]?\d(\.\d+)?|\d+:[0-5]?\d:[0-5]?\d(\.\d+)?", text):
        sys.exit(f"cannot read the time '{text}'. Use 95, 1:35 or 1:02:35.")
    v = 0.0
    for part in text.split(":"):
        v = v * 60 + float(part)
    return v


def clean(folder):
    d = Path(folder)
    if not (d / MARK).is_file():
        sys.exit(f"{d} was not made by this script, so nothing was deleted.")
    for name in ("frames", "hook"):
        shutil.rmtree(d / name, ignore_errors=True)
    for f in [*d.glob("sheet*.jpg"), *d.glob("hook*.jpg"), *d.glob("download.*")]:
        f.unlink()
    print("deleted frames and downloaded video in", d, "(report.txt kept)")


class Report:
    def __init__(self, path):
        self.file = open(path, "w", encoding="utf-8")

    def __call__(self, *parts):
        line = " ".join(str(p) for p in parts)
        sys.stdout.buffer.write((line + "\n").encode("utf-8", "replace"))
        sys.stdout.flush()
        self.file.write(line + "\n")
        self.file.flush()


def ff(*args, check=True, **kw):
    r = subprocess.run([FFMPEG, "-hide_banner", "-nostdin", *map(str, args)], capture_output=True, **kw)
    if check and r.returncode:
        e = r.stderr if isinstance(r.stderr, str) else r.stderr.decode("utf-8", "replace")
        sys.exit("ffmpeg failed: " + e[-500:])
    return r


def clock(t):
    return f"{int(t // 60)}:{t % 60:04.1f}"


# ---------------------------------------------------------------- source

def certificates(env):
    """Make yt-dlp trust the certificate file the user's network needs. Checking stays on.

    yt-dlp reads only the certifi list, so a proxy with its own certificate fails even when
    SSL_CERT_FILE is set. This joins both lists and points yt-dlp at the result.
    """
    own = [env[k] for k in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE") if env.get(k) and Path(env[k]).is_file()]
    if not own:
        return []
    lists = list(dict.fromkeys(own))
    try:
        import certifi
        lists.append(certifi.where())
    except ImportError:
        pass
    joined = P.HOME / f"certificates-{os.getpid()}.pem"
    joined.write_bytes(b"\n".join(Path(f).read_bytes() for f in lists))
    env["SSL_CERT_FILE"] = str(joined)
    return ["--compat-options", "no-certifi"]


REFUSED = re.compile(r"not a bot|sign in|HTTP Error (403|429)|too many requests", re.I)
BROKEN_LINE = re.compile(r"timed? ?out|connection (reset|aborted)|remote end closed|incompleteread|HTTP Error 5\d\d|"
                         r"temporary failure|bytes read, .* more expected", re.I)


def fetch(url, want, out):
    """Run yt-dlp. Returns the file, or stops with the reason in plain words."""
    env = P.env()
    trust = certificates(env)
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--no-progress", *trust,
           "--js-runtimes", P.js_runtime(), "--ffmpeg-location", FFMPEG, "--extractor-retries", "0",
           "--retries", "3", "--max-filesize", "1G", *want, "-o", str(out / "download.%(ext)s"), "--", url]
    try:
        for attempt in (1, 2):
            r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", env=env)
            got = [f for f in out.glob("download.*") if f.suffix not in (".part", ".ytdl")]
            e = "\n".join(l for l in (r.stderr + r.stdout).splitlines() if "ERROR" in l) or (r.stderr + r.stdout)[-800:]
            # a dropped line gets one more try, and it goes on from the part already saved. A refusal never does.
            if r.returncode == 0 or attempt == 2 or REFUSED.search(e) or not BROKEN_LINE.search(e):
                break
    finally:
        if trust:
            Path(env["SSL_CERT_FILE"]).unlink(missing_ok=True)
    if r.returncode == 0 and got:
        return got[0]
    for f in out.glob("download.*"):
        f.unlink()
    if "403" in e and re.search("proxy|tunnel", e, re.I):
        sys.exit("NETWORK BLOCKED: allow *.youtube.com, *.googlevideo.com and *.ytimg.com in the network settings, "
                 "or use a video file.")
    if REFUSED.search(e):
        sys.exit("YOUTUBE REFUSED: YouTube turned this machine away or asked it to sign in or prove it is not a bot. "
                 "Stop here and do not retry. Ask for the video file instead.")
    if "CERTIFICATE_VERIFY_FAILED" in e:
        sys.exit("CERTIFICATE PROBLEM: this network uses its own certificate. Set SSL_CERT_FILE to its certificate file "
                 "and run again. Do not turn certificate checks off.")
    if "max-filesize" in r.stdout + r.stderr:
        sys.exit("The video is larger than 1 GB. Try --audio or a smaller --res.")
    if BROKEN_LINE.search(e):
        sys.exit("CONNECTION DROPPED: the download broke off twice. Try again later, or use a video file.")
    sys.exit("download failed: " + e[-500:])


def youtube(url, o, out):
    """One download, no larger than needed. No cookies, no tokens, no second try after a refusal."""
    old = [f for f in out.glob("download.*") if f.suffix not in (".part", ".ytdl")]
    if old and (o.audio or (out / "download.mp4").exists()):
        return old[0]
    if not P.has("yt_dlp") or not P.js_runtime():
        sys.exit("YouTube links need: prepare.py --youtube, and Node.js 22+ or deno. A video file works without them.")
    want = ["-f", "ba[ext=m4a]/ba/b"] if o.audio else ["-S", f"res:{o.res}", "-f", "bv*+ba/b", "--merge-output-format", "mp4"]
    return fetch(url, want, out)


def probe(src):
    e = ff("-i", src, check=False, text=True, errors="replace").stderr
    if "Duration:" not in e:
        sys.exit("not a readable video or audio file: " + e.strip().splitlines()[-1])
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", e)
    if m:
        dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    else:  # some recordings do not store their length
        t = re.findall(r"time=(\d+):(\d+):([\d.]+)", ff("-i", src, "-f", "null", "-", text=True, errors="replace").stderr)
        dur = int(t[-1][0]) * 3600 + int(t[-1][1]) * 60 + float(t[-1][2]) if t else 0
    video = [l for l in re.findall(r"Stream #.*Video:.*", e) if "attached pic" not in l]
    size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", video[0]) if video else None
    fps = re.search(r"([\d.]+) fps", video[0]) if video else None
    return dur, (int(size[1]), int(size[2])) if size else None, float(fps[1]) if fps else 0, "Audio:" in e


# ---------------------------------------------------------------- eyes

DIGITS = {c: [int(b) for b in bits] for c, bits in {
    "0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
    "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001010010010",
    "8": "111101111101111", "9": "111101111001111", ":": "000010000010000", ".": "000000000000010",
    "#": "101111101111101", " ": "0" * 15}.items()}


def stamp(cell, text, k=3):
    """Write small numbers into a picture without needing a font."""
    w = np.zeros((7, 4 * len(text) + 1), np.uint8)
    for i, c in enumerate(text):
        w[1:6, 4 * i + 1:4 * i + 4] = np.array(DIGITS[c]).reshape(5, 3)
    w = np.kron(w, np.ones((k, k), np.uint8))
    cell[:w.shape[0], :w.shape[1]] = w[..., None] * 255


def contact(files, labels, dest, cell, cols=5, rows=4):
    """Numbered contact sheets: one picture shows many moments for few tokens."""
    made = []
    for p in range(0, len(files), cols * rows):
        part = files[p:p + cols * rows]
        page = np.full((-(-len(part) // cols) * cell[1], min(cols, len(part)) * cell[0], 3), 24, np.uint8)
        for i, f in enumerate(part):
            raw = ff("-v", "error", "-i", f, "-vf", f"scale={cell[0]}:{cell[1]}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-").stdout
            pic = np.frombuffer(raw, np.uint8).reshape(cell[1], cell[0], 3).copy()
            stamp(pic, labels[p + i])
            y, x = i // cols * cell[1], i % cols * cell[0]
            page[y:y + cell[1], x:x + cell[0]] = pic
        name = f"{dest}{len(made) + 1:02d}.jpg"
        ff("-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{page.shape[1]}x{page.shape[0]}",
           "-i", "-", "-q:v", "4", name, input=page.tobytes())
        made.append(Path(name).name)
    return made


def grab(src, times, folder, res):
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    scale = f"scale='if(gt(iw,ih),-2,min(iw,{res}))':'if(gt(iw,ih),min(ih,{res}),-2)'"

    def one(k):
        f = folder / f"{k + 1:03d}.jpg"
        for back in (0, .2, .6):  # the very last moment may have no picture
            ff("-v", "error", "-y", "-ss", max(0, times[k] - back), "-i", src, "-frames:v", 1, "-vf", scale, "-q:v", 3, f, check=False)
            if f.exists() and f.stat().st_size:
                return f
    with ThreadPoolExecutor(THREADS) as pool:
        got = list(pool.map(one, range(len(times))))
    return [(t, f) for t, f in zip(times, got) if f]


def picture_shape(f):
    m = re.search(r"Video:.*?\b(\d{2,5})x(\d{2,5})\b", ff("-i", f, check=False, text=True, errors="replace").stderr)
    return int(m[1]), int(m[2])


def cell_for(f, long_side):
    w, h = picture_shape(f)
    k = long_side / max(w, h)
    return max(2, round(w * k / 2) * 2), max(2, round(h * k / 2) * 2)


def find_cuts(cut, t0):
    e = ff(*cut, "-an", "-vf", "scale=320:-2,select='gt(scene,0.25)',showinfo", "-f", "null", "-", text=True, errors="replace").stderr
    cuts = []
    for t in map(float, re.findall(r"pts_time:([\d.]+)", e)):
        if not cuts or t0 + t - cuts[-1] > .2:
            cuts.append(t0 + t)
    return cuts


def pick_times(cuts, t0, t1, gap, most):
    """Every cut, plus one frame whenever nothing changes for `gap` seconds, thinned to `most`."""
    gap = max(gap, (t1 - t0) / most)
    times, last = [], None
    for edge in [t0, *[min(c + .08, t1) for c in cuts], t1]:
        while last is not None and edge - last > gap * 1.001:
            last += gap
            times.append(last)
        if edge < t1:
            times.append(edge)
            last = edge
    dropped = 0
    while len(times) > most:
        i = min(range(1, len(times)), key=lambda i: times[i] - times[i - 1]) if len(times) > 1 else 0
        times.pop(i)
        dropped += 1
    return times, dropped


def look(src, cut, t0, t1, o, out, say):
    n = t1 - t0
    if n > 2400:
        cuts = []
        say("\n== CUTS ==\nnot counted: over 40 minutes. Use --from and --to for a part.")
    else:
        cuts = find_cuts(cut, t0)
        shots = np.diff([t0, *cuts, t1])
        say(f"\n== CUTS ==\n{len(cuts)} cuts, {len(cuts) / n * 60:.1f} per minute, median shot {np.median(shots):.1f} s, longest {shots.max():.1f} s")
        say("at", " ".join(clock(c) for c in cuts[:80]) + (" ..." if len(cuts) > 80 else "") if cuts else "none")
    times, dropped = pick_times(cuts, t0, t1, o.gap, o.max)
    got = grab(src, times, out / "frames", o.res)
    if not got:
        say("no frame could be read")
        return cuts
    for f in out.glob("sheet*.jpg"):
        f.unlink()
    sheets = contact([f for _, f in got], [f"#{int(f.stem)} {clock(t)}" for t, f in got], out / "sheet", cell_for(got[0][1], 300))
    say(f"\n== FRAMES ==\n{len(got)} frames in frames/, overview in {', '.join(sheets)}. Each cell shows #number and time.")
    say(" ".join(f"#{int(f.stem)}={clock(t)}" for t, f in got))
    if dropped:
        say(f"{dropped} more moments were left out by --max {o.max}. Look closer with --from and --to.")
    return cuts


# ---------------------------------------------------------------- ears

def db(x):
    return 20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-6) if len(x) else -120.0


class Ears:
    def __init__(self, o):
        self.o, self.langs = o, [l for l in o.lang.lower().split(",") if l and l != "auto"]
        self.other = [l for l in self.langs if l not in SENSE_LANGS]
        c = P.MODELS / "ced"
        self.tagger = so.AudioTagging(so.AudioTaggingConfig(
            model=so.AudioTaggingModelConfig(ced=str(c / "model.int8.onnx"), num_threads=THREADS),
            labels=str(c / "class_labels_indices.csv"), top_k=8))
        self.sense = {}
        self.failed = 0
        self.turbo = None
        if o.accurate:
            t = P.MODELS / "turbo"
            self.turbo = so.OfflineRecognizer.from_whisper(
                encoder=str(t / "turbo-encoder.int8.onnx"), decoder=str(t / "turbo-decoder.int8.onnx"),
                tokens=str(t / "turbo-tokens.txt"), num_threads=THREADS, task="transcribe",
                language=self.langs[0] if len(self.langs) == 1 else "")

    def tags(self, x):
        """Sound names, or None when the sound model fails. Speech must never depend on it."""
        try:
            s = self.tagger.create_stream()
            s.accept_waveform(RATE, x)
            return self.tagger.compute(s)
        except Exception:  # the model reports its own errors as several types
            self.failed += 1
            return None

    def voice(self, x):
        tags = self.tags(x)
        return tags is None or max([t.prob for t in tags if VOICE.search(t.name)] or [0]) >= .2

    def run_sense(self, x, lang):
        if lang not in self.sense:
            m = P.MODELS / "sense"
            self.sense[lang] = so.OfflineRecognizer.from_sense_voice(
                model=str(m / "model.int8.onnx"), tokens=str(m / "tokens.txt"), num_threads=THREADS, use_itn=True, language=lang)
        s = self.sense[lang].create_stream()
        s.accept_waveform(RATE, x)
        self.sense[lang].decode_stream(s)
        return s.result

    def light(self, x):
        """Text, language and (time, word) pairs."""
        one = self.langs[0] if len(self.langs) == 1 and not self.other else "auto"
        r = self.run_sense(x, one)
        lang = re.sub(r"\W", "", r.lang)
        known = [l for l in self.langs if l in SENSE_LANGS]
        if len(self.langs) > 1 and known and lang not in known:  # e.g. music heard as another language
            r, lang = self.run_sense(x, known[0]), known[0]
        words = []
        for tok, t in zip(r.tokens, r.timestamps):
            t += .06  # the model marks a word one step before it is heard
            if not words or tok.startswith(" ") or (lang in ("ja", "zh", "yue") and not re.match(r"\W", tok)):
                words.append([t, tok.strip()])
            else:
                words[-1][1] += tok
        return r.text.strip(), lang, [(t, w) for t, w in words if w]

    def exact(self, x, timed):
        """Text from the larger model, timed by matching its letters to the light model's."""
        s = self.turbo.create_stream()
        s.set_option("max_tokens_per_second", "15")  # the default cuts Korean sentences short
        if len(self.langs) > 1:
            s.set_option("language_candidates", ",".join(self.langs))
        s.accept_waveform(RATE, x)
        self.turbo.decode_stream(s)
        text = re.sub(r"(.{6,}?)(\s*\1)+", r"\1", s.result.text.strip())
        a = [(c.lower(), i) for i, w in enumerate(text.split()) for c in w]
        b = [(c.lower(), t) for t, w in timed for c in w]
        known = {}
        for m in difflib.SequenceMatcher(None, [c for c, _ in a], [c for c, _ in b], autojunk=False).get_matching_blocks():
            for k in range(m.size):
                known[m.a + k] = b[m.b + k][1]
        xs = [-1, *sorted(known), len(a)]
        ys = [0.0, *[known[k] for k in sorted(known)], len(x) / RATE]
        words, pos = [], 0
        for w in text.split():
            words.append((float(np.interp(pos, xs, ys)), w))
            pos += len(w)
        return text, words


SPELLED = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}


def numbers(text):
    """Numbers in a sentence, with short English number words read as digits."""
    text = re.sub(r"[A-Za-z]+", lambda m: SPELLED.get(m[0].lower(), m[0]), text)
    return sorted(n.replace(",", "") for n in re.findall(r"\d+(?:,\d{3}(?!\d))*(?:\.\d+)?", text))


def loud_jumps(x, t0):
    """Moments at least 9 dB louder than the half second before them."""
    step = RATE // 20
    n = len(x) // step
    if n < 12:
        return []
    level = 10 * np.log10(np.square(x[:n * step].reshape(n, step)).mean(1) + 1e-6)
    before = np.array([level[max(0, i - 10):i].mean() if i else level[0] for i in range(n)])
    rise, out = level - before, []
    for i in np.argsort(-rise):
        if rise[i] < 9 or len(out) == 15:
            break
        if i >= 6 and level[i] > -40 and all(abs(i - j) > 8 for j in out):
            out.append(int(i))
    return [(t0 + i / 20, float(rise[i])) for i in sorted(out)]


def pieces(x, a, b, most=9, least=5):
    """Cut a stretch of speech into parts of at most `most` seconds, each time at the quietest moment.

    The speech detector treats its own limit as a wish: without pauses it can return minutes in one
    piece. Then the sound model fails (it takes about 30 s) and both speech models drop sentences.
    """
    out, hop, w = [], RATE // 100, RATE // 10
    while b - a > most * RATE:
        lo, hi = a + least * RATE, min(a + most * RATE, b - RATE)
        level = [float(np.square(x[i:i + w]).sum()) for i in range(lo, hi - w, hop)]
        c = lo + int(np.argmin(level)) * hop + w // 2
        out.append((a, c))
        a = c
    return [*out, (a, b)]


def listen(cut, t0, o, say):
    raw = ff("-v", "error", *cut, "-vn", "-f", "s16le", "-ar", RATE, "-ac", 1, "-", check=False).stdout
    pcm = np.frombuffer(raw[:len(raw) // 2 * 2], np.int16)
    if len(pcm) < RATE // 2 or np.abs(pcm[::7].astype(np.int32)).max() < 30:
        say("\n== SOUND ==\nno sound in this part")
        return None
    x = pcm.astype(np.float32) / 32768
    ears = Ears(o)
    e = ff(*cut, "-vn", "-af", "ebur128", "-f", "null", "-", check=False, text=True, errors="replace").stderr
    lufs, lra = re.findall(r"I:\s+(-?[\d.]+) LUFS", e), re.findall(r"LRA:\s+([\d.]+) LU", e)
    say(f"\n== SOUND ==\nloudness {lufs[-1] if lufs else '?'} LUFS, range {lra[-1] if lra else '?'} LU")
    tags, before = [], None
    say("heard (guesses with probability, a line when it changes):")
    for i in range(0, len(x), 2 * RATE):
        part = x[i:i + 2 * RATE]
        if len(part) < RATE // 2:
            break
        top = [t for t in ears.tags(part) or [] if t.prob > .2][:3]
        tags.append(", ".join(t.name for t in top))
        if {t.name for t in top} != before:
            say(f"[{clock(t0 + i / RATE)}] {db(part):4.0f} dB  " + (", ".join(f"{t.name} {t.prob:.2f}" for t in top) or "-"))
        before = {t.name for t in top}
    jumps = loud_jumps(x, t0)
    say("sudden louder moments:", " ".join(f"{clock(t)}(+{r:.0f}dB)" for t, r in jumps) or "none")

    c = so.VadModelConfig()
    c.silero_vad.model = str(P.MODELS / "vad" / "silero_vad.onnx")
    c.silero_vad.min_silence_duration, c.silero_vad.max_speech_duration = .3, 10
    c.sample_rate = RATE
    vad, w = so.VoiceActivityDetector(c, buffer_size_in_seconds=600), c.silero_vad.window_size
    said, doubts, end = [], [], 0
    say(f"\n== SPEECH == ({'accurate' if ears.turbo else 'light'} model)")

    def drain():
        nonlocal end
        while not vad.empty():
            a, b = vad.front.start, vad.front.start + len(vad.front.samples)
            vad.pop()
            a, b = max(end, a - int(.3 * RATE)), min(len(x), b + int(.2 * RATE))  # first and last sounds are easily lost
            end = b
            for a, b in pieces(x, a, b):
                hear(a, b)

    def hear(a, b):
        part = x[a:b]
        if len(part) < RATE // 4 or not ears.voice(part):
            return  # music without a voice makes speech models invent words
        text, lang, words = ears.light(part)
        if ears.turbo:
            rough = text
            text, words = ears.exact(part, words)
            short = len(re.sub(r"\W", "", text)) < .6 * len(re.sub(r"\W", "", rough))  # it may have dropped a sentence
            if not ears.other and (short or numbers(rough) != numbers(text)):
                doubts.append((t0 + a / RATE, text, rough))
        if not re.search(r"\w", text):
            return
        said.append((t0 + a / RATE, t0 + b / RATE, text))
        timed.extend((t0 + a / RATE + t, q) for t, q in words)
        say(f"[{clock(said[-1][0])}-{clock(said[-1][1])}] {text}")
    timed = []
    for i in range(0, len(x), w):
        block = x[i:i + w]
        vad.accept_waveform(block if len(block) == w else np.pad(block, (0, w - len(block))))
        drain()
    vad.flush()
    drain()
    if not said:
        say("no speech found")
    if ears.failed:
        say(f"NOTE: the sound model failed on {ears.failed} parts. Their sound names are missing, and speech was written down without checking for a voice.")
    if doubts:
        say("\n== CHECK THESE NUMBERS == the two models heard different numbers, or one wrote down much less. Compare with the picture before quoting.")
        for t, a, b in doubts:
            say(f"[{clock(t)}] {a}  |  other: {b}")
    return {"x": x, "tags": tags, "jumps": jumps, "words": timed, "said": said}


# ---------------------------------------------------------------- hook

def hook(src, t0, t1, cuts, heard, o, out, say):
    n = min(o.hook, t1 - t0, 30)
    rows = int(np.ceil(n * 2 - 1e-6))
    say(f"\n== HOOK == first {n:.1f} s, every half second")
    if cuts is not None:
        got = grab(src, [t0 + i / 2 for i in range(rows)], out / "hook", o.res)
        for f in out.glob("hook*.jpg"):
            f.unlink()
        if got:
            names = contact([f for _, f in got], [f"#{int(f.stem)} {clock(t)}" for t, f in got], out / "hook", cell_for(got[0][1], 300))
            say(f"pictures: {', '.join(names)}, single frames in hook/")
    words = heard["words"] if heard else []
    first = words[0][0] - t0 if words and words[0][0] < t0 + n else None
    inside = [w for t, w in words if t < t0 + n]
    say("summary:", ", ".join([
        f"first word at {first:.1f} s" if first is not None else "no speech",
        f"{len(inside) / max(.5, n - first):.1f} words per second" if first is not None else "",
        f"cuts in the first 3 s: {sum(c < t0 + 3 for c in cuts)}, in {n:.0f} s: {sum(c < t0 + n for c in cuts)}" if cuts is not None else "",
    ]).replace(", ,", ",").strip(", "))
    for i in range(rows):
        a = t0 + i / 2
        note = []
        if cuts and any(a <= c < a + .5 for c in cuts):
            note.append("CUT")
        if heard:
            note += [f"LOUDER +{r:.0f}dB" for t, r in heard["jumps"] if a <= t < a + .5]
            note.append(f"{db(heard['x'][i * RATE // 2:(i + 1) * RATE // 2]):.0f}dB")
            if i % 4 == 0 and i // 4 < len(heard["tags"]) and heard["tags"][i // 4]:
                note.append(heard["tags"][i // 4])
        say(f"#{i + 1:<2} {clock(a)} | {' '.join(w for t, w in words if a <= t < a + .5) or '-'} | {', '.join(note)}")


def main():
    global FFMPEG, np, so
    o = options()
    if o.clean:
        return clean(o.clean)
    FFMPEG = P.ffmpeg()
    missing = [n for n in ("vad", "sense", "ced", *(["turbo"] if o.accurate else [])) if not P.ready(n)]
    try:
        import numpy as np, sherpa_onnx as so
    except ImportError:
        missing.append("python packages")
    if missing or not FFMPEG:
        sys.exit("run prepare.py" + (" --accurate" if o.accurate else "") + " first. Missing: " + ", ".join(missing or ["ffmpeg"]))
    if o.lang != "auto" and not re.fullmatch(r"[a-z]{2,3}(,[a-z]{2,3})*", o.lang.lower()):
        sys.exit("--lang takes codes such as ko or ko,en")
    if o.lang != "auto" and not o.accurate and set(o.lang.lower().split(",")) - set(SENSE_LANGS):
        sys.exit(f"the light model knows {', '.join(SENSE_LANGS)}. For other languages add --accurate.")
    out = Path(o.out)
    if out.exists() and any(out.iterdir()) and not (out / MARK).is_file():
        sys.exit(f"{out} holds other files. Choose a new folder.")
    remote = "://" in o.source
    if remote and not YOUTUBE.match(o.source):
        sys.exit("only YouTube links and local files are supported")
    if not remote and not Path(o.source).is_file():
        sys.exit(f"no such file: {o.source}")
    out.mkdir(parents=True, exist_ok=True)
    (out / MARK).touch()
    src = youtube(o.source, o, out) if remote else Path(o.source).resolve()
    dur, size, fps, sound = probe(src)
    t0, t1 = seconds(o.start), min(seconds(o.end), dur) if o.end else dur
    if t1 - t0 < .5:
        sys.exit(f"the part must be at least half a second long and inside the video, which lasts {clock(dur)}")
    say = Report(out / "report.txt")
    say(f"== FILE ==\nlength {clock(dur)}, " + (f"{size[0]}x{size[1]}, {fps:g} fps, " if size else "no picture, ") +
        f"{src.stat().st_size / 1e6:.1f} MB. Looked at {clock(t0)} to {clock(t1)}.")
    cut = ["-ss", t0, "-t", t1 - t0, "-i", src]
    cuts = look(src, cut, t0, t1, o, out, say) if size and not o.audio else None
    heard = listen(cut, t0, o, say) if sound else say("\n== SOUND ==\nthis file has no sound track")
    if o.hook:
        hook(src, t0, t1, cuts, heard, o, out, say)
    say(f"\nWhen finished: python3 {shlex.quote(sys.argv[0])} --clean {shlex.quote(str(out))}")


if __name__ == "__main__":
    main()
