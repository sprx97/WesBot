#!/usr/bin/env python3
"""Post IIHF tournament game starts, goals, and finals to the OTH tech webhook."""

import argparse
import json
import sys
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from Cogs.Scoreboard_Helper import generate_embed_new

BASE_URL = "https://game-center-api.iihf.com/game-center"
TOURNAMENTS_FILE = Path(__file__).with_name("tournaments.json")
WEBHOOKS_FILE = Path(__file__).with_name("webhooks.json")
MESSAGES_FILE = Path(__file__).with_name("messages.json")
ROSTER_CACHE = {}

EMOJIS = {
    "CAN": "🇨🇦", "FIN": "🇫🇮", "SWE": "🇸🇪", "USA": "🇺🇸",
    "CZE": "🇨🇿", "SVK": "🇸🇰", "GER": "🇩🇪", "LAT": "🇱🇻",
    "SUI": "🇨🇭", "DEN": "🇩🇰", "ITA": "🇮🇹", "FRA": "🇫🇷",
    "JPN": "🇯🇵", "NOR": "🇳🇴", "goal": "<a:goalsiren:1354137595424014470>",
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
    aliases = ("GuestTeam", "guestTeam", "AwayTeam", "awayTeam", "guestTeamCode", "GuestTeamCode") if side == "GuestTeam" else ("HomeTeam", "homeTeam", "homeTeamCode", "HomeTeamCode")
    team = get_any(game, *aliases, default={})
    if not isinstance(team, dict):
        team = {"countryCode": team}
    code = team_code(team)
    name = f"{EMOJIS.get(code, '🏒')} {code} U20"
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
    first = get_any(player, "givenName", "GivenName", "firstName", "FirstName", default="")
    last = get_any(player, "familyName", "FamilyName", "lastName", "LastName", default="")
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

def event_id(event, index):
    return str(get_any(event, "eventId", "EventId", "id", "Id", "eventNumber", "EventNumber", default=index))

def event_clock(event):
    return str(get_any(event, "time", "Time", "timeOfPlay", "TimeOfPlay", "gameTime", "GameTime", "clock", "Clock", default=""))

def event_period(event):
    value = get_any(event, "period", "Period", "periodNumber", "PeriodNumber", "periodName", "PeriodName")
    if value is None:
        descriptor = get_any(event, "periodDescriptor", "PeriodDescriptor", default={})
        value = get_any(descriptor, "number", "Number", "periodType", "PeriodType", "name", "Name", default="")
    if isinstance(value, dict):
        value = get_any(value, "number", "Number", "periodType", "PeriodType", "name", "Name", default="")
    return str(value)


def event_type(event):
    return str(get_any(event, "type", "Type", "eventType", "EventType", "typeName", "TypeName", default="")).lower().replace("_", "-")


def is_shootout_event(event):
    period = event_period(event).strip().lower()
    kind = event_type(event)
    descriptor = get_any(event, "periodDescriptor", "PeriodDescriptor", default={})
    period_type = str(get_any(descriptor, "periodType", "PeriodType", "type", "Type", default="")).strip().lower()
    return period in {"so", "shootout", "penalty shootout"} or period_type in {"so", "shootout"} or "shootout" in kind


def game_score(game, event=None):
    away = get_any(game, "guestTeam", "GuestTeam", "awayTeam", "AwayTeam", default={})
    home = get_any(game, "homeTeam", "HomeTeam", default={})
    state = get_any(game, "state", "State", default={})
    away_score = get_any(state, "guestScore", "GuestScore", default=get_any(away, "points", "Points", "score", "Score", default=0))
    home_score = get_any(state, "homeScore", "HomeScore", default=get_any(home, "points", "Points", "score", "Score", default=0))
    if event:
        away_score = get_any(event, "guestScore", "GuestScore", default=away_score)
        home_score = get_any(event, "homeScore", "HomeScore", default=home_score)
    return away_score, home_score


def format_period(period):
    period = str(period)
    ordinals = {"1": "1st", "2": "2nd", "3": "3rd", "4": "OT"}
    if period in ordinals:
        return ordinals[period]
    if period.isdigit() and int(period) > 4:
        return f"{int(period) - 3}OT"
    return period


def is_truthy(value):
    return value is True or str(value).strip().lower() in {"true", "1", "yes", "y", "so", "shootout", "ot", "overtime"}


def event_content(event, game, rosters, kind):
    away_code, away, _ = team_info(game, "GuestTeam")
    home_code, home, _ = team_info(game, "HomeTeam")
    away_score, home_score = game_score(game, event if kind == "goal" else None)
    score_line = f"{away}  │  **{away_score} — {home_score}**  │  {home}"

    if kind == "start":
        return generate_embed_new("🏒 GAME STARTING", desc=f"{away} vs {home}")
    if kind == "end":
        state = get_any(game, "state", "State", default={})
        modifier = " (SO)" if is_truthy(get_any(state, "shootout", "Shootout", default=False)) else " (OT)" if is_truthy(get_any(state, "overtime", "Overtime", default=False)) else ""
        return generate_embed_new(f"🏁 FINAL{modifier}", desc=score_line)
    if kind == "shootout":
        return shootout_content(event, game, rosters)

    scorer_id = get_any(event, "playerId", "PlayerId", "scorerId", "ScorerId", "scoringPlayerId", "ScoringPlayerId")
    scorer = rosters.get(str(scorer_id), "UNKNOWN PLAYER")
    team = team_code(get_any(event, "teamCode", "TeamCode", "team", "Team", "executedByShortTeamName", "ExecutedByShortTeamName", default=""))
    if team not in {away_code, home_code}:
        team = str(get_any(event, "scoringTeam", "ScoringTeam", default=away_code)).upper()
    strength = get_any(event, "situation", "Situation", "situationType", "SituationType", default="")
    strength_text = f" ({strength})" if strength and str(strength).upper() != "EQ" else ""
    team_label = f"{EMOJIS.get(team, '🏒')} {team} U20"
    title = f"{EMOJIS['goal']} GOAL{strength_text} · {team_label}"
    period = format_period(event_period(event))
    period_label = "period" if period.endswith("st") or period.endswith("nd") or period.endswith("rd") else ""
    description = f"{event_clock(event)} · {period} {period_label}".strip(" ·")
    assist_ids = get_any(event, "assistIds", "AssistIds", default=[]) or []
    assists = []
    for assist in assist_ids:
        assist_id = get_any(assist, "playerId", "PlayerId", "id", "Id", default=assist) if isinstance(assist, dict) else assist
        assists.append(rosters.get(str(assist_id), "UNKNOWN PLAYER"))
    assist_line = " · ".join(assists) if assists else "Unassisted"
    goal_details = (
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"**SCORER**  │  {scorer}\n"
        f"**ASSISTS**  │  {assist_line}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{score_line}"
    )
    fields = [{"name": "\u200b", "value": goal_details, "inline": False}]
    replay_link = get_any(event, "videoUrl", "VideoUrl", "highlightUrl", "HighlightUrl", "replayUrl", "ReplayUrl")
    if not replay_link:
        replay_link = get_any(game, "videoUrl", "VideoUrl", "highlightUrl", "HighlightUrl", "replayUrl", "ReplayUrl")
    return generate_embed_new(title, link=replay_link, desc=description, fields=fields)


def shootout_content(events, game, rosters):
    away_code, away, _ = team_info(game, "GuestTeam")
    home_code, home, _ = team_info(game, "HomeTeam")
    team_lines = {away_code: [], home_code: []}
    for event in events:
        team = team_code(get_any(event, "teamCode", "TeamCode", "team", "Team", "executedByShortTeamName", "ExecutedByShortTeamName", default=""))
        if team not in team_lines:
            continue
        player_id = get_any(event, "playerId", "PlayerId", "scorerId", "ScorerId", "scoringPlayerId", "ScoringPlayerId", "shooterId", "ShooterId")
        if player_id is None:
            continue
        player = rosters.get(str(player_id), "UNKNOWN PLAYER")
        kind = event_type(event)
        outcome = get_any(event, "scored", "Scored", "successful", "Successful", "isGoal", "IsGoal", "result", "Result", "outcome", "Outcome", default="")
        scored = is_truthy(outcome) or any(token in kind for token in ("goal", "scored", "successful", "made"))
        team_lines[team].append(f"{'✅' if scored else '❌'} {player}")
    fields = [
        {"name": away, "value": "\n".join(team_lines[away_code]) or "—", "inline": True},
        {"name": home, "value": "\n".join(team_lines[home_code]) or "—", "inline": True},
    ]
    return generate_embed_new("SHOOTOUT", fields=fields)


def send_or_edit(messages, key, content, webhook_url, debug=False):
    stored = messages.get(key)
    if debug:
        previous = stored.get("content") if stored else None
        status = "unchanged" if previous == content else "updated" if previous is not None else "posted"
        if previous != content:
            if stored is None:
                stored = {}
                messages[key] = stored
            stored["content"] = content
            save_messages(messages)
        print(f"DEBUG {status.upper()} {key}\n{json.dumps(content, indent=2, ensure_ascii=False)}")
        return status, stored.get("message_id") if stored else None
    if stored and stored.get("content") == content:
        return "unchanged", stored.get("message_id")
    if not webhook_url:
        raise RuntimeError(f"Add the URL for webhook destination '{key.split(':')[1]}' in webhooks.json.")

    if stored and stored.get("message_id"):
        url = f"{webhook_url.rstrip('/')}/messages/{stored['message_id']}"
        response = requests.patch(url, json={"embeds": [content]}, timeout=20)
    else:
        response = requests.post(webhook_url, params={"wait": "true"}, json={"embeds": [content]}, timeout=20)
    response.raise_for_status()
    result = response.json()
    message_id = str(result.get("id", stored.get("message_id") if stored else ""))
    messages[key] = {"message_id": message_id, "content": content}
    save_messages(messages)
    return ("updated" if stored else "posted"), message_id

def process_tournament(tournament_id, webhook_names, webhooks, messages, debug=False):
    tournament = api_get(f"/tournaments/{tournament_id}")
    games = as_list(tournament)
    if not games and isinstance(tournament, dict):
        games = as_list(get_any(tournament, "games", "Games", "matches", "Matches", default=[]))
    if not games and isinstance(tournament, dict):
        games = [
            {"gameNumber": game_number}
            for stage in tournament.get("stages", [])
            for game_number in stage.get("gameNumbers", [])
        ]

    totals = {"games": 0, "posted": 0, "updated": 0, "unchanged": 0}
    for game in games:
        game_number = get_any(game, "gameNumber", "GameNumber", "gameNo", "GameNo", "number", "Number", "id", "Id")
        if game_number is None:
            continue
        totals["games"] += 1
        game_key = str(game_number)
        game_detail = api_get(f"/tournaments/{tournament_id}/games/{game_number}")
        if isinstance(game_detail, dict):
            nested_game = get_any(game_detail, "game", "Game", "data", "Data", default=game_detail)
            if isinstance(nested_game, dict):
                game = {**game, **nested_game}
        away_code, _, _ = team_info(game, "GuestTeam")
        home_code, _, _ = team_info(game, "HomeTeam")
        events_payload = api_get(f"/tournaments/{tournament_id}/games/{game_number}/events")
        events = as_list(events_payload)
        shootout_events = [event for event in events if is_shootout_event(event)]
        goals = [event for event in events if event_type(event) == "goal" and not is_shootout_event(event)]
        rosters = {}
        for country_code in ((away_code, home_code) if goals or shootout_events else ()):
            if country_code != "???":
                roster_key = (tournament_id, country_code)
                if roster_key not in ROSTER_CACHE:
                    try:
                        ROSTER_CACHE[roster_key] = build_roster(api_get(f"/tournaments/{tournament_id}/teams/{country_code}/roster"))
                    except requests.RequestException as error:
                        ROSTER_CACHE[roster_key] = {}
                        print(f"Roster request for {country_code} in tournament {tournament_id} failed: {error}")
                rosters.update(ROSTER_CACHE[roster_key])

        game_state = str(get_any(get_any(game, "state", "State", default={}), "status", "Status", default="")).lower()
        posts = []
        if game_state in {"inplay", "live", "ongoing", "started"}:
            posts.append(("start", {}, "start"))
        posts.extend((event_id(event, index), event, "goal") for index, event in enumerate(goals))
        if game_state in {"completed", "final", "finished"}:
            posts.append(("end", {}, "end"))
        if shootout_events:
            posts.append(("Shootout", shootout_events, "shootout"))

        for post_id, event, kind in posts:
            content = event_content(event, game, rosters, kind)
            for webhook_name in webhook_names:
                if webhook_name not in webhooks:
                    raise ValueError(f"Webhook '{webhook_name}' is missing from webhooks.json.")
                key = f"{tournament_id}:{webhook_name}:{game_key}:{post_id}"
                status, message_id = send_or_edit(messages, key, content, webhooks[webhook_name], debug)
                totals[status] += 1
                if status != "unchanged" and not debug:
                    print(f"{status.upper()} {key} message {message_id}: {content['title']}")
    return totals

def main():
    parser = argparse.ArgumentParser(description="Post IIHF game events to configured Discord webhooks.")
    parser.add_argument("--debug", action="store_true", help="print formatted events without posting or changing message state")
    args = parser.parse_args()
    config = load_json(TOURNAMENTS_FILE, {})
    tournaments = config.get("tournaments", [])
    webhooks = load_json(WEBHOOKS_FILE, {})
    for tournament in tournaments:
        for webhook_name in tournament.get("webhooks", []):
            if webhook_name not in webhooks:
                raise ValueError(f"Webhook '{webhook_name}' is missing from webhooks.json.")
            if not args.debug and not webhooks[webhook_name]:
                raise ValueError(f"Add the URL for webhook '{webhook_name}' in webhooks.json.")
    messages = load_json(MESSAGES_FILE, {})
    for tournament in tournaments:
        tournament_id = tournament["id"]
        webhook_names = tournament.get("webhooks", [])
        print(f"Checking IIHF tournament {tournament_id}...")
        try:
            totals = process_tournament(tournament_id, webhook_names, webhooks, messages, args.debug)
            print(f"Tournament {tournament_id}: checked {totals['games']} games; {totals['posted']} posted, {totals['updated']} updated, {totals['unchanged']} unchanged.")
        except requests.RequestException as error:
            print(f"Tournament {tournament_id} request failed: {error}")

if __name__ == "__main__":
    main()
