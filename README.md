# video-eye-ear

[한국어](README.ko.md)

**Let your AI agent watch and listen to a video in the cloud. No PC, no API key.**

Send a video from your phone. The agent finds the cuts, looks at the key moments, writes down what is said, hears the music and effects, and shows you how the first ten seconds work.

<p align="center">
  <img src="docs/hook-demo-en.gif" width="560" alt="A demo short about coffee plays while a table fills in, one line for every half second: the words spoken, the loudness, the sounds and the cuts. First word at 0.1 s, 2.8 words per second, 2 cuts in the first 3 s.">
</p>

## What it does

- **Speech without a key.** Korean, English and both mixed in one video. Nothing is sent to a speech service.
- **Sound, not only words.** Music, effects, silence, loudness, and the moments where the sound jumps.
- **Hook table.** Every half second of the opening: the picture, the word, the cut and the sound on one line.
- **Number check.** In accurate mode two speech models are compared, and every number they disagree on is listed.
- **Few tokens.** Up to 20 numbered moments fit in one picture, and at most 40 frames are kept.
- **Cleans up.** One command deletes the frames and any downloaded video. Your own file is never touched.

```
== HOOK == first 10.0 s, every half second
summary: first word at 1.1 s, 1.7 words per second, cuts in the first 3 s: 1, in 10 s: 2
#4  0:01.5 | 해외 엔지니어의 | -24dB
#5  0:02.0 | 말을 | CUT, -24dB, Speech
#11 0:05.0 | found 47 | -23dB
#13 0:06.0 | clashes | CUT, -28dB, Speech, Music
```

## Install from a phone or the web

