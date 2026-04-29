"""
Flask Web Interface for PPE Monitor
Provides live stream, dashboard, and API endpoints
"""
import cv2
import time
import threading
import os
from datetime import datetime
from flask import Flask, Response, render_template_string, jsonify,request, redirect, url_for
from src.config import get_config
from src.database import PPEDatabase
from src.reports import ReportGenerator
from flask import send_from_directory
config = get_config()

app = Flask(__name__)

# Shared state (will be updated by main.py)
# Shared state (will be updated by main.py)
class StreamState:
    def __init__(self):
        self.last_annotated_frame = None
        self.lock = threading.Lock()
        self.detection_updated = threading.Event()
        self.db = None
        self.sensor_system = None
        # Add dictionary to hold live UI data
        self.live_stats = {
            'status': 'WAITING...', 'color': '#888',
            'max_ars': 0.0, 'missing': 'None',
            'fps': 0, 'temp': '--', 'mode': 'INITIALIZING',
            'narration': ''
        }
        
    def update_data(self, frame, stats):
        """Update both the video frame and the live data"""
        with self.lock:
            self.last_annotated_frame = frame
            self.live_stats = stats
            self.detection_updated.set()
    
    def get_frame(self):
        """Get current frame for streaming"""
        with self.lock:
            if self.last_annotated_frame is not None:
                return self.last_annotated_frame.copy()
            return None

stream_state = StreamState()

def generate_stream():
    while True:
        stream_state.detection_updated.wait(timeout=1.0)
        stream_state.detection_updated.clear()
        frame = stream_state.get_frame()
        if frame is not None:
            _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + buffer.tobytes() + b'\r\n')
@app.route('/api/live_data')
def api_live_data():
    """Endpoint for the HTML overlay to fetch live stats"""
    with stream_state.lock:
        return jsonify(stream_state.live_stats)
