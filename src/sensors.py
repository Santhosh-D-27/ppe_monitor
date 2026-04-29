"""
Sensor System for PPE Monitor
Handles PIR motion detection and DHT22 temperature/humidity
"""
import time
import threading
from src.config import get_config
from src.database import PPEDatabase
import adafruit_dht
import board
config = get_config()

# Try to import sensor libraries
try:
    if config.ENABLE_SENSORS:
        import RPi.GPIO as GPIO
        SENSORS_AVAILABLE = True
    else:
        SENSORS_AVAILABLE = False
        print("Sensors disabled in config - sensor readings will be simulated")
except ImportError as e:
    SENSORS_AVAILABLE = False
    print(f"Sensor libraries not available: {e}")
    print("Sensor readings will be simulated")

class SensorSystem:
    def __init__(self, db: PPEDatabase):
        self.db = db
        self.running = False
        self.pir_thread = None
        self.dht_thread = None
        
        self.last_motion_time = 0
        self.motion_detected = False
        self.temperature = None
        self.humidity = None
        
        if SENSORS_AVAILABLE:
            self._setup_sensors()
        else:
            print("Sensor system running in SIMULATION mode")
    
    def _setup_sensors(self):
        """Initialize sensor GPIO pins"""
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        GPIO.setup(config.PIR_PIN, GPIO.IN)
        
        try:
            self.dht_device = adafruit_dht.DHT22(board.D18)
        except Exception as e:
            print(f"Failed to initialize DHT device: {e}")
            self.dht_device = None
            
        print(f"Sensors initialized: PIR={config.PIR_PIN}, DHT22={config.DHT_PIN}")
    
    def start(self):
        """Start dual sensor polling threads"""
        if self.running:
            return
        
        self.running = True
        self.pir_thread = threading.Thread(target=self._pir_loop, daemon=True)
        self.dht_thread = threading.Thread(target=self._dht_loop, daemon=True)
        
        self.pir_thread.start()
        self.dht_thread.start()
        print("Sensor polling started (Dual Threads)")
    
    def stop(self):
        """Stop sensor polling threads"""
        self.running = False
        if self.pir_thread:
            self.pir_thread.join(timeout=2)
        if self.dht_thread:
            self.dht_thread.join(timeout=2)
        print("Sensor polling stopped")
    
    def _pir_loop(self):
        """Dedicated high-speed loop for PIR sensor"""
        time.sleep(2) # Brief startup stabilization
        
        while self.running:
            try:
                if SENSORS_AVAILABLE:
                    motion = GPIO.input(config.PIR_PIN)
                    current_time = time.time()
                    
                    if motion:
                        if not self.motion_detected:
                            if config.DEBUG_MODE:
                                print("\n[PIR] 🏃 Motion DETECTED! (Pin HIGH)")
                            self.motion_detected = True
                            
                            # Log to database
                            self.db.log_environment(
                                temperature=self.temperature,
                                humidity=self.humidity,
                                motion_detected=1
                            )
                        self.last_motion_time = current_time
                    else:
                        # 5-second software latch
                        if self.motion_detected and (current_time - self.last_motion_time > 5.0):
                            if config.DEBUG_MODE:
                                print("\n[PIR] 🛑 Motion STOPPED. (5s Latch expired)")
                            self.motion_detected = False
                
                time.sleep(0.1)  # Lightning fast polling (10 times a second)
                
            except Exception as e:
                time.sleep(1)

    def _dht_loop(self):
        """Dedicated slow loop for DHT22 sensor"""
        while self.running:
            try:
                self._read_dht22()
                time.sleep(5)  # Rest for 5 seconds between reads
            except Exception as e:
                time.sleep(5)
                
    def _read_dht22(self):
        """Read DHT22 temperature and humidity sensor with silent retries"""
        if SENSORS_AVAILABLE and hasattr(self, 'dht_device') and self.dht_device:
            for attempt in range(3):
                try:
                    temperature = self.dht_device.temperature
                    humidity = self.dht_device.humidity
                    
                    if humidity is not None and temperature is not None:
                        self.temperature = round(temperature, 1)
                        self.humidity = round(humidity, 1)
                        return # Success!
                        
                except Exception as e:
                    time.sleep(0.5)
                    continue 

    def get_current_readings(self):
        return {
            'temperature': self.temperature,
            'humidity': self.humidity,
            'motion_detected': self.motion_detected,
            'last_motion_time': self.last_motion_time
        }
    def cleanup(self):
      self.stop()
      if SENSORS_AVAILABLE:
        if hasattr(self, 'dht_device') and self.dht_device:
            try:
                self.dht_device.exit()
            except:
                pass
        GPIO.cleanup([config.PIR_PIN])
        import subprocess
        subprocess.run(['pkill', '-f', 'libgpiod_pulsein64'], 
                      capture_output=True)
        print("Sensor GPIO cleaned up")
