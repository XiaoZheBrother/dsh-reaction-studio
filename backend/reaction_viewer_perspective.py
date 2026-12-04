"""Carry a viewer's optional first impression and its source through a viewing turn."""
import json
import re
import reaction_attention

def attach(actor, context):
    from reaction_performance import PERFORMANCE_PROMPT
    original_signal = reaction_attention.turn_signal
    def signal(observation, considered):
        note = observation.get("viewer_impulse")
        if isinstance(note, str) and note.strip():
            key = "self:" + observation["unit_id"] + ":" + note.strip()
            if key not in considered:
                return key
        cue = observation.get("newly_heard_event")
        if cue and cue not in considered:
            return cue
        return original_signal(observation, considered)
    actor.turn_signal = staticmethod(signal)

    original = actor.complete
    async def complete(engine, messages, key, structured=False):
        stage = engine.stage
        if stage not in ("observation","observation_repair","decision","expression"):
            return await original(engine,messages,key,structured)
        messages = [dict(m) for m in messages]
        user = next(m for m in messages if m["role"] == "user")
        def packet(data):
            return {"type":"text","text":json.dumps(data,ensure_ascii=False)}
        if stage.startswith("observation"):
            blocks = list(user["content"])
            current = json.loads(blocks[0]["text"])
            engine.view_evidence = (engine.source_cursor, [b for b in blocks if b.get("type")=="image_url" or re.fullmatch(r"已看画面 [0-9.]+ 秒",b.get("text",""))],
                [{k:c[k] for k in ("id","start","end","text") if k in c} for c in current.get("hearing",[]) if c.get("end",0)>engine.source_cursor-4])
            messages[0]["content"] += "\n在同一份 JSON 中可以另留 viewer_impulse：如果你本人在此刻有个想法想带到开口选择，就记下它；没有可省略。它可以出现于事情尚未结束时。这里不生成观众台词。"
            blocks.append(packet({"viewer_identity":context.get("persona",""), "previous_private_impression":getattr(engine,"impression","")}))
            user["content"] = blocks
            result = await original(engine,messages,key,structured)
            note = json.loads(result[0]).get("viewer_impulse")
            engine.impression = note if isinstance(note,str) else ""
            obj = json.loads(result[0])
            fresh = [str(c["id"]) for c in current.get("hearing",[]) if c["available_at"] > getattr(engine,"previous_cursor",0)]
            if fresh:
                obj["newly_heard_event"] = "heard:" + ",".join(fresh)
            if stage=="observation":engine.previous_cursor=engine.source_cursor
            return json.dumps(obj,ensure_ascii=False),result[1]
        evidence = getattr(engine,"view_evidence",None)
        if evidence and evidence[0]==engine.source_cursor:
            media, cues = evidence[1:]
            existing=user["content"]
            blocks=list(existing) if isinstance(existing,list) else [{"type":"text","text":existing}]
            blocks.extend([packet({"heard_in_scene":cues,"your_private_impression":getattr(engine,"impression","")}),*media])
            user["content"]=blocks
        if stage=="decision":
            system = messages[0]["content"]
            messages[0]["content"] = system + """
你和搭档正在一起看。画面和刚听到的对白来自影片，搭档没有发消息。你可以边看边随口说、安静地看、暂停或回看。用一个 JSON 留下这一刻你实际做了什么。action=continue/speak/replay。text 只放你真说出口的原话，安静时留空。interest 可留空或留下自己的关注，reason 是私下理由。focus_at 写对应的已看秒数。暂停发言用 delivery=pause 和 pause_reason，边看边说用 overlay。回看时填 seconds。""" + PERFORMANCE_PROMPT
            raw,n=await original(engine,messages,key,True)
            obj=json.loads(raw)
            if obj.get("action")=="speak":
                line=obj.get("text")
                if not isinstance(line,str) or not line.strip():
                    raise ValueError("Spoken action has no utterance")
                engine.chosen_utterance=(engine.source_cursor,line.strip())
                obj["topic"]=line
            if obj.get("focus_at") is None:obj["focus_at"]=engine.source_cursor
            return json.dumps(obj,ensure_ascii=False),n
        return await original(engine,messages,key,structured)
    actor.complete = complete
