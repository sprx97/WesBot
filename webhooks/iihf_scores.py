#!/usr/bin/env python3
"""Post IIHF tournament game starts, goals, and finals to the OTH tech webhook."""

import json
import os
import time
from pathlib import Path

import requests


BASE_URL = "https://game-center-api.iihf.com/game-center"
TOURNAMENTS_FILE = Path(__file__).with_name("tournaments.json")
MESSAGES_FILE = Path(__file__).with_name("messages.json")
WEBHOOK_URL = os.environ.get("OTH_TECH_WEBHOOK_URL")
POLL_SECONDS = int(os.environ.get("IIHF_POLL_SECONDS", "30"))
ROSTER_CACHE = {}

EMOJIS = {
    "CAN": ":flag_ca:", "FIN": ":flag_fi:", "SWE": ":flag_se:",
    "USA": ":flag_us:", "CZE": ":flag_cz:", "SVK": ":flag_sk:",
    "GER": ":flag_de:", "LAT": ":flag_lv:", "SUI": ":flag_ch:",
    "DEN": ":flag_dk:", "ITA": ":flag_it:", "FRA": ":flag_fr:",
    "JPN": ":flag_jp:", "goal": "<a:goalsiren:1354137595424014470>",
}

def load_json(path, default):
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as file:
        return json.load(file)

