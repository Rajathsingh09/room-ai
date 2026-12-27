import json,time,unittest,tempfile,threading
from pathlib import Path
from unittest.mock import patch,MagicMock
from room_clock import ClockGuard

class ClockTests(unittest.TestCase):
    def guard(self):
        guard=ClockGuard(boot_id='current-boot')
        guard.native_synchronized=lambda mono:False
        guard.marker=MagicMock()
        guard.marker.stat.return_value.st_uid=0
        guard.marker.stat.return_value.st_mode=0o644
        return guard
    def proof(self,**changes):
        return dict({'verified':True,'boot_id':'current-boot','source':'unit-test','checked_wall':time.time(),'checked_monotonic':time.monotonic()},**changes)
    def test_current_boot_native_sync_is_accepted(self):
        guard=self.guard();guard.native_synchronized=lambda mono:True
        self.assertTrue(guard.status()['verified'])
    def test_boot_wait_automatically_recovers_when_native_sync_arrives(self):
        guard=self.guard();guard.marker.stat.side_effect=FileNotFoundError()
        self.assertFalse(guard.status()['verified'])
        guard.cached_at=-100;guard.native_synchronized=lambda mono:True
        self.assertTrue(guard.status()['verified'])
    def test_missing_proof_is_rejected(self):
        guard=self.guard();guard.marker.stat.side_effect=FileNotFoundError()
        self.assertFalse(guard.status()['verified'])
    def test_old_boot_and_stale_proof_are_rejected(self):
        for change in ({'boot_id':'old-boot'},{'checked_monotonic':time.monotonic()-181}):
            guard=self.guard();guard.marker.read_text.return_value=json.dumps(self.proof(**change))
            self.assertFalse(guard.status()['verified'])
    def test_current_proof_accepted_but_wall_jump_rejected(self):
        guard=self.guard();guard.marker.read_text.return_value=json.dumps(self.proof())
        self.assertTrue(guard.status()['verified'])
        guard=self.guard();guard.marker.read_text.return_value=json.dumps(self.proof(checked_wall=time.time()-86400))
        self.assertFalse(guard.status()['verified'])
    def test_writable_proof_is_rejected(self):
        guard=self.guard();guard.marker.stat.return_value.st_mode=0o666
        self.assertFalse(guard.status()['verified'])
    def test_concurrent_refresh_never_publishes_temporary_false(self):
        guard=ClockGuard(boot_id='current-boot');guard.marker=MagicMock()
        guard.marker.stat.side_effect=FileNotFoundError()
        entered=threading.Event();release=threading.Event();answers=[]
        def refresh(mono):
            if not entered.is_set():
                guard.native_cached=False;entered.set()
                if not release.wait(2):raise AssertionError('test timed out')
                guard.native_cached=True
            return guard.native_cached
        guard.native_synchronized=refresh
        a=threading.Thread(target=lambda:answers.append(guard.status()['verified']))
        b=threading.Thread(target=lambda:answers.append(guard.status()['verified']))
        a.start();self.assertTrue(entered.wait(1));b.start()
        # The second reader must wait for verification, not see a transient fail.
        time.sleep(.03);self.assertEqual(answers,[])
        release.set();a.join(2);b.join(2);self.assertEqual(answers,[True,True])

if __name__=='__main__':unittest.main()
