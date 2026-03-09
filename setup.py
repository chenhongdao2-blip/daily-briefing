#!/usr/bin/env python3
"""
Interactive setup for Daily Briefing.
Creates ~/.daily-briefing/config.json from a profile template.
"""

import json
import os
import shutil
import sys
from pathlib import Path

PROFILES_DIR = Path(__file__).parent / "profiles"
ENGINE_DIR = Path(__file__).parent / "engine"
INSTALL_DIR = Path.home() / ".daily-briefing"
CONFIG_PATH = INSTALL_DIR / "config.json"


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    val = input(f"  {prompt}{suffix}: ").strip()
    return val or default


def ask_yn(prompt: str, default: bool = True) -> bool:
    suffix = " [Y/n]" if default else " [y/N]"
    val = input(f"  {prompt}{suffix}: ").strip().lower()
    if not val:
        return default
    return val in ("y", "yes")


def choose_profile() -> dict:
    profiles = sorted(PROFILES_DIR.glob("*.json"))
    profiles = [p for p in profiles if p.name != "_template.json"]
    profiles.append(PROFILES_DIR / "_template.json")

    print("\n  Available profiles:")
    for i, p in enumerate(profiles):
        name = p.stem
        with open(p) as f:
            cfg = json.load(f)
        label = cfg.get("name", name)
        print(f"    [{i+1}] {name:15s} - {label}")

    choice = ask("Choose profile number", "1")
    try:
        idx = int(choice) - 1
        if 0 <= idx < len(profiles):
            with open(profiles[idx]) as f:
                return json.load(f)
    except (ValueError, IndexError):
        pass
    print("  Invalid choice, using template.")
    with open(PROFILES_DIR / "_template.json") as f:
        return json.load(f)


def configure_api(config: dict) -> None:
    print("\n2. AI API Configuration")
    print("  Supports any OpenAI-compatible API (GPT, DeepSeek, Moonshot, etc.)")
    config["api"]["base_url"] = ask("API Base URL", config["api"]["base_url"])
    config["api"]["api_key"] = ask("API Key", "")
    config["api"]["model"] = ask("Model", config["api"]["model"])


def configure_delivery(config: dict) -> None:
    print("\n3. Push Channels")
    delivery = config["delivery"]

    if ask_yn("Enable Telegram?", delivery.get("telegram_enabled", False)):
        delivery["telegram_enabled"] = True
        delivery["telegram_bot_token"] = ask("Bot Token", delivery.get("telegram_bot_token", ""))
        delivery["telegram_chat_id"] = ask("Chat ID", delivery.get("telegram_chat_id", ""))
        delivery["telegram_proxy"] = ask("Telegram proxy (blank if none)", delivery.get("telegram_proxy", ""))
    else:
        delivery["telegram_enabled"] = False

    if ask_yn("Enable ServerChan (Server酱)?", bool(delivery.get("serverchan_key"))):
        delivery["serverchan_key"] = ask("ServerChan Key", delivery.get("serverchan_key", ""))
    else:
        delivery["serverchan_key"] = ""

    email = delivery.get("email", {})
    if ask_yn("Enable Email?", email.get("enabled", False)):
        email["enabled"] = True
        email["to"] = ask("Recipient email", email.get("to", ""))
        email["sender"] = ask("Sender email (Gmail)", email.get("sender", ""))
        email["password"] = ask("App password", "")
        email["smtp_host"] = ask("SMTP host", email.get("smtp_host", "smtp.gmail.com"))
        email["smtp_port"] = int(ask("SMTP port", str(email.get("smtp_port", 465))))
    else:
        email["enabled"] = False
    delivery["email"] = email


def configure_extras(config: dict) -> None:
    print("\n4. Optional Settings")
    config["proxy"] = ask("Network proxy (blank if none)", config.get("proxy", ""))
    config["perplexity_key"] = ask("Perplexity API key (blank to skip)", config.get("perplexity_key", ""))
    config["apify_token"] = ask("Apify API token (blank to skip)", config.get("apify_token", ""))


def setup_cron() -> None:
    print("\n5. Scheduled Execution")
    if not ask_yn("Set up daily cron job (8:00 AM)?", True):
        return

    engine_path = INSTALL_DIR / "daily_briefing.py"
    python = sys.executable
    cron_line = f'0 8 * * * cd {INSTALL_DIR} && {python} {engine_path} >> {INSTALL_DIR}/logs/cron.log 2>&1'

    print(f"\n  Add this line to your crontab (crontab -e):")
    print(f"  {cron_line}")

    if ask_yn("Auto-add to crontab?", False):
        import subprocess
        result = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        existing = result.stdout if result.returncode == 0 else ""
        if "daily_briefing" in existing:
            print("  Cron job already exists, skipping.")
            return
        new_crontab = existing.rstrip("\n") + "\n" + cron_line + "\n"
        proc = subprocess.run(["crontab", "-"], input=new_crontab, capture_output=True, text=True)
        if proc.returncode == 0:
            print("  Cron job added successfully.")
        else:
            print(f"  Failed to add cron job: {proc.stderr}")


def main():
    print("=" * 50)
    print("  Daily Briefing - Setup")
    print("  每日行业简报 - 安装向导")
    print("=" * 50)

    # 1. Choose profile
    print("\n1. Choose Industry Profile")
    config = choose_profile()

    # 2. API
    configure_api(config)

    # 3. Delivery
    configure_delivery(config)

    # 4. Extras
    configure_extras(config)

    # Install
    print(f"\n  Installing to {INSTALL_DIR}...")
    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    (INSTALL_DIR / "logs").mkdir(exist_ok=True)

    # Copy engine
    engine_src = ENGINE_DIR / "daily_briefing.py"
    engine_dst = INSTALL_DIR / "daily_briefing.py"
    shutil.copy2(engine_src, engine_dst)

    # Write config
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    os.chmod(CONFIG_PATH, 0o600)

    print(f"  Config saved: {CONFIG_PATH} (chmod 600)")

    # 5. Cron
    setup_cron()

    # Done
    print("\n" + "=" * 50)
    print("  Setup complete!")
    print(f"  Test run:  python3 {engine_dst} --test")
    print(f"  Full run:  python3 {engine_dst}")
    print(f"  Config:    {CONFIG_PATH}")
    print("=" * 50)


if __name__ == "__main__":
    main()
