# How the demo video is made

These scripts turn a raw screen recording of Claude Code Desktop into the
narrated demo, `demo/interject-desktop-demo.mp4`, and the pictures in
`demo/stills/`.

## What each file does

- `narration.json`: the words of the voiceover, one short line per key.
- `make_voice.py`: records each line with the built-in macOS voice
  (Samantha) into `vo/`.
- `music.py`: makes the quiet background music from scratch (soft chords,
  a few high notes, and some echo), so there is nothing to license.
- `render.py`: builds the video. It decides which parts of the recording to
  keep and at what speed, where the camera looks, where the orange boxes
  go, and when each line is spoken. Everything it needs to know is in the
  `CHAPTERS` list at the top. When the video reaches a moment that a line
  describes while the previous line is still being spoken, it holds that
  frame until the voice is free, so words and pictures stay in step. It then
  mixes the voice with the music, turning the music down while someone
  speaks.
- `make_stills.py`: exports one picture per feature, in the same style. Each
  picture has a "You click" strip, cut from the real form at the moment of
  the click, with the clicked button boxed.
- `make_thread_images.py`: exports 16:9 pictures for a social media thread,
  cropped tight so the text reads on a phone.
- `make_thread_preview.py`: recounts the X thread posts in `demo/thread/thread.md`
  the way X counts them and rebuilds `demo/thread/preview.html`.
- `make_poster.py`: makes the still picture shown before the video plays.

## Running it

You need macOS, `ffmpeg`, and a Python with `numpy`, `scipy`,
`opencv-python` and `Pillow`.

The narration is read by local voice models on a Mac with Apple silicon:
Qwen3-TTS VoiceDesign invents the narrator once from a written description,
and Ming-3.0-tts reads every line in that voice. `make_voice_ming.py` drives
them through the workers and the `mlxaudio` environment of a separate video
tool (VideoGeneration). It reads each sentence separately, reads again any
sentence that ends too abruptly or sounds unlike the rest, and slows the
voice to 90% speed. `check` has the Whisper speech-to-text model write down
what each clip says, to compare with the script. Without that tool, `python make_voice.py` records the lines with
macOS's `say` voice instead; render with `VOICE=Samantha`. The raw recording is not
in the repository (it is 440 MB). Put it at
`demo/raw/screen-recording-2026-11-20.mov`, or point `RAW` at it.

```bash
cd demo/video
export VG_WORKERS=/path/to/VideoGeneration/engine/workers
PY=~/VideoGenerationData/envs/mlxaudio/bin/python
$PY make_voice_ming.py design      # once: make the narrator sample
$PY make_voice_ming.py read        # read every line (about 2 minutes)
$PY make_voice_ming.py check       # compare what was said with the script
python render.py draft draft.mp4
python render.py full ../interject-desktop-demo.mp4
python make_stills.py ../raw/screen-recording-2026-11-20.mov ../stills
```

For the 49-second teaser (for the first post of a thread), set `STORY=teaser`:

```bash
STORY=teaser python render.py full teaser.mp4
```

`draft` renders at 10 frames per second for a quick look. `full` renders at
30. `python render.py timing x.mp4` prints when each line is spoken and where
the video holds a frame, without rendering anything.

Times in `CHAPTERS` are seconds in the raw recording. Rows and boxes are
in the chat column of the recording, in its own pixels.

## Publishing new videos and pictures

The videos and pictures that these scripts make are not stored on the main
branch, because installing the mod downloads main. They live on the `media`
branch instead, and the README's pictures load from there. After you make new
ones, copy them to that branch and push it:

```
sh demo/video/publish_media.sh
git push origin media
```

The script makes one commit on `media` with every `.mp4`, `.png` and `.jpg`
in `demo/`, `demo/stills/` and `demo/thread/`. It does not change the branch
that you have checked out.
