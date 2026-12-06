import subprocess
import webbrowser
import time
import sys
import os

def get_base_path():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

base = get_base_path()

db_path = os.path.join(base, "trustscore.db")
frontend_path = os.path.join(base, "frontend", "index.html")

os.environ["TRUSTSCORE_DB"] = db_path

print("=" * 50)
print("   TrustScore India - Starting...")
print("=" * 50)
print()
print("   Dashboard:  http://localhost:8001")
print("   API Docs:   http://localhost:8001/docs")
print()
print("   Press Ctrl+C to stop the server")
print("=" * 50)

try:
    webbrowser.open("http://localhost:8001")
except:
    pass

from uvicorn import run
from main import app

run(app, host="0.0.0.0", port=8001)