"""Stream Gemini TTS PCM to the configured sink without waiting for full synthesis.

Uses Google's documented Interactions SSE audio deltas. No microphone or image
is sent. Audio is memory-only. An interrupted/partial utterance is not retried.
"""
import base64
import json
import queue
import subprocess
import threading
import time
from experiment_hardware import google_response, speaker, speaker_volume, run


VOICE_DIRECTION = ('Speak in a natural Indian accent, like a warm Bengaluru host. '
                   'Use natural Kannada pronunciation and smooth Kannada-English code switching. '
                   'Begin softly, stay relaxed, never shout or use a dramatic opening. '
                   'Read only the following words, not these instructions: ')
FADE_SECONDS = 1.0


def onset_gain(position):
    """Continuous gentle fade across chunks: 5% of target to full in one second."""
    import numpy as np
    progress=np.clip(position/(24000*FADE_SECONDS),0,1)
    smooth=progress*progress*(3-2*progress)
    return (.05+.95*smooth)*np.clip(position/(24000*.04),0,1)


def audio_chunks(line,cancel,metrics,model='gemini-3.1-flash-tts-preview'):
    body={'model':model,'input':VOICE_DIRECTION+line,
          'response_format':{'type':'audio'},
          'generation_config':{'speech_config':[{'voice':'Kore'}]},'stream':True}
    start=time.monotonic();total=0;completed=False;fields=[]
    with google_response('/v1beta/interactions',body,
                         {'Api-Revision':'2026-05-20','Accept':'text/event-stream'},20) as response:
        for raw in response:
            if cancel(): raise ValueError('Context changed during voice generation')
            if time.monotonic()-start>45: raise TimeoutError('Voice stream exceeded deadline')
            line=raw.decode('utf-8').rstrip('\r\n')
            if line.startswith('data:'): fields.append(line[5:].strip())
            if line or not fields: continue
            payload='\n'.join(fields);fields=[]
            if payload=='[DONE]': completed=True;break
            event=json.loads(payload)
            if event.get('event_type')=='interaction.completed': completed=True
            if event.get('event_type') in ('error','interaction.failed'):
                raise RuntimeError('Gemini stream reported failure')
            delta=event.get('delta',{})
            if event.get('event_type')!='step.delta' or delta.get('type')!='audio' or not delta.get('data'):continue
            if delta.get('mime_type','audio/l16').split(';')[0] not in ('audio/l16','audio/pcm'):
                raise ValueError('Unsupported streaming audio format')
            pcm=base64.b64decode(delta['data'],validate=True)
            if pcm.startswith(b'RIFF'): raise ValueError('Expected headerless PCM, received WAV')
            total+=len(pcm)
            if total>24000*2*20: raise ValueError('Voice exceeds twenty seconds')
            metrics.setdefault('tts_first_audio_seconds',time.monotonic()-start)
            yield pcm
    if not total or not completed: raise RuntimeError('Incomplete Gemini audio stream')
    metrics['tts_total_seconds']=time.monotonic()-start


def stream_speech(line,target,cancel,state,metrics,source=None):
    sink=speaker()
    sink, volume=speaker_volume(sink)
    if not sink or volume is None: raise ValueError('Configured audio output unavailable')
    # Validate the sink before applying the target and per-stream soft onset.
    if 'MUTED' in volume: raise ValueError('Speaker is muted')
    import re, struct
    match=re.search(r'Volume: ([\d.]+)',volume)
    if not match: raise ValueError('Speaker volume could not be read')
    # The calculated target owns the configured output while speech is played.
    # The exact-zero keep-alive remains inaudible at any node volume.
    packets=queue.Queue(maxsize=12);done=threading.Event();errors=[]
    def cancelled(): return done.is_set() or cancel()
    def produce():
        try:
            for chunk in (source or audio_chunks)(line,cancelled,metrics):
                while not cancelled():
                    try:packets.put(chunk,timeout=.2);break
                    except queue.Full:pass
        except Exception as e: errors.append(e)
        finally:
            while not done.is_set():
                try:packets.put(None,timeout=.2);break
                except queue.Full:pass
    threading.Thread(target=produce,daemon=True).start()
    proc=None;start=time.monotonic();samples_sent=0;remainder=b''
    try:
        while True:
            if cancelled(): raise ValueError('Speech context is no longer current')
            if time.monotonic()-start>65: raise TimeoutError('Speech playback deadline exceeded')
            try:pcm=packets.get(timeout=.15)
            except queue.Empty:continue
            if pcm is None:break
            if proc is None:
                if cancel():raise ValueError('Stale audio discarded')
                # Set the visible output target. PCM fades from 5% to target over 1 s.
                changed=run(['wpctl','set-volume',str(sink['id']),str(target)])
                if changed.returncode:raise RuntimeError('Could not set speech output volume')
                proc=subprocess.Popen(['pw-play','--raw','--rate','24000','--channels','1','--format','s16',
                                       '--target',sink['name'],'-'],stdin=subprocess.PIPE,bufsize=0,
                                      stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                metrics['playback_started']=time.monotonic();state(True)
            import numpy as np, select, os
            pcm=remainder+pcm;remainder=pcm[len(pcm)//2*2:];pcm=pcm[:len(pcm)//2*2]
            samples=np.frombuffer(pcm,dtype='<i2').astype(np.float32)
            position=np.arange(len(samples))+samples_sent
            scaled=(samples*onset_gain(position)).clip(-32768,32767).astype('<i2').tobytes()
            samples_sent+=len(samples)
            view=memoryview(scaled);os.set_blocking(proc.stdin.fileno(),False)
            while view:
                if cancelled():raise ValueError('Speech stopped: context changed')
                if proc.poll() is not None:raise RuntimeError('Audio playback stopped')
                if time.monotonic()-start>65:raise TimeoutError('Playback stalled')
                if not select.select([], [proc.stdin], [], .15)[1]:continue
                try:
                    n=os.write(proc.stdin.fileno(),view);view=view[n:]
                    if n>0:
                        metrics['audio_bytes_written']=metrics.get('audio_bytes_written',0)+n
                        if 'audio_started_ns' not in metrics:
                            metrics['audio_started_ns']=time.monotonic_ns()
                            metrics['audio_started']=metrics['audio_started_ns']/1e9
                            metrics['audio_started_utc_ns']=time.time_ns()
                except BlockingIOError:pass
        if errors:raise errors[0]
        if not proc:raise RuntimeError('No speech audio received')
        proc.stdin.close()
        while proc.poll() is None:
            if cancel() or time.monotonic()-start>65:raise ValueError('Speech interrupted')
            time.sleep(.1)
        if proc.returncode:raise RuntimeError('Audio playback failed')
        metrics['audio_seconds']=samples_sent/24000
        metrics['effective_target']=target
        metrics['playback_completed']=True
        return metrics
    finally:
        done.set()
        if proc and proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=2)
            except subprocess.TimeoutExpired:proc.kill()
        if 'audio_started_ns' in metrics:
            metrics['player_ended_ns']=time.monotonic_ns()
        state(False)
