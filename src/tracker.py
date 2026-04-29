"""
Person Tracker with State Machine for PPE Monitor
Manages person states: COMPLIANT → GRACE → WARNING → CRITICAL
"""
import time
from src.config import get_config
from src.utils import calculate_person_ars, get_escalation_state
from src.database import PPEDatabase

config = get_config()

class PersonTracker:
    def __init__(self, db: PPEDatabase):
        self.db = db
        self.active_persons = {}  # person_idx -> PersonState
        self.lost_persons = {}    # person_idx -> time_lost
    
    def update(self, persons):
        """
        Update tracker with new detection results and memory cooldown
        """
        current_time = time.time()
        active_indices = {p['idx'] for p in persons}
        
        # Handle persons who left the frame (with 5-second memory cooldown)
        for idx in list(self.active_persons.keys()):
            if idx not in active_indices:
                # First time they disappeared? Log the time.
                if idx not in self.lost_persons:
                    self.lost_persons[idx] = current_time
                
                # Have they been gone for more than 5 seconds?
                elif current_time - self.lost_persons[idx] > 5.0:
                    self._end_person_tracking(idx, "left_frame")
                    del self.lost_persons[idx]
            else:
                # They reappeared! Remove them from the lost list.
                if idx in self.lost_persons:
                    del self.lost_persons[idx]
        
        # Update or create person states
        updated_persons = []
        for person in persons:
            idx = person['idx']
            missing = person['missing']
            
            if idx not in self.active_persons:
                # New person detected
                self.active_persons[idx] = PersonState(idx, missing, self.db)
            
            # Update person state
            person_state = self.active_persons[idx]
            person_state.update(missing, current_time)
            
            # Add state info to person dict
            person['state'] = person_state.current_state
            person['duration'] = person_state.get_violation_duration()
            person['person_ars'] = person_state.person_ars
            person['violation_id'] = person_state.violation_id
            person['timers'] = person_state.timers
            
            updated_persons.append(person)
        
        return updated_persons
    
    def _end_person_tracking(self, person_idx, reason):
        """End tracking for a person who left the frame"""
        if person_idx in self.active_persons:
            person_state = self.active_persons[person_idx]
            person_state.end_violation(reason)
            del self.active_persons[person_idx]
    
    def get_active_violations(self):
        """Get list of persons currently in violation"""
        return [
            ps for ps in self.active_persons.values()
            if ps.current_state in ['WARNING', 'CRITICAL']
        ]
    
    def get_critical_persons(self):
        """Get persons in CRITICAL state (for buzzer triggering)"""
        return [
            ps for ps in self.active_persons.values()
            if ps.current_state == 'CRITICAL'
        ]
