"""Record each narration line with the local voice models from the VideoGeneration
project, instead of macOS's `say`.

Two models do the work, both running on this Mac:
1. Qwen3-TTS VoiceDesign invents the narrator once, from a written description,
   and reads a short sample in that voice (vo/ming_ref.wav).
2. Ming-3.0-tts reads every line in a copy of that sample's voice, so the narrator
   sounds the same in every line.

It reuses that project's safeguards (engine/workers/tts_mlx.py): each sentence is
read separately; a sentence whose ending is still loud was probably cut off and is
read again; and a sentence whose voice fingerprint (CAM++, a small speaker model)
drifts from the rest is read again. `check` then has Whisper write down what each
clip says, to compare with the script.

Runs in that project's mlxaudio environment, with VG_WORKERS pointing at its workers:
  PY=~/VideoGenerationData/envs/mlxaudio/bin/python
  export VG_WORKERS=/path/to/VideoGeneration/engine/workers
  $PY make_voice_ming.py design          # make the narrator sample (once)
  $PY make_voice_ming.py read [keys]     # read all lines, or only these (comma-separated)
  $PY make_voice_ming.py check [keys]    # Whisper transcript vs. the script
Writes vo/ming_<key>.wav at 48 kHz; render.py uses them with VOICE=ming.
"""
import json, os, re, subprocess, sys, tempfile, wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORKERS = os.environ.get("VG_WORKERS")   # the VideoGeneration project's engine/workers folder
if not WORKERS or not os.path.isdir(WORKERS):
    sys.exit("Set VG_WORKERS to the VideoGeneration project's engine/workers folder.")
sys.path.insert(0, WORKERS)

DESIGN_MODEL = "mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-bf16"
CLONE_MODEL = "mlx-community/Ming-3.0-tts-0.5B-bf16"
WHISPER = "mlx-community/whisper-large-v3-turbo-asr-fp16"
DESCRIPTION = ("A friendly, clear young woman showing a colleague a new software tool. "
               "Warm, natural and conversational, medium pitch, steady relaxed pace, "
               "close microphone, neutral American accent.")
SAMPLE = ("Here's a quick look at a tool I made. Select any line of the reply, ask your question, "
          "and the answer shows up right where you were reading.")
HINT = "A demo of Interject, a mod for Claude Code. Claude writes a reply."
SENTENCE_PAUSE = 0.35
TEMPO = 0.9   # Ming reads about 240 words a minute; 0.9 slows it without changing pitch, as the video tool does
VO = os.path.join(HERE, "vo")
REF = os.path.join(VO, "ming_ref.wav")
REPORT = os.path.join(VO, "ming_report.json")
NARR = json.load(open(os.path.join(HERE, "narration.json")))


def done():
    sys.stdout.flush(); os._exit(0)   # skip Python's shutdown: avoids a GPU cleanup crash


def save48(path, audio, sr):
    """Write 16-bit mono at 48 kHz (what render.py expects) at TEMPO speed, using ffmpeg."""
    import tts_mlx
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as t:
        tmp = t.name
    tts_mlx.write_wav(tmp, audio, sr)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-af", f"atempo={TEMPO}", "-ar", "48000", "-ac", "1",
                    "-sample_fmt", "s16", path], check=True)
    os.remove(tmp)


def design(seed=11):
    import mlx.core as mx
    import tts_mlx
    from mlx_audio.tts.utils import load_model
    model = load_model(DESIGN_MODEL)
    mx.random.seed(seed)
    audio, sr = tts_mlx.to_numpy(model.generate_voice_design(text=SAMPLE, instruct=DESCRIPTION, language="English"))
    audio = tts_mlx.trim_silence(audio, sr)
    os.makedirs(VO, exist_ok=True)
    tts_mlx.write_wav(REF, audio, sr)
    json.dump({"description": DESCRIPTION, "text": SAMPLE, "model": DESIGN_MODEL, "seed": seed,
               "seconds": round(len(audio) / sr, 2)}, open(REF.replace(".wav", ".json"), "w"), indent=1)
    print(f"narrator sample: {len(audio) / sr:.1f} s -> {REF}")


def sentences_of(text):
    return [x for x in re.split(r"(?<=[.!?])\s+", text.strip()) if x.strip()]


