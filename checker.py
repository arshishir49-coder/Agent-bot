"""Post checking. Plug your AI in at ai_check()."""
import json
import os
import re

import ai

WORDS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corrections.json")
PUNCT = ".,!?;:।()[]{}\"'“”‘’"


def ai_check(text):
    """Return (fixed_text, list_of_problem_descriptions) using Gemini."""
    if not ai.enabled():
        return text, []
    try:
        result = json.loads(ai.ask(ai.CHECK, text, as_json=True))
        fixed = result["fixed"].strip() or text
        problems = [str(p) for p in result["problems"]]
    except Exception as e:
        return text, [f"AI দিয়ে যাচাই করা যায়নি: {e}"]
    if fixed != text.strip() and not problems:
        problems = ["AI কিছু সংশোধন প্রস্তাব করেছে"]
    return (fixed if fixed != text.strip() else text), problems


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
