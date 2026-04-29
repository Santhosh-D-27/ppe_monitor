#!/usr/bin/env python3
"""
PPE Monitor - Main Entry Point
Orchestrates all system components and manages threads
"""
import cv2
import time
import numpy as np
import threading
import sys
import signal

from src.config import get_config
from src.database import PPEDatabase
from src.detector import PPEDetector
from src.tracker import PersonTracker
from src.alerts import AlertSystem
from src.sensors import SensorSystem
from src.web import init_web, get_stream_state, run_flask, app
from src.utils import get_state_color, get_state_label, get_escalation_label

# Load configuration
config = get_config()

# Initialize components
db = PPEDatabase()
db.cleanup_stale_violations()
detector = PPEDetector()
tracker = PersonTracker(db)
alerts = AlertSystem(db)
sensors = SensorSystem(db)

# Initialize web app
init_web(db, sensors)
stream_state = get_stream_state()

# Shared state for threads
raw_frame = None
raw_lock = threading.Lock()

# Global control
running = True

def signal_handler(sig, frame):
    """Handle Ctrl+C gracefully"""
    global running
    print("\nShutting down PPE Monitor...")
    running = False

    # Cleanup
    try:
        sensors.cleanup()
        alerts.cleanup()
    except:
        pass

    # Give threads time to stop
    time.sleep(1)
    sys.exit(0)
signal.signal(signal.SIGINT, signal_handler)

# ─────────────────────────────────────────────────────────────────────────────
# CAMERA CAPTURE THREAD
# ─────────────────────────────────────────────────────────────────────────────
def capture_thread():
    """Capture frames from camera at 30fps"""
    global raw_frame

    print("Starting camera capture...")
    cap = cv2.VideoCapture(config.CAMERA_ID, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc('M', 'J', 'P', 'G'))
    cap.set(cv2.CAP_PROP_AUDIO_STREAM, -1)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_HEIGHT)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, config.CAMERA_BUFFER)

    if not cap.isOpened():
        print("ERROR: Cannot open camera")
        return

    print(f"Camera opened: {config.CAMERA_WIDTH}x{config.CAMERA_HEIGHT}")

    while running:
        ok, frame = cap.read()
        if ok:
            with raw_lock:
                raw_frame = frame
            time.sleep(0.033)
        else:
            print("WARNING: Failed to read frame")
            time.sleep(0.1)

    cap.release()
    print("Camera capture stopped")

# ─────────────────────────────────────────────────────────────────────────────
# ANNOTATION HELPER
# ─────────────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
# ANNOTATION HELPER
# ─────────────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
# ANNOTATION HELPER
# ─────────────────────────────────────────────────────────────────────────────
def annotate_frame(frame, boxes, confs, cids, persons, fps):
    """
    Draws bounding boxes on frame natively, returns clean frame and HUD data dictionary
    """
    annotated = frame.copy()
    sx, sy = 1.0, 1.0 # Maintain native resolution

    # Draw detection boxes
    for box, conf, cid in zip(boxes, confs, cids):
        x1, y1, x2, y2 = int(box[0]*sx), int(box[1]*sy), int(box[2]*sx), int(box[3]*sy)
        cn = config.CLASS_NAMES[cid]
        clr = config.CLASS_COLORS.get(cn, (200, 200, 200))

        cv2.rectangle(annotated, (x1, y1), (x2, y2), clr, 2)
        cv2.putText(annotated, f"{cn} {conf:.2f}", (x1, max(8, y1-4)),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.5, clr, 2)

    # Draw per-person violation boxes
    for p in persons:
        if p.get('state') not in ['WARNING', 'CRITICAL']:
            continue
        px1, py1, px2, py2 = p['box']
        px1, py1, px2, py2 = int(px1*sx), int(py1*sy), int(px2*sx), int(py2*sy)

        cv2.rectangle(annotated, (px1, py1), (px2, py2), (0, 0, 255), 2)
        ly = max(15, py1 - 10)
        for ppe in p['missing']:
            duration = p.get('duration', 0)
            label = get_escalation_label(duration)
            cv2.putText(annotated, f"NO {ppe} {label} ({int(duration)}s)",
                       (px1, ly), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 2)
            ly -= 18

    # --- COMPILE HUD DATA FOR HTML OVERLAY ---
    has_critical = any(p.get('state') == 'CRITICAL' for p in persons)
    has_warning = any(p.get('state') == 'WARNING' for p in persons)

    if has_critical:
        overall_label, html_color = "DANGER", "#ef4444"
    elif has_warning:
        overall_label, html_color = "WARNING", "#f59e0b"
    else:
        overall_label, html_color = "SAFE", "#10b981"

    max_ars = max([p.get('person_ars', 0) for p in persons], default=0)
    missing_all = [ppe for p in persons for ppe in p.get('missing', [])]

    temp_str = "--"
    if config.ENABLE_SENSORS:
        sensor_data = sensors.get_current_readings()
        if sensor_data['temperature'] is not None:
            temp_str = f"{sensor_data['temperature']:.1f}°C"

    # Pack the stats into a dictionary
    stats_dict = {
        'status': overall_label,
        'color': html_color,
        'max_ars': round(max_ars, 1),
        'missing': ', '.join(set(missing_all)) if missing_all else 'None',
        'fps': fps,
        'temp': temp_str
    }

    return annotated, stats_dict# ─────────────────────────────────────────────────────────────────────────────