def save_messages(messages):
    temporary = MESSAGES_FILE.with_suffix(".json.tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(messages, file, indent=2, ensure_ascii=False)
        file.write("\n")
    temporary.replace(MESSAGES_FILE)

def api_get(path):
    response = requests.get(f"{BASE_URL}{path}", timeout=20)
    response.raise_for_status()
    return response.json()

def as_list(value):
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("games", "Games", "events", "Events", "plays", "Plays", "items", "Items", "data", "Data", "results"):
            found = value.get(key)
            if isinstance(found, list):
                return found
            if isinstance(found, dict):
                nested = as_list(found)
                if nested:
                    return nested
    return []

def get_any(item, *keys, default=None):
    for key in keys:
        value = item.get(key) if isinstance(item, dict) else None
        if value is not None:
            return value
    return default

def team_code(team):
    if isinstance(team, dict):
        return str(get_any(team, "countryCode", "CountryCode", "teamCode", "TeamCode", "code", "Code", "shortName", "ShortName", default="???")).upper()
    return str(team or "???").upper()

def team_info(game, side):
    aliases = ("GuestTeam", "guestTeam", "AwayTeam", "awayTeam") if side == "GuestTeam" else ("HomeTeam", "homeTeam")
    team = get_any(game, *aliases, default={})
    if not isinstance(team, dict):
        team = {"countryCode": team}
    code = team_code(team)
    name = f"{EMOJIS.get(code, ':hockey:')} {code} U20"
    return code, name, team

def find_roster_players(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("players", "Players", "roster", "Roster", "items", "data"):
            if key in payload:
                found = find_roster_players(payload[key])
                if found:
                    return found
    return []

def roster_name(player):
    name = get_any(player, "reportingName", "ReportingName", "fullName", "FullName", "name", "Name")
    if name:
        return str(name)
    first = get_any(player, "firstName", "FirstName", default="")
    last = get_any(player, "lastName", "LastName", default="")
    if isinstance(first, dict):
        first = get_any(first, "default", "Default", default="")
    if isinstance(last, dict):
        last = get_any(last, "default", "Default", default="")
    return f"{first} {last}".strip() or "UNKNOWN PLAYER"

def build_roster(payload):
    roster = {}
    for player in find_roster_players(payload):
        player_id = get_any(player, "playerId", "PlayerId", "id", "Id")
        if player_id is not None:
            roster[str(player_id)] = roster_name(player)
    return roster

def event_player(event, roster, *keys):
    value = get_any(event, *keys)
    if isinstance(value, dict):
        return roster_name(value)
    if value is None:
        return None
    return roster.get(str(value), str(value))

def event_kind(event):
    raw = str(get_any(event, "type", "Type", "eventType", "EventType", "action", "Action", "typeDescKey", default="")).lower().replace("_", "-")
    if "goal" in raw and "disallow" not in raw:
        return "goal"
    if "start" in raw and ("game" in raw or "match" in raw or raw == "game-start"):
        return "start"
    if raw in {"game-start", "match-start", "period-start"}:
        return "start"
    if "end" in raw or "final" in raw or "finished" in raw:
        return "end"
    return ""

def event_id(event, index):
    return str(get_any(event, "eventId", "EventId", "id", "Id", "eventNumber", "EventNumber", default=index))

def event_clock(event):
    return str(get_any(event, "time", "Time", "timeOfPlay", "TimeOfPlay", "gameTime", "GameTime", "clock", "Clock", default=""))

def event_period(event):
    value = get_any(event, "period", "Period", "periodNumber", "PeriodNumber", "periodName", "PeriodName", default="")
    return str(value)

def game_score(game):
    away = get_any(game, "guestTeam", "GuestTeam", "awayTeam", "AwayTeam", default={})
    home = get_any(game, "homeTeam", "HomeTeam", default={})
    away_score = get_any(away, "points", "Points", "score", "Score", default=0)
    home_score = get_any(home, "points", "Points", "score", "Score", default=0)
    return away_score, home_score

def event_content(event, game, rosters, kind):
    away_code, away, _ = team_info(game, "GuestTeam")
    home_code, home, _ = team_info(game, "HomeTeam")
    away_score, home_score = game_score(game)
    score_line = f"{away} **{away_score} - {home_score}** {home}"

    if kind == "start":
        return {"title": f"{away} at {home} Starting.", "description": None, "fields": [], "url": None}
    if kind == "end":
        modifier = str(get_any(event, "periodType", "PeriodType", "gameResult", "GameResult", default=""))
        modifier = f" ({modifier})" if modifier and modifier.upper() not in {"REG", "REGULATION", "FINAL"} else ""
        return {"title": f"Final{modifier}: {EMOJIS.get(away_code, ':hockey:')} {away_code} U20 {away_score} - {home_score} {home_code} U20 {EMOJIS.get(home_code, ':hockey:')}", "description": None, "fields": [], "url": None}

    scorer = event_player(event, rosters, "scorerId", "ScorerId", "scoringPlayerId", "ScoringPlayerId", "scorer", "Scorer") or "UNKNOWN PLAYER"
    team = team_code(get_any(event, "team", "Team", "teamCode", "TeamCode", "executedByShortTeamName", "ExecutedByShortTeamName", default=""))
    if team not in {away_code, home_code}:
        team = str(get_any(event, "scoringTeam", "ScoringTeam", default=away_code)).upper()
    strength = get_any(event, "situation", "Situation", "situationType", "SituationType", default="")
    strength_text = f" ({strength})" if strength else ""
    title = f"{EMOJIS['goal']} GOAL{strength_text} {EMOJIS.get(team, ':hockey:')} {team} U20 {event_clock(event)} {event_period(event)}: {scorer}"
    assists = []
    for keys in (("assist1Id", "Assist1Id", "assistant1Id", "Assistant1Id", "assist1", "Assistant1"), ("assist2Id", "Assist2Id", "assistant2Id", "Assistant2Id", "assist2", "Assistant2")):
        name = event_player(event, rosters, *keys)
        if name:
            assists.append(name)
    title += f" assists: {', '.join(assists)}" if assists else " unassisted"
    return {"title": title, "description": score_line, "fields": [], "url": None}

def send_or_edit(messages, key, content):
    stored = messages.get(key)
    if stored and stored.get("content") == content:
        return
    if not WEBHOOK_URL:
        raise RuntimeError("Set OTH_TECH_WEBHOOK_URL to the OTH #oth-tech webhook URL before running.")

    if stored and stored.get("message_id"):
        url = f"{WEBHOOK_URL.rstrip('/')}/messages/{stored['message_id']}"
        response = requests.patch(url, json={"embeds": [content]}, timeout=20)
    else:
        response = requests.post(WEBHOOK_URL, params={"wait": "true"}, json={"embeds": [content]}, timeout=20)
    response.raise_for_status()
    result = response.json()
    messages[key] = {"message_id": str(result.get("id", stored.get("message_id") if stored else "")), "content": content}
    save_messages(messages)

def process_tournament(tournament_id, messages):
    tournament = api_get(f"/tournaments/{tournament_id}")
    games = as_list(tournament)
    if not games and isinstance(tournament, dict):
        games = as_list(get_any(tournament, "games", "Games", "matches", "Matches", default=[]))

    for game in games:
        game_number = get_any(game, "gameNumber", "GameNumber", "gameNo", "GameNo", "number", "Number", "id", "Id")
        if game_number is None:
            continue
        game_key = str(game_number)
        game_detail = api_get(f"/games/{game_number}")
        if isinstance(game_detail, dict):
            nested_game = get_any(game_detail, "game", "Game", "data", "Data", default=game_detail)
            if isinstance(nested_game, dict):
                game = {**game, **nested_game}
        away_code, _, _ = team_info(game, "GuestTeam")
        home_code, _, _ = team_info(game, "HomeTeam")
        rosters = {}
        for country_code in (away_code, home_code):
            if country_code != "???":
                if country_code not in ROSTER_CACHE:
                    try:
                        ROSTER_CACHE[country_code] = build_roster(api_get(f"/teams/{country_code}/roster"))
                    except requests.RequestException:
                        ROSTER_CACHE[country_code] = {}
                rosters.update(ROSTER_CACHE[country_code])

        events_payload = api_get(f"/games/{game_number}/events")
        events = as_list(events_payload)
        for index, event in enumerate(events):
            kind = event_kind(event)
            if kind not in {"start", "goal", "end"}:
                continue
            key = f"{tournament_id}:{game_key}:{event_id(event, index)}"
            send_or_edit(messages, key, event_content(event, game, rosters, kind))

def main():
    tournament_ids = load_json(TOURNAMENTS_FILE, [])
    if isinstance(tournament_ids, dict):
        tournament_ids = tournament_ids.get("tournament_ids", [])
    messages = load_json(MESSAGES_FILE, {})
    while True:
        for tournament_id in tournament_ids:
            try:
                process_tournament(tournament_id, messages)
            except requests.RequestException as error:
                print(f"Tournament {tournament_id} request failed: {error}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
