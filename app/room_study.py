"""Read-only matched-clock comparisons and honest daily speech counts."""
import bisect
import json
import sqlite3
import threading
import time
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ=ZoneInfo('Asia/Kolkata')
_CACHE={}
_LOCK=threading.Lock()


def day_start(day):
    return datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp()


def merge(windows):
    out=[]
    for a,b in sorted(windows):
        if b<=a:continue
        if out and a<=out[-1][1]:out[-1]=(out[-1][0],max(b,out[-1][1]))
        else:out.append((a,b))
    return out


def overlap(left,right):
    i=j=0;out=[]
    while i<len(left) and j<len(right):
        a=max(left[i][0],right[j][0]);b=min(left[i][1],right[j][1])
        if b>a:out.append((a,b))
        if left[i][1]<right[j][1]:i+=1
        else:j+=1
    return out


def windows_for(rows,day,opening=8,closing=20):
    origin=day_start(day)
    return merge((max(opening*3600,r['at']-origin-r['observed_seconds']),
                  min(closing*3600,r['at']-origin)) for r in rows if r['observed_seconds']>0)


def within(at,windows,starts):
    i=bisect.bisect_right(starts,at)-1
    return i>=0 and windows[i][0]<=at<windows[i][1]


def slice_metrics(rows,crossings,day,windows):
    origin=day_start(day);person_seconds=0.;starts=[w[0] for w in windows]
    for r in rows:
        end=r['at']-origin;duration=r['observed_seconds'];start=end-duration
        if duration<=0:continue
        i=max(0,bisect.bisect_right(starts,start)-1);covered=0.
        while i<len(windows) and windows[i][0]<end:
            covered+=max(0.,min(end,windows[i][1])-max(start,windows[i][0]));i+=1
        person_seconds+=r['person_seconds']*min(1.,covered/duration)
    entries=sum(r['direction']=='entry' and within(r['at']-origin,windows,starts) for r in crossings)
    exits=sum(r['direction']=='exit' and within(r['at']-origin,windows,starts) for r in crossings)
    return {'person_seconds':person_seconds,'entries':entries,'exits':exits,
            'estimated_minutes':person_seconds/60/entries if entries else None}


def read_events(database,condition,start,end,trial=None):
    result={}
    with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        db.row_factory=sqlite3.Row;db.execute('begin')
        for table,columns in [('observations','at,observed_seconds,person_seconds'),('crossings','at,direction')]:
            clause=' and trial=?' if trial else ''
            args=[condition,start,end]+([trial] if trial else [])
            rows=[dict(r) for r in db.execute('select '+columns+' from '+table+
                ' where condition=? and at>=? and at<?'+clause+
                ' and id not in(select local_id from cloud_event_holds where kind=?)',args+[table])]
            grouped=defaultdict(list)
            for row in rows:grouped[datetime.fromtimestamp(row['at'],TZ).date().isoformat()].append(row)
            result[table]=grouped
    return result


def prompt_counts(database,start,end):
    by_day={}
    with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        for at,kind,outcome in db.execute('select at,kind,outcome from speech where at>=? and at<?',(start,end)):
            day=datetime.fromtimestamp(at,TZ).date().isoformat()
            item=by_day.setdefault(day,{'automatic_prompts_played':0,'followups_played':0,
                'manual_tests_played':0,'failed_or_interrupted':0,'total_completed_utterances':0})
            if outcome!='played':item['failed_or_interrupted']+=1;continue
            item['total_completed_utterances']+=1
            key='automatic_prompts_played' if kind.startswith('prompt_') else 'followups_played' if kind=='action_response' else 'manual_tests_played'
            item[key]+=1
    return by_day