# INFERENCE THREAD
# ─────────────────────────────────────────────────────────────────────────────
def inference_thread():
    """Run detection, tracking, and alerts with motion-triggered optimization"""
    global raw_frame

    print("Starting inference thread with motion optimization...")

    # Pre-allocate buffer
    inference_buffer = np.empty((config.CAMERA_HEIGHT, config.CAMERA_WIDTH, 3), dtype=np.uint8)

    fps_start = time.time()
    fps_count = 0
    fps_disp = 0
    frame_count = 0

    # ═══════════════════════════════════════════════════════════
    # MOTION-TRIGGERED OPTIMIZATION SYSTEM
    # ═══════════════════════════════════════════════════════════
    motion_active = False
    motion_start_time = 0  # <--- Add this line
    last_motion_time = 0
    MOTION_TIMEOUT = 30  # Seconds to keep detecting after last motion

    # Track if persons detected in last processed frame
    last_had_persons = False

    # Statistics tracking
    optimization_stats = {
        'total_frames': 0,
        'processed_frames': 0,
        'skipped_frames': 0,
        'low_power_entries': 0,
        'last_mode_change': time.time()
    }
    # Drain stale startup frames
    print("Draining camera buffer...")
    for _ in range(30):
        with raw_lock:
            _ = raw_frame
        time.sleep(0.05)
    print("Buffer drained, starting inference")

    while running:
        frame_count += 1
        optimization_stats['total_frames'] += 1

        # ─────────────────────────────────────────────────────────
        # STEP 1: Check Motion State
        # ─────────────────────────────────────────────────────────
        # ═══════════════════════════════════════════════════════════
        # STRICT POWER MODE LOGIC (Replaces Step 1 & 2)
        # ═══════════════════════════════════════════════════════════
        # ─────────────────────────────────────────────────────────
        # STRICT POWER MODE & SOFT-START LOGIC
        # ─────────────────────────────────────────────────────────
        if config.ENABLE_SENSORS:
            if sensors.motion_detected or last_had_persons:
                if not motion_active:
                    motion_active = True
                    motion_start_time = time.time()  # Record exactly when we woke up
                    optimization_stats['last_mode_change'] = time.time()
                    print("\n[MODE SWITCH] ⚡ Motion detected! SOFT-START INITIATED...")
            else:
                if motion_active:
                    motion_active = False
                    optimization_stats['low_power_entries'] += 1
                    optimization_stats['last_mode_change'] = time.time()
                    print("\n[MODE SWITCH] 💤 No motion. LOW POWER (1 FPS)")
        else:
            motion_active = True
            motion_start_time = 0

        # ─────────────────────────────────────────────────────────
        # STEP 3: Adaptive Frame Skipping with Power Ramping
        # ─────────────────────────────────────────────────────────
        if motion_active:
            # Calculate how many seconds we've been active
            time_active = time.time() - motion_start_time

            if time_active < 1.0:
                # GEAR 1: First second ~3 FPS (Processes every 10th frame)
                if frame_count % 10 != 0:
                    optimization_stats['skipped_frames'] += 1
                    time.sleep(0.01)
                    continue
            elif time_active < 2.0:
                # GEAR 2: Second second ~6 FPS (Processes every 5th frame)
                if frame_count % 5 != 0:
                    optimization_stats['skipped_frames'] += 1
                    time.sleep(0.01)
                    continue
            else:
                # GEAR 3: FULL SPEED ~15 FPS (Processes every 2nd frame)
                if frame_count % 2 == 0:
                    optimization_stats['skipped_frames'] += 1
                    time.sleep(0.01)
                    continue
        else:
            # IDLE: LOW POWER MODE ~1 FPS (Processes every 30th frame)
            if frame_count % 30 != 0:
                optimization_stats['skipped_frames'] += 1
                time.sleep(0.01)
                continue

        # ─────────────────────────────────────────────────────────
        # STEP 4: Process Frame (Standard Detection Pipeline)
        # ─────────────────────────────────────────────────────────
        optimization_stats['processed_frames'] += 1

        # Get frame
        with raw_lock:
            if raw_frame is None:
                continue
            np.copyto(inference_buffer, raw_frame)

        try:
            # Run detection
            boxes, confs, cids, persons = detector.detect(inference_buffer)

            # Update tracker (adds state info to persons)
            persons = tracker.update(persons)

            # Update motion trigger for next iteration (use current frame's detection)
            last_had_persons = len(persons) > 0

            # Update alerts (buzzer and LED)
            temp = None
            if config.ENABLE_SENSORS:
                sensor_data = sensors.get_current_readings()
                temp = sensor_data.get('temperature')
            narration = alerts.update(persons, temperature=temp)

            # Save snapshots if needed
           

            # Calculate FPS
            fps_count += 1
            if time.time() - fps_start >= 1.0:
                fps_disp = fps_count
                fps_count = 0
                fps_start = time.time()

            # Print debug info
            # Print debug info (using processed_frames so it never goes silent)
            # Print debug info
            if optimization_stats['processed_frames'] % 10 == 0:
                active_violations = [p for p in persons if p.get('state') not in ['COMPLIANT', 'GRACE']]
                mode = "FULL" if motion_active else "LOW-POWER"

                if active_violations or config.DEBUG_MODE:
                    efficiency = (optimization_stats['skipped_frames'] / optimization_stats['total_frames'] * 100) if optimization_stats['total_frames'] > 0 else 0
                    print(f"[{mode}] Processed Frame {optimization_stats['processed_frames']} | FPS: {fps_disp} | Persons: {len(persons)} | Violations: {len(active_violations)} | Efficiency: {efficiency:.1f}%")

            # Annotate frame and get HUD data
            annotated, stats_dict = annotate_frame(inference_buffer, boxes, confs, cids, persons, fps_disp)
            for p in persons:
                person_state = tracker.active_persons.get(p['idx'])
                if person_state:
                    # Check if WARNING snapshot needed
                    if person_state.should_save_warning_snapshot():
                        snapshot_path = save_snapshot(annotated, p['idx'], "WARNING")
                        db.update_violation_snapshot(p['violation_id'], "warning", snapshot_path)
                        person_state.mark_snapshot_saved("warning")

                    # Check if CRITICAL snapshot needed
                    if person_state.should_save_critical_snapshot():
                        snapshot_path = save_snapshot(annotated, p['idx'], "CRITICAL")
                        db.update_violation_snapshot(p['violation_id'], "critical", snapshot_path)
                        person_state.mark_snapshot_saved("critical")

            # Add mode indicator to stats dictionary ONLY (HTML handles the display)
            stats_dict['mode'] = "FULL DETECTION" if motion_active else "LOW-POWER (1 FPS)"
            stats_dict['narration'] = narration or ""
            # Update web stream with both the clean video frame and the data
            stream_state.update_data(annotated, stats_dict)
        except Exception as e:
            print(f"Inference error: {e}")
            if config.DEBUG_MODE:
                import traceback
                traceback.print_exc()
            time.sleep(0.5)

    # ═══════════════════════════════════════════════════════════
    # SHUTDOWN: Print Final Statistics
    # ═══════════════════════════════════════════════════════════
    print("\n" + "="*60)
    print("MOTION OPTIMIZATION STATISTICS")
    print("="*60)
    print(f"Total Frames:      {optimization_stats['total_frames']}")
    print(f"Processed Frames:  {optimization_stats['processed_frames']}")
    print(f"Skipped Frames:    {optimization_stats['skipped_frames']}")
    print(f"Efficiency:        {optimization_stats['skipped_frames']/optimization_stats['total_frames']*100:.1f}% frames saved")
    print(f"Low-Power Entries: {optimization_stats['low_power_entries']}")
    print("="*60)

    print("Inference thread stopped")

