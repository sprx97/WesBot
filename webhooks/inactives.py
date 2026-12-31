#!/usr/bin/env python3
"""Copy of OTH's inactive-team check, posted to a Discord webhook."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from lxml import etree
import requests

# Use this project's shared configuration and database/API helpers.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from Shared import Config, get_leagues_from_database, log_api_usage_telemetry, make_api_call

MIN_INACTIVE_DAYS = 7
WEBHOOKS_FILE = Path(__file__).with_name("webhooks.json")

def get_webhook_url(name):
    with WEBHOOKS_FILE.open(encoding="utf-8") as file:
        webhooks = json.load(file)
    url = webhooks.get(name)
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError(f"Webhook destination '{name}' is missing or invalid in {WEBHOOKS_FILE}.")
    return url

def find_inactives():
    """Return the same inactive-team messages produced by OTH.check_inactives."""
    messages = []
    leagues = get_leagues_from_database(Config.config["year"])

    for league in leagues:
        standings = make_api_call(
            f"https://www.fleaflicker.com/api/FetchLeagueStandings?sport=NHL&league_id={league['id']}"
        )
        if not standings:
            continue

        teams = [team for division in standings.get("divisions", []) for team in division.get("teams", [])]
        for team in teams:
            team_url = f"https://www.fleaflicker.com/nhl/leagues/{league['id']}/teams/{team['id']}"

            owners = team.get("owners") or []
            if not owners:
                messages.append(f"**{league['name']}**: *Unowned team: {team['name']}* {team_url}")
                continue

            log_api_usage_telemetry("fleaflicker.com")
            headers = {
                "Cache-Control": "must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "User-Agent": "Mozilla/5.0",
                "Accept": "text/html",
            }
            try:
                response = requests.get(team_url, headers=headers, timeout=30)
                response.raise_for_status()
                tree = etree.HTML(response.content)
                datetime_values = tree.xpath("//relative-time/@datetime") if tree is not None else []
                if not datetime_values:
                    messages.append(f"**{league['name']}**: *No last lineup change found for {team['name']}* {team_url}")
                    continue

                changed_at = datetime.fromisoformat(datetime_values[0].replace("Z", "+00:00"))
                if changed_at.tzinfo is None:
                    changed_at = changed_at.replace(tzinfo=timezone.utc)
            except (requests.RequestException, ValueError):
                continue

            days_since_change = (datetime.now(timezone.utc) - changed_at).days
            if days_since_change > MIN_INACTIVE_DAYS:
                owner = owners[0].get("displayName", "Unknown owner") if owners else "Unknown owner"
                messages.append(
                    f"**{league['name']}**: *Owner {owner} no lineup changes in last {days_since_change} days* {team_url}"
                )

    return messages

def split_messages(messages, limit=2000):
    """Pack report lines into Discord's 2000-character message limit."""
    chunks = []
    current = ""
    for message in messages:
        line = message + "\n"
        if current and len(current) + len(line) > limit:
            chunks.append(current.rstrip())
            current = ""
        while len(line) > limit:
            chunks.append(line[:limit])
            line = line[limit:]
        current += line
    if current:
        chunks.append(current.rstrip())
    return chunks

def main():
    webhook_url = get_webhook_url("mods")
    messages = find_inactives()
    chunks = split_messages(messages or ["No inactive or unowned teams found."])
    for chunk in chunks:
        response = requests.post(webhook_url, json={"content": chunk, "flags": 4}, timeout=30)
        response.raise_for_status()

if __name__ == "__main__":
    main()
