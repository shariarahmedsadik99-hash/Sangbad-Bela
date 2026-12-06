"""Vercel serverless function entry point.

Vercel's @vercel/python runtime auto-detects the Flask `app` object and
wraps it as a WSGI serverless function. The project root is added to
sys.path automatically, so `from app import app` resolves correctly.

Environment variables (set in Vercel project settings):
  TURSO_DATABASE_URL  — libsql://....turso.io
  TURSO_AUTH_TOKEN    — eyJ...
  FLASK_SECRET_KEY    — stable session secret
  SITE_URL            — https://your-domain.vercel.app
  VERCEL              — set to "1" automatically by Vercel (triggers remote-only DB)
"""
from app import app