def read(keys, base_seed=1, tries=3, clip_db=-40.0, match_drop=0.08, match_tries=3):
    import mlx.core as mx
    import tts_mlx, voiceprint
    from mlx_audio.tts.utils import load_model
    from mlx_audio.utils import load_audio
    model = load_model(CLONE_MODEL)
    sr = int(getattr(model, "sample_rate", 24000))
    kwargs = dict(ref_audio=REF, ref_text=json.load(open(REF.replace(".wav", ".json")))["text"])
    # As in tts_mlx.read_script: convert the narrator sample once and send its fingerprint.
    vp = voiceprint.try_load(CLONE_MODEL)
    ref_raw = vp.raw(np.array(load_audio(REF, sample_rate=sr)), sr)
    ref_fp = ref_raw / np.linalg.norm(ref_raw)
    mx.random.seed(0)
    latent = model._encode_prompt_latent(load_audio(REF, sample_rate=sr)); mx.eval(latent)
    model._encode_prompt_latent = lambda _wave: latent
    kwargs["spk_emb"] = mx.array(ref_raw)

    def generate(text, seed):
        mx.random.seed(seed)
        extra = {"raw_text": True} if len(text.split()) <= 35 else {}
        return tts_mlx.to_numpy(model.generate(text=text, **kwargs, **extra))

    def score(a):
        if len(a) < voiceprint.MIN_SECONDS * sr:
            return None
        return round(float(vp.unit(a, sr) @ ref_fp), 3)

    allkeys = list(NARR)
    jobs = [(k, n, s) for k in keys for n, s in enumerate(sentences_of(NARR[k]))]
    picks = []
    for j, (k, n, text) in enumerate(jobs):
        best = None
        for t in range(tries):
            a, sr = generate(text, base_seed + 1000 * allkeys.index(k) + 37 * n + t)
            lvl = tts_mlx.end_level(a, sr)
            if best is None or lvl < best["end"]:
                best = {"audio": a, "end": lvl}
            if lvl <= clip_db:
                break
        best["match"] = score(best["audio"])
        print(f"{j + 1}/{len(jobs)} {k}.{n}: ending {best['end']:.0f} dB, match {best['match']}", flush=True)
        picks.append(best)

    old = json.load(open(REPORT)) if os.path.exists(REPORT) else {}
    typical, odd = voiceprint.outliers([p["match"] for p in picks], match_drop)
    if len(keys) < 8 and old.get("typical"):   # a few re-read lines: judge them against the full run
        typical = old["typical"]
        odd = [i for i, p in enumerate(picks) if p["match"] is not None and p["match"] < typical - match_drop]
    for i in odd:
        k, n, text = jobs[i]
        best = picks[i]
        for t in range(match_tries):
            a, sr = generate(text, base_seed + 1000 * allkeys.index(k) + 37 * n + 100 + t)
            lvl, m = tts_mlx.end_level(a, sr), score(a)
            if m is not None and lvl <= clip_db and m > (best["match"] or 0):
                best = {"audio": a, "end": lvl, "match": m}
            if best["match"] >= typical - match_drop / 2:
                break
        print(f"re-read {k}.{n}: match {picks[i]['match']} -> {best['match']}", flush=True)
        picks[i] = best

    report = old.get("lines", {})
    for k in keys:
        mine = [(n, p) for (kk, n, _), p in zip(jobs, picks) if kk == k]
        parts = []
        for n, p in mine:
            if parts:
                parts.append(np.zeros(int(SENTENCE_PAUSE * sr), np.float32))
            parts.append(tts_mlx.trim_silence(p["audio"], sr))
        audio = np.concatenate(parts)
        save48(os.path.join(VO, f"ming_{k}.wav"), audio, sr)
        report[k] = {"seconds": round(len(audio) / sr, 2), "match": [p["match"] for _, p in mine],
                     "ending_db": [round(p["end"], 1) for _, p in mine], "seed": base_seed}
    json.dump({"typical": typical if len(keys) >= 8 else old.get("typical", typical), "lines": report},
              open(REPORT, "w"), indent=1)
    print(f"typical voice match {typical:.2f}; wrote {len(keys)} lines")


def words(s):
    s = s.lower().replace("-", " ").replace("’", "'")
    return re.sub(r"[^a-z0-9' ]", " ", s).split()


def check(keys):
    from mlx_audio.stt import load
    model = load(WHISPER)
    bad = []
    targets = [("ref", SAMPLE, REF)] + [(k, NARR[k], os.path.join(VO, f"ming_{k}.wav")) for k in keys if k != "ref"]
    for k, text, path in targets:
        # The hint tells Whisper the topic: "Claude" and "clawed" sound the same, and without it
        # Whisper writes "a long clawed reply".
        heard = model.generate(path, language="en", initial_prompt=HINT).text.strip()
        ok = words(heard) == words(text)
        if not ok:
            bad.append(k)
        print(f"{'ok  ' if ok else 'DIFF'} {k}: {heard}" + ("" if ok else f"\n      script: {text}"), flush=True)
    print("differences:", ",".join(bad) if bad else "none")


if __name__ == "__main__":
    step = sys.argv[1]
    keys = sys.argv[2].split(",") if len(sys.argv) > 2 and sys.argv[2] else list(NARR)
    seed = int(os.environ.get("SEED", "1"))
    if step == "design":
        design(int(os.environ.get("SEED", "11")))
    elif step == "read":
        read(keys, base_seed=seed)
    elif step == "check":
        check(keys)
    done()
