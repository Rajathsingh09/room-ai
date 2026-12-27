"""Geometry and short-lived tracking for Room AI; no persistent person identity."""
import math
from dataclasses import dataclass, field


def inside(point, rect):
    return rect is None or rect[0] <= point[0] <= rect[2] and rect[1] <= point[1] <= rect[3]


def foot(box):
    return ((box[0] + box[2]) / 2, box[3])


def overlap(a, b):
    area = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    total = (a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-area
    return area / total if total > 0 else 0


def gate_side(point, gate):
    a, b, room = gate
    dx, dy = b[0]-a[0], b[1]-a[1]
    length = math.hypot(dx, dy)
    if length < .05:
        return 0
    cross = lambda p: (dx*(p[1]-a[1])-dy*(p[0]-a[0])) / length
    distance = cross(point)
    if abs(distance) < .018:
        return 0
    return 1 if distance * cross(room) > 0 else -1


def crosses_segment(p, q, gate):
    a, b, _ = gate
    dx, dy = b[0]-a[0], b[1]-a[1]
    cp = dx*(p[1]-a[1])-dy*(p[0]-a[0])
    cq = dx*(q[1]-a[1])-dy*(q[0]-a[0])
    if cp*cq > 0 or abs(cp-cq) < 1e-8:
        return False
    t = cp/(cp-cq)
    x, y = p[0]+t*(q[0]-p[0]), p[1]+t*(q[1]-p[1])
    u = ((x-a[0])*dx+(y-a[1])*dy) / (dx*dx+dy*dy)
    return -.04 <= u <= 1.04


@dataclass
class Track:
    id: int
    box: list
    last: float
    first: float
    hits: int = 1
    side: int = 0
    side_point: tuple = (0, 0)
    pending: int = 0
    pending_hits: int = 0
    last_cross: float = -100
    raised_since: float | None = None
    raised: bool = False
    doors: dict = field(default_factory=dict)


class Tracker:
    def __init__(self):
        self.tracks = {}
        self.next_id = 1

    def update(self, detections, now, gate=None, gates=None):
        # Forget after a short gap; never stitch identities through a disappearance.
        self.tracks = {k:v for k,v in self.tracks.items() if now-v.last < 1.2}
        candidates = []
        for k, t in self.tracks.items():
            for j, d in enumerate(detections):
                dist = math.dist(foot(t.box), foot(d['box']))
                iou = overlap(t.box, d['box'])
                if iou > .12 or dist < .09:
                    candidates.append((dist + .15*(1-iou), k, j))
        used_tracks, used_dets, matches = set(), set(), {}
        for _, k, j in sorted(candidates):
            if k not in used_tracks and j not in used_dets:
                matches[j] = self.tracks[k]
                used_tracks.add(k); used_dets.add(j)
        events, visible = [], []
        for j, d in enumerate(detections):
            t = matches.get(j)
            if t is None:
                t = Track(self.next_id, d['box'], now, now)
                self.next_id += 1
                self.tracks[t.id] = t
            else:
                t.hits += 1
            t.box, t.last = d['box'], now
            if d.get('hand_up'):
                if t.raised_since is None:
                    t.raised_since = now
                t.raised = now-t.raised_since >= .7
            else:
                t.raised_since, t.raised = None, False
            point = foot(t.box)
            all_gates=gates if gates is not None else ({'door':gate} if gate else {})
            for door_id,door_gate in all_gates.items():
                state=t.doors.setdefault(door_id,{'side':0,'point':point,'pending':0,'hits':0})
                side = gate_side(point, door_gate)
                if side:
                    if not state['side']:
                        state['side'],state['point']=side,point
                    elif side == state['side']:
                        state['pending'],state['hits']=0,0
                        state['point']=point
                    else:
                        state['hits']=state['hits']+1 if state['pending']==side else 1
                        state['pending']=side
                        if state['hits']>=2:
                            if t.hits >= 3 and now-t.last_cross >= 2 and crosses_segment(state['point'],point,door_gate):
                                direction='entry' if side==1 else 'exit'
                                events.append({'direction':direction,'door':door_id} if gates is not None else direction)
                                t.last_cross = now
                            state['side'],state['point']=side,point
                            state['pending'],state['hits']=0,0
            if t.hits >= 2:
                visible.append(t)
        return visible, events


def dwell_estimate(person_seconds, entries, coverage, calibrated):
    # Little's Law is an aggregate estimate, never individual visitor duration.
    if not calibrated or entries <= 0 or coverage < .9:
        return None
    return round(person_seconds / entries, 1)
