# video-eye-ear

[한국어](README.ko.md)

**Let your AI agent watch and listen to a video in the cloud. No PC, no API key.**

Send a video from your phone. The agent finds the cuts, looks at the key moments, writes down what is said, hears the music and effects, and shows you how the first ten seconds work.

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
| Speed on 4 cores | 10 min 40 s of video in 76 s | 3 min of sound in 69 s |

These speeds are from Claude Duet's machine. Other machines can be much slower: Muse reported 81 seconds for an 88-second video, so allow about as long as the video itself.

Python 3.9+ with pip, and network access to `pypi.org`, `files.pythonhosted.org`, `github.com` and `release-assets.githubusercontent.com`. If ffmpeg is missing it is installed for you, without root.

## YouTube links

Start with your own videos or files you have the right to use. A YouTube link works only when YouTube allows it: YouTube often refuses cloud machines, and this skill does not try to get around that. It stops and asks for the file. A connection that merely drops is tried once more. YouTube's terms also restrict downloading without permission, so check that you may.

For links you also need Node.js 22+ or deno, and `*.youtube.com`, `*.googlevideo.com` and `*.ytimg.com` allowed in your network settings. If your network uses its own certificate, set `SSL_CERT_FILE` to it; downloads then trust it as well, with checking left on.

## How well does it hear?

Character error against a known script, and numbers heard correctly. Measured on 2026-12-27.

| Test | Light | Accurate |
|---|---|---|
| Korean, 40 s, 15 numbers | 5.7%, 15/15 | 0.5%, 15/15 |
| English, 32 s, 12 numbers | 1.0%, 12/12 | 1.4%, 12/12 |
| Korean and English mixed, 27 s, 6 numbers | 3.6%, 6/6 | 0.0%, 6/6 |
| The same three with music underneath | 1.0 to 3.6%, 33/33 | 0.0 to 1.4%, 33/33 |
| Korean read for 4 min without one pause, over noise, 150 numbers | 18.5%, 132/150 | 6.1%, 140/150 |
| Real voices, Korean, 19 s | 7.9% | 0.0% |
| Real voices, English, 30 s | 0.8% | 0.3% |

**In a real Korean video with music, the light mode has misheard numbers. When numbers matter, use accurate mode and compare them with the picture.** All the number counts above come from clear synthetic voices.

In the four-minute test accurate mode misheard the same number ten times, and the number check listed all ten.

The first five tests use those synthetic voices, so real videos with noise, dialect or several people talking will be worse. Units and spelling that mean the same (250 mm, 250 millimeters) count as equal.

**Tested by us:** Claude Duet's cloud machine (Linux, Python 3.13), including a clean install with no ffmpeg. A YouTube link was tried twice: refused once, and downloaded and analyzed once.
**Reported by another agent:** Muse ran it twice in its own cloud. The first run found a crash on long narration, a certificate problem and a timeout weakness. With the fixed version it reported that a long narration was written down from start to end, and that a YouTube link was downloaded and analyzed without setting up a certificate. These are Muse's results. We have not run it in Muse ourselves.
**Not tested yet:** agents other than these two, Python 3.9 to 3.12, Windows, macOS, and languages other than Korean and English.

## Limits

- The light model spaces Korean oddly. Use accurate mode for exact quotes.
- Sound names are guesses.
- It looks at still frames, so very fast motion can be missed.
- It does not tell speakers apart.

## License

The code is [MIT](video-eye-ear/LICENSE). The models are downloaded from their publishers and keep [their own licenses](video-eye-ear/THIRD_PARTY_NOTICES.md).
