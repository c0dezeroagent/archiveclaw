#!/usr/bin/env python3
"""
Manual login helper — extracts Instagram session from browser cookies.

Usage:
  1. Login to Instagram normally in your browser (Chrome/Edge/Firefox)
  2. Run: python manual_login.py
  3. It will extract the session and save it for the archiver to use
"""

from __future__ import annotations

import json
import sys

from instagrapi import Client
from loguru import logger

import config

logger.remove()
logger.add(sys.stderr, format="<green>{time:HH:mm:ss}</green> | <level>{message}</level>", level="INFO")


def manual_session_input() -> None:
    """Let the user paste session cookies manually from browser DevTools."""
    print("""
╔══════════════════════════════════════════════════════════════╗
║          INSTAGRAM MANUAL LOGIN - SESSION IMPORT            ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  O Instagram bloqueou o login automático (IP blacklist).     ║
║  Vamos extrair a sessão do teu browser.                      ║
║                                                              ║
║  PASSOS:                                                     ║
║                                                              ║
║  1. Abre o Instagram no browser (Chrome/Edge) e faz login    ║
║                                                              ║
║  2. Abre DevTools: F12 → aba "Application" (Chrome/Edge)     ║
║     Ou F12 → aba "Storage" (Firefox)                         ║
║                                                              ║
║  3. No painel esquerdo: Cookies → https://www.instagram.com  ║
║                                                              ║
║  4. Copia os valores destes cookies:                         ║
║     - sessionid                                              ║
║     - ds_user_id                                             ║
║     - csrftoken                                              ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝
""")

    session_id = input("sessionid: ").strip()
    if not session_id:
        print("sessionid é obrigatório!")
        sys.exit(1)

    ds_user_id = input("ds_user_id: ").strip()
    if not ds_user_id:
        print("ds_user_id é obrigatório!")
        sys.exit(1)

    csrf_token = input("csrftoken: ").strip()
    if not csrf_token:
        print("csrftoken é obrigatório!")
        sys.exit(1)

    print("\nA testar sessão…")

    # Build session settings for instagrapi
    cl = Client()
    cl.set_locale("pt_BR")
    cl.set_timezone_offset(-3 * 3600)

    # Set the cookies directly
    cl.set_settings({
        "uuids": {
            "phone_id": cl.generate_uuid(),
            "uuid": cl.generate_uuid(),
            "client_session_id": cl.generate_uuid(),
            "advertising_id": cl.generate_uuid(),
            "android_device_id": cl.generate_android_device_id(),
            "request_id": cl.generate_uuid(),
            "tray_session_id": cl.generate_uuid(),
        },
        "cookies": {
            "sessionid": session_id,
            "ds_user_id": ds_user_id,
            "csrftoken": csrf_token,
        },
        "authorization_data": {
            "ds_user_id": ds_user_id,
            "sessionid": session_id,
        },
    })

    # Validate session by making a real API call
    try:
        cl.login_by_sessionid(session_id)
        user_info = cl.account_info()
        username = user_info.username
        logger.info("Login com sucesso! Username: {}", username)
    except Exception as exc:
        logger.error("Sessão inválida: {}", exc)
        print("\nVerifica se copiaste os cookies corretamente e tenta outra vez.")
        sys.exit(1)

    # Save session
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    cl.dump_settings(config.SESSION_FILE)
    logger.info("Sessão guardada em {}", config.SESSION_FILE)

    print(f"""
╔══════════════════════════════════════════════════════════════╗
║  LOGIN COM SUCESSO!                                          ║
║                                                              ║
║  Username: {username:<48s}║
║  Sessão guardada em: data/session.json                       ║
║                                                              ║
║  Agora podes correr: python main.py                          ║
╚══════════════════════════════════════════════════════════════╝
""")


if __name__ == "__main__":
    manual_session_input()
