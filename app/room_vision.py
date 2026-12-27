"""Whole-room persons and conservative torso colour estimates.

NanoDet decoding follows the Apache-2.0 OpenCV Zoo model's documented outputs.
No faces, identities, images or per-person colours are persisted.
"""
from collections import Counter
import cv2
import numpy as np


def clothing_colour(frame, box, others=()):
    """Approximate central upper-body colour; abstain on overlap/small/mixed crops.

    This is pixel colour sampling, NOT a garment segmentation model. Background,
    lighting and cropped bodies remain limitations; returned dominance is not a
    calibrated probability of clothing correctness.
    """
    h,w=frame.shape[:2]; x1,y1,x2,y2=box
    bw,bh=x2-x1,y2-y1
    # Sample the torso, not the face/hair. A box cut off at the bottom means the
    # visitor is close to the camera, so move the crop lower toward visible shirt.
    clipped=y2>.98
    top,bottom=(.80,.98) if clipped else (.34,.68)
    margin=.08 if clipped else .22
    crop_box=(x1+bw*margin,y1+bh*top,x2-bw*margin,y1+bh*bottom)
    for other in others:
        if max(crop_box[0],other[0])<min(crop_box[2],other[2]) and max(crop_box[1],other[1])<min(crop_box[3],other[3]):
            return None
    a,b,c,d=[int(v*s) for v,s in zip(crop_box,(w,h,w,h))]
    if c-a<16 or d-b<16 or y1<.01:
        return None
    crop=frame[max(0,b):min(h,d),max(0,a):min(w,c)]
    if crop.size==0: return None
    hsv=cv2.cvtColor(cv2.resize(crop,(32,32)),cv2.COLOR_BGR2HSV)
    hue,sat,val=(hsv[:,:,i] for i in range(3))
    labels=np.full(hue.shape,'unknown',dtype='<U8')
    labels[val<45]='black'
    labels[(sat<40)&(val>=45)&(val<180)]='grey'
    labels[(sat<40)&(val>=180)]='white'
    vivid=(sat>=60)&(val>=65)
    for name,low,high in [('red',0,10),('orange',10,23),('yellow',23,35),('green',35,85),('blue',85,130),('purple',130,165),('red',165,180)]:
        labels[vivid&(hue>=low)&(hue<high)]=name
    # Judge dominance among recognised pixels. Requiring 70% of *all* pixels
    # made ordinary shadows and highlights force almost every result to Unknown.
    # For a close, bottom-cropped person, the centre often contains face or a
    # microphone; use the two shoulder panels where shirt fabric is visible.
    sample=np.concatenate((labels[:,:12].ravel(),labels[:,20:].ravel())) if clipped else labels.ravel()
    known=sample[sample!='unknown']
    if known.size<labels.size*.25:return None
    counts=Counter(known.ravel());name,n=counts.most_common(1)[0]
    dominance=n/known.size
    if dominance<(.45 if clipped else .58):return None
    return {'name':name,'dominance':round(dominance,2)}


class NanoPersonDetector:
    """NanoDet Plus 1.5x 416, OpenCV CPU, COCO person class only."""
    def __init__(self,path):
        cv2.setNumThreads(2)
        self.net=cv2.dnn.readNet(str(path))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        self.mean=np.array([103.53,116.28,123.675],np.float32)
        self.std=np.array([57.375,57.12,58.395],np.float32)
        self.anchors=[]
        for stride in (8,16,32):
            y,x=np.mgrid[:416//stride,:416//stride]
            self.anchors.append(np.column_stack((x.ravel(),y.ravel()))*stride+.5*(stride-1))

    def infer(self,frame,threshold=.4):
        h,w=frame.shape[:2];scale=min(416/w,416/h)
        rw,rh=round(w*scale),round(h*scale);px,py=(416-rw)//2,(416-rh)//2
        square=np.zeros((416,416,3),np.uint8)
        square[py:py+rh,px:px+rw]=cv2.resize(frame,(rw,rh))
        blob=cv2.dnn.blobFromImage((square.astype(np.float32)-self.mean)/self.std)
        self.net.setInput(blob)
        outs=self.net.forward(self.net.getUnconnectedOutLayersNames())
        boxes=[];scores=[]
        # OpenCV 5 may return output names in a different order than OpenCV 4.
        # Pair each stride by anchor count and final channel dimension, not order.
        for stride,anchors in zip((8,16,32),self.anchors):
            cls=next(o for o in outs if o.shape[-1]==80 and o.size==len(anchors)*80)
            reg=next(o for o in outs if o.shape[-1]==32 and o.size==len(anchors)*32)
            cls=cls.reshape(-1,80);reg=reg.reshape(-1,4,8)
            chosen=(cls[:,0]>=threshold)&(np.argmax(cls,axis=1)==0)
            if not np.any(chosen): continue
            logits=reg[chosen];weights=np.exp(logits-logits.max(axis=2,keepdims=True))
            distance=(weights/weights.sum(axis=2,keepdims=True)@np.arange(8))*stride
            centres=anchors[chosen]
            bounds=np.column_stack((centres-distance[:,:2],centres+distance[:,2:]))
            for bounds_row,score in zip(bounds,cls[chosen,0]):
                a,b,c,d=bounds_row
                boxes.append([float(a),float(b),float(c-a),float(d-b)]);scores.append(float(score))
        selected=cv2.dnn.NMSBoxes(boxes,scores,threshold,.5)
        result=[]
        for i in np.asarray(selected).reshape(-1):
            x,y,bw,bh=boxes[i]
            rect=np.clip([(x-px)/scale/w,(y-py)/scale/h,(x+bw-px)/scale/w,(y+bh-py)/scale/h],0,1).tolist()
            if rect[2]-rect[0]>.015 and rect[3]-rect[1]>.025:
                result.append({'box':rect,'confidence':scores[i],'hand_up':False})
        for i,d in enumerate(result):
            d['colour']=clothing_colour(frame,d['box'],[o['box'] for j,o in enumerate(result) if i!=j])
        return result
