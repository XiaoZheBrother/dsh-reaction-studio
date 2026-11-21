"""A pause trimmed by rehearsal must shift downstream audio, subtitles and motions."""
import contextlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import reaction_av_review as av


class ReviewTest(unittest.TestCase):
    def test_pause_cut_shifts_later_events_and_keeps_originals(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            src = root / "source"
            src.mkdir()
            events = []
            for ident, at, mode in [(1, 0, "pause"), (2, 3, "overlay")]:
                with wave.open(str(src / f"voice-{ident}.wav"), "wb") as w:
                    w.setparams((1, 2, 16000, 0, "NONE", ""))
                    w.writeframes(bytes(64000))
                events.append(dict(id=ident, cursor=ident-1, output_at=at, audio=f"/audio/voice-{ident}.wav",
                                   duration=2, delivery=mode, text="“甲”，乙。", captions=[
                                       dict(start=0,end=1,text="“甲”，"),dict(start=1,end=2,text="乙。")]))
            state = dict(events=events, pauses=[dict(source=0,duration=2)],
                         playbacks=[dict(id=1,wall=0),dict(id=2,wall=3)],
                         performances=[dict(wall=0),dict(wall=3)])
            av.save(src/"viewing-state.json",state)
            av.save(src/"clock-metrics.json",dict(speed=1))
            av.save(src/"decisions.json",dict(events=events))
            with patch("faster_whisper.WhisperModel"), patch.object(av,"server",return_value=contextlib.nullcontext()), \
                 patch.object(av,"audition",side_effect=[{"final":"“甲”，"},{"final":"“甲”，乙。"}]):
                av.review({"alignment_model":"unused"},src,root/"unused",root/"cut","")
            after=av.read(root/"cut"/"viewing-state.json")
            self.assertEqual(after["events"][0]["text"],"“甲”。")
            self.assertEqual(after["events"][0]["captions"],[dict(start=0,end=1,text="“甲”。")])
            self.assertEqual(after["pauses"][0]["duration"],1)
            self.assertEqual(after["events"][1]["output_at"],2)
            self.assertEqual(after["playbacks"][1]["wall"],2)
            self.assertEqual(after["performances"][1]["wall"],2)
            self.assertEqual((src/"voice-2.wav").read_bytes(),(root/"cut"/"voice-2.wav").read_bytes())
            self.assertEqual(av.read(src/"viewing-state.json"),state)
