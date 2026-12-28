#!/usr/bin/env python3
"""Look at and listen to a video on this machine: frames, cuts, speech, music, effects.

watch.py FILE_OR_YOUTUBE_LINK OUT_FOLDER [options]
watch.py --clean OUT_FOLDER       delete the frames and any downloaded video

Run prepare.py once first. Nothing is sent to another service.
"""
import argparse, difflib, math, os, re, shlex, shutil, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prepare as P

BEGAN = float(os.environ.setdefault("VIDEO_EYE_EAR_BEGAN", str(time.time())))  # kept through the restart below

if P.python() and Path(sys.prefix).resolve() != (P.HOME / "venv").resolve():
    sys.exit(subprocess.run([str(P.python()), *sys.argv]).returncode)
if (P.HOME / "site").is_dir():
    sys.path.insert(0, str(P.HOME / "site"))

RATE = 16000
MARK = ".video-eye-ear"      # marks folders this script made, so --clean touches nothing else
SENSE_LANGS = ("ko", "en", "ja", "zh", "yue")
YOUTUBE = re.compile(r"https://(www\.|m\.|music\.)?(youtube\.com/(watch\?|shorts/|live/|embed/)|youtu\.be/)", re.I)
VOICE = re.compile(r"speech|speak|sing|conversation|rapping|whisper|vocal|a capella|narration", re.I)


def allowed_cores():
    """Cores this process may really use. A container often sees every core of a machine but may use only one."""
    try:
        n = float(len(os.sched_getaffinity(0)))
    except AttributeError:
        n = float(os.cpu_count() or 1)
    root = Path("/sys/fs/cgroup")
    try:
        mine = [l.split(":", 2) for l in Path("/proc/self/cgroup").read_text().splitlines()]
    except OSError:
        mine = []
    for _, kind, path in mine:
        if kind and "cpu" not in kind.split(","):
            continue
        for base in (root, root / "cpu", root / "cpu,cpuacct"):
            here = base / path.lstrip("/")
            for d in [here, *here.parents]:  # a limit can sit on any level above
                try:
                    if (d / "cpu.max").is_file():
                        quota, period = (d / "cpu.max").read_text().split()
                    else:
                        quota, period = ((d / f"cpu.cfs_{k}_us").read_text().strip() for k in ("quota", "period"))
                    if quota not in ("max", "-1"):
                        n = min(n, int(quota) / int(period))
                except (OSError, ValueError):
                    pass
                if d == base:
                    break
    return n


CORES = allowed_cores()
THREADS = max(1, min(4, math.ceil(CORES)))


class Clock:
    """How long each step took, so a slow machine can be understood from its report."""
    def __init__(self):
        self.took, self.lock = {}, threading.Lock()

    def __call__(self, name, since):
        with self.lock:
            self.took[name] = self.took.get(name, 0) + time.time() - since


CLOCK = Clock()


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
        sys.exit("ffmpeg failed: " + why(r))
    return r


def ffmpeg_version():
    m = re.search(rb"ffmpeg version (\S+)", subprocess.run([FFMPEG, "-version"], capture_output=True).stdout)
    return m[1].decode("utf-8", "replace") if m else "unknown"


def why(r):
    """The ffmpeg version and the lines that name the cause. The end of its output is only statistics."""
    e = r.stderr if isinstance(r.stderr, str) else r.stderr.decode("utf-8", "replace")
    named = [l.strip() for l in e.splitlines() if re.search(r"error|invalid|fail|nothing was|no such|cannot|could not|unable|unrecogni[sz]ed|not found|killed", l, re.I)]
    return f"(version {ffmpeg_version()}, exit code {r.returncode}) " + (" | ".join(list(dict.fromkeys(named))[:6]) or e.strip()[-400:] or "no message")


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
    return dur, (int(size[1]), int(size[2])) if size else None, float(fps[1]) if fps else 0, "Audio:" in e, \
        re.match(r"Stream #(\d+:\d+)", video[0])[1] if video else None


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


