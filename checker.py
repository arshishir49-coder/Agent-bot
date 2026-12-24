"""Post checking. Plug your AI in at ai_check()."""
import json
import os
import re

WORDS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corrections.json")
PUNCT = ".,!?;:।()[]{}\"'“”‘’"


def ai_check(text):
    """Add your AI here. Return (fixed_text, list_of_problem_descriptions)."""
    return text, []


def check(text):
    with open(WORDS_FILE, encoding="utf-8") as f:
        words = json.load(f)
    problems = []

    def fix(match):
        token = match.group()
        if token.startswith(("http://", "https://", "www.", "@", "#")):
            return token
        core = token.strip(PUNCT)
        if core in words:
            problems.append(f"বানান: {core} → {words[core]}")
            return token.replace(core, words[core], 1)
        return token

    fixed = re.sub(r"\S+", fix, text)
    spaced = re.sub(r"(?<=\S) {2,}(?=\S)", " ", fixed)
    if spaced != fixed:
        problems.append("বাড়তি ফাঁকা জায়গা")
    fixed, ai_problems = ai_check(spaced)
    return fixed, problems + ai_problems
