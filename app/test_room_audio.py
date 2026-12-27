import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import room_audio as audio

def sink(ident,name,card=''):
    return {'id':ident,'info':{'props':{'media.class':'Audio/Sink','node.name':name,
                                      'api.alsa.card.name':card}}}

class AudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{'ROOM_AI_DATA':self.tmp.name});self.env.start()
        audio.clear_cache()
    def tearDown(self):
        audio.clear_cache();self.env.stop();self.tmp.cleanup()
    def write(self,value):
        (Path(self.tmp.name)/'audio-output.json').write_text(json.dumps(value),encoding='utf-8')
        audio.clear_cache()
    def test_missing_config_preserves_known_bluetooth(self):
        self.assertEqual(audio.settings()['transport'],'bluetooth')
        self.assertTrue(audio.voice_allowed())
    def test_wired_prefers_headphones_not_hdmi_or_bluetooth(self):
        cfg={'transport':'wired_analog','label':'Honeywell'}
        nodes=[sink(1,'alsa_output.hdmi'),sink(2,audio.BLUETOOTH_PREFIX+'.a2dp-sink'),
               sink(3,audio.DEFAULT_WIRED_SINK,'bcm2835 Headphones')]
        self.assertEqual(audio.select_sink(nodes,cfg)['id'],3)
        self.assertIsNone(audio.select_sink(nodes[:2],cfg))
    def test_stable_card_identity_survives_node_name_change(self):
        result=audio.select_sink([sink(9,'alsa_output.renamed.stereo','bcm2835 Headphones')],{'transport':'wired_analog'})
        self.assertEqual(result['id'],9)
    def test_capture_source_never_selected(self):
        node=sink(3,audio.DEFAULT_WIRED_SINK);node['info']['props']['media.class']='Audio/Source'
        self.assertIsNone(audio.select_sink([node],{'transport':'wired_analog'}))
    def test_wired_sink_is_not_plug_confirmation(self):
        self.write({'transport':'wired_analog'})
        state=audio.output_status({'id':75,'name':audio.DEFAULT_WIRED_SINK})
        self.assertTrue(state['sink_ready']);self.assertFalse(state['operator_confirmed'])
        self.assertFalse(state['plug_detection_supported']);self.assertFalse(state['audibility_verified'])
        self.assertFalse(audio.voice_allowed())
    def test_confirmation_persists_across_cache_reset(self):
        self.write({'transport':'wired_analog'})
        audio.confirm_wired();audio.clear_cache()
        self.assertTrue(audio.settings()['operator_confirmed']);self.assertTrue(audio.voice_allowed())
    def test_cannot_confirm_bluetooth_as_wired(self):
        with self.assertRaises(ValueError):audio.confirm_wired()
    def test_corrupt_config_fails_quiet(self):
        (Path(self.tmp.name)/'audio-output.json').write_text('{broken')
        self.assertFalse(audio.voice_allowed())
        self.assertIsNone(audio.select_sink([sink(2,audio.BLUETOOTH_PREFIX)],audio.settings()))
    def test_cache_and_forced_refresh(self):
        self.write({'transport':'wired_analog'})
        result=subprocess.CompletedProcess([],0,json.dumps([sink(5,audio.DEFAULT_WIRED_SINK)]),'')
        with patch.object(audio,'run',return_value=result) as run:
            self.assertEqual(audio.speaker()['id'],5);self.assertEqual(audio.speaker()['id'],5)
            self.assertEqual(run.call_count,1)
            audio.speaker(refresh=True);self.assertEqual(run.call_count,2)
    def test_expired_cached_sink_is_rediscovered(self):
        self.write({'transport':'wired_analog'})
        a=subprocess.CompletedProcess([],0,json.dumps([sink(5,audio.DEFAULT_WIRED_SINK)]),'')
        b=subprocess.CompletedProcess([],0,json.dumps([sink(8,audio.DEFAULT_WIRED_SINK)]),'')
        with patch.object(audio,'run',side_effect=[a,b]),patch.object(audio.time,'monotonic',side_effect=[1,5]):
            self.assertEqual(audio.speaker()['id'],5);self.assertEqual(audio.speaker()['id'],8)
    def test_default_selection_only_uses_resolved_sink(self):
        self.write({'transport':'wired_analog'})
        with patch.object(audio,'speaker',return_value={'id':75,'name':audio.DEFAULT_WIRED_SINK}), \
             patch.object(audio,'run',return_value=subprocess.CompletedProcess([],0,'','')) as run:
            audio.select_default()
        self.assertEqual(run.call_args_list[0].args[0],['wpctl','set-default','75'])
        self.assertEqual(run.call_args_list[1].args[0],['wpctl','set-mute','75','0'])

if __name__=='__main__':unittest.main()
