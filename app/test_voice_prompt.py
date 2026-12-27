import unittest
from unittest.mock import patch
import experiment_hardware as hw

class Stop(Exception):
    pass

class PromptTests(unittest.TestCase):
    def test_engagement_rules_require_a_clear_response_hook(self):
        with patch('experiment_hardware.post',side_effect=Stop) as post:
            with self.assertRaises(Stop):
                hw.sentence({'condition':'C','approximate_people':1,'language':'English',
                             'engagement_moment':'fresh_arrival','creative_topic':'look for a pattern'},[])
        system=post.call_args.args[1]['systemInstruction']['parts'][0]['text']
        dynamic=post.call_args.args[1]['contents'][0]['parts'][0]['text']
        self.assertIn('answer or act on immediately',system)
        self.assertIn('Fresh arrival after a quiet room',dynamic)
    def generate(self,line,language='English'):
        answer={'candidates':[{'content':{'parts':[{'text':line}]}}]}
        with patch.object(hw,'post',return_value=answer):
            return hw.sentence({'condition':'B','approximate_people':2,'language':language},[])

    def test_number_condition_requires_actual_count(self):
        result=self.generate('Blue looks dramatic today!')
        self.assertIn('2',result)
        self.assertEqual(result.origin,'validated_number_fallback')
        self.assertEqual(self.generate('About 2 here; how many pairs?'),'About 2 here; how many pairs?')

    def test_kanglish_requires_both_scripts(self):
        repaired=self.generate('About 2 here; how many pairs?','Kanglish')
        self.assertRegex(repaired,r'[\u0C80-\u0CFF]')
        self.assertRegex(repaired,r'[A-Za-z]')
        self.generate('ಸುಮಾರು 2 people; ಎಷ್ಟು pairs?','Kanglish')

    def test_missing_count_gets_one_repair_even_when_length_and_language_are_valid(self):
        def answer(line):return {'candidates':[{'content':{'parts':[{'text':line}]}}]}
        with patch.object(hw,'post',side_effect=[answer('You there, how many pairs can you form?'),answer('About 2 here; how many pairs?')]) as post:
            result=hw.sentence({'condition':'B','approximate_people':2,'language':'English'},[])
        self.assertEqual(post.call_count,2)
        self.assertEqual(result.origin,'gemini_repaired')

    def test_wrong_count_is_not_accepted_and_fallbacks_keep_the_snapshot_count(self):
        for language in ('English','Kannada','Kanglish'):
            for count in (1,2,11,20):
                text=hw.number_prompt_fallback({'approximate_people':count,'language':language},[])
                self.assertRegex(text,r'(?<!\d)'+str(count)+r'(?!\d)')
                self.assertLessEqual(len(text.split()),12)
                if language!='English':self.assertRegex(text,r'[\u0C80-\u0CFF]')
                if language=='Kanglish':self.assertRegex(text,r'[A-Za-z]')
        result=self.generate('About 12 here; how many pairs?')
        self.assertRegex(result,r'(?<!\d)2(?!\d)')

    def test_kannada_numeral_is_a_valid_observed_count(self):
        result=self.generate('ಸುಮಾರು ೨ ಮಂದಿ, ಎಷ್ಟು ಜೋಡಿಗಳು?','Kannada')
        self.assertEqual(result.origin,'gemini')

    def test_recent_translation_instruction_is_sent(self):
        answer={'candidates':[{'content':{'parts':[{'text':'About 2 here; how many pairs?'}]}}]}
        with patch.object(hw,'post',return_value=answer) as post:
            hw.sentence({'condition':'B','approximate_people':2,'language':'English'},[])
        self.assertIn('translate a previous challenge',post.call_args.args[1]['systemInstruction']['parts'][0]['text'])

    def test_c_context_keeps_colour_for_direct_address_not_clothing_hunt(self):
        answer={'candidates':[{'content':{'parts':[{'text':'Could working backwards unlock your next idea?'}]}}]}
        with patch.object(hw,'post',return_value=answer) as post:
            hw.sentence({'condition':'C','approximate_people':2,'language':'English',
                         'approximate_clothing_colours':{'blue':1},'addressed_colour':'blue','creative_topic':'work backwards'},[])
        request=post.call_args.args[1]['contents'][0]['parts'][0]['text']
        self.assertIn('"addressed_colour": "blue"',request)
        self.assertIn('address them by that colour first',request)
        self.assertIn('not a clothing search',request)
        self.assertIn('Task C',request)

    def test_colour_address_is_removed_when_ambiguous_or_unobserved(self):
        answer={'candidates':[{'content':{'parts':[{'text':'You there, what happens if you start backwards?'}]}}]}
        for colours,chosen in [({'blue':2},'blue'),({},'red'),({'blue':1},'invented')]:
            with patch.object(hw,'post',return_value=answer) as post:
                hw.sentence({'condition':'C','approximate_people':2,'language':'English',
                             'approximate_clothing_colours':colours,'addressed_colour':chosen},[])
            request=post.call_args.args[1]['contents'][0]['parts'][0]['text']
            self.assertIn('"addressed_colour": null',request)

    def test_personal_address_respects_unknown_progress_and_solitary_visitors(self):
        with patch.object(hw,'post',side_effect=Stop) as post:
            with self.assertRaises(Stop):
                hw.sentence({'condition':'C','approximate_people':1,'language':'English',
                             'engagement_moment':'settled_dwell'},[])
        body=post.call_args.args[1]
        rules=body['systemInstruction']['parts'][0]['text']
        self.assertIn('never like background radio',rules)
        self.assertIn('do not invent a partner',rules)
        self.assertIn('progress is not observed',rules)
        self.assertIn('Do not read elapsed seconds aloud',rules)
        self.assertIn('metaphors only',rules)
        self.assertIn('room has remained occupied',body['contents'][0]['parts'][0]['text'])

    def test_one_bounded_repair_shortens_an_overlong_direct_address(self):
        def answer(line):return {'candidates':[{'content':{'parts':[{'text':line}]}}]}
        long='In blue? Yes, you, welcome! Ready to work backwards? What is the last step first?'
        short='In blue? Yes, you! Ready to try working backwards?'
        with patch.object(hw,'post',side_effect=[answer(long),answer(short)]) as post:
            result=hw.sentence({'condition':'C','approximate_people':1,'language':'English',
                'approximate_clothing_colours':{'blue':1},'addressed_colour':'blue'},[])
        self.assertEqual(result,short)
        self.assertEqual(post.call_count,2)

    def test_repair_corrects_kanglish_script_without_unbounded_retry(self):
        def answer(line):return {'candidates':[{'content':{'parts':[{'text':line}]}}]}
        with patch.object(hw,'post',side_effect=[answer('You, try swalpa backwards!'),answer('ನೀವು, try ಸ್ವಲ್ಪ backwards!')]) as post:
            self.assertEqual(hw.sentence({'condition':'C','language':'Kanglish'},[]),'ನೀವು, try ಸ್ವಲ್ಪ backwards!')
        self.assertEqual(post.call_count,2)
        with patch.object(hw,'post',return_value=answer(' '.join(['word']*15))) as post:
            with self.assertRaises(ValueError):hw.sentence({'condition':'C','language':'English'},[])
        self.assertEqual(post.call_count,2)
