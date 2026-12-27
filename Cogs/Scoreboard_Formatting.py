def format_start_title(away, home):
    return f"{away} at {home} Starting."

def format_goal_title(prefix, strength, team, clock, period, scorer, shot_type="", assists=(), unassisted=False):
    title = f"{prefix}{strength}{team} {clock} {period}: {scorer}{shot_type}"
    if assists:
        title += f" assists: {', '.join(assists)}"
    elif unassisted:
        title += " unassisted"
    return title

def format_score_line(away, away_score, home_score, home):
    return f"{away} **{away_score} - {home_score}** {home}"

def format_final_title(away, away_score, home_score, home, modifier=""):
    return f"Final{modifier}: {away} {away_score} - {home_score} {home}"
