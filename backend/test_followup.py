from pathlib import Path
import tempfile
import wave
import time
from reaction_followup import identity, REVIEW_VERSION
import unittest
from unittest.mock import patch

import numpy as np

from reaction_alignment import align, quiet_cut
from reaction_job_control import write_json,exclusive_job
from reaction_mcp import ReactionJobs
from reaction_followup import prefix, issues, select, verify_take, sha, line, read, run, retime


class CutTest(unittest.TestCase):
    def test_silence_and_reading_are_both_required(self):
        samples=np.full(32000,.1)
        words=[[s,i*.1+(i>=6)*.25,(i+1)*.1+(i>=6)*.25,.91] for i,s in enumerate("它站在窗户钱看看飞鸟")]
        orig="它站在窗户前，看看飞鸟。"
        wanted="它站在窗户前"
        self.assertEqual(align(orig,wanted,words,samples)["reason"],"no_quiet_boundary")
        samples[9900:13000]=0
        proof=align(orig,wanted,words,samples)
        self.assertTrue(.61<proof["seconds"]<.84)
        self.assertEqual(align(orig,wanted,words*2,samples)["reason"],"ambiguous_or_weak_anchor")
        # Matching context without the adjacent boundary syllable must not permit a cut.
        missing=words[:5]+words[6:]
        self.assertFalse(align(orig,wanted,missing,samples).get("seconds"))
        inside=words[:5]+[["钱看",.5,.95,.96]]+words[7:]
        self.assertFalse(align(orig,wanted,inside,samples).get("seconds"))
        self.assertIsNone(quiet_cut(np.zeros_like(samples),16000,.6,.85))
        self.assertEqual(align(orig,"它在门后",words,samples)["reason"],"not_an_exact_prefix")

    def test_secondary_heteronym_requires_other_side_perfect_and_no_shift(self):
        samples=np.full(32000,.1)
        samples[9900:13000]=0
        def check(heard):
            words=[[s,i*.1+(i>=6)*.25,(i+1)*.1+(i>=6)*.25,.91] for i,s in enumerate(heard)]
            return align("这样才真省事，接下来看看","这样才真省事",words,samples)
        self.assertTrue(check("这样才真行事接下来看看")["alternate_reading"])
        for wrong in ("这样才真行箱接下来看看","这样才真行事接下再看看","这样才真大事接下来看看","这样才行事接下来看看"):
            self.assertNotIn("seconds",check(wrong))

    def test_omitted_repeated_syllable_is_not_an_anchor(self):
        words=[[s,i*.1+(i>=6)*.25,(i+1)*.1+(i>=6)*.25,.91] for i,s in enumerate("你能不能再等听我说句话")]
        samples=np.full(32000,.1)
        samples[9900:13000]=0
        proof=align("你能不能再等等，听我说句话。","你能不能再等等",words,samples)
        self.assertNotIn("seconds",proof)

    def test_pause_shifts_only_later_presentations_and_overlay_never_shifts(self):
        state={"events":[{"id":0,"output_at":5,"delivery":"pause","duration":3},
                         {"id":1,"output_at":8,"delivery":"overlay","duration":4}],
               "playbacks":[{"id":0,"wall":5,"source":4},{"id":1,"wall":8,"source":5}],
               "performances":[{"wall":5},{"wall":10}],"pauses":[{"source":4,"duration":3.2}]}
        changes={0:{"text":"嗯","duration":1},1:{"text":"喔","duration":2}}
        retime(state,changes)
        self.assertEqual([r["wall"] for r in state["performances"]],[5,8])
        self.assertAlmostEqual(state["pauses"][0]["duration"],1.2)
        self.assertEqual(state["events"][1]["output_at"],6)
        self.assertEqual(state["playbacks"][1]["wall"],6)
        self.assertEqual(state["events"][1]["captions"][0]["end"],2)
        with self.assertRaises(ValueError):retime(state,{1:{"duration":4}})

    def test_transcript_cannot_be_rewritten(self):
        row={"original":"她刚说“好美啊”，我也这么觉得。","decision":{"final":"她刚说好美啊"}}
        self.assertEqual(prefix(row),"她刚说“好美啊”。")
        row["decision"]["final"]="这可真好看"
        with self.assertRaises(ValueError):prefix(row)


class FollowupTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        write_json(root/"config.json",{"job_root":str(root/'jobs'),"materials":{}})
        self.jobs=ReactionJobs(root/'config.json')
        self.job=self.jobs.folder("ep")
        base=self.job/"reviewed"
        base.mkdir(parents=True)
        write_json(self.job/"job.json",{"seconds":20,"audition":{"python":"python"}})
        write_json(self.job/"production.json",{"phase":"complete"})
        e={"id":0,"cursor":2,"audio":"/audio/a.wav","text":"别动，等一下。","duration":3,
           "output_at":2,"delivery":"overlay","captions":[{"start":0,"end":3,"text":"别动，等一下。"}]}
        state={"events":[e],"playbacks":[{"id":0,"source":2,"wall":2}],"performances":[],"pauses":[]}
        write_json(base/"viewing-state.json",state)
        write_json(base/"clock-metrics.json",{"speed":1})
        write_json(base/"decisions.json",{"events":[e]})
        write_json(base/"audition-decisions.json",[{"id":0,"original":e["text"],"decision":{"final":"别动"},
                                                 "warning":"unverified audio boundary; original retained"}])
        (base/"a.wav").write_bytes(b"base")
        self.take="c"*24
        self.folder=self.job/"followup"/"takes"/self.take
        self.folder.mkdir(parents=True)
        wav=self.folder/"voice.wav"
        with wave.open(str(wav),"wb") as w:
            w.setparams((1,2,16000,0,"NONE",""))
            w.writeframes(b"\x00\x02"*16000)
        self.new=wav.read_bytes()
        self.proof={"version":REVIEW_VERSION,"source":line(self.job,0)[3],"id":0,"take":self.take,"text":"别动。","duration":1,
                    "sha256":sha(wav),"operation":"realign","status":"ready"}
        write_json(self.folder/"take.json",self.proof)

    def approve(self):
        prev=self.folder/"listen.mp4"
        prev.write_bytes(b"preview")
        write_json(self.folder/"listened.json",{"take":self.take,"performance":identity(self.proof),"audio_sha256":self.proof["sha256"],
                  "preview_sha256":sha(prev),"agrees":True,"decision":{"final":"别动。"}})

    def test_selection_is_new_replay_not_destructive(self):
        self.assertEqual(issues(self.job)["unresolved"],1)
        with self.assertRaises(FileNotFoundError):select(self.job,0,self.take)
        self.approve()
        result=select(self.job,0,self.take)
        path=Path(result["replay"])
        self.assertEqual((path/"a.wav").read_bytes(),self.new)
        self.assertEqual((self.job/"reviewed"/"a.wav").read_bytes(),b"base")
        self.assertEqual(read(path/"decisions.json")["events"][0]["text"],"别动。")
        self.assertEqual(select(self.job,0,self.take),result)
        self.assertEqual(issues(self.job)["unresolved"],0)
        self.assertNotEqual(select(self.job,0,"original")["revision"],result["revision"])
        self.assertEqual((path/"a.wav").read_bytes(),self.new)

    def test_original_and_candidate_hash_are_both_required(self):
        with self.assertRaises(ValueError):verify_take(self.job,0,"../x")
        self.approve()
        for path in [self.folder/"voice.wav",self.folder/"listen.mp4",self.job/"reviewed"/"a.wav"]:
            old=path.read_bytes()
            path.write_bytes(b"x")
            with self.assertRaises(ValueError):select(self.job,0,self.take)
            path.write_bytes(old)

    @patch("reaction_followup.subprocess.Popen")
    def test_single_request_owner_retry_and_restore(self,spawn):
        with self.assertRaises(ValueError):self.jobs.review_line("ep",0,"bash")
        with self.assertRaises(ValueError):self.jobs.review_line("ep",True,"keep")
        with exclusive_job(self.job/".production.lock"):
            with self.assertRaises(ValueError):self.jobs.review_line("ep",0,"keep")
        req=self.jobs.review_line("ep",0,"keep")
        with self.assertRaises(ValueError):self.jobs.review_line("ep",0,"keep")
        self.assertEqual(spawn.call_count,1)
        run(self.job,req["request"])
        run(self.job,req["request"])
        status=self.jobs.review_issues("ep")
        self.assertEqual(status["unresolved"],0)
        self.assertEqual(status["last_request"]["status"],"completed")
        self.assertEqual(self.jobs.status("ep")["unresolved_listening"],0)
        self.assertFalse(self.jobs.status("ep")["running"])

    def test_reject_changed_words_decision_duration_and_stale_replay(self):
        self.approve()
        for field,value in [("text","别走。"), ("duration",1.5), ("status","retained")]:
            write_json(self.folder/"take.json",{**self.proof,field:value})
            with self.assertRaises(ValueError):verify_take(self.job,0,self.take)
        write_json(self.folder/"take.json",self.proof)
        receipt=self.folder/"listened.json"
        good=read(receipt)
        for bad in [{"agrees":1},{"decision":{"final":"其实不太确定"}},{"performance":"old"}]:
            write_json(receipt,{**good,**bad})
            with self.assertRaises(ValueError):select(self.job,0,self.take)
        write_json(receipt,good)
        revision=select(self.job,0,self.take)
        self.assertEqual(issues(self.job)["replay"],revision["replay"])
        path=Path(revision["replay"])/"decisions.json"
        write_json(path,{"events":[]})
        self.assertIsNone(issues(self.job)["replay"])
        self.assertEqual(issues(self.job)["unresolved"],1)

    def test_missing_or_changed_decisions_never_report_an_old_replay(self):
        self.approve()
        selected=select(self.job,0,self.take)
        write_json(self.job/"followup"/"latest.json",{"status":"completed","result":selected})
        p=self.job/"reviewed"/"audition-decisions.json"
        backup=read(p)
        p.unlink()
        for current in (None,[],[{**backup[0],"warning":""}],backup+backup):
            if current is not None:write_json(p,current)
            status=issues(self.job)
            self.assertIsNone(status["replay"])
            self.assertEqual(status["last_request"]["status"],"superseded")
        write_json(p,backup)
        self.assertEqual(issues(self.job)["replay"],selected["replay"])

    def test_invalid_unrelated_candidate_is_not_a_global_failure(self):
        self.approve()
        selected=select(self.job,0,self.take)
        other=self.folder.parent/("b"*24)
        other.mkdir()
        (other/"take.json").write_bytes(b"{")
        self.assertEqual(issues(self.job)["replay"],selected["replay"])
        (self.folder/"take.json").write_bytes(b"{")
        self.assertIsNone(issues(self.job)["replay"])
        self.assertEqual(select(self.job,0,"original")["lines"]["0"]["take"],"original")

    def test_stale_unedited_audio_invalidates_revision(self):
        self.approve()
        state=self.job/"reviewed"/"viewing-state.json"
        doc=read(state)
        doc["events"].append(dict(doc["events"][0],id=2,audio="/audio/other.wav"))
        write_json(state,doc)
        (state.parent/"other.wav").write_bytes(b"other")
        revision=select(self.job,0,self.take)
        (state.parent/"other.wav").write_bytes(b"replaced")
        self.assertIsNone(issues(self.job)["replay"])
        (state.parent/"other.wav").write_bytes(b"other")
        (Path(revision["replay"])/"other.wav").write_bytes(b"changed")
        self.assertEqual(issues(self.job)["unresolved"],1)
        with self.assertRaises(ValueError):select(self.job,0,self.take)

    @patch("reaction_followup.subprocess.Popen")
    def test_expired_queue_cannot_select_or_replay_after_another_worker(self,spawn):
        req=self.jobs.review_line("ep",0,"keep")
        marker=self.job/"followup"/"latest.json"
        write_json(marker,{**req,"created":time.time()-100})
        run(self.job,req["request"])
        self.assertEqual("interrupted",read(marker)["status"])
        self.assertEqual(issues(self.job)["unresolved"],1)
        req2=self.jobs.review_line("ep",0,"keep")
        run(self.job,req["request"])
        self.assertEqual(req2["request"],read(marker)["request"])
        self.assertEqual("queued",read(marker)["status"])
        self.assertEqual(spawn.call_count,2)
        run(self.job,req2["request"])
        self.assertEqual(issues(self.job)["unresolved"],0)

    def test_missing_wav_keeps_the_unresolved_receipt_readable(self):
        (self.job/"reviewed"/"a.wav").unlink()
        self.assertEqual(issues(self.job)["unresolved"],1)
        self.assertIsNone(issues(self.job)["revision"])
        self.assertEqual(1,self.jobs.status("ep")["unresolved_listening"])

    def test_legacy_take_and_historical_replay_path_do_not_authorize_use(self):
        self.approve()
        write_json(self.folder/"take.json",{**self.proof,"version":2})
        with self.assertRaises(ValueError):verify_take(self.job,0,self.take)
        self.assertEqual(issues(self.job)["lines"][0]["takes"],[])
        write_json(self.folder/"take.json",self.proof)
        root=self.job/"followup"
        write_json(root/"selection.json",{"lines":{"98":{"take":"stale","source":"bad"}}})
        result=select(self.job,0,self.take)
        self.assertTrue(list(root.glob("archived-*.json")))
        write_json(root/"latest.json",{"result":result,"status":"completed"})
        (Path(result["replay"])/"review-selection.json").unlink()
        record=issues(self.job)
        self.assertIsNone(record["replay"])
        self.assertEqual(record["last_request"]["status"],"superseded")
        self.assertIsNone(record["last_request"]["result"])