@app.route('/')
def index():
    """Main page with live video stream and HTML overlay"""
    html = '''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Live PPE Monitor</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body {
                background: #0f172a; font-family: 'Segoe UI', sans-serif;
                color: #f8fafc; min-height: 100vh;
                display: flex; flex-direction: column; align-items: center; padding: 20px;
            }
            .header-container { text-align: center; margin-bottom: 25px; width: 100%; max-width: 960px; }
            h1 { font-size: 2.2em; color: #e2e8f0; margin-bottom: 15px; }
            .nav-links a {
                background: #1e293b; color: #38bdf8; text-decoration: none;
                padding: 10px 20px; border-radius: 8px; font-weight: 600;
                border: 1px solid #334155; margin: 0 5px;
            }
            .video-wrapper {
                background: #000; padding: 10px; border-radius: 12px;
                box-shadow: 0 10px 30px rgba(0,0,0,0.5); border: 2px solid #334155;
                width: 100%; max-width: 960px; display: flex; justify-content: center;
            }
            .camera-container { position: relative; width: 100%; }
            .camera-container img { width: 100%; border-radius: 6px; display: block; }
            
            /* Professional Glassmorphism Overlay */
            .hud-overlay {
                position: absolute; top: 15px; left: 15px;
                background: rgba(15, 23, 42, 0.7);
                backdrop-filter: blur(4px); -webkit-backdrop-filter: blur(4px);
                padding: 15px 20px; border-radius: 8px;
                border: 1px solid rgba(255, 255, 255, 0.1);
                font-family: 'Courier New', monospace; z-index: 10;
                box-shadow: 0 4px 6px rgba(0,0,0,0.3);
            }
            .hud-top-right {
                position: absolute; top: 15px; right: 15px;
                text-align: right; font-family: 'Courier New', monospace;
                text-shadow: 1px 1px 3px rgba(0,0,0,0.8); z-index: 10; font-size: 1.1em;
            }
        </style>
    </head>
    <body>
        <div class="header-container">
            <h1>📷 Live Safety Feed</h1>
            <div class="nav-links">
                <a href="/">Live Stream</a>
                <a href="/dashboard">Violations</a>
                <a href="/report">Analytics Report</a>
            </div>
        </div>
        
        <div class="video-wrapper">
            <div class="camera-container">
                <div class="hud-overlay">
                    <h2 style="margin-bottom: 8px; font-size: 1.5em;">Status: <span id="hud-status" style="color: #10b981;">WAITING...</span></h2>
                    <div style="font-size: 1.2em; line-height: 1.6;">
                        <div>Max ARS: <span id="hud-ars" style="color: white; font-weight: bold;">0.0</span></div>
                        <div>Missing: <span id="hud-missing" style="color: #cbd5e1;">None</span></div>
                    </div>
                </div>
                
                <div class="hud-top-right">
                    <div id="hud-mode" style="color: #10b981; font-weight: bold; margin-bottom: 5px;">INITIALIZING</div>
                    <div style="color: #e2e8f0;">FPS: <span id="hud-fps">0</span></div>
                    <div style="color: #e2e8f0;">Temp: <span id="hud-temp">--</span></div>
                </div>
                <div id="ai-alert-box" style="
    display:none;
    position:absolute; bottom:15px; left:15px; right:15px;
    background:rgba(239,68,68,0.15);
    border:1px solid #ef4444;
    border-radius:8px; padding:12px 15px;
    font-family:'Segoe UI',sans-serif;
    backdrop-filter:blur(4px);
    z-index:20;">
    <span style="color:#ef4444; font-weight:bold; font-size:0.85em;">
        🤖 AI SAFETY ALERT
    </span>
    <p id="ai-alert-text" style="
        color:#fca5a5; margin:5px 0 0 0;
        font-size:0.9em; line-height:1.4;">
    </p>
</div>
                <img src="/video" alt="Camera Feed Loading...">
            </div>
        </div>

        <script>
            // Poll the backend for UI updates without refreshing the video
            setInterval(() => {
                fetch('/api/live_data')
                    .then(r => r.json())
                    .then(data => {
                        const statusEl = document.getElementById('hud-status');
                        statusEl.innerText = data.status;
                        statusEl.style.color = data.color;
                        
                        document.getElementById('hud-ars').innerText = data.max_ars;
                        
                        const missEl = document.getElementById('hud-missing');
                        missEl.innerText = data.missing;
                        missEl.style.color = data.missing !== 'None' ? '#f59e0b' : '#cbd5e1';

                        const modeEl = document.getElementById('hud-mode');
                        modeEl.innerText = data.mode;
                        modeEl.style.color = data.mode.includes('FULL') ? '#10b981' : '#94a3b8';

                        document.getElementById('hud-fps').innerText = data.fps;
                        document.getElementById('hud-temp').innerText = data.temp;
                        const alertBox = document.getElementById('ai-alert-box');
const alertText = document.getElementById('ai-alert-text');
if (data.narration && data.narration.length > 0) {
    alertText.innerText = data.narration;
    alertBox.style.display = 'block';
} else {
    alertBox.style.display = 'none';
}
                    }).catch(e => console.error(e));
            }, 300); // Super fast 300ms update
        </script>
    </body>
    </html>
    '''
    return html
@app.route('/video')
def video():
    """Video streaming route"""
    return Response(
        generate_stream(),
        mimetype='multipart/x-mixed-replace; boundary=frame',
        headers={'Cache-Control': 'no-cache', 'Pragma': 'no-cache'}
    )