def save_snapshot(frame, person_idx, state):
    """
    Save snapshot to disk
    Returns: filepath
    """
    import os
    from datetime import datetime

    # Ensure snapshots directory exists
    os.makedirs(config.SNAPSHOT_PATH, exist_ok=True)

    # Generate filename
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    filename = f"snapshot_{timestamp}_p{person_idx}_{state}.jpg"
    filepath = os.path.join(config.SNAPSHOT_PATH, filename)

    # Save image
    cv2.imwrite(filepath, frame)

    if config.DEBUG_MODE:
        print(f"Snapshot saved: {filename}")

    return filepath

# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────
def main():
    """Main entry point"""
    print("=" * 60)
    print("PPE Safety Monitor")
    print("=" * 60)
    print(f"Model: {config.MODEL_PATH}")
    print(f"Database: {config.DB_PATH}")
    print(f"Sensors: {'ENABLED' if config.ENABLE_SENSORS else 'DISABLED'}")
    print(f"Stream: http://{config.HOST}:{config.PORT}")
    print("=" * 60)

    # Start sensor polling (if enabled)
    if config.ENABLE_SENSORS:
        sensors.start()

    # Start threads
    threading.Thread(target=capture_thread, daemon=True).start()
    time.sleep(2)  # Let camera initialize

    threading.Thread(target=inference_thread, daemon=True).start()
    time.sleep(1)

    threading.Thread(target=run_flask, daemon=True).start()

    print("\nSystem ready!")
    print(f"Live stream: http://{config.HOST}:{config.PORT}")
    print(f"Dashboard: http://{config.HOST}:{config.PORT}/dashboard")
    print("Press Ctrl+C to stop\n")

    # Keep main thread alive
    try:
        while running:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nShutdown requested...")

    # Cleanup
    sensors.cleanup()
    alerts.cleanup()
    print("PPE Monitor stopped")

if __name__ == "__main__":
    main()
