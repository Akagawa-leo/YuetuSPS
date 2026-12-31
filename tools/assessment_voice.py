"""Offline Mandarin narration for Yuetu. Reuse one model for a whole report."""
import argparse
from functools import lru_cache
from pathlib import Path
import re
import wave

import numpy as np
import onnxruntime as ort


ROOT = Path(__file__).resolve().parents[1] / "LocalData" / "AssessmentVoice"
MODEL = ROOT / "kokoro-int8-multi-lang-v1_1"
RATE = 22050
MODEL_RATE = 24000
# Kokoro v1.1 zh speaker IDs. Keep the speaker fixed throughout a report.
VOICES = {"warm": 21, "steady": 47}
DIGITS = "零一二三四五六七八九"


def integer(n):
    if n < 10:
        return DIGITS[n]
    for base, unit in ((100000000, "亿"), (10000, "万"), (1000, "千"), (100, "百"), (10, "十")):
        if n < base:
            continue
        high, low = divmod(n, base)
        leading = "" if base == 10 and high == 1 else integer(high)
        if not low:
            return leading + unit
        # In 110 the final ten is 一十, whereas 10 alone is 十.
        tail = ("一" if 10 <= low < 20 else "") + integer(low)
        return leading + unit + ("零" if low < base // 10 else "") + tail


def spoken_numbers(text):
    def convert(match):
        whole, _, decimals = match.group().partition(".")
        if len(whole) > 12:
            raise ValueError("unsupported number")
        return integer(int(whole)) + ("点" + "".join(DIGITS[int(c)] for c in decimals) if decimals else "")
    text = re.sub(r"[0-9]{4}(?=年)", lambda m: "".join(DIGITS[int(c)] for c in m.group()), text)
    return re.sub(r"[0-9]+(?:\.[0-9]+)?", convert, text)


def sentences(text, *, phrase_spaces=False):
    """Keep signs, decimal values and the accompanying units together."""
    text = text.translate(str.maketrans(",;:?!", "，；：？！"))
    for i, sentence in enumerate(re.split(r"[。！？；\n]+|\.(?![0-9])", text)):
        sentence = re.sub(r"\s+", " " if phrase_spaces else "", sentence).strip("， ")
        if not sentence:
            continue
        if sentence.startswith("建议"):
            speed, pause = 1.08, .18
        elif "需要人工复核" in sentence or "不能据此" in sentence or "不判定" in sentence:
            speed, pause = 1.01, .39
        elif re.search(r"[0-9]", sentence):
            # Put a brief beat before the signed value, never between its digits.
            sentence = re.sub(r"差值是(?=[正负]?[0-9])", "差值是，", sentence)
            speed, pause = 1.07, .34
        elif i == 0:
            speed, pause = 1.06, .32
        else:
            speed, pause = 1.10, .25
        yield spoken_numbers(sentence) + "。", speed, pause


class Mandarin:
    def __init__(self, folder):
        self.tokens = {}
        for line in (folder / "tokens.txt").read_text(encoding="utf-8").splitlines():
            token, index = line.rsplit(" ", 1)
            self.tokens[token] = int(index)
        self.lexicon = {}
        for line in (folder / "lexicon-zh.txt").read_text(encoding="utf-8").splitlines():
            word, *phones = line.split()
            self.lexicon[word] = phones
        self.lexicon.update({"，": [","], "。": ["."], "、": [","], "：": [":"], " ": [" "]})
        # Contextual readings absent from the model's general-purpose lexicon.
        self.lexicon.update({
            "一处": ["ㄧ", "2", "ㄔ", "ㄨ", "4"],
            "重跑": ["ㄔ", "中", "2", "ㄆ", "ㄠ", "3"],
            "容差": ["ㄖ", "中", "2", "ㄔ", "ㄚ", "1"],
            "不可比": ["ㄅ", "ㄨ", "4", "ㄎ", "ㄜ", "2", "ㄅ", "ㄧ", "3"],
        })
        self.longest = max(map(len, self.lexicon))

    def encode(self, text):
        # Match phrases such as 长度, 增长 and 差值 before individual characters.
        ids = []
        while text:
            for n in range(min(self.longest, len(text)), 0, -1):
                phones = self.lexicon.get(text[:n])
                if phones is not None:
                    ids.extend(self.tokens[p] for p in phones)
                    text = text[n:]
                    break
            else:
                # Let the caller read the entire script with Windows instead of skipping a word.
                raise ValueError("unsupported speech character")
        if not 1 <= len(ids) <= 510:
            raise ValueError("speech phrase out of range")
        return ids


def narration_parts(text, encoder, voice, *, phrase_spaces=False):
    # Render each complete sentence in one pass. Inter-sentence breaths are
    # added only after processing the audio and cannot be shortened by it.
    lines = list(sentences(text, phrase_spaces=phrase_spaces))
    parts = []
    for i, (line, speed, pause) in enumerate(lines):
        if voice == "warm":
            speed = min(speed + .02, 1.08)
            # trim() leaves another 105 ms around each join.
            pause = max(pause, .33) if i + 1 < len(lines) else .16
        parts.append((encoder.encode(line), speed, pause))
    return parts


def smooth_pauses(samples, ids, durations, tokens):
    """Bridge gaps inside a phrase. Leave punctuation and both ends intact."""
    # The model predicts a frame count per token, including start and end tokens.
    # A pause often starts on the preceding vowel, before the punctuation token.
    durations = durations.reshape(-1)
    if len(durations) != len(ids) + 2 or durations.sum() <= 0:
        return samples
    starts = np.cumsum(durations)[:len(ids)] * (len(samples) / durations.sum())
    punctuation = starts[np.isin(ids, [tokens["."], tokens[","], tokens[":"]])]
    window = MODEL_RATE // 200  # 5 ms
    frames = samples[:len(samples) // window * window].reshape(-1, window)
    quiet = np.mean(frames ** 2, axis=1) < .0045 ** 2
    gaps = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
    fade = np.linspace(0, 1, window, dtype=np.float32)

    margin = round(.08 * MODEL_RATE)
    pieces = []
    cursor = 0
    for first, last in gaps:
        if first == 0 or last == len(quiet) or (last - first) * 5 <= 50:
            continue
        begin, end = first * window, last * window
        if np.any((punctuation >= begin - margin) & (punctuation <= end + margin)):
            continue
        # Leave the consonant release intact. Crossfade only inside the quiet span.
        cut = round(.82 * (end - begin - .032 * MODEL_RATE))
        left = (begin + end - cut - window) // 2
        right = left + cut
        pieces.append(samples[cursor:left])
        pieces.append(samples[left:left+window] * (1 - fade) + samples[right:right+window] * fade)
        cursor = right + window
    return np.concatenate([*pieces, samples[cursor:]]) if pieces else samples


def voice_style(styles, voice, length):
    style = styles[VOICES[voice], length-1:length]
    if voice == "warm":
        # Keep the warm speaker's timbre. Blend only the rhythm / pitch
        # conditioning with a more connected reading of the same length.
        style = style.copy()
        steady = styles[VOICES["steady"], length-1:length]
        style[:, 128:] = .08 * style[:, 128:] + .92 * steady[:, 128:]
    return style


def trim(samples):
    # Remove the model's variable outer silence, keeping breaths and internal pauses.
    if not np.isfinite(samples).all():
        raise ValueError("invalid speech")
    active = np.flatnonzero(np.abs(samples) > .004)
    if not active.size:
        raise ValueError("empty speech")
    samples = samples[max(0, active[0] - 960):active[-1] + 1560].copy()
    fade = np.linspace(0, 1, min(240, len(samples) // 2), dtype=np.float32)
    samples[:len(fade)] *= fade
    samples[-len(fade):] *= fade[::-1]
    return samples


@lru_cache(maxsize=1)
def _engine():
    encoder = Mandarin(MODEL)
    styles = np.memmap(MODEL / "voices.bin", dtype="<f4", mode="r", shape=(103, 510, 256))
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(str(MODEL / "model.int8.onnx"), options,
                                   providers=["CPUExecutionProvider"])
    return encoder, styles, session


def synthesize(text, voice, *, phrase_spaces=False):
    """Return mono signed 16-bit PCM at RATE, including natural sentence pauses."""
    encoder, styles, session = _engine()
    parts = narration_parts(text, encoder, voice, phrase_spaces=phrase_spaces)
    if not parts:
        raise ValueError("empty narration")
    audio = [np.zeros(1920, np.float32)]
    for ids, speed, pause in parts:
        data = {"tokens": np.array([[0, *ids, 0]], dtype=np.int64),
                "style": voice_style(styles, voice, len(ids)),
                "speed": np.array([speed], np.float32)}
        outputs = session.run(None if voice == "warm" else ["audio"], data)
        samples = outputs[0].reshape(-1)
        if voice == "warm" and len(outputs) > 1:
            samples = smooth_pauses(samples, ids, outputs[1], encoder.tokens)
        audio.extend([trim(samples), np.zeros(round(pause * MODEL_RATE), np.float32)])
    # Both Unity and the browser derive mouth poses from the final 22.05 kHz PCM.
    samples = np.concatenate(audio)
    positions = np.arange(0, len(samples), MODEL_RATE / RATE)
    samples = np.interp(positions, np.arange(len(samples)), samples)
    gain = min(.89 / np.max(np.abs(samples)), .095 / np.sqrt(np.mean(samples ** 2)))
    return np.rint(samples * gain * 32767).astype("<i2").tobytes()


def render(text, voice, output):
    pcm = synthesize(text, voice)
    with wave.open(str(output), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", ""))
        wav.writeframes(pcm)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--voice", choices=VOICES, default="warm")
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("output must differ from input")
    render(args.input.read_text(encoding="utf-8-sig").strip(), args.voice, args.output)
