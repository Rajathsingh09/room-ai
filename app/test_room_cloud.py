import io,json,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from room_cloud import CloudOutbox,TABLES

class CloudTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)
        with closing(sqlite3.connect(self.path/'experiment.sqlite3')) as c:
            c.executescript('create table cloud_outbox(id text primary key,kind text,body text);'
                'create table trials(id text primary key,start real,stop real,phase text,config text);')
            for t in TABLES:
                if t!='trials':c.execute('create table '+t+'(id integer primary key,at real,trial text)')
            c.execute('insert into cloud_outbox values(?,?,?)',('existing','speech',json.dumps({'id':'existing','kind':'speech'})))
            c.commit()
        self.cloud=CloudOutbox(self.path)
        self.cfg=patch.object(self.cloud,'configuration',return_value={'url':'https://room-ai.example.invalid/events','token':'example-only','device_id':'test-device'})
        self.cfg.start()
    def tearDown(self):self.cfg.stop();self.tmp.cleanup()
    def test_additive_upgrade_preserves_existing_queue(self):
        with self.cloud.connect() as c:
            self.assertEqual(c.execute('select count(*) from cloud_outbox').fetchone()[0],1)
            self.assertIsNone(c.execute('select acknowledged_at from cloud_outbox').fetchone()[0])
    def test_success_marks_does_not_delete_and_does_not_resend(self):
        with patch('room_cloud.urllib.request.urlopen',return_value=io.BytesIO(b'{"accepted":1}')) as post:
            self.assertEqual(self.cloud.upload(),1)
            self.cloud.upload();self.assertEqual(post.call_count,1)
        with self.cloud.connect() as c:
            row=c.execute('select * from cloud_outbox').fetchone()
            self.assertEqual(row['id'],'existing');self.assertIsNotNone(row['acknowledged_at'])
        self.assertEqual(self.cloud.status()['pending'],0)
        self.assertEqual(self.cloud.status()['acknowledged_retained'],1)
        self.assertIsNotNone(CloudOutbox(self.path).last_success)
    def test_failure_or_wrong_ack_never_marks_delivered(self):
        for error in (HTTPError('redacted',503,'failure',{},None),None):
            with patch('room_cloud.urllib.request.urlopen',side_effect=error,return_value=io.BytesIO(b'{"accepted":0}')):
                with self.assertRaises((HTTPError,ValueError)):self.cloud.upload()
            self.assertEqual(self.cloud.status()['pending'],1)
    def test_retained_acknowledged_rows_do_not_use_unsent_cap(self):
        with self.cloud.connect() as c:
            c.execute('update cloud_outbox set acknowledged_at=1')
            c.executemany('insert into cloud_outbox(id,kind,body,acknowledged_at) values(?,?,?,1)',[(str(i),'speech','{}') for i in range(10000)])
            c.execute("insert into observations values(1,1,null)")
        self.cloud.collect()
        self.assertEqual(self.cloud.status()['pending'],1)
        self.assertEqual(self.cloud.status()['unstaged'],0)
    def test_source_records_unchanged_and_uuid_stable(self):
        with self.cloud.connect() as c:c.execute('insert into observations values(1,1,null)')
        self.cloud.collect()
        with self.cloud.connect() as c:
            before=[tuple(r) for r in c.execute('select * from observations')]
            ids=[r[0] for r in c.execute('select id from cloud_outbox order by id')]
        self.cloud.collect()
        with self.cloud.connect() as c:
            self.assertEqual(before,[tuple(r) for r in c.execute('select * from observations')])
            self.assertEqual(ids,[r[0] for r in c.execute('select id from cloud_outbox order by id')])
    def test_clock_hold_retains_envelope_and_does_not_send_it(self):
        with self.cloud.connect() as c:
            c.execute("insert into cloud_event_holds values('existing','speech',1,1,'clock-test','clock unverified')")
        with patch('room_cloud.urllib.request.urlopen') as post:self.cloud.upload();post.assert_not_called()
        self.assertEqual(self.cloud.status()['held_for_clock_review'],1)
        self.assertEqual(self.cloud.status()['pending'],1)
    def test_incident_pause_blocks_all_uploads(self):
        (self.path/'cloud-upload-hold.json').write_text('{}')
        with patch('room_cloud.urllib.request.urlopen') as post:self.cloud.upload();post.assert_not_called()
        self.assertTrue(self.cloud.status()['uploads_paused'])

if __name__=='__main__':unittest.main()
