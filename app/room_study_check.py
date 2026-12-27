"""Independent read-only study checks. Never pause recording or play audio."""
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from room_study import TZ, day_start, prompt_counts



def audit(database,manifest,status,now):
    local=datetime.fromtimestamp(now,TZ);day=local.date().isoformat();start=day_start(day)
    open_hour,close_hour=(manifest.get('comparison_hours',[8,20]) if day>=manifest.get('hours_effective_date','') else (8,20))
    errors=[];warnings=[];inside=open_hour<=local.hour<close_hour and local.weekday() not in manifest.get('closed_weekdays',[0])
    with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        duration,persons,last=db.execute('''select coalesce(sum(observed_seconds),0),coalesce(sum(person_seconds),0),max(at)
            from observations where condition='V' and at>=? and at<? and id not in
            (select local_id from cloud_event_holds where kind='observations')''',(start+open_hour*3600,min(now+1,start+close_hour*3600+30))).fetchone()
        counts=dict(db.execute("select direction,count(*) from crossings where condition='V' and at>=? and at<? and id not in(select local_id from cloud_event_holds where kind='crossings') group by direction",(start+open_hour*3600,min(now+1,start+close_hour*3600+30))))
        played=db.execute("select max(at) from speech where at>=? and kind like 'prompt_%' and outcome='played'",(start,)).fetchone()[0]
    prompts=prompt_counts(database,start,start+86400).get(day,{'automatic_prompts_played':0,'followups_played':0,'manual_tests_played':0,'failed_or_interrupted':0,'total_completed_utterances':0})
    if not status:errors.append('Pi control service did not answer; recording status cannot be verified')
    else:
        measurement=status.get('measurement',{});cloud=status.get('cloud_sync',{});audio=status.get('audio_output',{})
        if not measurement.get('clock',{}).get('verified'):errors.append('Clock is unverified')
        if inside:
            if not status.get('camera_ok') or not status.get('detection_fresh'):errors.append('Camera/detection unavailable')
            if not last or now-last>30:errors.append('No fresh saved voice-mode measurements')
            if status.get('silent_observer') or measurement.get('voice_disabled'):errors.append('Voice is disabled during the voice phase')
        if cloud.get('error'):warnings.append('Cloud upload error: '+str(cloud['error'])[:160])
        if cloud.get('uploads_paused'):warnings.append('Cloud uploads are paused')
        if cloud.get('ready_to_upload',0)>1000:warnings.append('Upload-ready backlog exceeds 1000 events')
        if not audio.get('sink_ready'):warnings.append('Configured speaker output unavailable')
        if inside and persons>=300 and not prompts['automatic_prompts_played']:warnings.append('Detected person-time but no completed automatic prompts today')
        if inside and status.get('people',0)>0 and played and now-played>600:warnings.append('No completed automatic prompt for over ten minutes while someone is currently detected')
        limits=status.get('volume_logic',{})
        if limits.get('floor')!=50 or limits.get('ceiling')!=80 or not status.get('adaptive_volume'):warnings.append('Adaptive 50–80% volume setting changed')
    entries=counts.get('entry',0)
    return {'at':now,'at_ist':local.isoformat(),'date':day,'severity':'ERROR' if errors else 'WARN' if warnings else 'OK',
        'errors':errors,'warnings':warnings,'recorded_seconds':duration,'person_seconds':persons,
        'entries':entries,'exits':counts.get('exit',0),'estimated_minutes':persons/60/entries if entries else None,
        'latest_observation_at':last,'prompts':prompts,
        'camera_ok':status.get('camera_ok') if status else None,
        'voice_timing':status.get('voice_timing') if status else None,
        'cloud':{k:status.get('cloud_sync',{}).get(k) for k in ('ready_to_upload','held_for_clock_review','unstaged','last_success','error')} if status else {},
        'audibility':'Software playback/output readiness only; no acoustic verification'}
