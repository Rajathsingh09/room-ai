import unittest
from vision_trial import DetectorTrial

class TrialTests(unittest.TestCase):
    def setUp(self):
        self.now=100.;self.trial=DetectorTrial(lambda:self.now)
    def test_boot_is_yolo(self):
        self.assertEqual(self.trial.desired(),'yolov8n_ncnn')
        self.assertFalse(self.trial.snapshot()['temporary'])
    def test_requested_is_not_active_until_loaded(self):
        self.trial.request('yolov8n_ncnn',60)
        self.assertEqual(self.trial.active,'yolov8n_ncnn')
        self.trial.applied('yolov8n_ncnn')
        self.assertIsNone(self.trial.snapshot()['remaining_seconds'])
    def test_no_expiry(self):
        self.trial.request('yolov8n_ncnn',60);self.trial.applied('yolov8n_ncnn')
        self.now+=61
        self.assertEqual(self.trial.desired(),'yolov8n_ncnn')
        self.assertFalse(self.trial.snapshot()['expiry_enabled'])
        self.assertFalse(self.trial.snapshot()['temporary'])
    def test_heat_requests_rollback(self):
        self.trial.request('yolov8n_ncnn')
        self.assertEqual(self.trial.desired(77.9),'yolov8n_ncnn')
        self.assertEqual(self.trial.desired(78),'yolov8n_ncnn')
    def test_failure_and_manual_rollback(self):
        self.trial.request('yolov8n_ncnn');self.trial.failed('RuntimeError')
        self.assertEqual(self.trial.desired(),'yolov8n_ncnn')
        self.assertEqual(self.trial.snapshot()['error'],'RuntimeError')
        self.trial.request('yolov8n_ncnn');self.assertIsNone(self.trial.error)
    def test_invalid_selection_rejected(self):
        with self.assertRaises(ValueError):self.trial.request('unknown')
        with self.assertRaises(ValueError):self.trial.request('nanodet')

if __name__=='__main__':unittest.main()
