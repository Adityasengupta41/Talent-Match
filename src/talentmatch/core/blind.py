"""Hides who a candidate is, for jobs that are screened blind.

Scores never used identity, so hiding it changes none of them. This is a screening aid and not a
security boundary: it covers what the recruiter is shown and what the model is told. The full
profile stays in the database, where a determined recruiter could still read it.
"""

import hashlib
import re
from collections.abc import Iterable

from talentmatch.core.health import EMAIL, PHONE
from talentmatch.core.models import (
    CandidateProfile,
    Evidence,
    HealthReport,
    MatchedSkill,
    PersonalInfo,
    Skill,
)
from talentmatch.core.scoring import is_list_quote

HIDDEN = "[hidden]"
MIN_NAME_PART = 3
MIN_PHONE_DIGITS = 5
NATIONAL_DIGITS = 10
PHONE_GAP = r"[\s().\-\u2010-\u2015]*"
INSTITUTION = re.compile(
    r"\b(?:college|university|institute|school|academy|polytechnic)\b", re.IGNORECASE
)
# "IIT" in "IIT Bombay".
ACRONYM = re.compile(r"\b[A-Z]{3,}\b")
# Addresses that may lead to a person. A bare "Node.js" or "socket.io" is a tool and stays.
# They match from the start of an address only, or a crafted line could stall the search.
WEB_ADDRESS = (
    r"(?:https?://|www\.)[^\s,;)]*[^\s,;).]"
    r"|(?<![\w.-])[\w-]+(?:\.[\w-]+)*\.(?:com|org|in|io|dev|app|me)/[^\s,;)]*[^\s,;).]"
    r"|(?<![\w.-])[\w-]+(?:\.[\w-]+)*\.(?:github\.io|gitlab\.io|vercel\.app|netlify\.app|onrender\.com|streamlit\.app"
    r"|herokuapp\.com|web\.app|wordpress\.com|blogspot\.com|medium\.com)"
)

# What is_list_quote() counts: words, and the marks between list items. Hiding keeps them all.
_WORD_OF_A_LIST = re.compile(r"[^\s,;|·•:]+")
_NEIGHBOURS = re.compile(rf"{re.escape(HIDDEN)}(?:[\s,;:]*{re.escape(HIDDEN)})+")

PRONOUNS = {
    "he": "they",
    "she": "they",
    "him": "them",
    "hers": "theirs",
    "himself": "themselves",
    "herself": "themselves",
}
_PRONOUN = re.compile(r"(?<!\w)(he|she|him|himself|herself|hers|her|his)(?!\w)", re.IGNORECASE)
# "her" and "his" stand before the thing they own, unless one of these words comes next.
_OWNED = re.compile(
    r"\s+(?!(?:a|an|the|to|for|and|or|but|in|on|at|as|by|of|with|from|when|while|after|before"
    r"|because|if|is|was|who|that|this)\b)\w",
    re.IGNORECASE,
)


def redact_profile(profile: CandidateProfile) -> CandidateProfile:
    """Return a copy without identity that scores exactly the same.

    Skill names stay as they are, because scoring compares them.
    """
    personal = profile.personal
    skills = [
        Skill(
            name=skill.name,
            learning=skill.learning,
            evidence=[
                Evidence(quote=_scrub_quote(item.quote, personal), section=item.section)
                for item in skill.evidence
            ],
        )
        for skill in profile.skills
    ]
    nobody = PersonalInfo(name=None, email=None, phone=None, links=[], location=None, colleges=[])
    return profile.model_copy(
        deep=True,
        update={
            "personal": nobody,
            "skills": skills,
            "titles": [scrub(title, personal) for title in profile.titles],
            "summary": scrub(profile.summary, personal),
        },
    )


def redact_matched(matched: Iterable[MatchedSkill], personal: PersonalInfo) -> list[MatchedSkill]:
    """Return copies for showing. The job's own skill names stay as they are."""
    return [
        match.model_copy(
            update={
                "matched_to": scrub(match.matched_to, personal),
                "quote": scrub(match.quote, personal),
            }
        )
        for match in matched
    ]


def redact_report(report: HealthReport, personal: PersonalInfo) -> HealthReport:
    """Return a copy for showing. Its samples come from anywhere in the file, not from the parse."""

    def hide(text: str) -> str:
        # The file may hold a second email or number that the parse did not pick up.
        return PHONE.sub(HIDDEN, EMAIL.sub(HIDDEN, scrub(text, personal)))

    checks = [
        check.model_copy(
            update={"detail": hide(check.detail), "samples": [hide(s) for s in check.samples]}
        )
        for check in report.checks
    ]
    return report.model_copy(update={"checks": checks})


def scrub(text: str, personal: PersonalInfo) -> str:
    """Replace the person's name, contact details, links and colleges, and gendered pronouns."""
    return _NEIGHBOURS.sub(HIDDEN, _hide(text, personal))


def pseudonym(match_id: str) -> str:
    """Name a candidate after the match, so the name stays the same when scores move."""
    code = hashlib.sha256(match_id.encode()).hexdigest()[:8].upper()
    return f"Candidate {code[:4]}-{code[4:]}"


def _scrub_quote(quote: str, personal: PersonalInfo) -> str:
    """Scrub a quote without turning a sentence into a list, which would change the score."""
    short = scrub(quote, personal)
    return short if is_list_quote(short) == is_list_quote(quote) else _hide(quote, personal)


