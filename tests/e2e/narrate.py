"""The voice and the finished videos. Uses its own environment, so the app's packages stay as they are.

Once, in reports/e2e/voice_tools (ignored by Git): a virtual environment "venv" with
    pip install kokoro-onnx soundfile imageio-ffmpeg
and the files kokoro-v1.0.onnx and voices-v1.0.bin from the releases of github.com/thewh1teagle/kokoro-onnx

Then, from the project folder:
    reports/e2e/voice_tools/venv/Scripts/python tests/e2e/narrate.py voice     speaks script.py
    $env:RUN_E2E = "voice"; .venv/Scripts/python -m pytest tests/e2e           records in time with it
    reports/e2e/voice_tools/venv/Scripts/python tests/e2e/narrate.py videos    joins picture, voice, subtitles

The recording leaves in reports/e2e/recorded/<video>/: the pictures, and times.json with the moment
of every picture and every spoken line, in seconds from the start.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import soundfile
from script import SCRIPT, spoken

OUTPUT = Path(__file__).resolve().parents[2] / "reports" / "e2e"
TOOLS, VOICE, RECORDED, VIDEOS = (OUTPUT / name for name in ("voice_tools", "voice", "recorded", "narrated"))
SPEAKER, SPEED, RATE = "am_liam", 1.0, 24000
FRAMES_PER_SECOND = 30
STYLE = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Alignment, MarginL, MarginR, MarginV, BorderStyle, Outline, Shadow, Encoding
Style: Line,Segoe UI,40,&H00FFFFFF,&H00000000,&H00000000,0,5,120,120,0,1,0,0,1

[Events]
Format: Layer, Start, End, Style, MarginL, MarginR, MarginV, Text
"""


def make_voice() -> None:
    from kokoro_onnx import Kokoro

    kokoro = Kokoro(str(TOOLS / "kokoro-v1.0.onnx"), str(TOOLS / "voices-v1.0.bin"))
    lengths = {}
    for video, lines in SCRIPT.items():
        lengths[video] = {}
        for name, line in lines.items():
            text = spoken(line)
            version = hashlib.sha256(f"{SPEAKER} {SPEED} {text}".encode()).hexdigest()[:8]
            file = VOICE / video / f"{name}_{version}.wav"
            if not file.exists():
                file.parent.mkdir(parents=True, exist_ok=True)
                sound, rate = kokoro.create(text, voice=SPEAKER, speed=SPEED, lang="en-us")
                assert rate == RATE
                soundfile.write(file, sound, rate)
            lengths[video][name] = {"file": file.relative_to(OUTPUT).as_posix(), "seconds": soundfile.info(file).duration}
        print(video, f"{sum(line['seconds'] for line in lengths[video].values()):.0f} s of voice")
    (VOICE / "lengths.json").write_text(json.dumps(lengths, indent=1), encoding="utf-8")


def _clock(seconds: float, comma: bool) -> str:
    ms = round(seconds * 1000)
    hours, minutes, rest = ms // 3_600_000, ms // 60_000 % 60, ms % 60_000
    if comma:  # .srt
        return f"{hours:02}:{minutes:02}:{rest // 1000:02},{rest % 1000:03}"
    return f"{hours}:{minutes:02}:{rest // 1000:02}.{rest % 1000 // 10:02}"


def make_video(folder: Path) -> None:
    video = folder.name
    times = json.loads((folder / "times.json").read_text(encoding="utf-8"))
    lengths = json.loads((VOICE / "lengths.json").read_text(encoding="utf-8"))[video]
    assert [line["name"] for line in times["lines"]] == list(SCRIPT[video]), "Every line once, in order"

    sound = np.zeros(int((times["end"] + 0.5) * RATE), dtype=np.float32)
    srt, ass = [], [STYLE]
    for number, line in enumerate(times["lines"], 1):
        voice, _ = soundfile.read(OUTPUT / lengths[line["name"]]["file"], dtype="float32")
        start, text = line["start"], SCRIPT[video][line["name"]]
        end = start + len(voice) / RATE
        sound[int(start * RATE):][:len(voice)] += voice
        srt.append(f"{number}\n{_clock(start, True)} --> {_clock(end, True)}\n{text}\n")
        ass.append(f"Dialogue: 0,{_clock(start, False)},{_clock(end + 0.2, False)},Line,0,0,0,{{\\pos(960,1026)}}{text}\n")
    soundfile.write(folder / "voice.wav", sound, RATE)
    (folder / "lines.ass").write_text("".join(ass), encoding="utf-8")
    VIDEOS.mkdir(exist_ok=True)
    (VIDEOS / f"{video}.srt").write_text("\n".join(srt), encoding="utf-8")

    pictures = times["pictures"]
    moments = [0.0, *(p["at"] for p in pictures[1:]), times["end"]]
    joined = "".join(
        f"file '{p['file']}'\nduration {max(after - at, 0.001):.4f}\n"
        for p, at, after in zip(pictures, moments, moments[1:], strict=False)
    )
    (folder / "pictures.txt").write_text(f"{joined}file '{pictures[-1]['file']}'\n", encoding="utf-8")
    subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "concat", "-i", "pictures.txt",
         "-i", "voice.wav", "-vf",
         f"fps={FRAMES_PER_SECOND},scale=1920:972:force_original_aspect_ratio=decrease:flags=lanczos,"
         "pad=1920:972:(ow-iw)/2:(oh-ih)/2:color=0x26364d,pad=1920:1080:0:0:color=0x0f1a29,"
         "ass=lines.ass,format=yuv420p",
         "-af", "loudnorm=I=-16:TP=-1.5", "-ar", "48000", "-c:v", "libx264", "-crf", "20", "-preset", "medium",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-t", f"{times['end']:.3f}",
         str(VIDEOS / f"{video}.mp4")],
        cwd=folder, check=True,
    )
    print(video, f"{times['end']:.0f} s, {len(pictures)} pictures")


if __name__ == "__main__":
    if sys.argv[1:] == ["voice"]:
        make_voice()
    elif sys.argv[1:] == ["videos"]:
        for made in sorted(RECORDED.iterdir()):
            make_video(made)
    else:
        raise SystemExit(__doc__)
