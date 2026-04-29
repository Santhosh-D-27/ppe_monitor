"""
Configuration loader for PPE Monitor
Reads settings from config/config.ini
"""
import configparser
import os

class Config:
    def __init__(self, config_path="/home/rasp/ppe_monitor/config/config.ini"):
        if not os.path.exists(config_path):
            raise FileNotFoundError(f"Config file not found: {config_path}")
        
        self.parser = configparser.ConfigParser()
        self.parser.read(config_path)
        
        # Model settings
        self.MODEL_PATH = self.parser.get('model', 'path')
        self.CONFIDENCE = self.parser.getfloat('model', 'confidence')
        self.NMS_IOU = self.parser.getfloat('model', 'nms_iou')
        self.IMGSZ = self.parser.getint('model', 'imgsz')
        
        # Camera settings
        self.CAMERA_ID = self.parser.getint('camera', 'device_id')
        self.CAMERA_WIDTH = self.parser.getint('camera', 'width')
        self.CAMERA_HEIGHT = self.parser.getint('camera', 'height')
        self.CAMERA_BUFFER = self.parser.getint('camera', 'buffer_size')
        
        # Thresholds
        self.GRACE_PERIOD = self.parser.getfloat('thresholds', 'grace_period')
        self.WARNING_THRESHOLD = self.parser.getfloat('thresholds', 'warning_threshold')
        self.CRITICAL_THRESHOLD = self.parser.getfloat('thresholds', 'critical_threshold')
        
        # Weights
        self.WEIGHTS = {
            "Helmet": self.parser.getfloat('weights', 'helmet'),
            "Mask": self.parser.getfloat('weights', 'mask'),
            "Vest": self.parser.getfloat('weights', 'vest')
        }
        
        # Network
        self.HOST = self.parser.get('network', 'host')
        self.PORT = self.parser.getint('network', 'port')
        
        # Database
        self.DB_PATH = self.parser.get('database', 'path')
        
        # Snapshots
        self.SNAPSHOT_PATH = self.parser.get('snapshots', 'path')
        self.SAVE_ON_WARNING = self.parser.getboolean('snapshots', 'save_on_warning')
        self.SAVE_ON_CRITICAL = self.parser.getboolean('snapshots', 'save_on_critical')
        
        # GPIO
        self.PIR_PIN = self.parser.getint('gpio', 'pir_pin')
        self.DHT_PIN = self.parser.getint('gpio', 'dht_pin')
        self.BUZZER_PIN = self.parser.getint('gpio', 'buzzer_pin')
        self.LED_PIN = self.parser.getint('gpio', 'led_pin')
        self.BUZZER_ON_DURATION = self.parser.getfloat('gpio', 'buzzer_on_duration')
        self.BUZZER_OFF_DURATION = self.parser.getfloat('gpio', 'buzzer_off_duration')
        
        # Demo mode
        self.ENABLE_SENSORS = self.parser.getboolean('demo', 'enable_sensors')
        self.DEBUG_MODE = self.parser.getboolean('demo', 'debug_mode')
        
        # Class definitions
        self.CLASS_NAMES = {
            0:'Gloves', 1:'face_mask', 2:'face_nomask', 3:'gozluk',
            4:'hand_glove', 5:'hand_noglove', 6:'head_helmet',
            7:'head_nohelmet', 8:'person', 9:'vest'
        }
        
        self.CLASS_COLORS = {
            'person':(0,255,0), 'face_mask':(255,255,0), 'face_nomask':(0,0,255),
            'head_helmet':(255,128,0), 'head_nohelmet':(0,0,255),
            'vest':(255,0,255), 'Gloves':(0,255,255),
            'gozluk':(128,255,128), 'hand_glove':(0,200,200), 'hand_noglove':(0,0,200),
        }
    
    def __repr__(self):
        return f"<Config: Model={self.MODEL_PATH}, DB={self.DB_PATH}>"

# Singleton instance
_config = None

def get_config():
    """Get or create singleton config instance"""
    global _config
    if _config is None:
        _config = Config()
    return _config