@app.route('/dashboard')
@app.route('/dashboard')
def dashboard():
    """Violation dashboard with CSS Image Modal popups and Manual Resolve"""
    if stream_state.db is None:
        return "<h1>Database not initialized</h1>"

    import os
    from datetime import datetime
    violations = stream_state.db.get_recent_violations(limit=50)

    rows = ""
    for v in violations:
        start_time = datetime.fromtimestamp(v['start_time']).strftime('%Y-%m-%d %H:%M:%S')
        is_ongoing = v['end_time'] is None
        
        end_time_display = 'Ongoing' if is_ongoing else datetime.fromtimestamp(v['end_time']).strftime('%H:%M:%S')
        duration = f"{v['max_duration']:.1f}s" if v['max_duration'] is not None else "N/A"
        missing = ", ".join(v['missing_ppe'])

        # Color coding for state
        state_color = {'GRACE': '#10b981', 'WARNING': '#f59e0b', 'CRITICAL': '#ef4444'}.get(v['final_state'], '#888')

        # Logic: Create a unique ID for each modal trigger
        snap_links = []
        if v.get('warning_snapshot'):
            fname = os.path.basename(v['warning_snapshot'])
            snap_links.append(f'<span class="snap-link warning" onclick="openModal(\'/snapshots/{fname}\')">[Warning Pic]</span>')

        if v.get('critical_snapshot'):
            fname = os.path.basename(v['critical_snapshot'])
            snap_links.append(f'<span class="snap-link critical" onclick="openModal(\'/snapshots/{fname}\')">[Critical Pic]</span>')

        # Hide evidence column entirely if no images exist (cleaner UI)
        if not snap_links:
            evidence_html = '<span style="color: #444; font-style: italic;">(No evidence)</span>'
        else:
            evidence_html = " / ".join(snap_links)

        # --- NEW RESOLUTION LOGIC ---
        if is_ongoing:
            res_cell = f'''
                <a href="/resolve_manual/{v['id']}" 
                   style="background: #10b981; color: white; padding: 6px 12px; border-radius: 6px; text-decoration: none; font-size: 0.85em; font-weight: bold; box-shadow: 0 2px 4px rgba(0,0,0,0.2);">
                   Resolve Now
                </a>
            '''
        else:
            res_cell = f'<span style="color: #94a3b8;">{v["resolved_by"] or "N/A"}</span>'

        rows += f'''
        <tr>
            <td>{v['id']}</td>
            <td>Target {v['person_idx']}</td>
            <td>{start_time}</td>
            <td style="color: {'#fb923c' if is_ongoing else '#94a3b8'};">{end_time_display}</td>
            <td>{duration}</td>
            <td>{missing}</td>
            <td style="color: {state_color}; font-weight: bold;">{v['final_state'] or 'PENDING'}</td>
            <td>{evidence_html}</td>
            <td>{res_cell}</td>
        </tr>
        '''

    html = f'''
    <html>
    <head>
        <title>PPE Monitor - Dashboard</title>
        <style>
            body {{ margin: 0; padding: 20px; background: #0f172a; font-family: 'Segoe UI', sans-serif; color: #f8fafc; }}
            h1 {{ text-align: center; color: #38bdf8; margin-bottom: 30px; }}

            /* Table Styling */
            table {{ width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 10px; overflow: hidden; box-shadow: 0 10px 30px rgba(0,0,0,0.3); }}
            th {{ background: #334155; color: #38bdf8; padding: 15px; text-align: left; border-bottom: 2px solid #0ea5e9; }}
            td {{ padding: 12px 15px; border-bottom: 1px solid #334155; }}
            tr:hover {{ background: #1e293b; filter: brightness(1.2); }}

            /* Link Styling */
            .snap-link {{ cursor: pointer; font-weight: bold; text-decoration: underline; transition: 0.2s; }}
            .snap-link.warning {{ color: #f59e0b; }}
            .snap-link.critical {{ color: #ef4444; }}
            .snap-link:hover {{ filter: brightness(1.5); }}

            /* MODAL STYLES */
            .modal {{ display: none; position: fixed; z-index: 1000; left: 0; top: 0; width: 100%; height: 100%; background-color: rgba(0,0,0,0.9); }}
            .modal-content {{ margin: auto; display: block; width: 80%; max-width: 800px; max-height: 80%; border: 5px solid #38bdf8; border-radius: 10px; margin-top: 50px; }}
            .close {{ position: absolute; top: 15px; right: 35px; color: #f1f1f1; font-size: 40px; font-weight: bold; cursor: pointer; }}

            .nav {{ text-align: center; margin-bottom: 30px; }}
            .nav a {{ color: #38bdf8; text-decoration: none; padding: 10px 20px; border: 1px solid #38bdf8; border-radius: 5px; margin: 0 10px; transition: 0.3s; }}
            .nav a:hover {{ background: #38bdf8; color: #0f172a; }}
        </style>
    </head>
    <body>
        <h1>🛡️ Violation Management Dashboard</h1>

        <div class="nav">
            <a href="/">Live Stream</a>
            <a href="/report">Analytics Report</a>
        </div>

        <table>
            <thead>
                <tr><th>ID</th><th>Subject</th><th>Start Time</th><th>End Time</th><th>Duration</th><th>Missing PPE</th><th>State</th><th>Evidence</th><th>Resolved By</th></tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>

        <div id="imageModal" class="modal">
            <span class="close" onclick="closeModal()">&times;</span>
            <img class="modal-content" id="img01">
            <div id="caption" style="text-align:center; color:#ccc; padding:10px; font-size:20px;">Violation Evidence Snapshot</div>
        </div>

        <script>
            // Modal Functions
            function openModal(imgSrc) {{
                document.getElementById("imageModal").style.display = "block";
                document.getElementById("img01").src = imgSrc;
            }}

            function closeModal() {{
                document.getElementById("imageModal").style.display = "none";
            }}

            window.onclick = function(event) {{
                let modal = document.getElementById("imageModal");
                if (event.target == modal) {{ closeModal(); }}
            }}

            // --- NEW: Auto-Updating Table Logic ---
            setInterval(function() {{
                // Check if the supervisor is currently looking at an image
                let isModalOpen = document.getElementById("imageModal").style.display === "block";
                
                // Only auto-update if the modal is CLOSED
                if (!isModalOpen) {{
                    fetch('/dashboard')
                        .then(response => response.text())
                        .then(html => {{
                            // Convert the fetched text into an HTML document
                            let parser = new DOMParser();
                            let doc = parser.parseFromString(html, 'text/html');
                            
                            // Extract just the new table body and replace the old one
                            let newTbody = doc.querySelector('tbody').innerHTML;
                            document.querySelector('tbody').innerHTML = newTbody;
                        }})
                        .catch(err => console.log("Waiting for server..."));
                }}
            }}, 2000);
        </script>
    </body>
    </html>
    '''
    return html
