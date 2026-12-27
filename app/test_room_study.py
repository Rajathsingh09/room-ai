import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from room_study import build_report, day_start, merge, overlap, prompt_counts
from room_study_check import audit


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)/'baseline.sqlite3';self.live=Path(self.tmp.name)/'live.sqlite3'
        for path in (self.base,self.live):
            with closing(sqlite3.connect(path)) as db,db:
                db.executescript('''
                create table observations(id integer primary key,at real,trial text,condition text,observed_seconds real,person_seconds real);
                create table crossings(id integer primary key,at real,trial text,condition text,direction text);
                create table speech(id integer primary key,at real,kind text,outcome text);
                create table cloud_event_holds(kind text,local_id integer);
                ''')
        self.manifest={'start_date':'2026-11-27','end_date':'2026-11-27','setup_date':'2026-11-26',
            'pairs':[{'silent_date':'2026-11-20','voice_date':'2026-11-27'}],
            'baseline_database':str(self.base),'baseline_trial_id':'silent',
            'baseline_estimate_minutes':5.46,'audit_log':str(Path(self.tmp.name)/'audits.jsonl')}

    def observation(self,path,day,seconds,persons,end,condition,trial):
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('insert into observations(at,trial,condition,observed_seconds,person_seconds) values(?,?,?,?,?)',
                       (day_start(day)+end,trial,condition,seconds,persons))

    def crossing(self,path,day,at,condition,trial):
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('insert into crossings(at,trial,condition,direction) values(?,?,?,?)',
                       (day_start(day)+at,trial,condition,'entry'))

    def populate(self):
        self.observation(self.base,'2026-11-20',60,120,36000,'A','silent')
        self.observation(self.live,'2026-11-27',30,90,35985,'V','voice')
        for path,day,condition,trial in [(self.base,'2026-11-20','A','silent'),(self.live,'2026-11-27','V','voice')]:
            self.crossing(path,day,35970,condition,trial)
            self.crossing(path,day,35000,condition,trial)  # Outside common time.

    def test_interval_math(self):
        self.assertEqual(merge([(0,2),(1,3),(4,5)]),[(0,3),(4,5)])
        self.assertEqual(overlap([(0,3),(4,5)],[(2,4.5)]),[(2,3),(4,4.5)])

    def test_exact_common_clock_periods_not_just_equal_day_lengths(self):
        self.populate();before=self.base.read_bytes(),self.live.read_bytes()
        r=build_report(self.live,self.manifest,day_start('2026-11-27')+43200)
        t=r['totals'];self.assertEqual(t['matched_seconds'],30)
        self.assertEqual(t['silent_entries'],1);self.assertEqual(t['voice_entries'],1)
        self.assertEqual(t['silent_estimated_minutes'],1)
        self.assertEqual(t['voice_estimated_minutes'],1.5)
        self.assertEqual(t['change_percent'],50)
        self.assertEqual(r['baseline_original_estimate_minutes'],5.46)
        self.assertEqual(before,(self.base.read_bytes(),self.live.read_bytes()))

    def test_zero_entries_does_not_become_zero_dwell(self):
        self.populate()
        with closing(sqlite3.connect(self.live)) as db,db:db.execute('delete from crossings')
        r=build_report(self.live,self.manifest,day_start('2026-11-27')+43200)
        self.assertIsNone(r['totals']['voice_estimated_minutes']);self.assertIsNone(r['totals']['change_percent'])

    def test_future_dates_and_missing_coverage_are_not_zero_visitors(self):
        self.populate()
        r=build_report(self.live,self.manifest,day_start('2026-11-26')+43200)
        self.assertEqual(r['pairs'][0]['state'],'planned')
        self.assertIsNone(r['totals']['voice_estimated_minutes'])
        self.assertIsNone(r['daily_prompts'][0]['recorded_seconds'])

    def test_quarantined_observations_never_enter_comparison(self):
        self.populate()
        with closing(sqlite3.connect(self.base)) as db,db:db.execute("insert into cloud_event_holds values('observations',1)")
        r=build_report(self.live,self.manifest,day_start('2026-11-27')+43200)
        self.assertEqual(r['totals']['matched_seconds'],0)

    def test_played_prompts_followups_manual_and_failures_are_separate(self):
        t=day_start('2026-11-27')+43200
        with closing(sqlite3.connect(self.live)) as db,db:
            db.executemany('insert into speech(at,kind,outcome) values(?,?,?)',
                [(t,'prompt_B','played'),(t,'prompt_C','played'),(t,'prompt_D','failed'),
                 (t,'action_response','played'),(t,'test_C','played'),(t,'test_C','failed')])
        c=prompt_counts(self.live,t-1,t+1)['2026-11-27']
        self.assertEqual(c,{'automatic_prompts_played':2,'followups_played':1,
            'manual_tests_played':1,'failed_or_interrupted':2,'total_completed_utterances':4})

    def test_audit_failure_does_not_mutate_or_pause_recording(self):
        self.populate();before=self.live.read_bytes()
        result=audit(self.live,self.manifest,None,day_start('2026-11-27')+43200)
        self.assertEqual(result['severity'],'ERROR')
        self.assertIn('cannot be verified',result['errors'][0])
        self.assertEqual(before,self.live.read_bytes())


if __name__=='__main__':unittest.main()
