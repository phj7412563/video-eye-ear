#!/usr/bin/env python3
"""Checks how accurate mode treats words that the larger model invents or that people really say twice.

No model is loaded: made-up answers stand in for both speech models. Run prepare.py first.
"""
import argparse, subprocess, sys, tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "video-eye-ear" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import watch
import numpy as np

watch.np = np
BYE = "다음 영상에서 만나요."
# name: (light model, larger model, larger model on the second try or None if it must not be asked, text, left out)
CASES = {
    "nothing to fix": ("배관은 삼만 미터 입니다.", "배관은 3만 미터입니다.", None, "배관은 3만 미터입니다.", ""),
    "invented line in silence": (".", BYE, None, "", BYE),
    "invented line in music": ("그.", BYE, None, "", BYE),
    "the same line, really said": ("다음영상에서 만나 요.", BYE, None, BYE, ""),
    "short answer": (".", "네.", None, "네.", ""),
    "ending repeated and cut off": ("충돌이 38건으로 줄었습니다.", "충돌이 38건으로 줄었습니다. 충돌이 38건으로 줄었습니다. 충돌이 38", "충돌이 38건으로 줄었습니다.",
                                    "충돌이 38건으로 줄었습니다.", ""),
    "still repeated on the second try": ("원인은 습도입니다.", "원인은 습도입니다. 원인은 습도입니다. 원인은", "원인은 습도입니다. 원인은 습도입니다. 원인은", "원인은 습도입니다.", ""),
    "sentence added": ("정책을 바꿔야 합니다.", "정책을 바꿔야 합니다. 그것은 기차와 자동차를 모두 쓸 수 있습니다.", "정책을 바꿔야 합니다.", "정책을 바꿔야 합니다.",
                       "정책을 바꿔야 합니다. 그것은 기차와 자동차를 모두 쓸 수 있습니다."),
    "really said three times": ("절대 안됩 니다 절대 안 됩니다. 절대 안됩니다.", "절대 안 됩니다. 절대 안 됩니다. 절대 안 됩니다.", None, "절대 안 됩니다. 절대 안 됩니다. 절대 안 됩니다.", ""),
    "really said three times, English": ("Never give up never give up never give up.", "Never give up. Never give up. Never give up.", None, "Never give up. Never give up. Never give up.", ""),
    "English names heard as sounds": ("회의는 룸으로 하고 자료는 구좌브에.", "회의는 Zoom으로 하고 자료는 Google Drive에 올려둘게요.", "회의는 Zoom으로 하고 자료는 Google Drive에 올려둘게요.",
                                      "회의는 Zoom으로 하고 자료는 Google Drive에 올려둘게요.", ""),
}
ALONE = {  # text: one round of it
    "그렇게 했습니다. 이렇게 했습니다. 저렇게 했습니다.": "그렇게 했습니다. 이렇게 했습니다. 저렇게 했습니다.",
    "첫 문장이 있습니다. 둘째 문장입니다. 둘째 문장입니다. 둘째 문장": "첫 문장이 있습니다. 둘째 문장입니다.",
    "은 은 은 은 은 은 은 은 은": "은", "3.15 3.15": "3.15 3.15", "네": "네", "": "",
}


def report():
    """The whole way from a sound file to the report, with stand-ins for the models."""
    class Ears:
        turbo, other, failed = True, False, 0

        def __init__(self, o):
            self.n = -1

        def tags(self, x):
            return []

        def voice(self, x):
            return True

        def light(self, x):
            return "배관은 3만 미터입니다.", "ko", [(.1, "배관은")]

        def exact(self, x, words, light):
            self.n += 1
            return [("배관은 3만 미터입니다.", [(.1, "배관은")], ""), ("", [], BYE)][self.n]

    watch.Ears, watch.FFMPEG = Ears, watch.P.ffmpeg()
    watch.speech_parts = lambda x: [(0, watch.RATE), (watch.RATE, 2 * watch.RATE)]
    lines = []
    with tempfile.TemporaryDirectory() as d:
        f = str(Path(d) / "tone.wav")
        subprocess.run([watch.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=2", f], check=True)
        heard = watch.listen(["-i", f], 0, argparse.Namespace(), lambda *p: lines.append(" ".join(map(str, p))))
    text = "\n".join(lines)
    speech, _, left = text.partition("== LEFT OUT ==")
    return len(heard["said"]) == 1 and "3만" in speech and BYE not in speech and BYE in left and "CHECK THESE" not in text


def main():
    bad = 0
    for name, (light, first, second, text, left) in CASES.items():
        ears, asked = object.__new__(watch.Ears), []
        ears.other, ears.langs = False, []

        def answer(x, silence=0):
            asked.append(silence)
            return second if silence else first

        ears.run_turbo = answer
        got, words, out = ears.exact(np.zeros(3 * watch.RATE, np.float32), [], light)
        ok = (got, out) == (text, left) and (len(asked) == 2) == (second is not None) and " ".join(w for _, w in words) == got
        bad += not ok
        print("ok  " if ok else "FAIL", name, "" if ok else f"got {got!r}, left out {out!r}, asked {len(asked)} times")
    for text, once in ALONE.items():
        ok = watch.unloop(text) == once
        bad += not ok
        print("ok  " if ok else "FAIL", repr(text), "" if ok else f"got {watch.unloop(text)!r}")
    ok = report()
    bad += not ok
    print("ok  " if ok else "FAIL", "left-out words are listed apart in the report")
    print("all passed" if not bad else f"{bad} failed")
    return bad > 0


if __name__ == "__main__":
    sys.exit(main())