@app.route('/api/stats')
def api_stats():
    """JSON API endpoint for system statistics"""
    if stream_state.db is None:
        return jsonify({'error': 'Database not initialized'})
    
    violations = stream_state.db.get_recent_violations(limit=100)
    active_violations = stream_state.db.get_active_violations()
    
    stats = {
        'timestamp': time.time(),
        'total_violations': len(violations),
        'active_violations': len(active_violations),
        'violations_today': stream_state.db.get_violation_count_today(),
        'recent_violations': [
            {
                'id': v['id'],
                'person_idx': v['person_idx'],
                'start_time': v['start_time'],
                'missing_ppe': v['missing_ppe'],
                'max_ars': v['max_ars'],
                'final_state': v['final_state']
            }
            for v in violations[:10]  # Last 10 violations
        ]
    }
    
    # Add sensor data if available
    if stream_state.sensor_system:
        sensor_data = stream_state.sensor_system.get_current_readings()
        stats['environment'] = sensor_data
    
    return jsonify(stats)

@app.route('/api/violations')
def api_violations():
    """JSON API endpoint for violation list"""
    if stream_state.db is None:
        return jsonify({'error': 'Database not initialized'})
    
    limit = int(request.args.get('limit', 100))
    violations = stream_state.db.get_recent_violations(limit=limit)
    
    return jsonify({
        'count': len(violations),
        'violations': violations
    })

