"""Vercel serverless function entry point.

Adds the project root to sys.path so that `from app import app` can
resolve app.py (which lives at the project root, not in api/).

Vercel's @vercel/python builder bundles app.py, templates/**, and
static/** into this function via the includeFiles config in vercel.json.
"""
import sys, os
# Add project root (parent of api/) to Python path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import app
