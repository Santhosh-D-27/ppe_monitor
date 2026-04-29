"""
ONNX Model Detector for PPE Monitor
Handles model loading and inference
"""
import onnxruntime as ort
import numpy as np
from src.config import get_config
from src.utils import preprocess, postprocess, assign_ppe

config = get_config()

class PPEDetector:
    def __init__(self, model_path=None):
        self.model_path = model_path or config.MODEL_PATH
        self.session = None
        self.input_name = None
        self.output_name = None
        self._load_model()
    
    def _load_model(self):
        """Load ONNX model with CPU execution provider"""
        print(f"Loading model from: {self.model_path}")
        self.session = ort.InferenceSession(
            self.model_path, 
            providers=['CPUExecutionProvider']
        )
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name
        print("Model loaded successfully")
    
    def detect(self, frame):
        """
        Run detection on a single frame
        Args:
            frame: numpy array (BGR image)
        Returns:
            boxes: list of bounding boxes [[x1,y1,x2,y2], ...]
            confs: list of confidence scores
            cids: list of class IDs
            persons: list of person dicts with PPE assignment
        """
        # Preprocess frame
        blob, sx, sy = preprocess(frame)
        
        # Run inference
        output = self.session.run([self.output_name], {self.input_name: blob})
        
        # Postprocess results
        boxes, confs, cids = postprocess(output[0], sx, sy)
        
        # Assign PPE to persons
        persons = assign_ppe(boxes, cids)
        
        return boxes, confs, cids, persons
    
    def get_model_info(self):
        """Get model metadata"""
        return {
            'model_path': self.model_path,
            'input_name': self.input_name,
            'output_name': self.output_name,
            'providers': self.session.get_providers()
        }
