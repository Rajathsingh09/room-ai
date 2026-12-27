"""Bounded durable anonymous-event outbox, idempotent Edge Function uploads."""
import json
import sqlite3
import time
import urllib.request
import uuid
import threading
from pathlib import Path
from contextlib import contextmanager

TABLES=('run_events','trials','observations','crossings','speech','actions')

class CloudOutbox:
    def __init__(self,data):
        self.data=data;self.dbpath=data/'experiment.sqlite3'
        self.upload_lock=threading.Lock()
        self.last_success=None;self.last_error=None
        with self.connect() as c:
            c.executescript('''create table if not exists cloud_outbox(id text primary key,kind text,body text);
            create table if not exists cloud_progress(kind text primary key,last_row integer not null default 0);
            create table if not exists cloud_meta(key text primary key,value text);
            create table if not exists cloud_event_holds(event_id text primary key,kind text,local_id integer,original_at real,incident text,reason text);
            create index if not exists cloud_holds_source on cloud_event_holds(kind,local_id);''')
            if 'acknowledged_at' not in {r['name'] for r in c.execute('pragma table_info(cloud_outbox)')}:
                c.execute('alter table cloud_outbox add column acknowledged_at real')
            c.execute('create index if not exists cloud_outbox_pending on cloud_outbox(acknowledged_at) where acknowledged_at is null')
            c.execute('insert or ignore into cloud_meta values(?,?)',('database_id',str(uuid.uuid4())))
            self.namespace=uuid.UUID(c.execute('select value from cloud_meta where key=?',('database_id',)).fetchone()[0])
            saved=c.execute("select value from cloud_meta where key='last_success'").fetchone()
            if saved:self.last_success=float(saved[0])
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.dbpath,timeout=10);c.row_factory=sqlite3.Row
        try:
            with c:yield c
        finally:c.close()
    def configuration(self):
        try:return json.loads((Path.home()/'.config/room-ai-cloud.json').read_text())
        except (OSError,ValueError):return None
    def collect(self):
        with self.connect() as c:
            count=c.execute('select count(*) from cloud_outbox where acknowledged_at is null and id not in(select event_id from cloud_event_holds)').fetchone()[0]
            for table in TABLES:
                if count>=10000:break
                previous=c.execute('select last_row from cloud_progress where kind=?',(table,)).fetchone()
                last=previous[0] if previous else 0
                # Only stopped runs are immutable. Other tables are append-only.
                sql='select rowid as local_row,* from '+table+' where rowid>?'
                for row in c.execute(sql+' order by rowid limit 100',(last,)).fetchall():
                    if table=='trials' and row['stop'] is None:break
                    if count>=10000:break
                    r=dict(row);localrow=r.pop('local_row');eventid=str(uuid.uuid5(self.namespace,f'{table}:{localrow}'))
                    runid=r.get('trial') if table!='trials' else r['id']
                    phase=c.execute('select phase from trials where id=?',(runid,)).fetchone() if runid else None
                    # All metadata originates from allowlisted local tables, never images/config credentials.
                    if table=='trials':r.pop('config',None)
                    if table=='run_events':
                        # SQLite stores these arrays as JSON text; the cloud schema keeps
                        # them as real JSON arrays so the study setup is directly auditable.
                        for key in ('schedule','closed_weekdays'):
                            try:r[key]=json.loads(r.get(key) or '[]')
                            except (TypeError,ValueError):r[key]=[]
                    event={'id':eventid,'kind':table,'at':r.get('at',r.get('start')), 'run_id':runid,
                           'phase':phase[0] if phase else 'test','payload':r}
                    inserted=c.execute('insert or ignore into cloud_outbox(id,kind,body) values(?,?,?)',(eventid,table,json.dumps(event)))
                    c.execute('insert into cloud_progress values(?,?) on conflict(kind) do update set last_row=excluded.last_row',(table,localrow));count+=inserted.rowcount
            if count>=10000:self.last_error='Cloud outbox reached 10,000 rows; local history retained, upload backlog waiting'
    def upload(self):
        with self.upload_lock:
            return self._upload()
    def _upload(self):
        if (self.data/'cloud-upload-hold.json').exists():
            self.last_error='Uploads paused for clock/data audit; all records retained'
            return
        cfg=self.configuration()
        if not cfg:return
        if cfg.get('url')!='https://room-ai.example.invalid/events':
            raise ValueError('Unexpected cloud destination')
        self.collect()
        with self.connect() as c:rows=c.execute('select id,body from cloud_outbox where acknowledged_at is null and id not in(select event_id from cloud_event_holds) order by rowid limit 100').fetchall()
        if not rows:
            self.last_error=None
            return
        req=urllib.request.Request(cfg['url'],data=json.dumps({'events':[json.loads(r['body']) for r in rows]}).encode(),
            headers={'Content-Type':'application/json','Authorization':'Bearer '+cfg['token'],'X-Device-ID':cfg['device_id']})
        with urllib.request.urlopen(req,timeout=15) as response:answer=json.loads(response.read())
        if answer.get('accepted')!=len(rows):raise ValueError('Cloud did not acknowledge the batch')
        acknowledged=time.time()
        with self.connect() as c:
            c.executemany('update cloud_outbox set acknowledged_at=? where id=? and acknowledged_at is null',[(acknowledged,r['id']) for r in rows])
            c.execute("insert into cloud_meta values('last_success',?) on conflict(key) do update set value=excluded.value",(str(acknowledged),))
        self.last_success=acknowledged;self.last_error=None
        return len(rows)
    def status(self):
        with self.connect() as c:
            pending=c.execute('select count(*) from cloud_outbox where acknowledged_at is null').fetchone()[0]
            ready=c.execute('select count(*) from cloud_outbox where acknowledged_at is null and id not in(select event_id from cloud_event_holds)').fetchone()[0]
            acknowledged=c.execute('select count(*) from cloud_outbox where acknowledged_at is not null').fetchone()[0]
            held=c.execute('select count(*) from cloud_event_holds').fetchone()[0]
            unstaged=0
            for table in TABLES:
                previous=c.execute('select last_row from cloud_progress where kind=?',(table,)).fetchone()
                last=previous[0] if previous else 0
                suffix=' and stop is not null' if table=='trials' else ''
                unstaged+=c.execute('select count(*) from '+table+' where rowid>?'+suffix,(last,)).fetchone()[0]
        return {'configured':bool(self.configuration()),'pending':pending,'ready_to_upload':ready,'held_for_clock_review':held,'unstaged':unstaged,'acknowledged_retained':acknowledged,'last_success':self.last_success,'error':self.last_error,
                'uploads_paused':(self.data/'cloud-upload-hold.json').exists()}
    def history(self):
        cfg=self.configuration()
        if not cfg:return {'events':[],'configured':False}
        if cfg.get('url')!='https://room-ai.example.invalid/events':raise ValueError('Unexpected cloud destination')
        req=urllib.request.Request(cfg['url'],headers={'Authorization':'Bearer '+cfg['token'],'X-Device-ID':cfg['device_id']})
        with urllib.request.urlopen(req,timeout=15) as response:return json.loads(response.read())