def init_web(db: PPEDatabase, sensor_system=None):
    """Initialize web app with database and sensor references"""
    stream_state.db = db
    stream_state.sensor_system = sensor_system
    print("Web app initialized with database")

def get_stream_state():
    """Get stream state object (for main.py to update frames)"""
    return stream_state

def run_flask():
    """Run Flask app (called from main.py)"""
    app.run(host=config.HOST, port=config.PORT, threaded=True, debug=False)
# Add this to web.py after the existing routes (around line 200)
@app.route('/snapshots/<path:filename>')
def serve_snapshot(filename):
    """Allow the browser to access files in the snapshots directory"""
    return send_from_directory(config.SNAPSHOT_PATH, filename)

@app.route('/report')
def safety_report():
    """High-level consultative safety report with strategic AI insights"""
    if stream_state.db is None:
        return "<h1>Database not initialized</h1>"

    # 1. Get API key from config
    try:
        api_key = config.parser.get('reporting', 'groq_api_key', fallback=None)
        if not api_key:
            api_key = None
    except:
        api_key = None

    # 2. Initialize Generator and Gather Data
    generator = ReportGenerator(stream_state.db, api_key=api_key)
    violations = stream_state.db.get_recent_violations(limit=1000)

    # 3. Process Data
    stats = generator._calculate_statistics(violations)
    shifts = generator.analyze_shifts(violations)
    
    # 4. Generate the Detailed AI Insights
    # The generator now returns a dict: {'executive_summary': '', 'risk_factors': [], 'recommendations': []}
    ai_analysis = generator._generate_ai_insights(violations, stats, shifts)

    # 5. Prepare Chart Data
    hourly = generator.get_hourly_distribution(violations)
    import json
    hourly_labels = list(range(24))
    hourly_data = [hourly[h] for h in hourly_labels]
    shift_labels = list(shifts.keys())
    shift_data = [shifts[s]['violations'] for s in shift_labels]
    shift_compliance = [shifts[s]['compliance_rate'] for s in shift_labels]

    # Overall status logic
    if stats['compliance_rate'] >= 85:
        status, status_color = 'SAFE', '#10b981'
    elif stats['compliance_rate'] >= 70:
        status, status_color = 'WARNING', '#f59e0b'
    else:
        status, status_color = 'DANGER', '#ef4444'

    # Build AI HTML components
    risk_html = "".join([f'<div class="insight-item risk">⚠️ {r}</div>' for r in ai_analysis.get('risk_factors', [])])
    rec_html = "".join([f'<div class="insight-item action">✅ {r}</div>' for r in ai_analysis.get('recommendations', [])])

    html = f'''
<!DOCTYPE html>
<html>
<head>
    <title>Strategic PPE Safety Report</title>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <script src="/static/js/chart.umd.min.js"></script>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: #f3f4f6;
            padding: 20px;
            color: #1f2937;
        }}
        .container {{ max-width: 1400px; margin: 0 auto; }}
        
        /* Header Section */
        .header {{ 
            background: white; padding: 30px; border-radius: 15px; 
            margin-bottom: 20px; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1);
            border-top: 8px solid {status_color};
        }}
        .status-badge {{ 
            display: inline-block; padding: 8px 20px; border-radius: 50px; 
            color: white; font-weight: bold; background: {status_color}; 
        }}

        /* AI Insights Grid */
        .insights-grid {{ 
            display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-bottom: 25px; 
        }}
        .exec-summary {{ 
            grid-column: span 2; background: white; padding: 25px; border-radius: 15px;
            border-left: 10px solid #6366f1; box-shadow: 0 4px 6px rgba(0,0,0,0.05);
        }}
        .insight-card {{ 
            background: white; padding: 25px; border-radius: 15px; 
            box-shadow: 0 4px 6px rgba(0,0,0,0.05); 
        }}
        .insight-item {{ 
            padding: 12px; margin: 8px 0; border-radius: 8px; font-size: 0.95em; 
        }}
        .risk {{ background: #fef2f2; border-left: 4px solid #ef4444; }}
        .action {{ background: #f0fdf4; border-left: 4px solid #10b981; }}

        /* Metrics & Charts */
        .metrics {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 15px; margin-bottom: 20px; }}
        .metric-card {{ background: white; padding: 20px; border-radius: 12px; text-align: center; }}
        .metric-value {{ font-size: 2.2em; font-weight: bold; color: #4f46e5; }}
        
        .charts {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-bottom: 20px; }}
        .chart-card {{ background: white; padding: 20px; border-radius: 12px; height: 350px; }}

        .shift-table {{ background: white; padding: 25px; border-radius: 12px; margin-top: 20px; }}
        table {{ width: 100%; border-collapse: collapse; }}
        th {{ background: #f9fafb; padding: 15px; text-align: left; border-bottom: 2px solid #e5e7eb; }}
        td {{ padding: 15px; border-bottom: 1px solid #f3f4f6; }}
        
        .nav-links {{ text-align: center; margin-top: 30px; }}
        .nav-links a {{ 
            text-decoration: none; color: #4f46e5; font-weight: 600; 
            margin: 0 15px; padding: 10px 20px; background: white; border-radius: 8px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div style="display: flex; justify-content: space-between; align-items: center;">
                <div>
                    <h1>🛡️ Strategic PPE Compliance Analysis</h1>
                    <p style="color: #6b7280;">Audit Date: {datetime.now().strftime("%B %d, %Y")}</p>
                </div>
                <div class="status-badge">{status} PHASE</div>
            </div>
        </div>

        <div class="insights-grid">
            <div class="exec-summary">
                <h2 style="color: #4f46e5; margin-bottom: 10px;">📋 Executive Summary</h2>
                <p style="font-size: 1.1em; color: #4b5563; line-height: 1.6;">"{ai_analysis.get('executive_summary', 'Awaiting data synthesis...')}"</p>
            </div>
            
            <div class="insight-card">
                <h3 style="color: #ef4444; margin-bottom: 15px;">🚩 Priority Risk Factors</h3>
                {risk_html}
            </div>

            <div class="insight-card">
                <h3 style="color: #10b981; margin-bottom: 15px;">🚀 Recommended Corrective Actions</h3>
                {rec_html}
            </div>
        </div>

        <div class="metrics">
            <div class="metric-card"><div class="metric-value">{stats['total_violations']}</div><div style="color: #6b7280;">Total Incidents</div></div>
            <div class="metric-card"><div class="metric-value" style="color:#ef4444;">{stats['critical_violations']}</div><div style="color: #6b7280;">Critical Alerts</div></div>
            <div class="metric-card"><div class="metric-value" style="color:{status_color};">{stats['compliance_rate']:.1f}%</div><div style="color: #6b7280;">Site Compliance</div></div>
            <div class="metric-card"><div class="metric-value">{stats['avg_resolution_time']:.1f}s</div><div style="color: #6b7280;">Avg. Compliance Lag</div></div>
            <div class="metric-card"><div class="metric-value" style="color:#f59e0b;">{stats.get('avg_temp', '--')}°C</div><div style="color: #6b7280;">Avg Climate</div></div>
        </div>

        <div class="charts">
            <div class="chart-card"><h3>Hourly Incident Frequency</h3><canvas id="hourlyChart"></canvas></div>
            <div class="chart-card"><h3>Equipment Violation Mix</h3><canvas id="ppeChart"></canvas></div>
            <div class="chart-card"><h3>Shift-Wise Performance</h3><canvas id="shiftChart"></canvas></div>
            <div class="chart-card"><h3>Severity Triage</h3><canvas id="severityChart"></canvas></div>
        </div>

        <div class="shift-table">
            <h3 style="margin-bottom: 15px;">📅 Shift Intelligence Audit</h3>
            <table>
                <thead>
                    <tr><th>Shift Name</th><th>Active Hours</th><th>Violations</th><th>Critical Failures</th><th>Compliance</th></tr>
                </thead>
                <tbody>
'''

    for name, data in shifts.items():
        comp_clr = '#10b981' if data['compliance_rate'] >= 85 else '#f59e0b' if data['compliance_rate'] >= 70 else '#ef4444'
        html += f'''
                    <tr>
                        <td><strong>{name.split(' (')[0]}</strong></td>
                        <td>{data.get('hours', 'N/A')}</td>
                        <td>{data['violations']}</td>
                        <td style="color:#ef4444; font-weight:bold;">{data['critical']}</td>
                        <td style="color:{comp_clr}; font-weight:bold;">{data['compliance_rate']:.1f}%</td>
                    </tr>
'''

    html += f'''
                </tbody>
            </table>
        </div>

        <div class="nav-links">
            <a href="/">Live Monitor</a>
            <a href="/dashboard">Violation Logs</a>
            <a href="/report" style="background: #4f46e5; color: white;">Recalculate Audit</a>
        </div>
    </div>

    <script>
        // Line Chart
        new Chart(document.getElementById('hourlyChart'), {{
            type: 'line',
            data: {{
                labels: {json.dumps(hourly_labels)},
                datasets: [{{
                    label: 'Violations',
                    data: {json.dumps(hourly_data)},
                    borderColor: '#4f46e5', tension: 0.3, fill: true, backgroundColor: 'rgba(79, 70, 229, 0.05)'
                }}]
            }},
            options: {{ maintainAspectRatio: false, plugins: {{ legend: {{ display: false }} }} }}
        }});

        // Doughnut Chart
        new Chart(document.getElementById('ppeChart'), {{
            type: 'doughnut',
            data: {{
                labels: ['Helmet', 'Mask', 'Vest'],
                datasets: [{{
                    data: [{stats['helmet_violations']}, {stats['mask_violations']}, {stats['vest_violations']}],
                    backgroundColor: ['#ef4444', '#f59e0b', '#10b981']
                }}]
            }},
            options: {{ maintainAspectRatio: false }}
        }});

        // Shift Bar Chart
        new Chart(document.getElementById('shiftChart'), {{
            type: 'bar',
            data: {{
                labels: {json.dumps([s.split(' (')[0] for s in shift_labels])},
                datasets: [{{
                    label: 'Violations',
                    data: {json.dumps(shift_data)},
                    backgroundColor: '#4f46e5'
                }}, {{
                    label: 'Compliance %',
                    data: {json.dumps(shift_compliance)},
                    backgroundColor: '#10b981',
                    yAxisID: 'y1'
                }}]
            }},
            options: {{ maintainAspectRatio: false, scales: {{ y1: {{ position: 'right', max: 100 }} }} }}
        }});

        // Severity Chart
        const grace = {sum(1 for v in violations if v.get('final_state') == 'GRACE')};
        const warning = {sum(1 for v in violations if v.get('final_state') == 'WARNING')};
        new Chart(document.getElementById('severityChart'), {{
            type: 'bar',
            data: {{
                labels: ['Grace', 'Warning', 'Critical'],
                datasets: [{{
                    data: [grace, warning, {stats['critical_violations']}],
                    backgroundColor: ['#10b981', '#f59e0b', '#ef4444']
                }}]
            }},
            options: {{ maintainAspectRatio: false, plugins: {{ legend: {{ display: false }} }} }}
        }});
    </script>
</body>
</html>
'''
    return html
