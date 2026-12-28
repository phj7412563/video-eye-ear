#!/usr/bin/env python3
"""Runs watch.py on small made-up videos that have broken it before. Run prepare.py first.

test_edges.py                      test with the ffmpeg that watch.py would use
test_edges.py FFMPEG [FFMPEG ...]  test with each of these ffmpeg programs
"""
import os, re, subprocess, sys, tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "video-eye-ear" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import prepare

TONE = "sine=f=440:d={d}"
BLUE, RED, GREEN = (f"color=c={c}:s=360x640:r={{r}}:d={{d}}" for c in ("0x1f6feb", "0xcc3a3f", "0x2e8b3e"))
GREY, WHITE = "color=c=gray:s=360x640:r={r}:d={d}", "color=c=white:s=360x640:r={r}:d={d}"


def card(colour):
    return colour + ",drawbox=x=60:y=200:w=240:h=200:color=white:t=fill"


def over(colour, other, when):
    """Another colour on top while `when` is true."""
    return colour + f",drawbox=color={other.split('c=')[1].split(':')[0]}:t=fill:enable='{when}'"


# name: (pictures, frames a second, seconds, options, cuts expected, hook rows expected)
CASES = {
    "one colour, no cut": ([GREY], 30, 8, ["--hook"], 0, 16),
    "slow movement, no cut": (["gradients=s=360x640:r={r}:d={d}:speed=0.002:c0=gray:c1=white:x0=0:y0=0:x1=360:y1=640"], 30, 8, ["--hook"], 0, 16),
    "no cut and no sound": ([GREY], 30, 8, ["--hook", "silent"], 0, 16),
    "one cut": ([GREY, WHITE], 30, 4, ["--hook"], 1, 16),
    "shorter than a second": ([GREY], 30, .7, ["--hook"], 0, 2),
    "shorter than the hook": ([GREY, WHITE], 30, 1.5, ["--hook", "10"], 1, 6),
    "part with a single frame": ([GREY], 1, 8, ["--from", "3.2", "--to", "4.1", "--hook"], 0, 2),
    "part between two frames": ([GREY], 1, 8, ["--from", "3.2", "--to", "3.8", "--hook"], 0, 2),
    "last half second": ([GREY], 30, 8, ["--from", "7.5", "--hook"], 0, 1),
    "one frame kept": ([GREY, WHITE], 30, 4, ["--max", "1"], 1, 0),
    # colours just as bright as each other. The first is the change that was missed before 2026-12-28
    "blue to an equally bright red": ([BLUE, RED], 30, 3, ["--hook"], 1, 12),
    "a new colour behind a white card": ([card(BLUE), card(RED), card(GREEN)], 25, 2, ["--hook"], 2, 12),
    "a red flash of two frames": ([over(BLUE, RED, "between(n,45,46)")], 30, 3, ["--hook"], 0, 6),
    "lights that go blue, red, blue": ([over(BLUE, RED, "mod(floor(n/4),2)")], 30, 3, ["--hook"], 0, 6),
    "a slow fade from blue to red": ([BLUE + ",fade=out:st=1:d=1:color=0xcc3a3f"], 30, 3, ["--hook"], 0, 6),
}
# ffmpeg before 4.4 compares colours too, and like every version it takes the start of a flash it can see for a cut
SEEN_BY_OLD = ("a red flash of two frames", "lights that go blue, red, blue")
BREAK = """#!{python}
import os, sys
if any("showinfo@" in a for a in sys.argv):
    sys.stderr.write("Error: broken on purpose\\n"); sys.exit(1)
os.execv({real!r}, [{real!r}, *sys.argv[1:]])
"""


def make(ffmpeg, dest, pictures, fps, length, silent):
    cmd = [ffmpeg, "-v", "error", "-y"]
    for p in pictures:
        cmd += ["-f", "lavfi", "-i", p.format(r=fps, d=length)]
    n = len(pictures)
    join = "".join(f"[{i}:v]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]"
    if not silent:
        cmd += ["-f", "lavfi", "-i", TONE.format(d=length * n)]
    cmd += ["-filter_complex", join, "-map", "[v]", *([] if silent else ["-map", f"{n}:a"]), "-pix_fmt", "yuv420p", str(dest)]
    subprocess.run(cmd, check=True)


def run(ffmpeg, video, out, options):
    shim = out.parent / (out.name + "-bin")
    shim.mkdir()
    (shim / "ffmpeg").symlink_to(Path(ffmpeg).resolve())
    env = {**os.environ, "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}
    r = subprocess.run([sys.executable, str(SCRIPTS / "watch.py"), str(video), str(out), *options], capture_output=True, text=True, env=env)
    return r.returncode, r.stdout, r.stderr


def main():
    bad = 0
    for ffmpeg in sys.argv[1:] or [prepare.ffmpeg()]:
        version = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True).stdout.split()[2]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            broken = tmp / "broken-ffmpeg"
            broken.write_text(BREAK.format(python=sys.executable, real=str(Path(ffmpeg).resolve())))
            broken.chmod(0o755)
            for k, (name, (pictures, fps, length, options, cuts, rows)) in enumerate(CASES.items()):
                options = list(options)
                silent = "silent" in options
                if silent:
                    options.remove("silent")
                video = tmp / f"{k}.mp4"
                make(prepare.ffmpeg(), video, pictures, fps, length, silent)
                texts = []
                for way, program in (("one pass", ffmpeg), ("fallback", broken)):
                    code, text, err = run(program, video, tmp / f"{k}{way[0]}", options)
                    wrong = []
                    if code:
                        wrong.append(f"exit code {code}: {err[-400:]}")
                    old = tuple(map(int, re.findall(r"\d+", version)[:2])) < (4, 4) and name in SEEN_BY_OLD
                    if not old and not re.search(rf"^{cuts} cuts,", text, re.M):
                        wrong.append(f"expected {cuts} cuts")
                    if len(re.findall(r"^#\d+ +\d+:[\d.]+ \|", text, re.M)) != rows:
                        wrong.append(f"expected {rows} hook rows")
                    if "== TIME ==" not in text:
                        wrong.append("the report is not complete")
                    if ("NOTE: reading the picture in one pass failed" in text) != (way == "fallback"):
                        wrong.append("wrong way of reading, or no note about it")
                    pics = sorted(p.relative_to(tmp / f"{k}{way[0]}").as_posix() for p in (tmp / f"{k}{way[0]}").glob("*/*.jpg"))
                    texts.append((re.sub(r"\nNOTE: reading.*\n|\n== TIME ==[\s\S]*", "", text), pics))
                    bad += bool(wrong)
                    print("FAIL" if wrong else "ok  ", version, "|", name, "|", way, "|", "; ".join(wrong) or f"{len(pics)} pictures")
                if texts[0] != texts[1]:
                    bad += 1
                    print("FAIL", version, "|", name, "| the two ways give different reports")
    sys.exit(f"{bad} failed" if bad else 0)


if __name__ == "__main__":
    main()
