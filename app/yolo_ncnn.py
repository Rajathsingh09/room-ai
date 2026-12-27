"""YOLOv8 detection via native NCNN, without PyTorch on the Pi.

Input preparation and decoded [xywh, class probabilities] output follow
Ultralytics' NCNN export. Validate numerically against its predictor before use.
CPU FP32, Vulkan disabled; no face identity, camera owner or recording here.
"""
import time
from pathlib import Path
import cv2
import numpy as np


def prepare_yolo(frame,size=416,rect=False):
    h,w=frame.shape[:2];gain=min(size/h,size/w)
    nw,nh=(int(w*gain),int(h*gain)) if rect else (round(w*gain),round(h*gain))
    dw,dh=(((-nw)%32)/2,((-nh)%32)/2) if rect else ((size-nw)/2,(size-nh)/2)
    left,right=round(dw-.1),round(dw+.1)
    top,bottom=round(dh-.1),round(dh+.1)
    resized=cv2.resize(frame,(nw,nh),interpolation=cv2.INTER_LINEAR) if (nw,nh)!=(w,h) else frame
    padded=cv2.copyMakeBorder(resized,top,bottom,left,right,cv2.BORDER_CONSTANT,value=(114,114,114))
    rgb=cv2.cvtColor(padded,cv2.COLOR_BGR2RGB)
    tensor=np.ascontiguousarray(rgb.transpose(2,0,1),dtype=np.float32)/255.
    return tensor,(gain,left,top,w,h)


def decode_yolo(output,layout,threshold=.4,iou=.5,channel_first=None):
    rows=np.asarray(output)
    while rows.ndim>2 and rows.shape[0]==1:rows=rows[0]
    if rows.ndim!=2:raise ValueError(f'Unexpected YOLO output dimensions: {rows.shape}')
    if channel_first is True or (channel_first is None and rows.shape[0]==84):rows=rows.T
    if rows.shape[1]!=84:raise ValueError(f'Expected decoded 80-class YOLOv8 output, got {rows.shape}')
    scores=rows[:,4:]
    confidences=scores.max(axis=1);labels=scores.argmax(axis=1)
    keep=(confidences>threshold)&(labels==0)&np.isfinite(rows).all(axis=1)
    rows=rows[keep];confidences=confidences[keep]
    if not len(rows):return []
    # Suppression before clipping, matching the official prediction pipeline.
    boxes=np.column_stack((rows[:,0]-rows[:,2]/2,rows[:,1]-rows[:,3]/2,rows[:,2:4]))
    selected=np.asarray(cv2.dnn.NMSBoxes(boxes.tolist(),confidences.tolist(),threshold,iou)).reshape(-1)[:300]
    gain,left,top,w,h=layout
    result=[]
    for index in selected:
        x,y,bw,bh=boxes[index]
        box=np.clip([(x-left)/gain/w,(y-top)/gain/h,(x+bw-left)/gain/w,(y+bh-top)/gain/h],0,1).tolist()
        result.append({'box':box,'confidence':float(confidences[index]),'hand_up':False})
    return result


def decode_raw_yolo(output,layout,input_hw,threshold=.4,iou=.5):
    """Vectorized Tencent/ncnn examples/yolov8.cpp DFL decoder (16 bins).

    Applies class-specific person NMS, equivalent to filtering its class-aware
    COCO output to person. This is NOT the Ultralytics decoded 84-channel export.
    """
    rows=np.asarray(output).squeeze()
    if rows.ndim!=2 or rows.shape[1]!=144:raise ValueError(f'Expected NCNN raw 144-channel head, got {rows.shape}')
    h,w=input_hw;offset=0;candidates=[]
    for stride in (8,16,32):
        gh,gw=h//stride,w//stride;n=gh*gw
        level=rows[offset:offset+n];offset+=n
        if len(level)!=n:raise ValueError('Raw output grid does not match the actual padded input')
        logits=level[:,64:]
        labels=logits.argmax(axis=1);scores=1/(1+np.exp(-np.clip(logits.max(axis=1),-80,80)))
        chosen=(scores>=threshold)&(labels==0)
        if not np.any(chosen):continue
        y,x=np.mgrid[:gh,:gw]
        centres=np.column_stack((x.ravel()+.5,y.ravel()+.5))[chosen]*stride
        reg=level[chosen,:64].reshape(-1,4,16)
        exp=np.exp(reg-reg.max(axis=2,keepdims=True))
        distances=(exp/exp.sum(axis=2,keepdims=True)@np.arange(16))*stride
        xy0=centres-distances[:,:2];xy1=centres+distances[:,2:]
        decoded=np.zeros((len(centres),84),np.float32)
        decoded[:,:2]=(xy0+xy1)/2;decoded[:,2:4]=xy1-xy0;decoded[:,4]=scores[chosen]
        candidates.append(decoded)
    if offset!=len(rows):raise ValueError('Unexpected extra rows in the NCNN output')
    return decode_yolo(np.concatenate(candidates),layout,threshold,iou,channel_first=False) if candidates else []


class YoloNcnnDetector:
    def __init__(self,model_dir,size=416,threads=2,output_kind='decoded'):
        import ncnn
        self.ncnn=ncnn;self.size=size;self.threads=threads;self.output_kind=output_kind
        root=Path(model_dir)
        self.net=ncnn.Net()
        self.net.opt.num_threads=threads
        self.net.opt.use_vulkan_compute=False
        self.net.opt.use_fp16_packed=False
        self.net.opt.use_fp16_storage=False
        self.net.opt.use_fp16_arithmetic=False
        if self.net.load_param(str(root/'model.ncnn.param'))!=0:raise ValueError('NCNN parameter file could not be loaded')
        if self.net.load_model(str(root/'model.ncnn.bin'))!=0:raise ValueError('NCNN weights could not be loaded')
        self.last_timing_ms={}

    def infer(self,frame,threshold=.4):
        start=time.perf_counter()
        tensor,layout=prepare_yolo(frame,self.size,rect=self.output_kind=='raw_dfl')
        ready=time.perf_counter()
        with self.net.create_extractor() as extractor:
            if extractor.input('in0',self.ncnn.Mat(tensor))!=0:raise RuntimeError('NCNN input rejected')
            code,mat=extractor.extract('out0')
            if code!=0:raise RuntimeError('NCNN inference failed')
            output=np.array(mat,copy=True)
        forwarded=time.perf_counter()
        result=decode_raw_yolo(output,layout,tensor.shape[1:],threshold) if self.output_kind=='raw_dfl' else decode_yolo(output,layout,threshold)
        ended=time.perf_counter()
        self.last_timing_ms={'prepare':(ready-start)*1000,'network':(forwarded-ready)*1000,
                             'postprocess':(ended-forwarded)*1000,'total':(ended-start)*1000}
        return result
