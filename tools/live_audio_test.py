"""Live test of sound in and out, through the real speakers and microphone (only when the person at the computer
agrees: it speaks out loud for ~15 s). Unhindered's own voice says a Dutch and an English sentence through the
speakers while dictation (dictation.py, Whisper, offline) listens through the microphone, as it does in the app; the
words written are compared with the sentence. Then two spoken-word commands and a sentence that is none go through
the voice listener (voice.Listener with Vosk word commands) from the microphone: each command fires (said again once
when not heard, as a person would),
the sentence never fires. Run it in a quiet room, the volume up.

    .venv/bin/python tools/live_audio_test.py
"""
import glob
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unhindered import netguard  # noqa: E402
netguard.install()                  # (the same network lock as the app, before the speech models load)
import numpy as np  # noqa: E402
import sounddevice as sd  # noqa: E402

from unhindered import dictation, speech  # noqa: E402

TESTS = (("nl", "Ik ga morgen met de trein naar Amsterdam."), ("en", "The children are playing in the garden."))


def say(sentence, lang):
    """Unhindered's first voice for this language: the samples and their rate."""
    import sherpa_onnx
    d = speech.voices_dir() / speech.VOICES[lang][0]
    tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
        vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=glob.glob(str(d / "*.onnx"))[0], tokens=str(d / "tokens.txt"),
                                                   data_dir=str(speech.voices_dir() / "espeak-ng-data"),
                                                   noise_scale=0.0, noise_scale_w=0.0),   # (the same sound each run:
        num_threads=2)))                                        # with the voice's variation some takes sound odd)
    a = tts.generate(sentence, sid=0, speed=1.0)
    return np.asarray(a.samples, np.float32), a.sample_rate


def words(text):
    return [w.strip(".,!?").lower() for w in text.split()]


def commands_heard():
    """Word commands through the real microphone: [(phrase said, events heard, takes said)]."""
    import tempfile
    from pathlib import Path
    from unhindered import voice, wordcommands
    if wordcommands.unavailable():
        return None
    folder = Path(tempfile.mkdtemp())
    c = voice.Commands(folder)
    c.set_words("open het toetsenbord", "open het toetsenbord", "nl")
    c.set_words("stop listening", "stop listening", "en")
    listener = voice.Listener(commands=voice.Commands(folder))
    mic = voice.open_microphone(None, 1600, listener.feed)
    time.sleep(1.5)                             # (the listener learns the room's quiet first)
    out = []
    try:
        for lang, phrase in (("nl", "open het toetsenbord"), ("en", "stop listening"),
                             ("nl", "het weer is mooi vandaag")):
            listener.events()                   # (anything before: not this phrase's)
            samples, rate = say(phrase, lang)
            samples = np.interp(np.arange(0, len(samples), rate / 16000), np.arange(len(samples)),
                                samples).astype(np.float32)
            rate = 16000                        # (as the checks give it; played at the voice's 22 kHz through a
            #                                     laptop speaker, "open het toetsenbord" was missed 2 runs in 3)
            command = not phrase.startswith("het weer")
            for take in (1, 2) if command else (1, 2):
                sd.play(samples, rate)
                sd.wait()
                got, end = [], time.monotonic() + 3.0   # (the listener decides after the sound, once it is quiet)
                while not got and time.monotonic() < end:
                    time.sleep(0.2)
                    got = listener.events()
                if got and command:
                    break
            out.append((phrase, got, take))
    finally:
        mic.stop()
        mic.close()
    return out


def main():
    if not dictation.installed() or not speech.installed():
        sys.exit("needs the dictation model and the voices in models/ (./install-dev.sh)")
    model = "small" if "small" in dictation.installed() else dictation.installed()[0]
    results = []
    for lang, sentence in TESTS:
        samples, rate = say(sentence, lang)
        dic = dictation.Dictation(model=model, language=lang)
        dic.toggle()                            # listening through the real microphone
        time.sleep(0.5)
        player = threading.Thread(target=lambda: (sd.play(samples, rate), sd.wait()))
        player.start()
        player.join()
        time.sleep(0.8)
        dic.toggle()
        end = time.time() + 60
        while dic.working and time.time() < end:
            time.sleep(0.05)
        text = dic.done() or ""
        right = sum(w in words(text) for w in words(sentence))
        results.append((lang, sentence, text, right, len(words(sentence)), dic.error))
    heard = commands_heard()
    failed = 0
    for lang, sentence, text, right, n, err in results:
        ok = err is None and right >= 0.7 * n
        failed += not ok
        print("%s  %s: %d of %d words  said %r  heard %r%s" % ("ok  " if ok else "FAIL", lang, right, n, sentence, text,
                                                              "  (%s)" % err if err else ""))
    total = len(results)
    for phrase, events, takes in heard or []:
        want = [] if phrase.startswith("het weer") else ["Say:%s" % phrase]
        ok = events == want
        failed += not ok
        total += 1
        print("%s  word command %r: heard %s (%d take%s)" % ("ok  " if ok else "FAIL", phrase, events, takes,
                                                              "s" if takes > 1 else ""))
    print("%d of %d passed" % (total - failed, total))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
