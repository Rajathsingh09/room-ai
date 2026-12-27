"""Fail-visible measurement clock guard; preview remains available while waiting."""
import json,time,subprocess,threading
try:import pwd
except ImportError:pwd=None
from pathlib import Path

class ClockGuard:
    def __init__(self,marker=None,boot_id=None):
        self.marker=Path(marker or '/run/room-ai-time/verified.json')
        try:self.boot_id=boot_id or Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        except OSError:self.boot_id='unavailable'
        self.cached=None;self.cached_at=-100.
        self.native_cached=False;self.native_checked_at=-100.
        self.lock=threading.RLock()
    def native_synchronized(self,mono):
        if mono-self.native_checked_at<10:return self.native_cached
        self.native_checked_at=mono;self.native_cached=False
        try:
            proof=Path('/run/systemd/timesync/synchronized').stat()
            # Debian's NTP service runs as systemd-timesync, not as root.
            owners={0}
            if pwd is not None:owners.add(pwd.getpwnam('systemd-timesync').pw_uid)
            if proof.st_uid not in owners or proof.st_mode & 0o022:return False
            answer=subprocess.run(['timedatectl','show','-p','NTPSynchronized','--value'],capture_output=True,text=True,timeout=2)
            self.native_cached=answer.returncode==0 and answer.stdout.strip()=='yes'
        except (OSError,KeyError,subprocess.SubprocessError):pass
        return self.native_cached
    def status(self):
        # Capture, detection and HTTP handlers share this guard. Never publish
        # the refresh-in-progress native_cached=False as a failed clock proof.
        with self.lock:return self._status()
    def _status(self):
        mono=time.monotonic()
        if self.cached is not None and mono-self.cached_at<.5:return dict(self.cached)
        result={'verified':False,'reason':'Waiting for boot-time clock verification','source':None}
        if self.native_synchronized(mono):
            result={'verified':True,'reason':'Clock verified','source':'systemd-timesyncd (this boot)','ntp_synchronized':True}
            self.cached=result;self.cached_at=mono
            return dict(result)
        try:
            stat=self.marker.stat()
            if stat.st_uid!=0 or stat.st_mode & 0o022:raise ValueError('Clock proof is not root-protected')
            proof=json.loads(self.marker.read_text())
            age=mono-proof['checked_monotonic']
            if not proof.get('verified') or proof['boot_id']!=self.boot_id:raise ValueError('Clock proof belongs to another boot or is invalid')
            if age<0 or age>180:raise ValueError('Clock verification is stale')
            if abs(time.time()-(proof['checked_wall']+age))>3:raise ValueError('System clock jumped after verification')
            result={'verified':True,'reason':'Clock verified','source':proof['source'],'age_seconds':round(age,1)}
        except (OSError,ValueError,KeyError,TypeError) as e:
            if isinstance(e,ValueError):result['reason']=str(e)
        self.cached=result;self.cached_at=mono
        return dict(result)
