"""
Alert System for PPE Monitor
Handles buzzer and LED control with graceful degradation
"""
import time
import threading
from src.config import get_config
from src.database import PPEDatabase

config = get_config()
try:
    from groq import Groq
    GROQ_AVAILABLE = True
except ImportError:
    GROQ_AVAILABLE = False
# Try to import GPIO, but don't fail if not available
try:
    if config.ENABLE_SENSORS:
        import RPi.GPIO as GPIO
        GPIO_AVAILABLE = True
    else:
        GPIO_AVAILABLE = False
        print("Sensors disabled in config - alerts will be simulated")
except ImportError:
    GPIO_AVAILABLE = False
    print("RPi.GPIO not available - alerts will be simulated")

class AlertSystem:
    def __init__(self, db: PPEDatabase):
        self.db = db
        self.buzzer_active = False
        self.last_buzzer_time = 0
        self.current_led_state = "GREEN"
        
        if GPIO_AVAILABLE:
            self._setup_gpio()
        else:
            print("Alert system running in SIMULATION mode")
    
    def _setup_gpio(self):
        """Initialize GPIO pins for buzzer and LED"""
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        
        # Setup buzzer
        GPIO.setup(config.BUZZER_PIN, GPIO.OUT)
        GPIO.output(config.BUZZER_PIN, GPIO.LOW)
        
        # Setup LED (assuming RGB LED or just single color)
        GPIO.setup(config.LED_PIN, GPIO.OUT)
        GPIO.output(config.LED_PIN, GPIO.LOW)
        
        print(f"GPIO initialized: Buzzer={config.BUZZER_PIN}, LED={config.LED_PIN}")
    
    def update(self, persons, temperature=None):
	    """
	    Update alerts based on current person states
	    Args:
	        persons: list of person dicts with 'state', 'person_idx', etc.
	        temperature: current temperature from DHT22
	    """
	    has_critical = any(p.get('state') == 'CRITICAL' for p in persons)
	    has_warning = any(p.get('state') == 'WARNING' for p in persons)

	    if has_critical:
	        self.set_led("RED")
	    elif has_warning:
	        self.set_led("YELLOW")
	    else:
	        self.set_led("GREEN")

	    critical_persons = [p for p in persons if p.get('state') == 'CRITICAL']

	    if critical_persons:
	        self.trigger_buzzer(critical_persons)

	        # Generate AI narration for first critical person
	        # Only generate if not generated recently (30s cooldown)
	        current_time = time.time()

	        if not hasattr(self, '_last_narration_time'):
	            self._last_narration_time = 0
	            self._last_narration = None

	        if current_time - self._last_narration_time > 30:
	            narration = self.generate_critical_narration(
	                critical_persons[0], temperature
	            )

	            if narration:
	                self._last_narration = narration
	                self._last_narration_time = current_time
	                print(f"[AI ALERT] {narration}")

	    else:
	        # Clear narration when no critical violations
	        if hasattr(self, '_last_narration'):
	            self._last_narration = None

	    return getattr(self, '_last_narration', None)
    def set_led(self, color):
        """
        Set LED color
        Args:
            color: "GREEN", "YELLOW", or "RED"
        """
        if color == self.current_led_state:
            return  # No change needed
        
        self.current_led_state = color
        
        if GPIO_AVAILABLE:
            # For simple single-color LED, just turn on/off
            # For RGB LED, you'd set different PWM values here
            if color == "RED":
                GPIO.output(config.LED_PIN, GPIO.HIGH)
            elif color == "YELLOW":
                # Could use PWM for dimmed red if RGB LED
                GPIO.output(config.LED_PIN, GPIO.HIGH)
            else:  # GREEN or COMPLIANT
                GPIO.output(config.LED_PIN, GPIO.LOW)
        else:
            if config.DEBUG_MODE:
                print(f"[LED] {color}")
        
        # Log LED state change
        self.db.log_alert("led", reason=f"LED set to {color}")
    
    def trigger_buzzer(self, critical_persons):
        """
        Trigger buzzer with 3s-on/10s-off pattern
        Args:
            critical_persons: list of persons in CRITICAL state
        """
        current_time = time.time()
        
        # Check if we're in the cooldown period
        time_since_last = current_time - self.last_buzzer_time
        
        if time_since_last < config.BUZZER_OFF_DURATION:
            # Still in cooldown, don't buzz
            return
        
        # Time to buzz again
        if not self.buzzer_active:
            self._start_buzzer(critical_persons)
    
    def _start_buzzer(self, critical_persons):
        """Start buzzer beep"""
        self.buzzer_active = True
        self.last_buzzer_time = time.time()
        
        # Log alert
        person_indices = [p['idx'] for p in critical_persons]
        print(f"[BUZZER DEBUG] Attempting to beep for persons: {person_indices}")  # ← ADD THIS
        self.db.log_alert(
            "buzzer",
            reason=f"Critical violations: persons {person_indices}"
        )
        
        if GPIO_AVAILABLE:
            GPIO.output(config.BUZZER_PIN, GPIO.HIGH)
            # Schedule buzzer off
            threading.Timer(config.BUZZER_ON_DURATION, self._stop_buzzer).start()
        else:
            if config.DEBUG_MODE:
                print(f"[BUZZER] BEEP! Critical violations: {person_indices}")
            # Simulate buzzer duration
            threading.Timer(config.BUZZER_ON_DURATION, self._stop_buzzer).start()
    
    def _stop_buzzer(self):
        """Stop buzzer beep"""
        if GPIO_AVAILABLE:
            GPIO.output(config.BUZZER_PIN, GPIO.LOW)
        
        self.buzzer_active = False
        
        if config.DEBUG_MODE and not GPIO_AVAILABLE:
            print("[BUZZER] Stop")
    def generate_critical_narration(self, person, temperature):
     """Generate live AI narration for CRITICAL violation"""

     if not GROQ_AVAILABLE:
        return None

     try:
        from src.config import get_config

        config = get_config()
        api_key = config.parser.get('reporting', 'groq_api_key', fallback=None)

        if not api_key:
            return None

        client = Groq(api_key=api_key)

        missing = ', '.join(person.get('missing', []))
        duration = int(person.get('duration', 0))
        temp_str = f"{temperature:.1f}°C" if temperature else "unknown"

        prompt = f"""You are a workplace safety AI.

                  A worker is missing: {missing}
                  Violation duration: {duration} seconds
                  Factory temperature: {temp_str}

Write exactly 2 short urgent sentences for a supervisor.
Be specific. Mention the PPE and duration. If temperature above 30C mention heat stress."""

        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=80,
            temperature=0.4
        )

        return response.choices[0].message.content.strip()

     except Exception as e:
        print(f"[GROQ] Narration failed: {e}")
        return None 
    
    def force_buzzer_test(self):
        """Test buzzer (for setup/debugging)"""
        print("Testing buzzer...")
        if GPIO_AVAILABLE:
            GPIO.output(config.BUZZER_PIN, GPIO.HIGH)
            time.sleep(1)
            GPIO.output(config.BUZZER_PIN, GPIO.LOW)
        else:
            print("[BUZZER] BEEP (simulated)")
        print("Buzzer test complete")
    
    def cleanup(self):
        """Cleanup GPIO on shutdown"""
        if GPIO_AVAILABLE:
            GPIO.output(config.BUZZER_PIN, GPIO.LOW)
            GPIO.output(config.LED_PIN, GPIO.LOW)
            GPIO.cleanup([config.BUZZER_PIN, config.LED_PIN])
            print("GPIO cleaned up")
