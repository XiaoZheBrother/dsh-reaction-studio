"""Review the actual mixed rehearsal before final rendering; originals are read-only."""
import argparse
import base64
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request

import imageio_ffmpeg


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")


def letters(text):
    return "".join(c for c in text if c.isalnum())


@contextmanager
def server(config, log):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    args = [config["server"], "-m", config["model"], "--mmproj", config["projector"],
            "-ngl", "99", "-c", "8192", "-np", "1", "--host", "127.0.0.1", "--port", str(port)]
    proc = subprocess.Popen(args, stdout=log, stderr=log)
    try:
        for _ in range(120):
            if proc.poll() is not None:
                raise RuntimeError("Audio review server startup failed")
            try:
                with urllib.request.urlopen(url + "/health", timeout=1):
                    break
            except OSError:
                time.sleep(1)
        else:
            raise TimeoutError("Audio review server startup timed out")
        yield url
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait()


def audition(url, ff, film, event, persona):
    at, duration = event["output_at"], event["duration"]
    start = max(0, at - 1.5)
    def media(t, args):
        return subprocess.check_output([ff, "-v", "error", "-ss", str(t), "-i", str(film), *args])
    parts = []
    for t in [start, at + duration * .33, at + duration * .66, at + duration - .1]:
        jpg = media(t, ["-frames:v", "1", "-vf", "scale=768:-2", "-f", "image2pipe", "-c:v", "mjpeg", "-"])
        if jpg:
            parts.append({"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+base64.b64encode(jpg).decode()}})
    sound = media(start, ["-t", str(at-start+duration), "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", "-"])
    parts.append({"type":"input_audio","input_audio":{"format":"wav","data":base64.b64encode(sound).decode()}})
    parts.append({"type":"text","text":"这是你的陪看试读。按时间排列的是影片画面，音轨里有影片原声和你自己的试读，附文是你自己的口播记录，没有观众留言。结合实际声音、画面和自己的感受，决定让观众听到什么。整句保留和在自己选的位置收口都可以。只输出你决定让观众听到的逐字原文，从第一个字写到最后一个字，不加说明。原话："+event["text"]})
    body = {"messages":[{"role":"system","content":persona},{"role":"user","content":parts}],
            "temperature":.35,"seed":17,"max_tokens":550,"chat_template_kwargs":{"enable_thinking":False}}
    req = urllib.request.Request(url+"/v1/chat/completions",data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=180) as res:
        first = json.load(res)["choices"][0]["message"]["content"].strip()
    if letters(first) and letters(event["text"]).startswith(letters(first)):
        return {"final": first}
    # Select an endpoint in one choice. Generating a whole transcript under a
    # prefix grammar would repeatedly favor the next word over ending the turn.
    text = event["text"]
    options = [i+1 for i,c in enumerate(text) if c in "，。！？；、——：…」』’”" and
               (i+1==len(text) or text[i+1] not in "，。！？；、——：…」』’”")]
    options = sorted(set(options + [len(text)]))
    choices = {f"{i:03}":text[:end] for i,end in enumerate(options)}
    menu = "\n".join(key+"  "+value[-14:]+("（整句）" if value==text else "") for key,value in choices.items())
    other = "自由"
    body["messages"].extend([{"role":"assistant","content":first},
        {"role":"user","content":"请把刚才的回听落实为播放决定。选择停在哪里最符合你的本意，整句保留同样有效。下面显示每个位置前面的原话；也可以选自由并指定自己的位置。只填选项。\n"+menu+"\n自由  自选其他位置"}])
    body["grammar"] = "root ::= " + " | ".join(json.dumps(k,ensure_ascii=False) for k in [*choices,other])
    req = urllib.request.Request(url+"/v1/chat/completions",data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=180) as res:
        final=json.load(res)["choices"][0]["message"]["content"].strip()
    if final == other:
        body["messages"].extend([{"role":"assistant","content":other},{"role":"user","content":"只写你所选收口位置之前最后几个连续原字，供定位。"}])
        body.pop("grammar")
        req=urllib.request.Request(url+"/v1/chat/completions",data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=180) as res:
            quote=json.load(res)["choices"][0]["message"]["content"].strip()
        final=text[:text.index(quote)+len(quote)] if quote and text.count(quote)==1 else quote
    else:
        final=choices[final]
    return {"final":final,"initial":first}


def endpoint(event, wanted, wav, model, ff):
    """Prefer measured subtitle boundaries; otherwise require a unique ASR anchor."""
    import numpy as np
    prefix = ""
    for cap in event["captions"]:
        prefix += letters(cap["text"])
        if prefix == wanted:
            return cap["end"]
    samples = np.frombuffer(subprocess.check_output([ff,"-v","error","-i",str(wav),"-ac","1","-ar","16000","-f","f32le","-"]),dtype=np.float32)
    segments,_ = model.transcribe(samples, language="zh",word_timestamps=True)
    words = [w for seg in segments for w in seg.words]
    transcript = "".join(letters(w.word) for w in words)
    anchor = wanted[-5:]
    if len(anchor)<3 or transcript.count(anchor)!=1 or letters(event["text"]).count(anchor)!=1:
        # A homophone just before the boundary can spoil the left anchor.
        # Require a unique match spanning the splice in both transcripts.
        remaining=letters(event["text"])[len(wanted):]
        left=wanted[-2:]
        joined=left+remaining[:3]
        if len(joined)<5 or transcript.count(joined)!=1 or letters(event["text"]).count(joined)!=1:
            return None
        pos=transcript.index(joined)+len(left)
    else:
        pos=transcript.index(anchor)+len(anchor)
    count = 0
    for i,w in enumerate(words):
        count += len(letters(w.word))
        if count == pos:
            gap = max(0,words[i+1].start-w.end) if i+1<len(words) else 0
            return min(event["duration"], w.end+min(.18,gap/2))
    return None


def review(config, source, film, output, persona):
    from faster_whisper import WhisperModel
    ff=imageio_ffmpeg.get_ffmpeg_exe()
    model=WhisperModel(config["alignment_model"], device="cpu", compute_type="int8", cpu_threads=4)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        dst=Path(temp)/"reviewed"
        shutil.copytree(source,dst)
        state=read(dst/"viewing-state.json")
        edits=[]
        shifts=[]
        with (dst/"audition.log").open("wb") as log, server(config,log) as url:
            for e in state["events"]:
                if not e.get("audio"):
                    continue
                result=audition(url,ff,film,e,persona)
                orig=e["text"]; wanted=letters(result["final"]); full=letters(orig)
                row=dict(id=e["id"],source=e["cursor"],original=orig,decision=result,applied="keep",before=e["duration"])
                edits.append(row)
                if wanted==full:
                    continue
                if not wanted or not full.startswith(wanted):
                    row["warning"]="non-prefix decision; original retained"
                    continue
                wav=dst/Path(e["audio"]).name
                end=endpoint(e,wanted,wav,model,ff)
                if not end or not 0<end<e["duration"]:
                    row["warning"]="unverified audio boundary; original retained"
                    continue
                cut=len(wanted); captions=[]; used=0
                for cap in e["captions"]:
                    if used>=cut: break
                    text=cap["text"]; size=len(letters(text))
                    if used+size>=cut:
                        i=next(i for i in range(1,len(text)+1) if len(letters(text[:i]))==cut-used)
                        while i<len(text) and text[i] in "”’」』！？?!":
                            i+=1
                        text=text[:i]
                        if not text.endswith(("！","？","!","?")):
                            text+="。"
                    captions.append(dict(start=cap["start"],end=min(end,cap["end"]),text=text))
                    used+=size
                trimmed=wav.with_suffix(".trim.wav")
                subprocess.run([ff,"-v","error","-i",str(wav),"-t",str(end),"-af",f"afade=t=out:st={max(0,end-.025)}:d=0.025",str(trimmed)],check=True)
                trimmed.replace(wav)
                if e.get("delivery")=="pause":
                    for pause in state["pauses"]:
                        if pause["source"]==e["cursor"]:
                            delta=e["duration"]-end
                            pause["duration"]-=delta
                            shifts.append((e["output_at"],delta))
                            break
                e.update(text="".join(c["text"] for c in captions),captions=captions,duration=end)
                row.update(applied="stop",after=end)
        by_id={e["id"]:e for e in state["events"]}
        for rows,field in [(state["events"],"output_at"),(state["performances"],"wall"),(state["playbacks"],"wall")]:
            for row in rows:
                row[field]-=sum(delta for at,delta in shifts if row[field]>at)
        for row in state["playbacks"]:
            row["text"]=by_id[row["id"]]["text"]
        save(dst/"viewing-state.json",state)
        decisions=read(dst/"decisions.json"); decisions["events"]=state["events"];save(dst/"decisions.json",decisions)
        metrics=read(dst/"clock-metrics.json")
        metrics.update({key:state[key] for key in ("playbacks","performances","pauses")})
        save(dst/"clock-metrics.json",metrics)
        save(dst/"audition-decisions.json",edits)
        dst.rename(output)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("config","source","film","output","persona"):
        parser.add_argument("--"+key,type=Path,required=True)
    parser.add_argument("--prefix",default="")
    args=parser.parse_args()
    review(read(args.config),args.source,args.film,args.output,args.persona.read_text(encoding="utf-8-sig")+"\n"+args.prefix)
