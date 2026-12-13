"""Conservative recovery for a *chosen* endpoint, never choose words or a pause."""
from difflib import SequenceMatcher
from functools import lru_cache
import math
import subprocess


def letters(text):
    return "".join(c.lower() for c in text if c.isalnum())


@lru_cache(maxsize=1)
def converter():
    from opencc import OpenCC
    return OpenCC("t2s")


def syllables(text):
    # Punctuation is discarded only for comparison, not in the subtitles.
    from pypinyin import lazy_pinyin
    return lazy_pinyin(converter().convert(letters(text)), errors=lambda s: list(s))


def possible_reading(character, heard):
    """Secondary support only. Never substitute the syllable next to a cut."""
    from pypinyin import pinyin, Style
    readings=pinyin(character, style=Style.NORMAL, heteronym=True,errors='ignore')
    return bool(readings and heard in readings[0])


def quiet_cut(samples, rate, left, right):
    """An ASR gap is not proof of a silence. Require sustained low energy."""
    import numpy as np
    if not (0 < left < right < len(samples)/rate) or right-left < .09:
        return None
    window = int(rate*.01)
    n = len(samples)//window
    if n < 12:
        return None
    rms = np.sqrt(np.mean(samples[:window*n].astype("float64").reshape(n,window)**2, axis=1))
    if not np.isfinite(rms).all():
        return None
    reference = float(np.percentile(rms, 92))
    if reference < .001:
        return None
    limit = min(.006, reference*.055)
    a, b = round(left*rate/window), round(right*rate/window)
    if min(max(rms[max(0,a-50):a+1]), max(rms[b-1:b+51])) < 4*limit:
        return None
    # Stay away from a plosive on either side and leave space for a fade.
    choices = [(i, float(max(rms[i-4:i+3]))) for i in range(a+4, b-2)]
    usable = [(i, v) for i, v in choices if v < limit]
    if not usable:
        return None
    i, peak = min(usable, key=lambda pair: abs(pair[0]-(a+b)/2))
    return {"seconds": round(i*window/rate, 5), "quiet_db": round(20*math.log10(max(peak,1e-8)),1),
            "gap": [float(left), float(right)]}


def align(original, final, words, samples, rate=16000):
    """The prefix must be exact in the actor's own transcript, rare in ASR, and quiet."""
    target, full = letters(final), letters(original)
    if not target or target == full or not full.startswith(target):
        return {"reason":"not_an_exact_prefix"}
    head, tail = syllables(target), syllables(full[len(target):])
    # Compare across the boundary. A single matching word or homophone is insufficient.
    if len(head)<3 or len(tail)<2:
        return {"reason":"too_little_context"}
    before, after = head[-6:], tail[:5]
    words = [w for w in words if letters(w[0])]
    heard, indices = [], {}
    for j, word in enumerate(words):
        heard.extend(syllables(word[0]))
        indices[len(heard)] = j
    def agreement(x, y):
        return SequenceMatcher(None, x, y, autojunk=False).ratio()
    positions = []
    for i in range(len(before), len(heard)-len(after)+1):
        l = agreement(before,heard[i-len(before):i])
        r = agreement(after,heard[i:i+len(after)])
        if heard[i-1]!=before[-1] or heard[i:i+2]!=after[:2]:
            continue
        alternate = heard[i-2]!=before[-2]
        if alternate and not (len(head)==len(target) and i==len(head) and r==1 and l>=.82
                              and before[-1]!=before[-2] and possible_reading(target[-2],heard[i-2])):
            continue
        if min(l,r)>=.72 and (l+r)/2>=.87:
            positions.append((i,round(l,3),round(r,3),alternate))
    # Repeated phrases or a word spanning the cut are unsafe, even if one is quieter.
    if len(positions)!=1:
        return {"reason":"ambiguous_or_weak_anchor","matches":len(positions)}
    i, l, r, alternate = positions[0]
    # A dropped repeated syllable may still match two neighbours (e.g. "等等等").
    if i!=len(head) and (before[-1]==before[-2] or after[0]==after[1]):
        return {"reason":"uncertain_repeated_boundary"}
    if i not in indices or abs(i-len(head))>max(1,len(head)*.12) or agreement(head,heard[:i]) < .72:
        return {"reason":"inside_word_or_shifted"}
    j = indices[i]
    if min(float(words[j][3]),float(words[j+1][3]))<.30:
        return {"reason":"low_word_confidence"}
    proof = quiet_cut(samples,rate,words[j][2],words[j+1][1])
    if not proof:
        return {"reason":"no_quiet_boundary"}
    return {**proof,"method":"phonetic-context+waveform","left":l,"right":r,
            "asr_neighbours":[words[j][0],words[j+1][0]],"alternate_reading":alternate}


def realign(original, final, wav, model, ff):
    import numpy as np
    samples = np.frombuffer(subprocess.check_output([ff,"-v","error","-i",str(wav),"-ac","1",
                           "-ar","16000","-f","f32le","-"]),dtype="<f4")
    segments,_ = model.transcribe(samples,language="zh",word_timestamps=True,beam_size=5)
    words = [(w.word,w.start,w.end,w.probability) for seg in segments for w in seg.words]
    return align(original,final,words,samples)
