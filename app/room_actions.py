"""Short, local raised-hand windows and same-voice response preparation."""
import threading
import time
from collections import OrderedDict
from gemini_stream import audio_chunks
from experiment_core import Tracker


ASKS={
    'English':[
        'Puzzle cracked? Raise one hand and hold—detective roll call!',
        'Solved something? Raise one hand and hold, puzzle superstar!',
        'Cracked a puzzle? One hand up—hold for detective inspection!'],
    'Kannada':[
        'ಒಗಟು ಬಿಡಿಸಿದ್ದೀರಾ? ಒಂದು ಕೈ ಎತ್ತಿ ಹಿಡಿಯಿರಿ, ಪತ್ತೇದಾರರೇ!',
        'ಉತ್ತರ ಸಿಕ್ಕಿತಾ? ಒಂದು ಕೈ ಎತ್ತಿ ಹಿಡಿಯಿರಿ, ನೋಡೋಣ!',
        'ಒಗಟು ಬಿಡಿಸಿದವರು ಒಂದು ಕೈ ಎತ್ತಿ ಹಿಡಿಯಿರಿ, ಶಾಬಾಶ್!'],
    'Kanglish':[
        'Puzzle solve ಆಯ್ತಾ? ಒಂದು hand ಎತ್ತಿ hold ಮಾಡಿ, detectives!',
        'Answer ಸಿಕ್ಕಿತಾ? ಒಂದು ಕೈ ಎತ್ತಿ hold ಮಾಡಿ, superstars!',
        'Puzzle cracked ಆಯ್ತಾ? ಒಂದು hand up, ಸ್ವಲ್ಪ hold ಮಾಡಿ!']}

REPLIES={
    'English':('I spotted raised hands—share a clue, not the answer!',
               "I couldn't confirm raised hands; keep puzzling, no pressure!"),
    'Kannada':('ಎತ್ತಿದ ಕೈಗಳು ಕಂಡವು! ಸುಳಿವು ಹಂಚಿಕೊಳ್ಳಿ, ಉತ್ತರ ಬೇಡ!',
               'ಎತ್ತಿದ ಕೈಗಳು ಸ್ಪಷ್ಟವಾಗಿ ಕಾಣಲಿಲ್ಲ. ಪರವಾಗಿಲ್ಲ, ಪ್ರಯತ್ನ ಮುಂದುವರಿಸಿ!'),
    'Kanglish':('Hands ಕಂಡವು! ಒಂದು clue share ಮಾಡಿ, answer ಬೇಡ!',
               'Hands ಸ್ಪಷ್ಟವಾಗಿ ಕಾಣಲಿಲ್ಲ. No pressure, puzzle ಮುಂದುವರಿಸಿ!')}


class VoiceCache:
    """Only generated phrases; bounded RAM, no images or microphone recording."""
    def __init__(self):
        self.items=OrderedDict();self.pending=set();self.lock=threading.Lock()

    def prepare(self,lines,stop):
        def work():
            for line in lines:
                if stop():break
                with self.lock:
                    if line in self.items or line in self.pending:continue
                    self.pending.add(line)
                try:
                    metrics={};pcm=b''.join(audio_chunks(line,stop,metrics))
                    with self.lock:
                        self.items[line]=pcm
                        while len(self.items)>24 or sum(map(len,self.items.values()))>12*1024*1024:
                            self.items.popitem(last=False)
                except Exception:pass # Normal speech path reports errors, no secrets logged.
                finally:
                    with self.lock:self.pending.discard(line)
        threading.Thread(target=work,daemon=True).start()

    def chunks(self,line,cancel,metrics):
        with self.lock:pcm=self.items.get(line)
        if pcm is None:
            yield from audio_chunks(line,cancel,metrics)
            return
        metrics.update(tts_first_audio_seconds=0.,tts_total_seconds=0.,voice_cache_hit=True)
        for offset in range(0,len(pcm),4800):
            if cancel():raise ValueError('Prepared reply is no longer relevant')
            yield pcm[offset:offset+4800]


def observe_hands(detector,frame_source,cancel,update,duration=8):
    """Approximate simultaneous raised people, not unique visitors or solved puzzles."""
    start=time.monotonic();previous=0.;samples=0;peak=0;tracker=Tracker()
    while time.monotonic()-start<duration and not cancel():
        frame,at=frame_source()
        if frame is None or at==previous or time.monotonic()-at>2:
            time.sleep(.05);continue
        previous=at;t=time.monotonic()
        detections=detector.infer(frame,.5)
        if cancel():break
        tracks,_=tracker.update(detections,time.monotonic())
        count=sum(t.raised for t in tracks)
        peak=max(peak,count);samples+=1
        update({'peak':peak,'samples':samples,'remaining':max(0,round(duration-(time.monotonic()-start),1))})
        time.sleep(max(0,1-(time.monotonic()-t)))
    return {'peak':peak,'samples':samples,'completed':samples>=4 and not cancel()}