def build_report(database,manifest,now=None):
    now=time.time() if now is None else now
    pairs=manifest['pairs'];start=day_start(manifest['start_date']);end=day_start(manifest['end_date'])+86400
    opening,closing=manifest.get('comparison_hours',[8,20])
    baseline=read_events(Path(manifest['baseline_database']),'A',
        day_start(min(p['silent_date'] for p in pairs)),day_start(max(p['silent_date'] for p in pairs))+86400,
        manifest['baseline_trial_id'])
    voice=read_events(database,'V',start,min(now+1,end))
    results=[];total={'matched_seconds':0.,'silent_person_seconds':0.,'voice_person_seconds':0.,
                      'silent_entries':0,'voice_entries':0}
    for pair in pairs:
        a,b=pair['silent_date'],pair['voice_date'];ar=baseline['observations'][a];br=voice['observations'][b]
        aw=windows_for(ar,a,opening,closing);bw=windows_for(br,b,opening,closing);shared=overlap(aw,bw)
        left=slice_metrics(ar,baseline['crossings'][a],a,shared)
        right=slice_metrics(br,voice['crossings'][b],b,shared)
        seconds=sum(y-x for x,y in shared)
        results.append({**pair,'silent_recorded_seconds':sum(r['observed_seconds'] for r in ar),
            'voice_recorded_seconds':sum(r['observed_seconds'] for r in br),
            'matched_seconds':seconds,'silent':left,'voice':right,
            'state':'planned' if day_start(b)>now else 'no_shared_records' if not shared else 'partial_or_available'})
        total['matched_seconds']+=seconds
        for prefix,metrics in [('silent',left),('voice',right)]:
            total[prefix+'_person_seconds']+=metrics['person_seconds'];total[prefix+'_entries']+=metrics['entries']
    for prefix in ('silent','voice'):
        n=total[prefix+'_entries'];total[prefix+'_estimated_minutes']=total[prefix+'_person_seconds']/60/n if n else None
    a,b=total['silent_estimated_minutes'],total['voice_estimated_minutes']
    total['change_percent']=(b/a-1)*100 if a and b is not None else None
    counts=prompt_counts(database,day_start(manifest['setup_date']),end)
    daily=[];day=datetime.fromisoformat(manifest['setup_date']).date();last=datetime.fromtimestamp(min(now,end-1),TZ).date()
    primary={p['voice_date'] for p in pairs}
    while day<=last:
        key=day.isoformat();rows=voice['observations'][key]
        daily.append({'date':key,'role':'setup/test' if key<manifest['start_date'] else 'closed Monday' if day.weekday()==0 else 'paired' if key in primary else 'extra retained day',
            'recorded_seconds':None if key<manifest['start_date'] else sum(r['observed_seconds'] for r in rows),
            **counts.get(key,{'automatic_prompts_played':0,'followups_played':0,'manual_tests_played':0,
                             'failed_or_interrupted':0,'total_completed_utterances':0})})
        day+=timedelta(days=1)
    audits=[];path=Path(manifest['audit_log'])
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines()[-9:]:
            try:audits.append(json.loads(line))
            except ValueError:pass
    return {'configured':True,'start_date':manifest['start_date'],'end_date':manifest['end_date'],
        'updated_at':now,'pairs':results,'totals':total,'daily_prompts':daily,'audits':audits,
        'baseline_original_estimate_minutes':manifest['baseline_estimate_minutes'],
        'checks_ist':manifest.get('checks_ist',['08:05','14:05','20:05']), 'comparison_hours':[opening,closing],
        'caveat':'Shared clock intervals only; interval-edge person-time is prorated within approximately five-second samples. Counts and crossings remain detection estimates. Completed software playback is not proof of audibility.'}


def cached_report(database,manifest_path):
    if not manifest_path.exists():return {'configured':False,'pairs':[],'daily_prompts':[],'audits':[]}
    key=(str(database),str(manifest_path),manifest_path.stat().st_mtime_ns)
    with _LOCK:
        if _CACHE.get('key')==key and time.monotonic()<_CACHE.get('expires',0):return _CACHE['value']
        result=build_report(database,json.loads(manifest_path.read_text(encoding='utf-8')))
        _CACHE.update(key=key,value=result,expires=time.monotonic()+30)
        return result
