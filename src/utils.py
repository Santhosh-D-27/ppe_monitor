"""
Utility functions for PPE Monitor
Helper functions for detection, tracking, and scoring
"""
import cv2
import numpy as np
import time
from src.config import get_config

config = get_config()

def preprocess(frame):
    """
    Preprocess frame for ONNX model inference
    Returns: blob, scale_x, scale_y
    """
    h, w = frame.shape[:2]
    img = cv2.resize(frame, (config.IMGSZ, config.IMGSZ))
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    blob = np.expand_dims(np.transpose(img, (2, 0, 1)), axis=0)
    return blob, w / config.IMGSZ, h / config.IMGSZ

def postprocess(output, sx, sy):
    """
    Postprocess ONNX output to get boxes, confidences, class IDs
    Returns: boxes, confs, cids
    """
    pred = output[0].T
    braw = pred[:, :4]
    scores = pred[:, 4:]
    cids = np.argmax(scores, axis=1)
    confs = scores[np.arange(len(scores)), cids]
    mask = confs > config.CONFIDENCE
    braw, confs, cids = braw[mask], confs[mask], cids[mask]
    
    if len(braw) == 0:
        return [], [], []
    
    x1 = (braw[:, 0] - braw[:, 2] / 2) * sx
    y1 = (braw[:, 1] - braw[:, 3] / 2) * sy
    x2 = (braw[:, 0] + braw[:, 2] / 2) * sx
    y2 = (braw[:, 1] + braw[:, 3] / 2) * sy
    boxes = np.stack([x1, y1, x2, y2], axis=1).astype(int)
    idx = cv2.dnn.NMSBoxes(boxes.tolist(), confs.tolist(), config.CONFIDENCE, config.NMS_IOU)
    
    if len(idx) == 0:
        return [], [], []
    
    idx = idx.flatten()
    return boxes[idx].tolist(), confs[idx].tolist(), cids[idx].tolist()

def iou(box_a, box_b):
    """Calculate Intersection over Union between two boxes"""
    xA = max(box_a[0], box_b[0])
    yA = max(box_a[1], box_b[1])
    xB = min(box_a[2], box_b[2])
    yB = min(box_a[3], box_b[3])
    
    inter = max(0, xB - xA) * max(0, yB - yA)
    if inter == 0:
        return 0.0
    
    area_a = (box_a[2] - box_a[0]) * (box_a[3] - box_a[1])
    area_b = (box_b[2] - box_b[0]) * (box_b[3] - box_b[1])
    union = area_a + area_b - inter
    
    return inter / float(union)

def assign_ppe(boxes, cids):
    """
    Assign PPE items to detected persons
    Returns: list of person dicts with box, idx, missing PPE
    """
    pboxes = [b for b, c in zip(boxes, cids) if config.CLASS_NAMES[c] == "person"]
    ppes = [(b, config.CLASS_NAMES[c]) for b, c in zip(boxes, cids) if config.CLASS_NAMES[c] != "person"]
    persons = []
    
    for idx, pb in enumerate(pboxes):
        px1, py1, px2, py2 = pb
        confirmed = []
        
        for pb2, cls in ppes:
            cx = (pb2[0] + pb2[2]) // 2
            cy = (pb2[1] + pb2[3]) // 2
            if iou(pb, pb2) > 0.05 or (px1 < cx < px2 and py1 < cy < py2):
                confirmed.append(cls)
        
        missing = []
        if "head_nohelmet" in confirmed:
            missing.append("Helmet")
        elif "head_helmet" not in confirmed:
            missing.append("Helmet")
        
        if "face_nomask" in confirmed:
            missing.append("Mask")
        elif "face_mask" not in confirmed:
            missing.append("Mask")
        
        if "vest" not in confirmed:
            missing.append("Vest")
        
        persons.append({"box": pb, "idx": idx, "missing": missing})
    
    return persons

def calculate_person_ars(missing_ppe, timers):
    """
    Calculate ARS for a single person based on their missing PPE
    Args:
        missing_ppe: list of missing PPE items (e.g., ["Helmet", "Mask"])
        timers: dict mapping PPE to start time (e.g., {"Helmet": 123.45})
    Returns: float ARS score
    """
    score = 0.0
    current_time = time.time()
    for ppe in missing_ppe:
        if ppe in timers:
            duration = current_time - timers[ppe]
            weight = config.WEIGHTS.get(ppe, 0)
            score += weight * duration
    return round(score, 1)

def get_escalation_state(duration, person_ars):
    """
    Determine escalation state based on duration and ARS
    Returns: "COMPLIANT", "GRACE", "WARNING", or "CRITICAL"
    """
    if duration == 0:
        return "COMPLIANT"
    elif duration < config.GRACE_PERIOD:
        return "GRACE"
    elif duration < config.WARNING_THRESHOLD or person_ars < config.WARNING_THRESHOLD:
        return "WARNING"
    else:
        return "CRITICAL"

def get_escalation_label(duration):
    """Get human-readable label for violation duration"""
    if duration < 5:
        return "REMINDER"
    elif duration < 15:
        return "WARNING"
    else:
        return "CRITICAL"

def get_state_color(state):
    """Get color for visualization based on state"""
    color_map = {
        "COMPLIANT": (0, 200, 0),    # Green
        "GRACE": (0, 200, 0),         # Green
        "WARNING": (0, 200, 255),     # Yellow
        "CRITICAL": (0, 0, 255)       # Red
    }
    return color_map.get(state, (200, 200, 200))

def get_state_label(state):
    """Get display label for state"""
    label_map = {
        "COMPLIANT": "SAFE",
        "GRACE": "SAFE",
        "WARNING": "WARNING",
        "CRITICAL": "DANGER"
    }
    return label_map.get(state, "UNKNOWN")