def _hide(text: str, personal: PersonalInfo) -> str:
    """Hide word by word, so that the text keeps its number of words and its commas."""
    patterns = _identity_patterns(personal)
    if patterns:
        # One pass, longest things first: a name inside an email must not break the email up.
        identity = re.compile(rf"(?<!\w)(?:{'|'.join(patterns)})(?!\w)", re.IGNORECASE)
        text = identity.sub(lambda match: _WORD_OF_A_LIST.sub(HIDDEN, match[0]), text)
    return _PRONOUN.sub(_neutral, text)


def _identity_patterns(personal: PersonalInfo) -> list[str]:
    patterns = [_phrase(personal.email)] if personal.email else []
    patterns += [_link(link) for link in personal.links if re.search(r"[./@]", link)]
    # A CV may hold more addresses than the parse listed as contact details.
    patterns.append(WEB_ADDRESS)
    patterns += _phones(personal.phone or "")
    colleges = {form for college in personal.colleges for form in _college_forms(college)}
    patterns += [_college(college) for college in sorted(colleges, key=len, reverse=True)]
    acronyms = {short for college in personal.colleges for short in _acronyms(college)}
    # Capitals only, so that no ordinary word is hidden.
    patterns += [f"(?-i:{short})" for short in sorted(acronyms, key=len, reverse=True)]
    name = personal.name or ""
    parts = [part for part in re.split(r"[\s.,\-]+", name) if len(part) >= MIN_NAME_PART]
    patterns += _handles(parts)
    patterns += [_phrase(item) for item in (name, *sorted(parts, key=len, reverse=True))]
    return [pattern for pattern in patterns if pattern]


def _handles(name_parts: list[str]) -> list[str]:
    """Match a name written as one word, and the address around it: "asha_rao", "asharao.dev"."""
    if len(name_parts) < 2:
        return []
    spellings = {tuple(name_parts), (name_parts[0], name_parts[-1])}
    joined = "|".join(r"[._-]?".join(map(re.escape, parts)) for parts in sorted(spellings))
    return [rf"(?<![\w./@+-])[\w./@+-]*(?:{joined})(?:[\w./@+-]*\w)?"]


def _college(form: str) -> str:
    """Match a college with either kind of apostrophe, and with or without its dots."""
    return re.sub(r"['’]", "['’]?", _phrase(form)).replace(r"\.", r"\.?")


def _phrase(text: str) -> str:
    """Match the words of a text, whatever the spaces between them."""
    return r"\s+".join(map(re.escape, text.split()))


def _link(link: str) -> str:
    """Match a link with or without https and www, and any page below it."""
    core = re.sub(r"^(?:https?://)?(?:www\.)?", "", link.strip(), flags=re.IGNORECASE).rstrip("/")
    return rf"(?:https?://)?(?:www\.)?{_phrase(core)}(?:/[^\s,;)]*)?" if core else ""


def _phones(phones: str) -> list[str]:
    """Match each number however it is spaced, with or without the country code or a 0."""
    patterns = []
    for phone in re.split(r"[/,;|]", phones):
        digits = re.sub(r"\D", "", phone)
        if len(digits) < MIN_PHONE_DIGITS:
            continue
        code, number = digits[:-NATIONAL_DIGITS], digits[-NATIONAL_DIGITS:]
        prefix = rf"(?:\+?\(?(?:{code or '91'}|91|0)\)?{PHONE_GAP}){{0,2}}"
        # The prefix may begin with "+" or "(", which are not part of a word.
        patterns.append(rf"\(?{prefix}{PHONE_GAP.join(number)}")
    return patterns


def _college_forms(college: str) -> list[str]:
    """Return "Hill College (HC), Pune" as written, and also "Hill College" and "HC"."""
    short_forms = re.findall(r"\(([^()]+)\)", college)
    full = " ".join(re.sub(r"\([^()]*\)", " ", college).split())
    parts = [part.strip() for part in full.split(",")]
    institutions = [part for part in parts if INSTITUTION.search(part) or ACRONYM.search(part)]
    forms = [college.strip(), full, *short_forms, *institutions]
    return [form for form in forms if re.search(r"\w{2}", form)]


def _acronyms(college: str) -> set[str]:
    """Return "KIIT" for "KIIT University" and for "Kalinga Institute of Industrial Technology"."""
    if college.isupper():
        return set()  # every word would look like an acronym
    found = set(ACRONYM.findall(college))
    for part in college.split(","):
        if INSTITUTION.search(part):
            initials = "".join(re.findall(r"\b[A-Z](?=[a-z])", part))
            # The last word may be the town: "IIT" for "Indian Institute of Technology Bombay".
            found |= {short for short in (initials, initials[:-1]) if len(short) >= 3}
    return found


def _neutral(match: re.Match[str]) -> str:
    word = match[0]
    is_owner = _OWNED.match(match.string, match.end()) is not None
    if word.lower() == "her":
        neutral = "their" if is_owner else "them"
    elif word.lower() == "his":
        neutral = "their" if is_owner else "theirs"
    else:
        neutral = PRONOUNS[word.lower()]
    if word.isupper():
        return neutral.upper()
    return neutral.capitalize() if word[0].isupper() else neutral