def contact(pics, labels, dest, cols=5, rows=4):
    """Numbered contact sheets: one picture shows many moments for few tokens."""
    made = []
    high, wide = pics[0].shape[:2]
    for p in range(0, len(pics), cols * rows):
        part = pics[p:p + cols * rows]
        page = np.full((-(-len(part) // cols) * high, min(cols, len(part)) * wide, 3), 24, np.uint8)
        for i, pic in enumerate(part):
            pic = pic.copy()
            stamp(pic, labels[p + i])
            y, x = i // cols * high, i % cols * wide
            page[y:y + high, x:x + wide] = pic
        name = f"{dest}{len(made) + 1:02d}.jpg"
        ff("-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{page.shape[1]}x{page.shape[0]}",
           "-i", "-", "-q:v", "4", name, input=page.tobytes())
        made.append(Path(name).name)
    return made


def frame_scale(res):
    return f"scale='if(gt(iw,ih),-2,min(iw,{res}))':'if(gt(iw,ih),min(ih,{res}),-2)'"


SMALL = "scale='if(gt(iw,ih),300,-2)':'if(gt(iw,ih),-2,300)'"


def pictures(data):
    """Pictures from a run of PPM files."""
    out, at = [], 0
    while m := re.compile(rb"P6\s+(\d+)\s+(\d+)\s+255\s").match(data, at):
        w, h, at = int(m[1]), int(m[2]), m.end()
        out.append(np.frombuffer(data, np.uint8, w * h * 3, at).reshape(h, w, 3))
        at += w * h * 3
    return out


def grab(src, times, folder, res):
    """Single frames by jumping to each time. Slow when there are many: every jump decodes from the last key frame."""
    folder.mkdir(exist_ok=True)

    def one(t):
        f = folder / f"at{t:.3f}.jpg"
        for back in (0, .2, .6):  # the very last moment may have no picture
            ff("-v", "error", "-y", "-ss", max(0, t - back), "-i", src, "-frames:v", 1, "-vf", frame_scale(res), "-q:v", 3, f, check=False)
            if f.exists() and f.stat().st_size:
                return f, pictures(ff("-v", "error", "-i", f, "-vf", SMALL, "-f", "image2pipe", "-c:v", "ppm", "-").stdout)[0]
    with ThreadPoolExecutor(THREADS) as pool:
        return list(pool.map(one, times))


def collect(src, times, seen, folder, res):
    """The frame for each time: from the pass over the video if it was kept there, else by a jump."""
    found = []
    for t in times:
        near = min((k for k in seen if -.002 <= k - t < .15), default=None)
        found.append(seen[near] if near is not None else None)
    lost = [i for i, f in enumerate(found) if f is None]
    for i, f in zip(lost, grab(src, [times[i] for i in lost], folder, res) if lost else []):
        found[i] = f
    got, first = [], {}
    for k, (t, f) in enumerate(zip(times, found)):
        if f:
            name = folder / f"{k + 1:03d}.jpg"
            if f[0] in first:
                shutil.copy(first[f[0]], name)
            else:
                f[0].rename(name)
                first[f[0]] = name
            got.append((t, name, f[1]))
    for f in [*folder.glob("s*.jpg"), *folder.glob("at*.jpg")]:
        f.unlink()
    return got


def survey_slowly(cut, stream, t0, out, reason, say):
    """Used when the single pass fails: the cuts from a plain pass, and later a jump to every frame."""
    for name in ("frames", "hook"):
        shutil.rmtree(out / name, ignore_errors=True)
    graph, tiny = cut_finder(f"[{stream}]", "showinfo", out)
    r = ff("-y", *cut, "-filter_complex", graph, *tiny, check=False, text=True, errors="replace")
    say("\nNOTE: reading the picture in one pass failed, so a slower way was used. " +
        ("Nothing is missing because of it." if not r.returncode else "Finding cuts failed too: the cuts below may be incomplete. " + why(r)) +
        f" Cause: ffmpeg {reason}")
    return cuts_found(r, "showinfo", t0, out, say), {"frames": {}, "hook": {}}


def thin(times):
    """Two cuts within 0.2 s count as one."""
    cuts = []
    for t in times:
        if not cuts or t - cuts[-1] > .2:
            cuts.append(t)
    return cuts


TINY = 16  # pixels on each side


def cut_finder(source, note, out):
    """Filters that note jumps in brightness (`note` in the log), and the time and a tiny colour copy of every
    picture. Returns them with the options that write the copies.

    ffmpeg compares only the brightness of ordinary video, so blue to a red just as bright is no change to it.
    """
    return (f"{source}scale=320:-2:flags=area,split[l][c];[l]select='gt(scene,0.25)',{note},nullsink;"  # a video without cuts sends nothing here
            f"[c]scale={TINY}:{TINY}:flags=area,format=rgb24,metadata=mode=add:key=a:value=1,metadata=mode=print:file=-[tiny]",
            ["-map", "[tiny]", *as_is(), "-f", "rawvideo", out / "tiny.rgb"])


def cuts_found(r, note, t0, out, say):
    """Jumps in brightness, and jumps in colour alone."""
    cuts = thin([t0 + float(t) for t in re.findall(rf"{note}[^\n]*pts_time:\s*(-?[\d.]+)", r.stderr)])
    at = np.array([t0 + float(t) for t in re.findall(r"pts_time:\s*(-?[\d.]+)", r.stdout)])
    file = out / "tiny.rgb"
    tiny = np.fromfile(file, np.uint8) if file.is_file() else np.empty(0, np.uint8)
    file.unlink(missing_ok=True)
    if not len(at) or len(tiny) != len(at) * TINY * TINY * 3:
        say("NOTE: colours could not be compared, so cuts between colours of the same brightness may be missing.")
        return cuts
    return sorted(cuts + thin([t for t in colour_jumps(at, tiny.reshape(len(at), -1, 3)) if all(abs(t - c) > .2 for c in cuts)]))


def colour_jumps(at, tiny, near=.2, least=12):
    """Moments when the colours, with brightness taken out, become others at once and stay so.

    A flash comes back within `near` seconds, and fast movement changes the picture before or after as well.
    Of 417 made-up cuts that brightness missed, the smallest jump was 16. Of 25 other moments that passed the rest, the largest was 9.
    """
    def colours(x):
        return x.astype(np.float32) @ np.array([[-.169, .5], [-.331, -.419], [.5, -.081]], np.float32)

    out = []
    for k in range(0, len(at), 1000):  # a long video does not fit in memory as decimals
        jumps = np.abs(np.diff(colours(tiny[max(0, k - 1):k + 1000]), axis=0)).mean((1, 2))
        for i in np.flatnonzero(jumps > least) + max(1, k):
            a, b = np.searchsorted(at, [at[i] - near - 1e-6, at[i] + near - 1e-6])
            before, after = colours(tiny[a:i]), colours(tiny[i:b])
            if not len(before):
                continue
            jump = np.abs(after[0] - before[-1]).mean()
            apart = min(np.abs(after - x).mean((1, 2)).min() for x in before)
            moving = max(np.abs(np.diff(x, axis=0)).mean((1, 2)).max(initial=0) for x in (before, after))
            if min(apart, jump - moving) >= jump / 2:
                out.append(float(at[i]))
    return out


def as_is():
    """Write every picture once, whatever its length. ffmpeg before 5.1 has another name for this."""
    v = re.match(r"n?(\d+)\.(\d+)", ffmpeg_version())
    return ["-vsync", "0"] if v and (int(v[1]), int(v[2])) < (5, 1) else ["-fps_mode", "passthrough"]


def survey(cut, stream, t0, gap, hook_s, out, res, say):
    """One pass over the picture that finds the cuts and keeps the frames that may be needed.

    Decoding is most of the work, so everything is taken from the same pass: cuts from a small copy, one
    frame after each cut and one every `gap` seconds, and one every half second for the hook.
    """
    # registers: 0 time of the last frame kept, 1 time of the last cut, 2 a cut waits for its frame
    keep = (f"if(eq(n,0),st(0,0);st(1,-1);1,if(gt(scene,0.25)*gt(t-ld(1),0.2),st(1,t);st(2,1));"
            f"if(ld(2)*gte(t,ld(1)+0.078),st(2,0);st(0,ld(1)+0.08);1,if(gte(t,ld(0)+{gap}),st(0,ld(0)+{gap}*floor((t-ld(0))/{gap}));1,0)))")
    want = {"frames": keep}
    if hook_s:
        # the first frame is always kept: newer ffmpeg stops with an error when an output gets no frame at all
        want["hook"] = f"if(eq(n,0)+lt(t,{hook_s})*gte(t,ld(0)/2),st(0,floor(t*2)+1);1,0)"
    n, once = len(want), as_is()
    finder, outs = cut_finder("[a]", "showinfo@cut", out)
    graph = [f"[{stream}]split={n + 1}[a]" + "".join(f"[b{i}]" for i in range(n)), finder]
    for i, (name, rule) in enumerate(want.items()):
        shutil.rmtree(out / name, ignore_errors=True)
        (out / name).mkdir()
        graph.append(f"[b{i}]select='{rule}',showinfo@{name},split[p{i}][q{i}];"
                     f"[p{i}]{frame_scale(res)}[f{i}];[q{i}]{SMALL}[g{i}]")
        outs += ["-map", f"[f{i}]", *once, "-q:v", 3, out / name / "s%05d.jpg",
                 "-map", f"[g{i}]", *once, "-f", "image2pipe", "-c:v", "ppm", out / name / "small.ppm"]
    r = ff("-y", "-threads", THREADS, "-filter_complex_threads", THREADS, *cut, "-filter_complex", ";".join(graph), *outs,
           check=False, text=True, errors="replace")
    if r.returncode:
        return survey_slowly(cut, stream, t0, out, why(r), say)
    e = r.stderr
    at = {k: [t0 + float(t) for t in re.findall(rf"showinfo@{k} @[^\n]*pts_time:\s*(-?[\d.]+)", e)] for k in want}
    seen = {}
    for name in want:
        small = pictures((out / name / "small.ppm").read_bytes())
        (out / name / "small.ppm").unlink()
        files = sorted((out / name).glob("s*.jpg"))
        # never guess which picture belongs to which time. Without a match, collect() jumps to each time
        seen[name] = {t: (f, p) for t, f, p in zip(at[name], files, small)} if len(at[name]) == len(files) == len(small) else {}
    return cuts_found(r, "showinfo@cut", t0, out, say), seen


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


def look(src, cut, stream, t0, t1, o, out, say):
    """Returns the cuts and the hook pictures."""
    n, began = t1 - t0, time.time()
    hook_s = min(o.hook, n, 30)
    if n > 2400:
        cuts, seen = [], {"frames": {}, "hook": {}}
        say("\n== CUTS ==\nnot counted: over 40 minutes. Use --from and --to for a part.")
    else:
        cuts, seen = survey(cut, stream, t0, max(o.gap, n / o.max), hook_s, out, o.res, say)
        shots = np.diff([t0, *cuts, t1])
        say(f"\n== CUTS ==\n{len(cuts)} cuts, {len(cuts) / n * 60:.1f} per minute, median shot {np.median(shots):.1f} s, longest {shots.max():.1f} s")
        say("at", " ".join(clock(c) for c in cuts[:80]) + (" ..." if len(cuts) > 80 else "") if cuts else "none")
    CLOCK("reading the picture", began)
    began = time.time()
    times, dropped = pick_times(cuts, t0, t1, o.gap, o.max)
    got = collect(src, times, seen["frames"], out / "frames", o.res)
    first = collect(src, [t0 + i / 2 for i in range(math.ceil(hook_s * 2 - 1e-6))], seen["hook"], out / "hook", o.res) if hook_s else []
    for f in [*out.glob("sheet*.jpg"), *out.glob("hook*.jpg")]:
        f.unlink()
    if got:
        sheets = contact([p for _, _, p in got], [f"#{int(f.stem)} {clock(t)}" for t, f, _ in got], out / "sheet")
        say(f"\n== FRAMES ==\n{len(got)} frames in frames/, overview in {', '.join(sheets)}. Each cell shows #number and time.")
        say(" ".join(f"#{int(f.stem)}={clock(t)}" for t, f, _ in got))
        if dropped:
            say(f"{dropped} more moments were left out by --max {o.max}. Look closer with --from and --to.")
    else:
        say("no frame could be read")
    names = contact([p for _, _, p in first], [f"#{int(f.stem)} {clock(t)}" for t, f, _ in first], out / "hook") if first else []
    CLOCK("frames and overviews", began)
    return cuts, names


# ---------------------------------------------------------------- ears

def db(x):
    return 20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-6) if len(x) else -120.0


class Ears:
    def __init__(self, o):
        self.o, self.langs = o, [l for l in o.lang.lower().split(",") if l and l != "auto"]
        self.other = [l for l in self.langs if l not in SENSE_LANGS]
        c = P.MODELS / "ced"
        self.tagger = so.AudioTagging(so.AudioTaggingConfig(
            model=so.AudioTaggingModelConfig(ced=str(c / "model.int8.onnx"), num_threads=1),
            labels=str(c / "class_labels_indices.csv"), top_k=8))
        self.sense = {}
        self.failed = 0
        self.lock = threading.Lock()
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
            with self.lock:
                self.failed += 1
            return None

    def voice(self, x):
        tags = self.tags(x)
        return tags is None or max([t.prob for t in tags if VOICE.search(t.name)] or [0]) >= .2

    def run_sense(self, x, lang):
        with self.lock:
            if lang not in self.sense:
                m = P.MODELS / "sense"
                self.sense[lang] = so.OfflineRecognizer.from_sense_voice(
                    model=str(m / "model.int8.onnx"), tokens=str(m / "tokens.txt"), num_threads=1, use_itn=True, language=lang)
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

    def run_turbo(self, x, silence=0):
        s = self.turbo.create_stream()
        s.set_option("max_tokens_per_second", "15")  # the default cuts Korean sentences short
        s.set_option("max_context_tokens", str(max(1, int(15 * len(x) / RATE))))  # added silence allows no more words
        if len(self.langs) > 1:
            s.set_option("language_candidates", ",".join(self.langs))
        s.accept_waveform(RATE, np.concatenate([x, np.zeros(silence, np.float32)]) if silence else x)
        self.turbo.decode_stream(s)
        return s.result.text.strip()

    def exact(self, x, timed, light):
        """Text from the larger model, timed by matching its letters to the light model's.

        With little silence after the words the larger model can miss the end. Then it repeats the last
        sentence or adds one. Giving it 30 s every time takes twice as long and loses other sentences,
        so only a part that got too many words is heard again that way.
        Returns the text, the timed words, and words that were left out because they are probably invented.
        """
        text, left = self.run_turbo(x), ""
        if not self.other and len(letters(light)) < 2 and len(letters(text)) > 3:
            return "", [], text  # no word was heard here. In silence and music the larger model invents some

        def like(t):
            return difflib.SequenceMatcher(None, letters(t).lower(), letters(light).lower(), autojunk=False).ratio()

        def much(t):
            once = unloop(t)
            if self.other:  # the light model does not know this language, so only a loop can be seen
                return once != t
            # words really said twice are in both texts, so taking them out makes the texts less alike
            return len(letters(t)) > 1.35 * len(letters(light)) + 3 or (once != t and like(once) > like(t))

        if much(text):
            first, once = text, unloop(text)
            second = self.run_turbo(x, max(0, int(29.4 * RATE) - len(x))) or text
            if much(second):
                second = unloop(second)
            # the second try can lose words that were right the first time, so take the one closer to the light model
            text = once if not self.other and like(once) > like(second) else second
            if much(once) and letters(first) != letters(text):
                left = first  # more than a repeat was added, so show it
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
        return text, words, left


def letters(text):
    return re.sub(r"[\W_]", "", text)


def wordy(text, seconds):
    """Enough different words for the time to be real speech. In noise and music the light model writes a word or two at most."""
    ab = "\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3"
    marks = set(re.findall(rf"[{ab}\d]|[^\W\d_{ab}]+", text.lower()))
    return sum(1 if re.match(rf"[{ab}\d]", m) else 2 for m in marks) >= max(6, 2 * seconds)  # a word in letters counts as two syllables


def unloop(text):
    """Keep one round of words that go round and round, also when the last round is cut off."""
    at = [i for i, c in enumerate(text) if re.match(r"[^\W_]", c)]
    s = "".join(text[i].lower() for i in at)
    heads = [k for k, i in enumerate(at) if not i or text[i - 1].isspace()]  # a round starts with a word
    for k in heads:
        for k2 in heads:
            again = len(s) - k2  # letters after the first round
            if k2 > k and again >= max(6, (k2 - k) / 2) and s[k2:] == s[k:k + again]:
                return text[:at[k2]].strip()
    return re.sub(r"(.{6,}?)(\s*\1)+", r"\1", text)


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


def speech_parts(x):
    """Where the speech is, as (first, last) sample pairs of at most 9 seconds."""
    c = so.VadModelConfig()
    c.silero_vad.model = str(P.MODELS / "vad" / "silero_vad.onnx")
    c.silero_vad.min_silence_duration, c.silero_vad.max_speech_duration = .3, 10
    c.sample_rate = RATE
    vad, w = so.VoiceActivityDetector(c, buffer_size_in_seconds=600), c.silero_vad.window_size
    out, end = [], 0

    def drain():
        nonlocal end
        while not vad.empty():
            a, b = vad.front.start, vad.front.start + len(vad.front.samples)
            vad.pop()
            a, b = max(end, a - int(.3 * RATE)), min(len(x), b + int(.2 * RATE))  # first and last sounds are easily lost
            end = b
            out.extend((a, b) for a, b in pieces(x, a, b) if b - a >= RATE // 4)

    for i in range(0, len(x), w):
        block = x[i:i + w]
        vad.accept_waveform(block if len(block) == w else np.pad(block, (0, w - len(block))))
        drain()
    vad.flush()
    drain()
    return out


def listen(cut, t0, o, say):
    began = time.time()
    # one pass gives the samples for the models and, on the side, the loudness
    r = ff("-threads", THREADS, *cut, "-vn", "-f", "s16le", "-ar", RATE, "-ac", 1, "-", "-vn", "-af", "ebur128", "-f", "null", "-", check=False)
    raw, e = r.stdout, r.stderr.decode("utf-8", "replace")
    CLOCK("reading the sound", began)
    pcm = np.frombuffer(raw[:len(raw) // 2 * 2], np.int16)
    if len(pcm) < RATE // 2 or np.abs(pcm[::7].astype(np.int32)).max() < 30:
        say("\n== SOUND ==\nno sound in this part")
        return None
    x = pcm.astype(np.float32) / 32768
    began = time.time()
    ears = Ears(o)
    CLOCK("loading models", began)
    began = time.time()
    lufs, lra = re.findall(r"I:\s+(-?[\d.]+) LUFS", e), re.findall(r"LRA:\s+([\d.]+) LU", e)
    say(f"\n== SOUND ==\nloudness {lufs[-1] if lufs else '?'} LUFS, range {lra[-1] if lra else '?'} LU")
    tags, before = [], None
    say("heard (guesses with probability, a line when it changes):")
    blocks = [x[i:i + 2 * RATE] for i in range(0, len(x), 2 * RATE) if len(x) - i >= RATE // 2]
    # the models run several parts side by side, one core each. That is faster than many cores on one part.
    with ThreadPoolExecutor(THREADS) as pool:
        for i, (part, found) in enumerate(zip(blocks, pool.map(ears.tags, blocks))):
            top = [t for t in found or [] if t.prob > .2][:3]
            tags.append(", ".join(t.name for t in top))
            if {t.name for t in top} != before:
                say(f"[{clock(t0 + 2 * i)}] {db(part):4.0f} dB  " + (", ".join(f"{t.name} {t.prob:.2f}" for t in top) or "-"))
            before = {t.name for t in top}
        jumps = loud_jumps(x, t0)
        say("sudden louder moments:", " ".join(f"{clock(t)}(+{r:.0f}dB)" for t, r in jumps) or "none")
        CLOCK("naming sounds", began)
        began = time.time()
        said, doubts, timed, invented = [], [], [], []
        say(f"\n== SPEECH == ({'accurate' if ears.turbo else 'light'} model)")

        def rough(ab):
            part = x[ab[0]:ab[1]]
            heard = ears.light(part)
            # Music without a voice makes speech models invent words. But loud music also hides a voice from the sound model.
            return heard if wordy(heard[0], len(part) / RATE) or ears.voice(part) else None

        parts = speech_parts(x)
        for (a, b), heard in zip(parts, pool.map(rough, parts)):
            if not heard:
                continue
            text, lang, words = heard
            if ears.turbo:
                light = text
                text, words, left = ears.exact(x[a:b], words, light)
                if left:
                    invented.append((t0 + a / RATE, left))
                    if not text:
                        continue
                short = len(re.sub(r"\W", "", text)) < .6 * len(re.sub(r"\W", "", light))  # it may have dropped a sentence
                if not ears.other and (short or numbers(light) != numbers(text)):
                    doubts.append((t0 + a / RATE, text, light))
            if not re.search(r"\w", text):
                continue
            said.append((t0 + a / RATE, t0 + b / RATE, text))
            timed.extend((t0 + a / RATE + t, q) for t, q in words)
            say(f"[{clock(said[-1][0])}-{clock(said[-1][1])}] {text}")
    if not said:
        say("no speech found")
    if ears.failed:
        say(f"NOTE: the sound model failed on {ears.failed} parts. Their sound names are missing, and speech was written down without checking for a voice.")
    if doubts:
        say("\n== CHECK THESE NUMBERS == the two models heard different numbers, or one wrote down much less. Compare with the picture before quoting.")
        for t, a, b in doubts:
            say(f"[{clock(t)}] {a}  |  other: {b}")
    if invented:
        say("\n== LEFT OUT == only the larger model wrote these words, and not again on a second try or not where the light model heard speech. Probably invented.")
        for t, w in invented:
            say(f"[{clock(t)}] {w[:160]}")
    CLOCK("writing down speech", began)
    return {"x": x, "tags": tags, "jumps": jumps, "words": timed, "said": said}


# ---------------------------------------------------------------- hook

def hook(t0, t1, cuts, names, heard, o, say):
    n = min(o.hook, t1 - t0, 30)
    rows = int(np.ceil(n * 2 - 1e-6))
    say(f"\n== HOOK == first {n:.1f} s, every half second")
    if names:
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
    CLOCK("starting", BEGAN)
    began = time.time()
    src = youtube(o.source, o, out) if remote else Path(o.source).resolve()
    if remote:
        CLOCK("downloading", began)
    dur, size, fps, sound, stream = probe(src)
    t0, t1 = seconds(o.start), min(seconds(o.end), dur) if o.end else dur
    if t1 - t0 < .5:
        sys.exit(f"the part must be at least half a second long and inside the video, which lasts {clock(dur)}")
    say = Report(out / "report.txt")
    say(f"== FILE ==\nlength {clock(dur)}, " + (f"{size[0]}x{size[1]}, {fps:g} fps, " if size else "no picture, ") +
        f"{src.stat().st_size / 1e6:.1f} MB. Looked at {clock(t0)} to {clock(t1)}.")
    cut = ["-ss", t0, "-t", t1 - t0, "-i", src]
    later = []  # the sound is worked on while the picture is read, and printed after it
    with ThreadPoolExecutor(1) as side:
        job = side.submit(listen, cut, t0, o, lambda *p: later.append(p)) if sound and THREADS > 1 else None
        cuts, names = look(src, cut, stream, t0, t1, o, out, say) if size and not o.audio else (None, [])
        heard = job.result() if job else listen(cut, t0, o, say) if sound else say("\n== SOUND ==\nthis file has no sound track")
    for line in later:
        say(*line)
    if o.hook:
        hook(t0, t1, cuts, names, heard, o, say)
    say(f"\n== TIME ==\n{time.time() - BEGAN:.0f} s for {t1 - t0:.0f} s of video, {CORES:g} of {os.cpu_count()} cores usable" +
        (", picture and sound side by side: " if job else ": ") + ", ".join(f"{k} {v:.1f}" for k, v in CLOCK.took.items()))
    say(f"\nWhen finished: python3 {shlex.quote(sys.argv[0])} --clean {shlex.quote(str(out))}")


if __name__ == "__main__":
    main()
