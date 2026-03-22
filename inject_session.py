#!/usr/bin/env python3
"""Inject browser cookies and save session — no interactive input needed.

Usage:
  1. Login to Instagram in your browser (Chrome/Edge/Firefox)
  2. Open DevTools (F12) -> Application tab -> Cookies -> instagram.com
  3. Run this script and paste the cookie values when prompted
"""

from __future__ import annotations

import json
import sys

import requests
from loguru import logger

import config

logger.remove()
logger.add(sys.stderr, format="<green>{time:HH:mm:ss}</green> | <level>{message}</level>", level="INFO")

# ── Collect browser cookies from user input ──────────────────────────────────
print("""
+--------------------------------------------------------------+
|          INJECT SESSION - Browser Cookie Import               |
+--------------------------------------------------------------+
|                                                              |
|  Instagram blocks automated login from server IPs.           |
|  We'll import your session from your browser instead.        |
|                                                              |
|  STEPS:                                                      |
|                                                              |
|  1. Open Instagram in your browser and log in                |
|                                                              |
|  2. Open DevTools: F12 -> "Application" tab (Chrome/Edge)    |
|     Or F12 -> "Storage" tab (Firefox)                        |
|                                                              |
|  3. In the left panel: Cookies -> https://www.instagram.com  |
|                                                              |
|  4. Copy the values for these cookies:                       |
|     - sessionid                                              |
|     - ds_user_id                                             |
|     - csrftoken                                              |
|                                                              |
+--------------------------------------------------------------+
""")

SESSION_ID = input("Paste your sessionid: ").strip()
if not SESSION_ID:
    print("ERROR: sessionid is required!")
    sys.exit(1)

DS_USER_ID = input("Paste your ds_user_id: ").strip()
if not DS_USER_ID:
    print("ERROR: ds_user_id is required!")
    sys.exit(1)

CSRF_TOKEN = input("Paste your csrftoken: ").strip()
if not CSRF_TOKEN:
    print("ERROR: csrftoken is required!")
    sys.exit(1)

# ─────────────────────────────────────────────────────────────────────────────

logger.info("Testing session cookies...")

# Validate with a simple page load
session = requests.Session()
session.cookies.set("sessionid", SESSION_ID, domain=".instagram.com")
session.cookies.set("ds_user_id", DS_USER_ID, domain=".instagram.com")
session.cookies.set("csrftoken", CSRF_TOKEN, domain=".instagram.com")

r = session.get(
    "https://www.instagram.com/",
    headers={"Referer": "https://www.instagram.com/"},
    timeout=15,
    allow_redirects=False,
)

if r.status_code == 302 or "/accounts/login" in r.text:
    logger.error("Cookies invalid or expired!")
    sys.exit(1)

if DS_USER_ID in r.text:
    logger.info("Cookies valid!")
else:
    logger.warning("Could not confirm session — saving anyway")

# Save in a format the instagram_client.py can read
config.DATA_DIR.mkdir(parents=True, exist_ok=True)
session_data = {
    "cookies": {
        "sessionid": SESSION_ID,
        "ds_user_id": DS_USER_ID,
        "csrftoken": CSRF_TOKEN,
    },
    "authorization_data": {
        "ds_user_id": DS_USER_ID,
        "sessionid": SESSION_ID,
    },
}
config.SESSION_FILE.write_text(json.dumps(session_data, indent=2))
logger.info("Session saved to {}", config.SESSION_FILE)
print("\nDone! Now run: python main.py")
