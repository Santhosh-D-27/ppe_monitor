#!/usr/bin/env python3
"""
Test the hybrid report generator with Groq
Usage: python3 test_report.py
"""

from src.database import PPEDatabase
from src.reports import ReportGenerator

# Initialize
db = PPEDatabase()

# Option 1: Without API key (template mode)
print("="*60)
print("TEST 1: Template-Based Insights (No API Key)")
print("="*60)
generator = ReportGenerator(db, api_key=None)
report = generator.generate_text_report()
print(report)

# Option 2: With Groq API key (AI mode if internet available)
print("\n" + "="*60)
print("TEST 2: AI-Powered Insights (With Groq API Key)")
print("="*60)

# Get API key from config
try:
    from src.config import get_config
    config = get_config()
    API_KEY = config.parser.get('reporting', 'groq_api_key', fallback=None)
    
    if API_KEY and API_KEY != "":
        print("Groq API key found in config. Testing AI mode...")
        generator_ai = ReportGenerator(db, api_key=API_KEY)
        report_ai = generator_ai.generate_text_report()
        print(report_ai)
    else:
        print("No Groq API key in config.ini")
        print("\nTo enable AI insights:")
        print("1. Get free API key from: https://console.groq.com/")
        print("2. Edit config/config.ini and add:")
        print("   [reporting]")
        print("   groq_api_key = gsk_...")
except Exception as e:
    print(f"Error: {e}")
    print("\nManual test: Uncomment lines below and add your key")
    print("# API_KEY = 'gsk_...'")
    print("# generator_ai = ReportGenerator(db, api_key=API_KEY)")
    print("# report_ai = generator_ai.generate_text_report()")

print("="*60)
