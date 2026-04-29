"""
Database operations for PPE Monitor
Handles violation tracking, state changes, alerts, and metrics
Now includes auto-repair for malformed database files.
"""
import sqlite3
import json
import time
import threading
import os
from datetime import datetime
from src.config import get_config

config = get_config()

class PPEDatabase:
    def __init__(self, db_path=None):
        self.db_path = db_path or config.DB_PATH
        self.lock = threading.Lock()
        
        # Step 1: Check for corruption and repair if necessary
        self._check_and_repair()
        
        # Step 2: Initialize tables (and enable WAL mode)
        self._create_tables()

    def _check_and_repair(self):
        """Detects malformed database and resets it automatically to prevent crashes"""
        if not os.path.exists(self.db_path):
            return

        try:
            # Attempt to connect and run a quick integrity check
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            # This will throw a DatabaseError if the file is malformed
            cursor.execute('PRAGMA integrity_check;')
            result = cursor.fetchone()[0]
            conn.close()
            
            if result != "ok":
                raise sqlite3.DatabaseError("Integrity check failed")
                
        except (sqlite3.DatabaseError, sqlite3.OperationalError) as e:
            print(f"\n[DATABASE REPAIR] 🛠️ Corrupted database detected: {e}")
            print(f"[DATABASE REPAIR] 🗑️ Deleting malformed file: {self.db_path}")
            try:
                # Close any existing connections and delete the file
                if os.path.exists(self.db_path): 
                    os.remove(self.db_path)
                
                # Also clean up WAL temporary files if they exist
                for ext in ["-wal", "-shm", "-journal"]:
                    tmp_file = self.db_path + ext
                    if os.path.exists(tmp_file):
                        os.remove(tmp_file)
                        
                print("[DATABASE REPAIR] ✅ Success. A fresh database will be created.")
            except Exception as delete_error:
                print(f"[DATABASE REPAIR] ❌ Critical Error: Could not delete file: {delete_error}")

    def _get_connection(self):
        """Create new connection per thread"""
        return sqlite3.connect(self.db_path, check_same_thread=False)

    def _create_tables(self):
        """Initialize database schema"""
        conn = self._get_connection()
        cursor = conn.cursor()
        
        # Enable WAL mode - much safer for SD cards and prevents locking issues
        try:
            cursor.execute('PRAGMA journal_mode=WAL;')
        except sqlite3.Error:
            pass # Fallback to default if WAL is not supported

        # Violations table - tracks complete violation lifecycle
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS violations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_idx INTEGER NOT NULL,
                start_time REAL NOT NULL,
                end_time REAL,
                missing_ppe TEXT NOT NULL,
                final_state TEXT,
                max_duration REAL,
                max_ars REAL,
                warning_snapshot TEXT,
                critical_snapshot TEXT,
                buzzer_triggered INTEGER DEFAULT 0,
                resolved_by TEXT
            )
        ''')

        # State changes - audit trail of every state transition
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS state_changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                violation_id INTEGER NOT NULL,
                timestamp REAL NOT NULL,
                old_state TEXT NOT NULL,
                new_state TEXT NOT NULL,
                person_ars REAL,
                duration REAL,
                FOREIGN KEY (violation_id) REFERENCES violations (id)
            )
        ''')

        # Alerts - log all system alerts (buzzer, LED, snapshots)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                alert_type TEXT NOT NULL,
                person_idx INTEGER,
                reason TEXT,
                details TEXT
            )
        ''')

        # Environment - sensor data from DHT22, PIR
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS environment (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                temperature REAL,
                humidity REAL,
                motion_detected INTEGER
            )
        ''')

        # Daily stats - computed compliance metrics
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS daily_stats (
                date TEXT PRIMARY KEY,
                total_time REAL,
                compliant_time REAL,
                compliance_rate REAL,
                total_violations INTEGER,
                avg_resolution_time REAL,
                max_ars REAL
            )
        ''')

        conn.commit()
        conn.close()

    def start_violation(self, person_idx, missing_ppe):
        """Start a new violation record"""
        with self.lock:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO violations (person_idx, start_time, missing_ppe)
                VALUES (?, ?, ?)
            ''', (person_idx, time.time(), json.dumps(missing_ppe)))
            violation_id = cursor.lastrowid
            conn.commit()
            conn.close()
            return violation_id

    def log_state_change(self, violation_id, old_state, new_state, person_ars, duration):
        """Log a state transition"""
        with self.lock:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO state_changes
                (violation_id, timestamp, old_state, new_state, person_ars, duration)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (violation_id, time.time(), old_state, new_state, person_ars, duration))
            conn.commit()
            conn.close()

    def update_violation_snapshot(self, violation_id, snapshot_type, snapshot_path):
        """Update violation with snapshot path"""
        with self.lock:
            conn = self._get_connection()
            cursor = conn.cursor()
            if snapshot_type == "warning":
                cursor.execute('UPDATE violations SET warning_snapshot = ? WHERE id = ?', 
                             (snapshot_path, violation_id))
            elif snapshot_type == "critical":
                cursor.execute('UPDATE violations SET critical_snapshot = ? WHERE id = ?', 
                             (snapshot_path, violation_id))
            conn.commit()
            conn.close()

    def end_violation(self, violation_id, final_state, max_duration, max_ars, resolved_by):
        """Mark violation as resolved"""
        with self.lock:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE violations
                SET end_time = ?, final_state = ?, max_duration = ?,
                    max_ars = ?, resolved_by = ?
                WHERE id = ?
            ''', (time.time(), final_state, max_duration, max_ars, resolved_by, violation_id))
            conn.commit()
            conn.close()

    def mark_buzzer_triggered(self, violation_id):
        """Mark that buzzer was triggered for this violation"""
        with self.lock:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('UPDATE violations SET buzzer_triggered = 1 WHERE id = ?', (violation_id,))
            conn.commit()
            conn.close()

    def log_alert(self, alert_type, person_idx=None, reason=None, details=None):
        """Log system alert (buzzer, LED, snapshot)"""
        with self.lock:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO alerts (timestamp, alert_type, person_idx, reason, details)
                VALUES (?, ?, ?, ?, ?)
            ''', (time.time(), alert_type, person_idx, reason, details))
            conn.commit()
            conn.close()

    def log_environment(self, temperature=None, humidity=None, motion_detected=0):
        """Log environmental sensor data"""
        with self.lock:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO environment (timestamp, temperature, humidity, motion_detected)
                VALUES (?, ?, ?, ?)
            ''', (time.time(), temperature, humidity, motion_detected))
            conn.commit()
            conn.close()

    def get_recent_violations(self, limit=100):
        """Get recent violations for dashboard"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id, person_idx, start_time, end_time, missing_ppe,
                   final_state, max_duration, max_ars, resolved_by,
                   warning_snapshot, critical_snapshot
            FROM violations
            ORDER BY start_time DESC
            LIMIT ?
        ''', (limit,))
        rows = cursor.fetchall()
        conn.close()

        violations = []
        for row in rows:
            violations.append({
                'id': row[0],
                'person_idx': row[1],
                'start_time': row[2],
                'end_time': row[3],
                'missing_ppe': json.loads(row[4]),
                'final_state': row[5],
                'max_duration': row[6],
                'max_ars': row[7],
                'resolved_by': row[8],
                'warning_snapshot': row[9],
                'critical_snapshot': row[10]
            })
        return violations

    def get_active_violations(self):
        """Get currently active (unresolved) violations"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id, person_idx, start_time, missing_ppe
            FROM violations
            WHERE end_time IS NULL
            ORDER BY start_time DESC
        ''')
        rows = cursor.fetchall()
        conn.close()

        violations = []
        for row in rows:
            violations.append({
                'id': row[0],
                'person_idx': row[1],
                'start_time': row[2],
                'missing_ppe': json.loads(row[3])
            })
        return violations

    def get_violation_count_today(self):
        """Get total violations today"""
        conn = self._get_connection()
        cursor = conn.cursor()
        today_start = datetime.now().replace(hour=0, minute=0, second=0).timestamp()
        cursor.execute('SELECT COUNT(*) FROM violations WHERE start_time >= ?', (today_start,))
        count = cursor.fetchone()[0]
        conn.close()
        return count
    def update_violation_missing_ppe(self, violation_id, missing_ppe):

        """Update missing PPE list as situation changes"""

        with self.lock:

            conn = self._get_connection()

            cursor = conn.cursor()

            cursor.execute(

                'UPDATE violations SET missing_ppe = ? WHERE id = ?',

                (json.dumps(missing_ppe), violation_id)

            )

            conn.commit()

            conn.close()
    def close(self):
        """Cleanup"""
        pass
    def cleanup_stale_violations(self):
        """Finds violations that never closed and marks them as 'System Reset'"""
        with self.lock:
            conn = self._get_connection()
            cursor = conn.cursor()
            # Mark any ongoing violation from a previous run as closed
            cursor.execute('''
                UPDATE violations 
                SET end_time = start_time, 
                    final_state = 'INCOMPLETE',
                    resolved_by = 'system_restart'
                WHERE end_time IS NULL
            ''')
            conn.commit()
            conn.close()
            print("[DATABASE] 🧹 Cleaned up stale 'Ongoing' sessions.")