class PersonState:
    """Tracks state for a single person"""
    
    def __init__(self, person_idx, missing_ppe, db: PPEDatabase):
        self.person_idx = person_idx
        self.db = db
        self.previous_state = "COMPLIANT"
        self.timers = {}  # PPE -> start_time
        self.violation_id = None
        self.person_ars = 0.0
        self.violation_start_time = None
        self.max_ars = 0.0
        self.max_duration = 0.0
        self.buzzer_triggered = False
        self.warning_snapshot_saved = False
        self.critical_snapshot_saved = False
        
        # Initialize state based on missing PPE
        if missing_ppe:
            self.current_state = "GRACE"  # Start in GRACE if violations present
            self._start_violation(missing_ppe)
        else:
            self.current_state = "COMPLIANT"
    
    def update(self, missing_ppe, current_time):
        """Update state based on current missing PPE"""
        # Update timers
        self._update_timers(missing_ppe, current_time)
        
        # Calculate person ARS
        self.person_ars = calculate_person_ars(missing_ppe, self.timers)
        self.max_ars = max(self.max_ars, self.person_ars)
        
        # Determine new state
        duration = self.get_violation_duration()
        self.max_duration = max(self.max_duration, duration)
        new_state = self._determine_state(missing_ppe, duration)
        
        # Handle state transitions
        if new_state != self.current_state:
            self._transition_state(new_state, duration)
    
    def _update_timers(self, missing_ppe, current_time):
        """Update timers for missing PPE"""
        missing_set = set(missing_ppe)
        current_timers = set(self.timers.keys())
        
        # Add new missing PPE
        for ppe in missing_set:
            if ppe not in self.timers:
                self.timers[ppe] = current_time
        
        # Remove corrected PPE
        for ppe in current_timers - missing_set:
            del self.timers[ppe]
        if self.violation_id and missing_ppe != list(current_timers):
            self.db.update_violation_missing_ppe(
                self.violation_id, 
                list(missing_set)
            )
        # If all PPE corrected, end violation
        if not missing_ppe and self.violation_id:
            self.end_violation("compliance")
    
    def _determine_state(self, missing_ppe, duration):
        """Determine escalation state based on missing PPE and duration"""
        if not missing_ppe:
            return "COMPLIANT"
        elif duration < config.GRACE_PERIOD:
            return "GRACE"
        elif duration < config.WARNING_THRESHOLD:
            return "WARNING"
        else:
            return "CRITICAL"
    
    def _transition_state(self, new_state, duration):
        """Handle state transition"""
        old_state = self.current_state
        
        # Log state change to database
        if self.violation_id:
            self.db.log_state_change(
                self.violation_id, 
                old_state, 
                new_state, 
                self.person_ars, 
                duration
            )
        
        # Update state
        self.previous_state = old_state
        self.current_state = new_state
        
        # Only print meaningful transitions (not COMPLIANT → GRACE spam from re-detection)
        if config.DEBUG_MODE and not (old_state == "COMPLIANT" and new_state == "GRACE"):
            print(f"Person {self.person_idx}: {old_state} → {new_state} (ARS={self.person_ars:.1f}, Duration={duration:.1f}s)")
    
    def _start_violation(self, missing_ppe):
        """Start a new violation record"""
        if not self.violation_id:
            self.violation_start_time = time.time()
            self.violation_id = self.db.start_violation(self.person_idx, missing_ppe)
            
            # Initialize timers
            for ppe in missing_ppe:
                self.timers[ppe] = self.violation_start_time
    
    def end_violation(self, resolved_by):
        """End violation tracking"""
        if self.violation_id:
            self.db.end_violation(
                self.violation_id,
                self.current_state,
                self.max_duration,
                self.max_ars,
                resolved_by
            )
            self.violation_id = None
            self.timers = {}
            self.violation_start_time = None
            self.current_state = "COMPLIANT"
            self.person_ars = 0.0
            self.buzzer_triggered = False
            self.warning_snapshot_saved = False
            self.critical_snapshot_saved = False
    
    def get_violation_duration(self):
        """Get total violation duration in seconds"""
        if self.violation_start_time:
            return time.time() - self.violation_start_time
        return 0.0
    
    def should_trigger_buzzer(self):
        """Check if buzzer should be triggered for this person"""
        return (
            self.current_state == "CRITICAL" and 
            not self.buzzer_triggered
        )
    
    def mark_buzzer_triggered(self):
        """Mark that buzzer was triggered"""
        self.buzzer_triggered = True
        if self.violation_id:
            self.db.mark_buzzer_triggered(self.violation_id)
    
    def should_save_warning_snapshot(self):
        """Check if WARNING snapshot should be saved"""
        return (
            self.current_state == "WARNING" and 
            not self.warning_snapshot_saved and
            config.SAVE_ON_WARNING
        )
    
    def should_save_critical_snapshot(self):
        """Check if CRITICAL snapshot should be saved"""
        return (
            self.current_state == "CRITICAL" and 
            not self.critical_snapshot_saved and
            config.SAVE_ON_CRITICAL
        )
    
    def mark_snapshot_saved(self, snapshot_type):
        """Mark that snapshot was saved"""
        if snapshot_type == "warning":
            self.warning_snapshot_saved = True
        elif snapshot_type == "critical":
            self.critical_snapshot_saved = True
