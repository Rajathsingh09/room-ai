import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from room_daily_report import daily_report, TZ


class DailyReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'test.sqlite3'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript('''
                create table observations(id integer primary key, at real, trial text,
                    condition text, observed_seconds real, person_seconds real);
                create table crossings(id integer primary key, at real, trial text,
                    condition text, direction text);
                create table cloud_event_holds(kind text,local_id integer);
            ''')
        self.trial = {'id': 'silent', 'opening_hour': 8, 'closing_hour': 20}

    def at(self, day, hour=12):
        return datetime(2026, 11, day, hour, tzinfo=TZ).timestamp()

    def observation(self, day, seconds, people_seconds, condition='A', trial='silent'):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute('insert into observations(at,trial,condition,observed_seconds,person_seconds) values(?,?,?,?,?)',
                              (self.at(day), trial, condition, seconds, people_seconds)).lastrowid

    def entries(self, day, count, condition='A'):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany('insert into crossings(at,trial,condition,direction) values(?,?,?,?)',
                           [(self.at(day), 'silent', condition, 'entry')]*count)

    def test_partial_days_included_and_pooled_not_mean_of_means(self):
        self.observation(14, 600, 600); self.entries(14, 2)
        self.observation(15, 600, 1800); self.entries(15, 8)
        r = daily_report(self.path, self.trial, self.at(15, 18))
        self.assertEqual(r['totals'][0]['days'], 2)
        self.assertEqual(r['totals'][0]['estimated_minutes'], 4)
        self.assertTrue(all(d['partial'] for d in r['days']))
        self.assertEqual(r['refresh_seconds'], 5)

    def test_closed_mondays_retained_in_table_excluded_from_total_and_no_records_shown(self):
        self.observation(14, 600, 600); self.entries(14, 2)
        self.observation(16, 1000, 9000); self.entries(16, 1)
        r = daily_report(self.path, self.trial, self.at(17))
        by_date = {d['date']: d for d in r['days']}
        self.assertTrue(by_date['2026-11-16']['closed'])
        self.assertEqual(by_date['2026-11-16']['samples'], 1)
        self.assertEqual(by_date['2026-11-15']['samples'], 0)
        self.assertIsNone(by_date['2026-11-15']['estimated_minutes'])
        self.assertEqual(r['totals'][0]['days'], 1)
        self.assertEqual(r['totals'][0]['estimated_minutes'], 5)

    def test_no_entries_is_unavailable_not_zero(self):
        self.observation(14, 600, 600)
        r = daily_report(self.path, self.trial, self.at(14))
        self.assertIsNone(r['days'][0]['estimated_minutes'])
        self.assertIsNone(r['totals'][0]['estimated_minutes'])

    def test_quarantine_and_other_runs_excluded_without_modification(self):
        row = self.observation(14, 600, 600)
        self.observation(14, 900, 9000, trial='setup')
        self.entries(14, 1)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('insert into cloud_event_holds values(?,?)', ('observations', row))
        before = self.path.read_bytes()
        r = daily_report(self.path, self.trial, self.at(14))
        self.assertEqual(r['days'], [])
        self.assertEqual(before, self.path.read_bytes())

    def test_silent_and_voice_not_pooled_together(self):
        self.observation(14, 600, 600); self.entries(14, 2)
        self.observation(15, 600, 2400, condition='V'); self.entries(15, 2, condition='V')
        totals = daily_report(self.path, self.trial, self.at(15))['totals']
        self.assertEqual({t['condition']: t['estimated_minutes'] for t in totals}, {'A': 5, 'V': 20})

    def test_ist_date_and_zero_occupancy_with_entry(self):
        self.observation(14, 600, 0); self.entries(14, 1)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('update observations set at=?', (self.at(14, 8),))
        r = daily_report(self.path, self.trial, self.at(14, 10))
        self.assertEqual(r['days'][0]['date'], '2026-11-14')
        self.assertEqual(r['days'][0]['estimated_minutes'], 0)


if __name__ == '__main__':
    unittest.main()
