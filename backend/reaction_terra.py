"""Send already budgeted and time-bounded observations to one Codex task per film."""
import base64
import tempfile
import threading
from pathlib import Path
from terra_task_session import TerraTask

_sessions = {}
_lock = threading.Lock()

def complete_turn(checkpoint, messages, structured=False):
    checkpoint = checkpoint.resolve()
    parts = ['只处理这轮给出的观察和记忆，不调用工具。']
    with tempfile.TemporaryDirectory() as folder:
        images = []
        for message in messages:
            parts.append(message['role'])
            if message.get('prefix'):
                parts.append(message.get('reasoning_content',''))
            content = message.get('content','')
            for block in content if isinstance(content,list) else [dict(type='text',text=content)]:
                if block['type']=='text':
                    parts.append(block['text'])
                elif block['type']=='image_url':
                    uri=block['image_url']['url']
                    header, data=uri.split(',',1)
                    if header not in ('data:image/jpeg;base64','data:image/png;base64'):raise ValueError('Expected inline frame')
                    frame=Path(folder)/f"{len(images)+1}.{'png' if 'png' in header else 'jpg'}"
                    frame.write_bytes(base64.b64decode(data,validate=True))
                    images.append(frame)
                    parts.append(f'附图 {len(images)}')
                else:raise ValueError('Unsupported observation modality')
        if structured:parts.append('只返回 JSON。')
        with _lock:
            if checkpoint not in _sessions:
                _sessions[checkpoint]=TerraTask(checkpoint.parent,str(checkpoint.parent),checkpoint)
            actor=_sessions[checkpoint]
            try:
                reply=actor.decide('\n'.join(parts),images).strip()
            except Exception:
                _sessions.pop(checkpoint,None)
                actor.close()
                raise
            if reply.startswith('```') and reply.endswith('```'):
                reply='\n'.join(reply.splitlines()[1:-1])
            return reply,actor.last_tokens
