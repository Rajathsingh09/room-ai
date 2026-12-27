"""Permanent YOLOv8n person detector; no lease, expiry or NanoDet fallback."""
import time

NAMES={'yolov8n_ncnn':'YOLOv8n NCNN 416'}


class DetectorTrial:
    def __init__(self,clock=time.monotonic):
        self.clock=clock;self.active='yolov8n_ncnn';self.target='yolov8n_ncnn'
        self.expires=None;self.reason='Permanent YOLOv8n deployment; no expiry';self.error=None

    def request(self,model,seconds=1800):
        if model not in NAMES:raise ValueError('Only the permanent YOLOv8n detector is installed')
        self.target=model;self.expires=None
        self.reason='Permanent YOLOv8n deployment; no expiry'
        self.error=None

    def desired(self,temperature=None):
        return self.target

    def applied(self,model):
        self.active=model

    def failed(self,error):
        self.error=error;self.reason='YOLO error; no substitute detector. See camera/vision health.'

    def snapshot(self):
        return {'active':self.active,'requested':self.target,'model':NAMES[self.active],
                'temporary':False,'expiry_enabled':False,'remaining_seconds':None,
                'reason':self.reason,'error':self.error,'boot_default':'yolov8n_ncnn',
                'thermal_pause_c':80,'thermal_resume_below_c':72}


def make_detector(model,root):
    from room_vision import clothing_colour
    if model!='yolov8n_ncnn':raise ValueError('Unknown detector')
    from yolo_ncnn import YoloNcnnDetector
    base=YoloNcnnDetector(root/'models/yolov8n-maintainer-ncnn',416,2,'raw_dfl')
    class WithColours:
        def infer(self,frame,threshold=.4):
            detections=base.infer(frame,threshold)
            for j,d in enumerate(detections):
                d['colour']=clothing_colour(frame,d['box'],[o['box'] for k,o in enumerate(detections) if k!=j])
            return detections
    return WithColours()
