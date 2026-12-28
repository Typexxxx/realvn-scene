# Qwen3-TTS behind shell/qwen.js. Run: python qwen_server.py <model folder>. Reads one JSON per line from stdin
# ({id, text, speaker, how, out}), writes the wav, answers {id, ok, seconds} on stdout. Ends when stdin closes.
import json
import os
import sys
import time
import wave

os.environ["HF_HUB_OFFLINE"] = "1"  # the model is on disk; nothing is fetched
# Only the answers go to stdout; whatever the libraries print goes to stderr.
answers = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
os.dup2(2, 1)
sys.stdout = sys.stderr
sys.stdin.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "py"))


def answer(**what):
    answers.write(json.dumps(what) + "\n")
    answers.flush()


def main(folder):
    import numpy as np
    from faster_qwen3_tts import FasterQwen3TTS

    model = FasterQwen3TTS.from_pretrained(folder, local_files_only=True)

    def speak(text, speaker, how):
        sounds, rate = model.generate_custom_voice(text=text, language="English", speaker=speaker, instruct=how)
        first = sounds[0]
        samples = np.asarray(first.cpu() if hasattr(first, "cpu") else first).squeeze()
        return (np.clip(samples, -1, 1) * 32767).astype("<i2"), rate

    speak("Ready.", "serena", "")  # the first line is slow: it is spent here
    answer(ready=True)
    for line in sys.stdin:
        try:
            job = json.loads(line)
        except ValueError:
            continue
        try:
            began = time.time()
            samples, rate = speak(job["text"], job["speaker"], job.get("how", ""))
            with wave.open(job["out"] + ".tmp", "wb") as sound:
                sound.setnchannels(1)
                sound.setsampwidth(2)
                sound.setframerate(rate)
                sound.writeframes(samples.tobytes())
            os.replace(job["out"] + ".tmp", job["out"])
            answer(id=job["id"], ok=True, seconds=round(time.time() - began, 2))
        except Exception as error:  # one bad line must not end the voice
            print(f"line failed: {type(error).__name__}: {error}")
            answer(id=job.get("id"), ok=False)


if __name__ == "__main__":
    main(sys.argv[1])
