"""
Entry point – run from project root:
  python main.py
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))
from app import app

if __name__ == "__main__":
    print("[*] Food Ingredient Health Analyzer")
    print("   API  -> http://localhost:5000/analyze")
    print("   App  -> http://localhost:5000/")
    app.run(debug=True, port=5000)
