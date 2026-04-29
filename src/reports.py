"""
PPE Monitor - Shift Report Generator
Now includes trend detection across shifts.
"""
import json
import time
from datetime import datetime
from collections import Counter

try:
    from groq import Groq
    GROQ_AVAILABLE = True
except ImportError:
    GROQ_AVAILABLE = False

class ReportGenerator:
    def __init__(self, db, api_key=None):
        self.db = db
        self.api_key = api_key
        # Check if internet is actually available even if key is provided
        self.use_ai = GROQ_AVAILABLE and bool(api_key)

        if self.use_ai:
            print("Report generator: AI mode (Groq API)")
        else:
            print("Report generator: Template mode (rule-based)")

    def check_internet(self):
        """Quick internet connectivity check"""
        try:
            import socket
            socket.create_connection(("8.8.8.8", 53), timeout=2)
            return True
        except OSError:
            return False

    def _detect_violation_trend(self, shift_data):
        """
        Logic: Compare consecutive shifts to see if violations are rising.
        Input: Result from analyze_shifts()
        """
        # Define the order of shifts to check the trend
        shift_order = [
            'Morning (6 AM - 2 PM)', 
            'Evening (2 PM - 10 PM)', 
            'Night (10 PM - 6 AM)'
        ]
        
        # Extract counts in order
        values = [shift_data[name]['violations'] for name in shift_order]
        
        trend_steps = []
        for i in range(1, len(values)):
            if values[i] > values[i-1]:
                trend_steps.append("increase")
            elif values[i] < values[i-1]:
                trend_steps.append("decrease")
            else:
                trend_steps.append("stable")

        # If violations went up twice (Morning -> Evening and Evening -> Night)
        if trend_steps.count("increase") >= 2:
            return "📈 Violation trend increasing significantly across shifts."
        elif "increase" in trend_steps:
            return "📊 Minor upward trend in violations detected."
        elif trend_steps.count("decrease") >= 2:
            return "📉 Positive trend: Violations decreasing across shifts."
        
        return None

    def generate_shift_report(self):
        """Generate complete shift report with insights"""
        violations = self.db.get_recent_violations(limit=1000)
        stats = self._calculate_statistics(violations)
        
        # Calculate shift-specific data
        shift_data = self.analyze_shifts(violations)
        
        # Generate insights (AI or template)
        insights = self._generate_insights(violations, stats, shift_data)

        return {
            'timestamp': time.time(),
            'stats': stats,
            'insights': insights,
            'shift_data': shift_data,
            'violations': violations[:50]
        }

    def _calculate_statistics(self, violations):
        """Calculate violation statistics and environmental data"""
        if not violations:
            return {
                'total_violations': 0, 'compliance_rate': 100.0, 'avg_resolution_time': 0.0,
                'helmet_violations': 0, 'mask_violations': 0, 'vest_violations': 0, 'max_ars': 0, 'critical_violations': 0,
                'avg_temp': 0.0 # Added default avg_temp
            }

        ppe_missing_counts = Counter()
        for v in violations:
            for ppe in v['missing_ppe']:
                ppe_missing_counts[ppe] += 1

        resolved = [v for v in violations if v['end_time'] is not None]
        avg_resolution = sum(v['max_duration'] for v in resolved if v['max_duration']) / len(resolved) if resolved else 0.0
        critical_count = sum(1 for v in violations if v['final_state'] == 'CRITICAL')
        compliance_rate = max(0, 100 - (len(violations) * 2))

        # --- NEW: Fetch average temperature from the environment table ---
        try:
            conn = self.db._get_connection()
            cursor = conn.cursor()
            cursor.execute('SELECT temperature FROM environment ORDER BY timestamp DESC LIMIT 50')
            temps = [row[0] for row in cursor.fetchall() if row[0] is not None]
            conn.close()
            avg_temp = sum(temps) / len(temps) if temps else 0.0
        except Exception as e:
            print(f"[REPORT] Error fetching temperature: {e}")
            avg_temp = 0.0
        # -----------------------------------------------------------------

        return {
            'total_violations': len(violations),
            'critical_violations': critical_count,
            'helmet_violations': ppe_missing_counts.get('Helmet', 0),
            'mask_violations': ppe_missing_counts.get('Mask', 0),
            'vest_violations': ppe_missing_counts.get('Vest', 0),
            'compliance_rate': round(compliance_rate, 1),
            'avg_resolution_time': round(avg_resolution, 1),
            'max_ars': max([v['max_ars'] for v in violations if v['max_ars']], default=0),
            'avg_temp': round(avg_temp, 1) # Added to returned dict
        }
    def analyze_shifts(self, violations):
        """Analyze violations by shift and calculate compliance rates"""
        from datetime import datetime

        shifts = {
            'Morning (6 AM - 2 PM)': {'violations': 0, 'critical': 0, 'hours': '06:00-14:00'},
            'Evening (2 PM - 10 PM)': {'violations': 0, 'critical': 0, 'hours': '14:00-22:00'},
            'Night (10 PM - 6 AM)': {'violations': 0, 'critical': 0, 'hours': '22:00-06:00'}
        }

        for v in violations:
            dt = datetime.fromtimestamp(v['start_time'])
            hour = dt.hour

            if 6 <= hour < 14:
                shift_name = 'Morning (6 AM - 2 PM)'
            elif 14 <= hour < 22:
                shift_name = 'Evening (2 PM - 10 PM)'
            else:
                shift_name = 'Night (10 PM - 6 AM)'

            shifts[shift_name]['violations'] += 1
            if v.get('final_state') == 'CRITICAL':
                shifts[shift_name]['critical'] += 1

        # FIX: Explicitly calculate and add the compliance_rate key for each shift
        for name, data in shifts.items():
            total = data['violations']
            # Simple logic: 100% minus 2% per violation (minimum 0%)
            data['compliance_rate'] = max(0, 100 - (total * 2)) if total > 0 else 100.0

        return shifts
    def get_hourly_distribution(self, violations):
        """Get violations by hour of day (0-23) for Chart.js"""
        # Initialize dictionary with 0s for every hour
        hourly = {i: 0 for i in range(24)}

        for v in violations:
            dt = datetime.fromtimestamp(v['start_time'])
            hourly[dt.hour] += 1

        return hourly

    def _generate_insights(self, violations, stats, shift_data):
        """Generate insights - AI if available, template otherwise"""
        if self.use_ai and self.check_internet():
            try:
                return self._generate_ai_insights(violations, stats, shift_data)
            except Exception as e:
                return self._generate_template_insights(violations, stats, shift_data)
        else:
            return self._generate_template_insights(violations, stats, shift_data)

    def _generate_ai_insights(self, violations, stats, shift_data):
        """Strategic AI Audit Logic with Heat Stress Analysis and robust JSON cleaning"""
        if not self.use_ai:
            return self._generate_template_insights(violations, stats, shift_data)

        client = Groq(api_key=self.api_key)

        # --- NEW: Added Heat Stress Context to the AI Prompt ---
        prompt = f"""
        Analyze this PPE telemetry: {json.dumps(stats)}
        Shift data: {json.dumps(shift_data)}
        Average Factory Temperature: {stats.get('avg_temp', 0.0)}°C

        If the temperature is high (above 30°C), aggressively correlate missing Helmets/Masks with Heat Stress in your risk factors, and suggest hydration/ventilation in recommendations.

        Return a JSON object ONLY. No conversational text.
        Structure:
        {{
          "executive_summary": "string",
          "risk_factors": ["string1", "string2", "string3"],
          "recommendations": ["string1", "string2", "string3"]
        }}
        """

        try:
            completion = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3 # Lower temperature = less "chatty" AI
            )

            raw_content = completion.choices[0].message.content.strip()

            # --- THE SAFETY NET: Extract only the JSON part ---
            start_index = raw_content.find('{')
            end_index = raw_content.rfind('}') + 1

            if start_index != -1 and end_index != -1:
                clean_json = raw_content[start_index:end_index]
                return json.loads(clean_json)
            else:
                raise ValueError("No JSON found in AI response")

        except Exception as e:
            print(f"AI Insights failed ({e}). Falling back to template.")
            return self._generate_template_insights(violations, stats, shift_data)
    def _generate_template_insights(self, violations, stats, shift_data):
        """Standard rule-based fallback (must return dict)"""
        return {
            "executive_summary": "System operating in baseline rule-mode. Local metrics show stable compliance.",
            "risk_factors": [
                f"High violation count ({stats['total_violations']})",
                "Resolution lag detected" if stats['avg_resolution_time'] > 20 else "Low incident volume"
            ],
            "recommendations": [
                "Increase floor inspections",
                "Review PPE accessibility"
            ]
        }
    def generate_text_report(self):
        """Generate human-readable text report"""
        report_data = self.generate_shift_report()
        stats = report_data['stats']
        insights = report_data['insights']

        report = f"""
{'='*60}
PPE SAFETY MONITOR - SHIFT REPORT
{'='*60}
Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

STATISTICS:
-----------
Total Violations:      {stats['total_violations']}
Compliance Rate:       {stats['compliance_rate']:.1f}%
Avg Resolution Time:   {stats['avg_resolution_time']:.1f}s

KEY INSIGHTS:
-------------
"""
        for i, insight in enumerate(insights, 1):
            report += f"{i}. {insight}\n"
        
        report += f"\n{'='*60}\n"
        return report

if __name__ == "__main__":
    from src.database import PPEDatabase
    db = PPEDatabase()
    # Masking your key for safety in this display
    API_KEY = ""
    generator = ReportGenerator(db, api_key=API_KEY)
    print(generator.generate_text_report())
