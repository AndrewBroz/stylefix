"""Ambiguous words: the options the adjudicator may choose between."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    options: tuple[str, ...]  # first option is the variety-specific form
    rule: str                 # guidance for the model only; may be empty
    explain: str = ""         # the distinction in plain prose, for the person answering


def _pair(uk_or_us: str, same: str, explain: str, plural: str | None = None,
          plural_same: str | None = None, rule: str = "") -> dict[str, Candidate]:
    out = {same: Candidate((uk_or_us, same, "KEEP"), rule, explain)}
    if plural:
        out[plural_same or same + "s"] = Candidate((plural, plural_same or same + "s", "KEEP"), rule, explain)
    return out


TO_UK: dict[str, Candidate] = {}
TO_UK.update(_pair("licence", "license",
                   "In British English, 'licence' is the noun (a driving licence) and 'license' is "
                   "the verb (to license software).",
                   "licences"))
TO_UK.update(_pair("practise", "practice",
                   "In British English, 'practice' is the noun (a medical practice, in practice) and "
                   "'practise' is the verb (to practise the piano).",
                   "practises"))
TO_UK.update(_pair("programme", "program",
                   "In British English, 'programme' is used for broadcasts, events, plans and "
                   "schedules, and 'program' only for computer software.",
                   "programmes"))
TO_UK.update(_pair("cheque", "check",
                   "In British English, 'cheque' is only the bank payment slip. Everything else is "
                   "'check' (check the figures, a security check, a checked shirt).",
                   "cheques"))
TO_UK.update(_pair("storey", "story",
                   "In British English, 'storey' is a floor of a building (a six-storey block) and "
                   "'story' is a narrative.",
                   "storeys", "stories"))
TO_UK.update(_pair("tyre", "tire",
                   "In British English, 'tyre' is the rubber ring on a wheel and 'tire' is the verb "
                   "(long meetings tire everyone).",
                   "tyres"))
TO_UK.update(_pair("metre", "meter",
                   "In British English, 'metre' is the unit of length (and the rhythm of a poem) and "
                   "'meter' is a measuring device (a gas meter).",
                   "metres"))
TO_UK.update(_pair("kerb", "curb",
                   "In British English, 'kerb' is the edge of a pavement and 'curb' is the verb "
                   "(to curb spending).",
                   "kerbs"))
TO_UK.update(_pair("enquiry", "inquiry",
                   "In British English, 'enquiry' is an ordinary question or request and 'inquiry' "
                   "is a formal investigation (a public inquiry).",
                   "enquiries", "inquiries"))
TO_UK.update(_pair("draught", "draft",
                   "In British English, 'draught' is used for air currents, beer on tap, a ship's "
                   "depth, draught animals and the board game. 'Draft' is a first version, a bank "
                   "draft or conscription.",
                   "draughts"))
TO_UK.update(_pair("judgement", "judgment",
                   "In British English, 'judgement' is the general spelling (use your judgement) and "
                   "'judgment' is a court's formal decision.",
                   "judgements"))
TO_UK.update(_pair("learnt", "learned",
                   "In British English, 'learnt' is the past tense of learn (we learnt a lot) and "
                   "'learned', said as two syllables, means scholarly (a learned professor)."))
TO_UK.update(_pair("disc", "disk",
                   "In British English, 'disc' is used for compact discs, brake discs, anatomy and "
                   "flat round objects, and 'disk' for magnetic computer disks.",
                   "discs"))
TO_UK.update(_pair("tonne", "ton",
                   "In British English, 'tonne' is the metric unit (1,000 kg) and 'ton' is the "
                   "imperial unit or means a lot (tons of work).",
                   "tonnes"))
TO_UK.update(_pair("whisky", "whiskey",
                   "In British English, 'whisky' is Scotch or Canadian and 'whiskey' is Irish or "
                   "American.",
                   "whiskies", "whiskeys"))
TO_UK.update(_pair("mum", "mom",
                   "In British English, a mother is 'mum'.",
                   "mums", rule="Keep 'mom' only inside a quotation or a name."))

TO_US: dict[str, Candidate] = {}
TO_US.update(_pair("disk", "disc",
                   "In American English, 'disk' is used for computer disks and in general, and "
                   "'disc' for compact discs, brake discs and anatomy.",
                   "disks"))
TO_US.update(_pair("metric ton", "tonne",
                   "In American English, 1,000 kg is a 'metric ton'.",
                   "metric tons", rule="Keep 'tonne' only inside a quotation or a proper name."))
TO_US.update(_pair("whiskey", "whisky",
                   "In American English, 'whiskey' is the general spelling, but Scotch and Canadian "
                   "are 'whisky'.",
                   "whiskeys", "whiskys"))
TO_US.update(_pair("mom", "mum",
                   "In American English, a mother is 'mom'. 'Mum' means silent (keep mum) or is the "
                   "flower.",
                   "moms"))

TABLES = {"uk": TO_UK, "us": TO_US}


VARIETY = {"us": "American English", "uk": "British English",
           "oxford": "British English with Oxford spelling"}


def variety_key(target: str, oxford: bool = False) -> str:
    """The key into VARIETY and VarCon's maps: Oxford spelling is a kind of British."""
    return "oxford" if (target == "uk" and oxford) else target


def lookup(target: str, word: str, oxford: bool = False) -> Candidate | None:
    """Hand-written entry first; otherwise one built from VarCon's glosses."""
    hit = TABLES[target].get(word.lower())
    if hit:
        return hit
    from . import varcon
    key = variety_key(target, oxford)
    m = varcon.maps(key)
    forms = m.ambiguous.get(word.lower())
    if not forms:
        return None
    options = tuple(sorted(forms, key=lambda f: (f == word.lower(), f))) + ("KEEP",)
    return Candidate(options, "", m.explain(word.lower(), VARIETY[key]))


_WHY = {
    "capitalized": "It is {capitalised} mid-sentence here, so it may be a name or a title, which "
                   "keeps its own spelling.",
    "quoted": "It is inside a quotation here, and a quotation keeps its original spelling.",
    "emphasised": "It is emphasised here, and emphasis often marks the title of a work, which "
                  "keeps its own spelling.",
}

# What the model is told for each of these questions. A name keeps its spelling however
# the sentence treats it: "the Center for AI Safety" is a name though "the" comes first.
NAME_RULE = ("KEEP if the word is part of a name or a title: an organisation, institute, "
             "company, publication, journal (abbreviated too, as in 'Ann. Math. Stat.'), product "
             "or work, such as 'Center for AI Safety', 'World Health Organization' or 'Journal of "
             "Applied Behavior Analysis'. A name keeps its own spelling in every variety, even "
             "after 'the'. KEEP if it is quoted from a source. Otherwise use the target spelling.")


def spelling_question(target: str, oxford: bool, spelling: str, source: str) -> tuple[str, str]:
    """(explain, rule) for a variety spelling asked about because the word is
    capitalised mid-sentence ("capitalized"), inside a quotation ("quoted") or
    emphasised ("emphasised").
    The explain is spelt in the target variety."""
    us = target == "us"
    why = _WHY[source].format(capitalised="capitalized" if us else "capitalised")
    explain = (f"In {VARIETY[variety_key(target, oxford)]} this is {'spelled' if us else 'spelt'} "
               f"'{spelling}'. {why}")
    return explain, NAME_RULE
