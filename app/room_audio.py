"""Explicit audio routing. Never silently fall back to HDMI or an unknown sink."""
import argparse
import json
import os
import subprocess
import threading
import time
from pathlib import Path

BLUETOOTH_PREFIX='bluez_output.00_00_00_00_00_00'  # Offline example
DEFAULT_WIRED_SINK='alsa_output.platform-fe00b840.mailbox.stereo-fallback'
_LOCK=threading.RLock()
_SETTINGS=None
_SIGNATURE=None
_SINK=None
_SINK_AT=0.
_SINK_SIGNATURE=None

def settings_path():
    return Path(os.environ.get('ROOM_AI_DATA',str(Path.home()/'.local/share/room-ai-experiment')))/'audio-output.json'

def settings():
    global _SETTINGS,_SIGNATURE
    path=settings_path()
    try:signature=(str(path),path.stat().st_mtime_ns)
    except OSError:signature=(str(path),None)
    with _LOCK:
        if _SETTINGS is not None and signature==_SIGNATURE:return dict(_SETTINGS)
        if signature[1] is None:
            value={'transport':'bluetooth','label':'boAt Orion'}
        else:
            try:value=json.loads(path.read_text(encoding='utf-8'))
            except (OSError,ValueError):value={'transport':'unavailable','label':'Invalid audio configuration'}
        if value.get('transport') not in ('bluetooth','wired_analog'):
            value={'transport':'unavailable','label':'Invalid audio configuration'}
        _SETTINGS=value;_SIGNATURE=signature
        return dict(value)

def clear_cache():
    global _SINK,_SINK_AT,_SINK_SIGNATURE,_SETTINGS,_SIGNATURE
    with _LOCK:
        _SINK=None;_SINK_AT=0.;_SINK_SIGNATURE=None;_SETTINGS=None;_SIGNATURE=None

def select_sink(nodes,cfg):
    transport=cfg.get('transport')
    for node in nodes:
        props=node.get('info',{}).get('props',{})
        name=props.get('node.name','')
        if props.get('media.class')!='Audio/Sink':continue
        if transport=='bluetooth':
            matched=name.startswith(BLUETOOTH_PREFIX)
        elif transport=='wired_analog':
            # A Pi headphone sink stays present even with no plug inserted.
            card=props.get('api.alsa.card.name',props.get('alsa.card_name',''))
            matched=name==cfg.get('sink_name',DEFAULT_WIRED_SINK) or (
                name.startswith('alsa_output.') and card=='bcm2835 Headphones')
        else:matched=False
        if matched:return {'id':node['id'],'name':name,'transport':transport,
                           'label':cfg.get('label','Gallery audio')}
    return None

def speaker(refresh=False,runner=None):
    global _SINK,_SINK_AT,_SINK_SIGNATURE
    cfg=settings();signature=(cfg.get('transport'),cfg.get('sink_name'),cfg.get('label'))
    with _LOCK:
        now=time.monotonic()
        if _SINK is not None and not refresh and now-_SINK_AT<3 and signature==_SINK_SIGNATURE:
            return dict(_SINK)
        _SINK=None
        try:
            result=(runner or run)(['pw-dump'])
            if result.returncode==0:_SINK=select_sink(json.loads(result.stdout),cfg)
        except (OSError,ValueError,subprocess.SubprocessError):pass
        _SINK_AT=now;_SINK_SIGNATURE=signature
        return dict(_SINK) if _SINK else None

def run(args,timeout=6):
    return subprocess.run(args,capture_output=True,text=True,timeout=timeout)

def output_status(sink=None):
    cfg=settings();wired=cfg.get('transport')=='wired_analog'
    return {'transport':cfg.get('transport'),'label':cfg.get('label','Gallery audio'),
            'sink_ready':bool(sink),'sink_name':sink.get('name') if sink else None,
            'plug_detection_supported':False if wired else None,
            'operator_confirmed':bool(cfg.get('operator_confirmed',False)),
            'audibility_verified':False,
            'note':('AUX output readiness does not prove the speaker is plugged in, powered or audible.'
                    if wired else 'Bluetooth output availability is not an acoustic listening test.')}

def voice_allowed():
    cfg=settings()
    return cfg.get('transport')=='bluetooth' or (cfg.get('transport')=='wired_analog' and bool(cfg.get('operator_confirmed')))

def confirm_wired():
    cfg=settings()
    if cfg.get('transport')!='wired_analog':raise ValueError('Wired output is not configured')
    cfg.update(operator_confirmed=True,confirmed_at=time.time())
    path=settings_path();temp=path.with_suffix('.new')
    temp.write_text(json.dumps(cfg,indent=2),encoding='utf-8');os.replace(temp,path)
    clear_cache()

def select_default():
    sink=speaker(refresh=True)
    if not sink:raise RuntimeError('Configured wired output is not ready')
    for args in (['wpctl','set-default',str(sink['id'])],['wpctl','set-mute',str(sink['id']),'0']):
        if run(args).returncode:raise RuntimeError('Could not select wired audio output')
    return sink

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--select-wired',action='store_true')
    args=parser.parse_args()
    if args.select_wired:
        if settings().get('transport')!='wired_analog':raise SystemExit('Wired routing is not configured')
        for attempt in range(10):
            try:
                sink=select_default();print('Wired audio output selected: '+sink['name']);break
            except RuntimeError:
                if attempt==9:raise
                time.sleep(2)
