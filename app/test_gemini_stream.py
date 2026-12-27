import base64
import io
import json
import unittest
from contextlib import nullcontext
from unittest.mock import patch
from gemini_stream import audio_chunks, onset_gain, VOICE_DIRECTION
import numpy as np

def event(data):return ('data: '+json.dumps(data)+'\n\n').encode()
def stream(completed=True,mime='audio/l16',data=b'\0\0'*20):
    result=event({'event_type':'step.delta','delta':{'type':'audio','mime_type':mime,
                                                        'data':base64.b64encode(data).decode()}})
    if completed:result+=event({'event_type':'interaction.completed'})
    return io.BytesIO(result)

class StreamingTests(unittest.TestCase):
    def test_gentle_onset_continuous_and_bounded(self):
        gain=onset_gain(np.arange(72000))
        self.assertEqual(gain[0],0)
        self.assertLess(gain[2400],.1)
        self.assertAlmostEqual(gain[24000],1)
        self.assertTrue(np.all(np.diff(gain)>=0))
        self.assertTrue(np.all(gain<=1))
        np.testing.assert_equal(gain[30000:40000],onset_gain(np.arange(30000,40000)))
        self.assertIn('Indian accent',VOICE_DIRECTION)
    def read(self,response,cancel=lambda:False):
        metrics={}
        with patch('gemini_stream.google_response',return_value=nullcontext(response)):
            chunks=list(audio_chunks('Test.',cancel,metrics))
        return chunks,metrics
    def test_completed_stream(self):
        chunks,metrics=self.read(stream())
        self.assertEqual(b''.join(chunks),b'\0\0'*20)
        self.assertIn('tts_first_audio_seconds',metrics)
        self.assertIn('tts_total_seconds',metrics)
    def test_incomplete_stream_not_success(self):
        with self.assertRaises(RuntimeError):self.read(stream(False))
    def test_wrong_format_rejected(self):
        with self.assertRaises(ValueError):self.read(stream(mime='audio/mpeg'))
    def test_wav_rejected(self):
        with self.assertRaises(ValueError):self.read(stream(data=b'RIFFnotraw'))
    def test_stale_context_rejected(self):
        with self.assertRaises(ValueError):self.read(stream(),lambda:True)

if __name__=='__main__':unittest.main()
