"""Bridge the episode evidence graph to the installed event-based viewer."""
import json
from pathlib import Path
import re
from reaction_relations import empty_graph, apply_graph, ingest_observation, graph_context, viewing_context, review_relation, check_public_claims, RELATIONS
from reaction_relation_run import OBSERVE, AUDIT

def packet(value):
    return {'type':'text','text':json.dumps(value,ensure_ascii=False)}

def bind_graph(call):
    async def linked(engine,messages,key,structured=False):
        stage=engine.stage; cursor=engine.source_cursor
        if stage not in ('observation','observation_repair','decision','expression','replay') or not engine.usage_log:
            return await call(engine,messages,key,structured)
        folder=Path(engine.usage_log).parent/'relation-evidence'
        folder.mkdir(exist_ok=True)
        path=folder/f'{cursor:010.2f}.json'
        snapshots=sorted(p for p in folder.glob('*.json') if p<path)
        graph=empty_graph() if not snapshots else json.loads(snapshots[-1].read_text('utf8'))['graph']
        messages=[dict(m) for m in messages]
        user=next(m for m in messages if m['role']=='user')
        blocks=list(user['content']) if isinstance(user['content'],list) else [packet(user['content'])]
        user['content']=blocks
        if stage.startswith('observation'):
            observed=json.loads(blocks[0]['text'])
            evidence=[dict(id='audio:'+c['id'],at=c['start'],available_at=c['available_at'],modality='audio',cue=c)
                      for c in observed.get('hearing',[]) if c['available_at']<=cursor]
            for block in blocks:
                match=re.fullmatch(r'已看画面 ([0-9.]+) 秒',block.get('text',''))
                if match:
                    at=float(match[1]); evidence.append(dict(id=f'frame:{at:.2f}',at=at,available_at=at,modality='visual'))
            graph=apply_graph(graph,evidence,{},cursor)
            blocks.append(packet(dict(previous_relations=graph_context(graph,cursor,3500),evidence_ids=[e['id'] for e in evidence],
                                     relation_schema={k:[sorted(a),sorted(b)] for k,(a,b) in RELATIONS.items()})))
            messages[0]['content']+='\n保留原观察 JSON 的所有字段。在 relation_delta 子对象中另外遵守以下关系记录协议：\n'+OBSERVE
            raw,n=await call(engine,messages,key,structured)
            delta=json.loads(raw)['relation_delta']; graph,rejected=ingest_observation(graph,delta,cursor)
            tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(dict(graph=graph,rejected=rejected),ensure_ascii=False),'utf8');tmp.replace(path)
            return raw,n
        if path.exists():graph=json.loads(path.read_text('utf8'))['graph']
        blocks.append(packet(viewing_context(graph,cursor)))
        if stage in ('decision','replay'):
            messages[0]['content']+='\n如需先翻查具体人物或事件依据，可加 review_references（图中已有 id 数组）。'
        chosen=getattr(engine,'chosen_utterance',None)
        if stage=='expression' and chosen and chosen[0]==cursor:
            raw,n=chosen[1],0
        else:
            raw,n=await call(engine,messages,key,structured)
        if stage in ('decision','replay'):
            refs=json.loads(raw).get('review_references')
            if refs:
                blocks.append(packet(review_relation(graph,refs,cursor)))
                raw,n=await call(engine,messages,key,structured)
        if stage=='expression':
            for attempt in range(2):
                engine.stage='relation_claim_check'
                try:
                    check,_=await call(engine,[dict(role='system',content=AUDIT),dict(role='user',content=[packet(dict(relation_graph=graph_context(graph,cursor,7000),candidate_text=raw))])],key,True)
                    result=check_public_claims(graph,raw,json.loads(check)['claims'])
                finally:engine.stage=stage
                (folder/f'{cursor:.2f}-audit.txt').write_text(json.dumps(result,ensure_ascii=False),'utf8')
                if not result['issues']:break
                if attempt:raise ValueError('Unresolved contradictory claim before speech')
                blocks.append(packet(dict(candidate_text=raw,factual_conflicts_only=result['issues'])))
                raw,n=await call(engine,messages,key,structured)
        return raw,n
    return linked