1. Download [video-eye-ear.zip](video-eye-ear.zip) (open it, then tap the download button).
2. **Claude:** open [your skills list](https://claude.ai/customize/skills/yours), tap **Add**, then **Upload plugin**, and choose the zip. In Claude Duet you can also attach the zip to a chat and ask to save it as a skill.
   **Another agent with a Linux shell:** attach the zip and say "Unzip this and follow SKILL.md."
3. Attach a video and ask, for example: "Analyze the hook of this video."

The first run takes about a minute to set up. In an agent whose machine is replaced between chats, that repeats.

## What it needs

| | Light (default) | Accurate |
|---|---|---|
| Download | about 190 MB of models, plus Python packages | 560 MB more |
| Disk | about 550 MB in all | about 1.6 GB in all |

Python 3.9+ with pip, and network access to `pypi.org`, `files.pythonhosted.org`, `github.com` and `release-assets.githubusercontent.com`. If ffmpeg is missing it is installed for you, without root.

## How long it takes

An 88-second video with speech, cuts, frames, sound and the hook table, measured on Claude Duet's machine with fewer cores allowed each time:

| Cores it may use | 720p (the size taken from YouTube) | 1080p |
|---|---|---|
| 4 | 7 s | 10 s |
| 2 | 10 s | 16 s |
| 1 | 18 s | 29 s |

A 1080p video of 10 min 40 s took 59 s on 4 cores and 172 s on 1 core. Accurate mode took 32 s on 4 cores and 95 s on 1 core for the 88-second video in 720p. A part where it seems to invent words is heard a second time, about 3 s more each on 4 cores. In our recordings that was about 1 part in 45. Setting up (about a minute, once per machine) and downloading come on top.

Comparing colours (new on 2026-12-28) adds up to half a second to these times. Each cut found by colour alone takes about 0.15 s more on 4 cores and 0.3 s on 1 core, because its picture is fetched separately.

Every report ends with a `== TIME ==` line: how many cores the machine allowed and how long each step took. If it is slow for you, that line shows why.

## How well does it find cuts?

It used to compare only brightness, so a change from blue to an equally bright red was missed. Since 2026-12-28 it also compares colours with the brightness taken out. A change counts when it happens at once and stays, so coloured flashes, blinking lights, fades and moving graphics are not counted.

We drew 348 short clips that were not used to choose the limits, half of them heavily compressed. Of their 236 cuts, 72 were found before and all 236 now. Moments wrongly counted as cuts stayed at 100, all from the brightness check: very fast camera movement, white flashes and light that changes at once. In 11 other videos, among them a film trailer, street footage and finished shorts, the cuts are the same as before.

## YouTube links

Start with your own videos or files you have the right to use. A YouTube link works only when YouTube allows it: YouTube often refuses cloud machines, and this skill does not try to get around that. It stops and asks for the file. A connection that merely drops is tried once more. YouTube's terms also restrict downloading without permission, so check that you may.

For links you also need Node.js 22+ or deno, and `*.youtube.com`, `*.googlevideo.com` and `*.ytimg.com` allowed in your network settings. If your network uses its own certificate, set `SSL_CERT_FILE` to it; downloads then trust it as well, with checking left on.

## How well does it hear?

Character error against a known script, and numbers heard correctly. Measured on 2026-12-27 with two sets of recordings of the same script; the range covers both.

| Test | Light | Accurate |
|---|---|---|
| Korean, 40 s, 15 numbers | 5.2 to 5.7%, 15/15 | 0.5 to 1.0%, 15/15 |
| English, 32 s, 12 numbers | 1.0 to 2.4%, 11 to 12/12 | 0.0 to 1.4%, 12/12 |
| Korean and English mixed, 27 s, 6 numbers | 2.4 to 3.6%, 6/6 | 0.0%, 6/6 |
| The same three with music underneath | 0.3 to 3.6%, 31 to 33/33 | 0.0 to 1.4%, 33/33 |
| Korean read for 4 min without one pause, over noise, 150 numbers | 15.6 to 18.5%, 132 to 137/150 | 3.3 to 6.1%, 140 to 148/150 |
| Real voices, Korean, 19 s | 7.9% | 0.0% |
| Real voices, English, 30 s | 0.8% | 0.3% |
| Real voices, Korean, 289 recordings of read sentences, 113 numbers (2026-12-28) | 6.1 to 6.4%, 93/113 | 3.7 to 4.0%, 109/113 |
| Real voices, Korean, 140 recordings with fairly loud music, 121 numbers (2026-12-28) | 8.3 to 10.2%, 88/121 | 6.1 to 8.1%, 119/121 |

**In a real Korean video with music, the light mode has misheard numbers. When numbers matter, use accurate mode and compare them with the picture.** The number counts in the first five rows come from clear synthetic voices.

**Invented words.** The larger speech model sometimes repeats the end of a sentence or writes a goodbye that nobody said. Since 2026-12-28 accurate mode checks its text against the light model: a suspicious part is heard again, repeats are taken out, and words written where no speech was heard are listed apart under `== LEFT OUT ==`. Of 587 recordings, 15 got better, one got worse by a single letter, one changed without getting better, and the rest stayed the same. Sentences that people really say ("See you in the next video", or the same sentence three times) came through in 85 of 99 synthetic recordings, against 67 before. Real words can still be lost next to invented ones.

**Speech under loud music.** A part is written down only when a voice is noticed, because speech models invent words in music. Loud music used to hide the voice, and whole sentences were skipped. Now a part also counts as speech when the light model hears enough different words for its length. In the 140 recordings with music, missing letters in accurate mode went from 5.6 to 7.6% down to 1.7 to 2.0%. In accurate mode 33 of 703 recordings got better and none got worse, and 423 new pieces of music and noise without speech gave no new invented words. When the music is as loud as the voice, or louder, 15 to 31% of the letters are still missing.

In the first four-minute test accurate mode misheard the same number ten times, and the number check listed all ten.

The first five tests use those synthetic voices, so real videos with noise, dialect or several people talking will be worse. Units and spelling that mean the same (250 mm, 250 millimeters) count as equal.

**Tested by us:** Claude Duet's cloud machine (Linux, Python 3.13), including a clean install with no ffmpeg, and ffmpeg 4.2, 6.1, 7.0 and 9.0 (4.4 and 5.0 only with the version of 2026-12-27). YouTube links were tried three times: refused once, and downloaded and analyzed twice.
**Reported by another agent:** Muse ran it in its own cloud, version by version. Its runs found a crash on long narration, a certificate problem, a timeout weakness and a stop on videos without cuts, all fixed since. With the version of 2026-12-27 it reported that an 88-second video without cuts was analyzed to the end in 20.2 seconds, where an earlier version took 81.2 seconds (download and setup not counted), and that the transcript quality was the same as before. An earlier version also downloaded and analyzed a YouTube link there without setting up a certificate. Muse used its own ffmpeg 9.1, not the 9.0 that this skill installs; 9.0 was tested by us. These are Muse's results. We have not run it in Muse ourselves.
**Not tested yet:** agents other than these two, Python 3.9 to 3.12, Windows, macOS, and languages other than Korean and English (only one short synthetic clip each in Spanish and German).

`tests/test_edges.py` runs the videos that broke it before: no cuts, one cut, under a second, shorter than the hook, parts with almost no frames, and changes between equally bright colours. `tests/test_words.py` checks the handling of invented words, truly repeated words and speech under loud music.

## Limits

- The light model spaces Korean oddly. Use accurate mode for exact quotes.
- Sound names are guesses.
- Parts where no voice is noticed are skipped. Single short answers ("Yes.") and speech under music as loud as the voice can still be missed, in both modes.
- Very fast camera movement, a white flash or a light switched on can be counted as a cut. With ffmpeg older than 4.4 coloured flashes can be, too.
- It looks at still frames, so very fast motion can be missed.
- It does not tell speakers apart.

## License

The code is [MIT](video-eye-ear/LICENSE). The models are downloaded from their publishers and keep [their own licenses](video-eye-ear/THIRD_PARTY_NOTICES.md).