from src.reports import ReportGenerator

# Initialize the generator (using the same DB as the stream)
# If you want to use the AI features, put your Groq key here
report_gen = ReportGenerator(stream_state.db, api_key=None)

@app.route('/report')
def analytics_report():
    """Renders the detailed shift report with trend analysis"""
    report_data = report_gen.generate_shift_report()
    stats = report_data['stats']
    insights = report_data['insights']
    shifts = report_data['shift_data']

    # Build the Shift Breakdown HTML
    shift_html = ""
    for name, data in shifts.items():
        shift_html += f'''
        <div class="stat-box">
            <div style="font-size: 1em; color: #888;">{name}</div>
            <div class="stat-value" style="font-size: 1.8em;">{data['violations']}</div>
            <div style="font-size: 0.8em; color: #fa0;">{data['critical']} Critical</div>
        </div>
        '''

    # Build the Insights HTML
    insights_html = "".join([f"<li>{item}</li>" for item in insights])

    html = f'''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Safety Analytics Report</title>
        <style>
            body {{ background: #0f172a; color: #f8fafc; font-family: 'Segoe UI', sans-serif; padding: 40px; }}
            .container {{ max-width: 1000px; margin: auto; }}
            h1, h2 {{ color: #38bdf8; }}
            .stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px; margin: 30px 0; }}
            .stat-box {{ background: #1e293b; padding: 20px; border-radius: 12px; border: 1px solid #334155; text-align: center; }}
            .stat-value {{ font-size: 2.5em; font-weight: bold; color: #f1f5f9; }}
            .insights-box {{ background: #0ea5e915; border-left: 4px solid #0ea5e9; padding: 20px; border-radius: 4px; margin: 30px 0; }}
            ul {{ line-height: 1.8; font-size: 1.1em; list-style-type: none; padding: 0; }}
            li {{ margin-bottom: 10px; }}
            .nav-back {{ margin-bottom: 20px; }}
            .nav-back a {{ color: #38bdf8; text-decoration: none; font-weight: bold; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="nav-back"><a href="/">← Back to Live Feed</a></div>
            <h1>📊 Safety Analytics Report</h1>
            <p>Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>

            <div class="insights-box">
                <h2>Key Insights & Trends</h2>
                <ul>{insights_html}</ul>
            </div>

            <h2>Shift Breakdown</h2>
            <div class="stats-grid">{shift_html}</div>

            <h2>Overall Performance</h2>
            <div class="stats-grid">
                <div class="stat-box">
                    <div class="stat-value">{stats['compliance_rate']}%</div>
                    <div style="color: #888;">Compliance Rate</div>
                </div>
                <div class="stat-box">
                    <div class="stat-value">{stats['avg_resolution_time']}s</div>
                    <div style="color: #888;">Avg Resolution Time</div>
                </div>
                <div class="stat-box">
                    <div class="stat-value">{stats['total_violations']}</div>
                    <div style="color: #888;">Total Violations</div>
                </div>
            </div>
        </div>
    </body>
    </html>
    '''
    return html
@app.route('/resolve_manual/<int:violation_id>')
def resolve_manual(violation_id):
    """Manually marks an ongoing violation as resolved by a supervisor"""
    if stream_state.db:
        conn = stream_state.db._get_connection()
        cursor = conn.cursor()
        # Update the specific violation: set end time and resolution method
        cursor.execute('''
            UPDATE violations 
            SET end_time = ?, 
                resolved_by = 'manual_supervisor',
                final_state = CASE WHEN final_state IS NULL THEN 'RESOLVED' ELSE final_state END
            WHERE id = ? AND end_time IS NULL
        ''', (time.time(), violation_id))
        conn.commit()
        conn.close()
    
    return redirect(url_for('dashboard'))
@app.route('/shutdown')
def shutdown():
    import subprocess
    subprocess.Popen(['sudo', 'shutdown', '-h', 'now'])
    return '<h1>Shutting down safely... wait 10 seconds then unplug.</h1>'
