"""Vercel serverless function entry point.

Adds the project root to sys.path so `from app import app` resolves
app.py at the project root (parent of api/).
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import app
