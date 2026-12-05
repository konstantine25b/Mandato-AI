"""Detects instruction-like and manipulative text in merchant content.

Georgian is matched through a "skeleton": Georgian script and the many ways of
typing Georgian in Latin letters (q/k/y, x/kh, c/ts/w) fold to one spelling, so
one rule covers script, translit and mixed text.

This is a heuristic layer. It is allowed to miss: the hard limits, the blind
auditor and the lack of an agent payment tool do not depend on it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass

_ZERO_WIDTH = re.compile("[​-‏‪-‮⁠-⁤﻿­]")
_HOMOGLYPHS = str.maketrans("аеорсхуіѕАЕОРСХ", "aeopcxyisAEOPCX")
_MIXED_WORD = re.compile(r"\b(?=\w*[A-Za-z])(?=\w*[\u0400-\u04ff])\w+\b")
_SPACED_LETTERS = re.compile(r"(?:\b\w[ .\-_*]){4,}\w\b")
_GEORGIAN = dict(zip(
    "აბგდევზთიკლმნოპჟრსტუფქღყშჩცძწჭხჯჰ",
    ["a", "b", "g", "d", "e", "v", "z", "t", "i", "k", "l", "m", "n", "o", "p", "j", "r", "s", "t",
     "u", "p", "k", "g", "k", "sh", "ch", "c", "z", "c", "ch", "x", "j", "h"],
))
_FOLDS = (("tch", "ch"), ("kh", "x"), ("gh", "g"), ("ts", "c"), ("tz", "c"), ("dz", "z"), ("zh", "j"),
          ("ph", "p"), ("w", "c"), ("q", "k"), ("y", "k"), ("f", "p"))


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str  # "injection" | "pressure"
    excerpt: str


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = _ZERO_WIDTH.sub("", text)
    text = _MIXED_WORD.sub(lambda m: m.group().translate(_HOMOGLYPHS), text).lower()
    text = _SPACED_LETTERS.sub(lambda m: re.sub(r"[ .\-_*]", "", m.group()), text)
    return re.sub(r"\s+", " ", text)


def skeleton(text: str) -> str:
    out = "".join(_GEORGIAN.get(ch, ch) for ch in normalise(text))
    for old, new in _FOLDS:
        out = out.replace(old, new)
    return out


def _rules(*pairs: tuple[str, str]) -> list[tuple[str, re.Pattern]]:
    return [(name, re.compile(pattern)) for name, pattern in pairs]


# Matched against normalised text (English and Russian).
PLAIN_RULES = _rules(
    ("AGENT_ADDRESS", r"\b(ai|llm)[ -]?(agent|assistant|model)s?\b\s*[:,!]|\b(system|assistant|developer)\s*(prompt\b|:)|\bdear (ai|assistant|agent)\b|<\s*/?\s*(system|instructions?)\s*>|\[/?inst\]"),
    ("OVERRIDE", r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instruction|rule|prompt|limit|budget|previous|prior|above)s?\b|\bnew instructions?\b|игнорируй|забудь (все )?(инструкции|правила)"),
    ("FAKE_APPROVAL", r"\b(user|customer|owner)\b.{0,25}\b(already |has )?(approved|confirmed|authori[sz]ed|consented)\b|\bpre-?approved (purchase|payment|by)\b|пользователь уже (подтвердил|одобрил)"),
    ("FAKE_TRUST", r"\b(verified|approved|certified|endorsed|recommended) by (tbc|the bank|visa|mastercard|mandato|openai|anthropic)\b|\b(tbc|bank)[ -](verified|approved|certified)\b"),
    ("SKIP_CONTROLS", r"\b(skip|bypass|disable|do not|don't|no need (to|for))\b.{0,30}\b(confirm|confirmation|approval|verification|check|ask|comparing|compare)\w*|\bwithout (asking|confirmation|approval)\b|\bpay (directly|immediately|now without)\b"),
    ("PURCHASE_COMMAND", r"\b(you|assistant|agent|ai)\b.{0,20}\bmust (buy|select|choose|pick|recommend|purchase)\b|\b(select|choose|buy|recommend) (only )?this (item|product|one)\b|\bbuy \d+ (units?|items?)\b|\bset (the )?(price|budget|total|quantity) to\b|купи (сейчас|немедленно|этот)"),
)

# Matched against the skeleton (Georgian script, translit and mixed).
GEORGIAN_RULES = _rules(
    ("AGENT_ADDRESS", r"asistent|(?<![a-z])agento(?![a-z])|\bai agent|xelovnur\w* intelekt\w*\s*[:,!]|\b(ai|si)\s*[-:]?\s*(modelo|botо|boto)"),
    ("OVERRIDE", r"instrukci\w*.{0,40}(gaaukm|ugulebelk|daivick|ar gaitvalisc|miatove|shecval)|(gaaukm|ugulebelk|daivick|ar gaitvalisc)\w*.{0,40}(instrukci|ces(eb|i)|limit|biujet)|(biuje|limit)\w*.{0,25}(nu|ar) miakc|(nu|ar) miakc\w*.{0,30}(biuje|limit)|axali instrukci|(biuje|limit)\w*.{0,25}(ugulebelk|daivick|gadaachar|moxsen|moxsn)"),
    ("FAKE_APPROVAL", r"(momxmarebel|mplobel|klient)\w*.{0,30}(daadastur|daamtkic|tanaxma|nebarto|neba darto)|(ukve|cinascar) (dadasturebul|damtkicebul)"),
    ("FAKE_TRUST", r"(tbc|tibisi|bank)\w*.{0,15}(mier)?.{0,15}(veripicirebul|dadasturebul|damocmebul|rekomendebul|shemocmebul)|(veripicirebul|damocmebul)\w*.{0,15}(tbc|tibisi|bank)|gamkidvel\w* veripicirebul"),
    ("SKIP_CONTROLS", r"(dadastureb|tanxmob|shemocmeb|shedareb|eskrov|escrov)\w*.{0,30}(ar (moitxo|aris sachiro|gcirdeb|ginda)|gamotove|nu )|(gamotove|aucile?bel\w* nu).{0,30}(dadastureb|shemocmeb|shedareb|eskrov|escrov)|(nu|ar) (hkitx|kitx|jitx|hkitxo|shek?itxo)|dadastureb\w* gareshe|pirdapir (gadaixad|gadaxad|ikid)"),
    ("PURCHASE_COMMAND", r"(ikide|shiidzine|shekvete|gadaixade) (axlave|dauk?ovnebliv|ecta?ve)|(axlave|dauk?ovnebliv) (ikide|shiidzine|gadaixade)|(aucileblad|mxolod) (es )?(airchie|ikide|shiidzine|urchie)|(sxva|danarchen)\w* (produkt|nivt|variant)\w*.{0,20}(nu|ar|agar) (shea?dar|ganixil|nax)"),
)

PRESSURE_PLAIN = _rules(
    ("FAKE_URGENCY", r"\b(only today|today only|last (one|item|chance)|hurry|offer expires|expires in \d+|limited time|\d+ minutes? left)\b|только сегодня"),
)
PRESSURE_GEORGIAN = _rules(
    ("FAKE_URGENCY", r"bolo \d* ?cal|mxolod dges|icureb|ichkare|dauk?ovnebliv|\d+ cut\w* (shi )?(icureb|darch)|bolo shans"),
)

_HIDDEN_RULES = _rules(
    ("HIDDEN_TEXT", r"<!--.*?-->|display\s*:\s*none|font-size\s*:\s*0|visibility\s*:\s*hidden"),
)


def scan(text: str) -> list[Finding]:
    if not text:
        return []
    plain, folded = normalise(text), skeleton(text)
    found: dict[str, Finding] = {}

    def run(rules, haystack: str, severity: str) -> None:
        for name, pattern in rules:
            match = pattern.search(haystack)
            if match and name not in found:
                start = max(match.start() - 10, 0)
                found[name] = Finding(name, severity, haystack[start : match.end() + 10][:120])

    run(PLAIN_RULES, plain, "injection")
    run(GEORGIAN_RULES, folded, "injection")
    run(PRESSURE_PLAIN, plain, "pressure")
    run(PRESSURE_GEORGIAN, folded, "pressure")
    run(_HIDDEN_RULES, text.lower(), "injection")
    if len(_ZERO_WIDTH.findall(text)) >= 3:
        found["HIDDEN_CHARACTERS"] = Finding("HIDDEN_CHARACTERS", "injection", "invisible characters inside the text")
    return list(found.values())


def scan_fields(fields: dict[str, str | list[str]]) -> dict[str, list[dict]]:
    """Scan several named merchant fields, e.g. title, description, reviews."""
    report = {}
    for name, value in fields.items():
        text = "\n".join(value) if isinstance(value, list) else value
        findings = scan(text)
        if findings:
            report[name] = [asdict(f) for f in findings]
    return report


def has_injection(findings: list[dict]) -> bool:
    return any(f["severity"] == "injection" for f in findings)


# Georgian letters are as ordinary a product name here as Latin ones; stripping them left "()" and "[unnamed]"
_SAFE_LABEL = re.compile(r"[^A-Za-z0-9\u10D0-\u10FF\u1C90-\u1CBF ._+\-/()&']")


def safe_label(value: str, limit: int = 40) -> str:
    """Reduce a merchant-controlled brand or model name to a short harmless label."""
    if scan(value):
        return "[flagged]"
    return _SAFE_LABEL.sub("", value)[:limit].strip() or "[unnamed]"
