import unittest
from experiment_core import Tracker, gate_side, crosses_segment, dwell_estimate, inside

GATE=[[.1,.5],[.9,.5],[.5,.8]]
def person(y,x=.5,hand=False):
    return {'box':[x-.08,y-.25,x+.08,y], 'hand_up':hand}

class GeometryTests(unittest.TestCase):
    def test_inside(self):
        self.assertTrue(inside((.5,.6),[.1,.1,.8,.8]))
        self.assertFalse(inside((.9,.6),[.1,.1,.8,.8]))
    def test_gate(self):
        self.assertEqual(gate_side((.5,.7),GATE),1)
        self.assertEqual(gate_side((.5,.3),GATE),-1)
        self.assertEqual(gate_side((.5,.5),GATE),0)
        self.assertTrue(crosses_segment((.5,.3),(.5,.7),GATE))
        self.assertFalse(crosses_segment((.99,.3),(.99,.7),GATE))
    def test_initial_appearance_is_not_entry(self):
        tracker=Tracker()
        for t in range(4): self.assertEqual(tracker.update([person(.65)],t*.2,GATE)[1],[])
    def test_directional_entry_and_exit(self):
        tracker=Tracker(); result=[]
        for i,y in enumerate([.4,.43,.48,.54,.57,.6,.6,.6,.6,.6,.6,.6,.6,.6,.6,.55,.46,.43]):
            result+=tracker.update([person(y)],i*.25,GATE)[1]
        self.assertEqual(result,['entry','exit'])
    def test_gap_does_not_stitch_entry(self):
        tracker=Tracker(); tracker.update([person(.4)],0,GATE)
        tracker.update([person(.4)],.2,GATE)
        self.assertEqual(tracker.update([person(.6)],3,GATE)[1],[])
        self.assertEqual(tracker.update([person(.6)],3.2,GATE)[1],[])
    def test_two_people_stay_separate(self):
        tracker=Tracker(); ds=[person(.6,.25),person(.6,.75)]
        tracker.update(ds,0); tracks,_=tracker.update(ds,.3)
        self.assertEqual(len(tracks),2)
    def test_hand_debounce(self):
        tracker=Tracker(); tracker.update([person(.7,hand=True)],0)
        tracks,_=tracker.update([person(.7,hand=True)],.5);self.assertFalse(tracks[0].raised)
        tracks,_=tracker.update([person(.7,hand=True)],.8);self.assertTrue(tracks[0].raised)
    def test_little_law_gates(self):
        self.assertIsNone(dwell_estimate(360,0,1,True))
        self.assertIsNone(dwell_estimate(360,2,.5,True))
        self.assertIsNone(dwell_estimate(360,2,1,False))
        self.assertEqual(dwell_estimate(360,2,1,True),180)
    def test_named_doorway_reports_which_door_was_crossed(self):
        tracker=Tracker();events=[]
        gates={'left':[[.1,.5],[.45,.5],[.25,.8]],
               'right':[[.55,.5],[.9,.5],[.75,.8]]}
        for i,y in enumerate([.4,.43,.48,.54,.57,.6]):
            events+=tracker.update([person(y,.25)],i*.25,gates=gates)[1]
        self.assertEqual(events,[{'direction':'entry','door':'left'}])

if __name__=='__main__': unittest.main()
