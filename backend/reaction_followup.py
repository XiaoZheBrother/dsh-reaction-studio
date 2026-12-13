"""Repair one unresolved listening decision in a new take. Never edits a reviewed film."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import wave
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from reaction_alignment import letters
from reaction_job_control import exclusive_job, write_json


REVIEW_VERSION = 4


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def identity(payload):
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def child(root, *parts):
    path = root.joinpath(*parts)
    if not path.resolve().is_relative_to(root.resolve()) or path.resolve()!=path.absolute():
        raise ValueError("Use plain project files")
    return path


def audio(root, e):
    name = Path(e["audio"]).name
    if not re.fullmatch(r"[\w-]+\.(wav|mp3)",name) or e["audio"] not in (name,"/audio/"+name):
        raise ValueError("Invalid local audio")
    return child(root,name)


def line(job, event_id):
    if type(event_id) is not int or event_id<0:
        raise ValueError("Choose an existing event")
    base=child(job,"reviewed")
    rows=read(child(base,"audition-decisions.json"))
    events=read(child(base,"viewing-state.json"))["events"]
    rows=[r for r in rows if r["id"]==event_id and r.get("warning")]
    events=[e for e in events if e["id"]==event_id and e.get("audio")]
    if len(rows)!=1 or len(events)!=1:
        raise ValueError("No unique unresolved event")
    e, row=events[0], rows[0]
    wav=audio(base,e)
    if e["text"]!=row["original"]:
        raise ValueError("Decision and performance no longer match")
    return e,row,wav,identity([REVIEW_VERSION,e,row,sha(wav)])


def prefix(row):
    final=row["decision"]["final"].strip()
    if not letters(final) or not letters(row["original"]).startswith(letters(final)) or letters(final)==letters(row["original"]):
        raise ValueError("No approved shorter text. Keep original.")
    # Transcribe from the original; free-form model punctuation cannot add new speech.
    text=row["original"]
    stop=next(i for i in range(1,len(text)+1) if len(letters(text[:i]))==len(letters(final)))
    while stop<len(text) and text[stop] in "？！。!?”’」』":
        stop+=1
    take=text[:stop].rstrip("，、；：…")
    for left,right in (("“","”"),("‘","’"),("「","」"),("『","』")):
        if take.count(left)>take.count(right):
            take+=right
    return take if take.endswith(tuple("？！。!?")) else take+"。"


def candidates(job, event_id, source):
    items=[]
    for f in child(job,"followup","takes").glob("*/take.json"):
        if not re.fullmatch(r"[a-f0-9]{24}",f.parent.name):
            continue
        try:
            t=read(child(job,"followup","takes",f.parent.name,"take.json"))
            if (isinstance(t,dict) and t.get("version")==REVIEW_VERSION and t.get("id")==event_id
                    and t.get("source")==source and t.get("take")==f.parent.name):
                items.append({k:t.get(k) for k in ("take","operation","status","proof","duration","text")})
                receipt=child(job,"followup","takes",f.parent.name,"listened.json")
                if receipt.is_file():
                    items[-1]["listened"]=read(receipt)["decision"]
        except (KeyError, TypeError, OSError, ValueError):
            # Unrelated interrupted drafts are not receipts. Selected takes are checked independently.
            continue
    return sorted(items,key=lambda t:t["take"])


def source_snapshot(job):
    """Tie a revised cut to the entire reviewed timeline, including untouched audio."""
    base=child(job,"reviewed")
    paths=[child(base,k+".json") for k in ("audition-decisions","decisions","clock-metrics","viewing-state")]
    paths.extend(audio(base,e) for e in read(paths[-1])["events"] if e.get("audio"))
    return identity([(p.name,sha(p)) for p in paths])


def verified_replay(root,chosen):
    revision=chosen.get("revision")
    if not isinstance(revision,str) or not re.fullmatch("[a-f0-9]{24}",revision):
        return None
    try:
        folder=child(root,"replay-"+revision)
        audit=read(child(folder,"review-selection.json"))
        if (chosen.get("version")!=REVIEW_VERSION or chosen.get("replay")!=str(folder)
                or chosen.get("snapshot")!=source_snapshot(root.parent)
                or audit!={k:v for k,v in chosen.items() if k!="replay_meta"}):
            return None
        names=("decisions.json","clock-metrics.json","viewing-state.json")
        if chosen["replay_meta"]!={k:sha(child(folder,k)) for k in names}:
            return None
        decisions,metrics,state=(read(child(folder,k)) for k in names)
        stems={}
        for event in state["events"]:
            if event.get("audio"):
                path=audio(folder,event)
                if path.name in stems:
                    return None
                stems[path.name]=sha(path)
        fingerprint=identity([chosen["snapshot"],chosen["lines"],decisions,metrics,state,stems])[:24]
        return folder if fingerprint==revision else None
    except (OSError,KeyError,ValueError,TypeError,AttributeError):
        return None


def issues(job):
    p=child(job,"reviewed","audition-decisions.json")
    rows=read(p) if p.is_file() else []
    root=child(job,"followup")
    chosen=read(child(root,"selection.json")) if child(root,"selection.json").exists() else {}
    queue=[]
    revision=chosen.get("revision")
    replay=verified_replay(root,chosen)
    if replay:
        warnings=[str(r["id"]) for r in rows if r.get("warning")]
        if any(warnings.count(k)!=1 for k in chosen["lines"]):
            replay=None
    for row in rows:
        if not row.get("warning"):
            continue
        record={"id":row["id"],"original":row["original"],"wanted":row["decision"]["final"],
                "warning":row["warning"],"choice":None,"takes":[]}
        queue.append(record)
        try:
            e,r,wav,source=line(job,row["id"])
            record.update(source_seconds=e["cursor"],takes=candidates(job,e["id"],source))
            item=chosen.get("lines",{}).get(str(e["id"]),{})
            if item:
                if replay is None or item["source"]!=source:
                    raise ValueError("Expired replay")
                take=item["take"]
                expected=sha(wav)
                if take!="original":
                    folder,t=verify_take(job,e["id"],take)
                    if not checked_listen(folder,t)["agrees"]:
                        raise ValueError("Disagreed")
                    expected=t["sha256"]
                if sha(audio(replay,e))!=expected:
                    raise ValueError("Changed audio")
                record["choice"]=take
        except (ValueError,OSError,KeyError,TypeError,EOFError,wave.Error):
            record["warning"]="Source or revision unavailable. Keep original and inspect the receipt."
            replay=None
    if not replay:
        for record in queue:
            record["choice"]=None
    marker=child(root,"latest.json")
    job_state=read(marker) if marker.is_file() else None
    if job_state and job_state["status"] in ("queued","running") and not busy(job):
        job_state={**job_state,"status":"interrupted"}
    if job_state and isinstance(job_state.get("result"),dict) and "replay" in job_state["result"]:
        if not replay or job_state["result"].get("revision")!=revision:
            job_state={**job_state,"status":"superseded","result":None}
    return {"reviewed":len(rows),"unresolved":sum(not r["choice"] for r in queue),"lines":queue,
            "last_request":job_state,"revision":revision if replay else None,"replay":str(replay) if replay else None,"original_unchanged":True}


def busy(job):
    root=child(job,"followup")
    if not root.exists():
        return False
    marker=child(root,"latest.json")
    if marker.is_file():
        row=read(marker)
        if row.get("status")=="queued" and time.time()-row["created"]<40:return True
    try:
        with exclusive_job(child(root,".lock")):
            f=child(root,"latest.json")
            if not f.is_file():
                return False
            current=read(f)
            return current["status"]=="queued" and time.time()-current["created"]<40
    except RuntimeError:
        return True


def measured_wav(path):
    import array
    with wave.open(str(path),'rb') as f:
        if f.getsampwidth()!=2 or f.getnchannels()!=1 or f.getframerate()<8000:
            raise ValueError("Use mono PCM16 for a new performance")
        total=f.getnframes()
        if not 0<total<=f.getframerate()*3600:raise ValueError("Invalid audio length")
        samples=array.array('h',f.readframes(total))
        if len(samples)!=total or max(abs(x) for x in samples)<33:
            raise ValueError("Missing or silent performance")
        return total/f.getframerate()


def verify_take(job, event_id, take):
    if not isinstance(take,str) or not re.fullmatch(r"[0-9a-f]{24}",take):
        raise ValueError("Choose a valid take")
    folder=child(job,"followup","takes",take)
    t=read(child(folder,"take.json"))
    if t.get("version")!=REVIEW_VERSION or t["take"]!=take or t["status"]!="ready" or t["id"]!=event_id or t["source"]!=line(job,event_id)[3]:
        raise ValueError("Take no longer matches event")
    e,row,_,_=line(job,event_id)
    wav=child(folder,"voice.wav")
    if (sha(wav)!=t["sha256"] or t["text"]!=prefix(row)
            or not 0<t["duration"]<=e["duration"]
            or abs(measured_wav(wav)-t["duration"])>1/16000):
        raise ValueError("Take changed or mismatched")
    return folder,t


def preset_for(job,e,wav,settings):
    from reaction_voice import load_voice
    profile=load_voice(settings)
    allowed={str(p["id"]) for p in profile["presets"]}
    choice=e.get("voice_delivery") or {}
    pid=str(choice.get("preset_id")) if isinstance(choice,dict) else ""
    if pid in allowed:
        return pid
    match=set()
    digest=sha(wav)
    for f in child(job,"voice-cache").glob("*/result.json"):
        proof=read(child(job,"voice-cache",f.parent.name,"result.json"))
        if (proof.get("sha256")==digest and proof.get("voice_profile")==profile["id"]
                and str(proof.get("preset")) in allowed):
            match.add(str(proof["preset"]))
    if len(match)!=1:
        raise ValueError("Cannot confirm this actor's original voice preset")
    return match.pop()


def prepare(job, event_id, operation):
    import imageio_ffmpeg
    ff=imageio_ffmpeg.get_ffmpeg_exe()
    e,row,wav,source=line(job,event_id)
    text=prefix(row)
    if wav.suffix.lower()!=".wav":
        raise ValueError("Re-dub legacy compressed audio to PCM before cutting")
    cfg=read(child(job,"job.json"))
    voice=cfg.get("voice_studio") or {}
    takes=child(job,"followup","takes")
    takes.mkdir(parents=True,exist_ok=True)
    take=identity([REVIEW_VERSION,source,operation,text,voice if operation=="redub" else cfg["audition"]["alignment_model"]])[:24]
    dest=child(takes,take)
    if dest.exists():
        old=read(child(dest,"take.json"))
        if old.get("status")=="ready":
            verify_take(job,event_id,take)
        return old
    rec={"version":REVIEW_VERSION,"take":take,"source":source,"id":event_id,"text":text,"operation":operation}
    with tempfile.TemporaryDirectory(dir=takes) as tmp:
        folder=Path(tmp)/"item"
        folder.mkdir()
        out=folder/"voice.wav"
        if operation=="realign":
            from faster_whisper import WhisperModel
            from reaction_alignment import realign
            model=WhisperModel(cfg["audition"]["alignment_model"],device="cpu",compute_type="int8",
                               cpu_threads=4, local_files_only=True)
            result=realign(e["text"],text,wav,model,ff)
            rec["proof"]=result
            end=result.get("seconds")
            if end and .08<end<e["duration"]:
                subprocess.run([ff,"-v","error","-i",str(wav),"-t",str(end),"-af",
                                f"afade=t=out:st={end-.022}:d=0.022","-c:a","pcm_s16le",str(out)],check=True)
        elif operation=="redub":
            from reaction_voice import prepare_voice
            pid=preset_for(job,e,wav,voice)
            async def reuse(*_):
                return {"preset_id":pid,"intent":"沿用原句的演绎"}
            result=asyncio.run(prepare_voice(text,voice,child(job,"followup","voice-cache"),reuse,
                                 {"event":event_id,"source":source,"preset":pid}))
            if sha(Path(result["path"]))!=result["sha256"] or result["text"]!=text or str(result["preset"])!=pid:
                raise ValueError("Voice proof mismatch")
            rec["proof"]={"preset":pid,"profile":result["voice_profile"],"asr":result.get("asrSimilarity")}
            shutil.copyfile(result["path"],out)
        else:
            raise ValueError("Unknown operation")
        if out.exists():
            seconds=measured_wav(out)
            if not .08<seconds<=e["duration"]:
                rec.update(status="retained",reason="would_change_playback_intent")
            else:
                rec.update(status="ready",duration=seconds,sha256=sha(out))
        else:
            rec.update(status="retained",reason="no_verified_cut")
        write_json(folder/"take.json",rec)
        folder.rename(dest)
    return rec


def rehearsal(ff,job,cfg,e,wav,seconds,out):
    # Rebuild the excerpt from the original film. Never mix a second voice into a
    # rehearsal which already contains the old take, or read story after the job.
    state=read(child(job,"reviewed","viewing-state.json"))
    hits=[p for p in state["playbacks"] if p["id"]==e["id"]]
    if len(hits)!=1:
        raise ValueError("Missing playback time")
    at=float(hits[0]["source"])
    if not 0<=at<=float(cfg["seconds"]):
        raise ValueError("Outside already viewed timeline")
    lead=min(1.5,at)
    view=min(lead+seconds,float(cfg["seconds"])-at+lead)
    if e.get("delivery")=="pause":
        view=min(view,lead+1/30)
    source=Path(cfg["video"])
    start=float(cfg.get("start_seconds",0))+at-lead
    if view<=0 or start<0:
        raise ValueError("No viewable excerpt")
    gain=float(cfg.get("speech_gain",1.0))
    if not math.isfinite(gain) or not 0<gain<=8:
        raise ValueError("Invalid speech gain")
    total=lead+seconds
    sound_limit=lead if e.get("delivery")=="pause" else view
    graph=(f"[0:v]setpts=PTS-STARTPTS,scale=768:-2,tpad=stop_mode=clone:stop_duration={total}[v];"
           f"[0:a]asetpts=PTS-STARTPTS,aresample=48000,atrim=end={sound_limit},apad=whole_dur={total}[src];"
           f"[1:a]aresample=48000,volume={gain},adelay={round(lead*48000)}S:all=1[voice];"
           "[src][voice]amix=inputs=2:normalize=0,alimiter=limit=0.97:level=0:latency=1[a]")
    subprocess.run([ff,"-v","error","-ss",str(start),"-t",str(view),"-i",str(source),"-i",str(wav),
                    "-filter_complex",graph,"-map","[v]","-map","[a]","-t",str(total),"-c:v","libx264",
                    "-preset","veryfast","-pix_fmt","yuv420p","-crf","17","-c:a","aac","-b:a","192k",str(out)],
                   check=True)
    return {"output_at":lead,"duration":seconds,"source":at,"original_audio":True,
            "delivery":e["delivery"],"sources":["film_picture","film_sound","own_voice"],"viewer_message":False}


def listen(job,event_id,take):
    import imageio_ffmpeg
    from reaction_av_review import audition,server
    folder,t=verify_take(job,event_id,take)
    receipt=child(folder,"listened.json")
    if receipt.is_file():
        return checked_listen(folder,t)
    e,_,_,_=line(job,event_id)
    cfg=read(child(job,"job.json"))
    persona=Path(cfg["persona"]).read_text("utf-8-sig")
    if cfg.get("reaction_prefix"):
        persona+="\n"+cfg["reaction_prefix"]
    elif cfg.get("home"):
        pref_file=Path(cfg["home"])/"bili-duty"/"comment-prefill.json"
        if pref_file.is_file():
            pref=read(pref_file)
            if pref.get("enabled") is True:
                persona+="\n"+pref.get("prefix","")
    ff=imageio_ffmpeg.get_ffmpeg_exe()
    preview=child(folder,"listen.mp4")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        excerpt=Path(tmp)/"listen.mp4"
        context=rehearsal(ff,job,cfg,e,child(folder,"voice.wav"),t["duration"],excerpt)
        with child(folder,"listen.log").open("wb") as log, server(cfg["audition"],log) as url:
            result=audition(url,ff,excerpt,{**context,"text":t["text"]},persona)
        excerpt.replace(preview)
    record={"take":take,"performance":identity(t),"audio_sha256":t["sha256"],"preview":str(preview),"preview_sha256":sha(preview),
            "decision":result,"evidence":context,"agrees":letters(result["final"])==letters(t["text"])}
    write_json(receipt,record)
    return record


def checked_listen(folder,t):
    record=read(child(folder,"listened.json"))
    if (type(record.get("agrees")) is not bool or record.get("performance")!=identity(t) or record["take"]!=t["take"] or record["audio_sha256"]!=t["sha256"]
            or record["agrees"]!=(letters(record["decision"]["final"])==letters(t["text"]))
            or record["preview_sha256"]!=sha(child(folder,"listen.mp4"))):
        raise ValueError("Hearing evidence has changed")
    return record


def retime(state,changes):
    """All time shifts are relative to the original timeline, never an edited copy."""
    shifts=[]
    for e in state["events"]:
        t=changes.get(e["id"])
        if not t:
            continue
        playback,=[p for p in state["playbacks"] if p["id"]==e["id"]]
        delta=e["duration"]-t["duration"]
        if delta<0 or t["duration"]<=0 or not math.isfinite(delta):
            raise ValueError("Incompatible replacement length")
        if e["delivery"]=="pause":
            matches=[p for p in state["pauses"] if abs(p["source"]-playback["source"])<.001]
            if len(matches)!=1 or matches[0]["duration"]<=delta:
                raise ValueError("Ambiguous pause receipt")
            matches[0]["duration"]-=delta
            shifts.append((playback["wall"],delta))
        if "sha256" in t:
            e["audio_sha256"]=t["sha256"]
        e.update(text=t["text"],duration=t["duration"],captions=[
            {"text":t["text"],"start":0,"end":t["duration"]}])
        playback["text"]=t["text"]
    for group,field in (("events","output_at"),("playbacks","wall"),("performances","wall")):
        for row in state[group]:
            if field in row:
                row[field]-=sum(dt for start,dt in shifts if row[field]>start)
    for row in [*state["events"],*state.get("tool_receipts",[])]:
        tool=row.get("tool_result") or row.get("result") or {}
        if isinstance(tool,dict) and "output_start" in tool and "output_resume" in tool:
            for key in ("output_start","output_resume"):
                tool[key]-=sum(dt for start,dt in shifts if tool[key]>start)
    if "voice_until" in state:
        state["voice_until"]=max((e["output_at"]+e["duration"] for e in state["events"]
                                   if e.get("audio") and "output_at" in e),default=0)
    return state


def select(job,event_id,take):
    root=child(job,"followup")
    current=child(root,"selection.json")
    previous=read(current) if current.exists() else {}
    snapshot=source_snapshot(job)
    if previous and (previous.get("version")!=REVIEW_VERSION or previous.get("snapshot")!=snapshot):
        # Keep a byte-independent copy of the old decision. Its weak alignment is not approval.
        book=child(root,"archived-"+identity(previous)[:24]+".json")
        if not book.exists():
            write_json(book,previous)
        previous={}
    selected=previous.get("lines",{})
    selected[str(event_id)]={"take":take,"source":line(job,event_id)[3]}
    base=child(job,"reviewed")
    state=read(child(base,"viewing-state.json"))
    changes={}
    paths={}
    for key,chosen in selected.items():
        k=int(key)
        if line(job,k)[3]!=chosen["source"]:
            raise ValueError("Selection refers to a stale source")
        if chosen["take"]=="original":
            continue
        folder,t=verify_take(job,k,chosen["take"])
        if not checked_listen(folder,t)["agrees"]:
            raise ValueError("Pending another listening decision. Keep the original.")
        changes[k]=t
        paths[k]=child(folder,"voice.wav")
    metrics=read(child(base,"clock-metrics.json"))
    if metrics["speed"]!=1:
        raise ValueError("Only normal-speed replay can be revised")
    decisions=read(child(base,"decisions.json"))
    retime(state,changes)
    decisions["events"]=state["events"]
    metrics.update({k:state[k] for k in ("playbacks","performances","pauses")})
    stems={}
    for e in state["events"]:
        if e.get("audio"):
            source=audio(base,e)
            src=paths.get(e["id"],source)
            if source.name in stems:
                raise ValueError("Audio names must be unique")
            stems[source.name]=(src,sha(src))
    fingerprint=identity([snapshot,selected,decisions,metrics,state,{k:h for k,(_,h) in stems.items()}])[:24]
    dest=child(root,"replay-"+fingerprint)
    payload={"version":REVIEW_VERSION,"snapshot":snapshot,"revision":fingerprint,"lines":selected,"replay":str(dest),"original_unchanged":True}
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            out=Path(tmp)/"revision"
            out.mkdir()
            for name,(src,h) in stems.items():
                shutil.copyfile(src,out/name)
                if sha(out/name)!=h:
                    raise ValueError("Source changed during snapshot")
            for name,value in (("decisions",decisions),("clock-metrics",metrics),
                               ("viewing-state",state),("review-selection",payload)):
                write_json(out/(name+".json"),value)
            out.rename(dest)
    for name,(_,h) in stems.items():
        if sha(child(dest,name))!=h:
            raise ValueError("Revision audio changed")
    for name,value in (("decisions",decisions),("clock-metrics",metrics),("viewing-state",state)):
        if read(child(dest,name+".json"))!=value:
            raise ValueError("Replay metadata changed")
    payload["replay_meta"]={k:sha(child(dest,k)) for k in ("decisions.json","clock-metrics.json","viewing-state.json")}
    if verified_replay(root,payload)!=dest:
        raise ValueError("Invalid replay receipt")
    write_json(current,payload)
    return payload


def enqueue(job,event_id,operation,take=""):
    """Caller already holds the job manager lock. Worker has a separate, durable lease."""
    if operation not in ("realign","redub","listen","select","keep"):
        raise ValueError("Invalid recovery operation")
    e,row,wav,source=line(job,event_id)
    if operation in ("select","listen"):
        folder,t=verify_take(job,event_id,take)
        if operation=="select" and not checked_listen(folder,t)["agrees"]:
            raise ValueError("Unconfirmed audio")
    elif operation!="keep":
        prefix(row)
    if busy(job):
        raise ValueError("Another review is running. Check review_issues.")
    cfg=read(child(job,"job.json"))
    root=child(job,"followup")
    root.mkdir(exist_ok=True)
    marker=child(root,"latest.json")
    with exclusive_job(child(root,".lock")):
        req={"request":uuid.uuid4().hex,"created":time.time(),"id":event_id,"source":source,
             "operation":operation,"take":take if operation in ("select","listen") else "","status":"queued"}
        write_json(marker,req)
    # Publish queued under the manager lock, release the worker lock before its process runs.
    try:
        with child(root,"worker.log").open("ab") as log:
            subprocess.Popen([cfg["audition"]["python"],"-u",str(Path(__file__).resolve()),
                                  "--job",str(job),"--request",req["request"]],
                                 stdin=subprocess.DEVNULL,stdout=log,stderr=log,close_fds=True,
                                 creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0,
                                 env={**os.environ,"PYTHONUTF8":"1"})
    except Exception:
        write_json(marker,{**req,"status":"failed"})
        raise
    return req


def run(job,request):
    root=child(job,"followup")
    marker=child(root,"latest.json")
    with exclusive_job(child(root,".lock")):
        q=read(marker)
        if q["request"]!=request or q["status"]!="queued":
            return
        if time.time()-q["created"]>=40:
            write_json(marker,{**q,"status":"interrupted"})
            return
        write_json(marker,{**q,"status":"running"})
        try:
            with exclusive_job(child(job,".production.lock")):
                k=q["id"]
                if line(job,k)[3]!=q["source"]:
                    raise ValueError("Source changed")
                op=q["operation"]
                if op in ("realign","redub"):
                    result=prepare(job,k,op)
                elif op=="listen":
                    result=listen(job,k,q["take"])
                elif op in ("select","keep"):
                    result=select(job,k,"original" if op=="keep" else q["take"])
                else:
                    raise ValueError("Unknown operation")
            write_json(marker,{**q,"status":"completed","result":result})
        except Exception as exc:
            write_json(marker,{**q,"status":"failed","error":type(exc).__name__,
                               "note":"Original retained. Check worker.log and retry."})
            raise


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--job",type=Path,required=True)
    p.add_argument("--request",required=True)
    a=p.parse_args()
    run(a.job,a.request)
