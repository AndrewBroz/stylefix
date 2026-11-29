"""Library API: regularize a Markdown string to a variety and style guide."""

from __future__ import annotations

import dataclasses
import functools
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from adjudicate import (emphasis_spans, prose_regions, protected_spans, question, Annotation, Change, ReviewItem, Skipped,
                        derive_changes)
from adjudicate.core import Decision
from adjudicate.llm import Endpoint

from . import abbreviations, candidates, patterns, spellcheck, styleguides, styleitems, varcon
from .adjudicate import Cache, Item, adjudicate
from .apply import Edit, apply_edits, match_case, to_offsets
from .context import at_sentence_start, inside_quotes, sentence_context
from .conventions import Stats, normalize
from .vale_runner import Alert, ValeNotFound, run_vale_text

FRONT_MATTER = re.compile(r"\A\ufeff?---\n.*?\n---\n", re.S)  # an optional byte-order mark first


@dataclass(frozen=True)
class Detection:
    target: str | None
    uk: int
    us: int


# A whole lower-case word: not the tail of "Use" ("se"), "Age" ("ge") or "x_color".
_DETECT_WORD = re.compile(r"(?<!\w)[a-z]{3,}(?:[’'][a-z]+)?(?!\w)")


# Everyday or technical spellings in both varieties, whatever VarCon says, and Latin
# ("et al.", "per se"). Words under three letters are VarCon's fragments and
# abbreviations ("ce", "ge", "fe") and never count.
_NOT_EVIDENCE = frozenset({"artifact", "catalog", "et", "se"})


@functools.lru_cache(maxsize=1)
def _variety_words() -> tuple[frozenset[str], frozenset[str]]:
    """Spellings one variety accepts in every sense and the other in none."""
    b_all, a_all = set(), set()
    for c in varcon.clusters():
        b_all |= c.accepted("B")
        a_all |= c.accepted("A")
    return (frozenset(b_all - a_all - _NOT_EVIDENCE),
            frozenset(a_all - b_all - _NOT_EVIDENCE))


_INDENTED = re.compile(r"(?:(?<=\n\n)|\A)(?:(?: {4,}|\t)[^\n]*(?:\n|\Z))+")


def detect_variety(text: str, accept: Iterable[str] = ()) -> Detection:
    """Which variety a text is written in, from words only one variety uses."""
    uk_words, us_words = _variety_words()
    skip = {w.lower() for w in accept}
    seen_uk, seen_us = set(), set()
    code = [m.span() for m in _INDENTED.finditer(text)]
    for s, e in prose_regions(text):
        for m in _DETECT_WORD.finditer(text, s, e):
            w = m.group(0)
            if any(cs <= m.start() < ce for cs, ce in code):
                continue
            if w in skip or inside_quotes(text, m.start()):
                continue
            if w in uk_words:
                seen_uk.add(w)
            elif w in us_words:
                seen_us.add(w)
    uk, us = len(seen_uk), len(seen_us)
    if uk >= 2 and uk >= 2 * us:
        return Detection("uk", uk, us)
    if us >= 2 and us >= 2 * uk:
        return Detection("us", uk, us)
    return Detection(None, uk, us)


_MONTH = (r"(?:J(?i:an(?:uary)?)|F(?i:eb(?:ruary)?)|M(?i:ar(?:ch)?)|A(?i:pr(?:il)?)|M(?i:ay)|J(?i:une?)"
          r"|J(?i:uly?)|A(?i:ug(?:ust)?)|S(?i:ep(?:t(?:ember)?)?)|O(?i:ct(?:ober)?)|N(?i:ov(?:ember)?)"
          r"|D(?i:ec(?:ember)?))\.?")  # a month name starts with a capital: "may" and "march" are verbs
_DATE_BEFORE = re.compile(rf"\b{_MONTH}\s*$")
_DATE_AFTER = re.compile(rf"^\s*(?:(?i:(?:st|nd|rd|th)\b)\s*)?(?:(?i:of)\s+)?{_MONTH}\b")
_DATE_SHAPE = re.compile(r"\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}|\d+(?:st|nd|rd|th)\b")


def _is_date_numeral(text: str, s: int, e: int) -> bool:
    """A numeral next to a month name or inside a date pattern is a date, not a count."""
    before, after = text[max(0, s - 16):s], text[e:e + 24]
    if _DATE_BEFORE.search(before) or _DATE_AFTER.match(after):
        return True
    return bool(_DATE_SHAPE.search(text[max(0, s - 6):e + 8]))


def partition(text: str, alerts: list[Alert], target: str, guide: str | styleguides.StyleGuide,
              oxford: bool = False, adjudicate_style: bool = False):
    """Split Vale alerts into deterministic edits, adjudication items, and review.

    Style-guide alerts (serial comma, numerals) become items when a model is
    available to adjudicate them; otherwise they stay review alerts."""
    style = styleguides.get(guide)
    fm = FRONT_MATTER.match(text)
    fm_lines = text[:fm.end()].count("\n") if fm else 0
    edits: list[Edit] = []
    items: list[Item] = []
    review: list[Alert] = []
    next_id = 1
    # Table hits win over pattern hits on the same span.
    table_spans = {(a.line, a.start, a.end) for a in alerts if a.replacement}
    table_lines = {}
    for a in alerts:
        if a.replacement:
            table_lines.setdefault(a.line, []).append((a.start, a.end))
    protected = protected_spans(text)
    emphasised = emphasis_spans(text)
    for a in alerts:
        if a.line <= fm_lines:
            continue  # never touch front matter
        s, e = to_offsets(text, Edit(a.line, a.start, a.end, a.match, "", ""))
        if any(s < pe and e > ps for ps, pe in protected):
            continue  # code, links, Obsidian syntax: never edited, never asked about
        rule = a.check.rsplit(".", 1)[-1]
        if rule == "Numbers":
            ns = s + (len(a.match) - len(a.match.lstrip()))
            if _is_date_numeral(text, ns, e - (len(a.match) - len(a.match.rstrip()))):
                continue  # dates keep their numerals, with or without a model
        if rule in patterns.CHECK_FAMILY:
            if any(st <= a.start <= en or st <= a.end <= en for st, en in table_lines.get(a.line, [])):
                continue
            out = patterns.decide(a.match, patterns.CHECK_FAMILY[rule], target, oxford)
            if out.status in ("skip", "reject"):
                continue
            if out.status == "ask":
                cand = match_case(a.match, out.candidate)
                items.append(Item(next_id, a.match, (cand, "KEEP"),
                                  "Choose the rewritten form if this is an ordinary English word with "
                                  "that ending; KEEP if it is a name, a deliberate coinage, or not "
                                  "that suffix at all.",
                                  sentence_context(text, s, e), a.line, a.start, a.end,
                                  source="pattern",
                                  explain=patterns.explain(out.family, target, oxford, cand)))
                next_id += 1
                continue
            # auto: treat exactly like a table replacement from here on
            a = Alert(a.line, a.start, a.end, a.check, a.match, a.message, a.severity,
                      "replace", [out.candidate])
        if a.replacement:
            capitalized = a.match[:1].isupper() and not a.match.isupper() \
                and not at_sentence_start(text, s)
            quoted = inside_quotes(text, s)
            emphasis = any(ps < s and e < pe for ps, pe in emphasised)
            if capitalized or quoted or emphasis:
                source = "capitalized" if capitalized else "quoted" if quoted else "emphasised"
                spelling = match_case(a.match, a.replacement)
                explain, rule = candidates.spelling_question(target, oxford, spelling, source)
                items.append(Item(next_id, a.match, (spelling, "KEEP"), rule,
                                  sentence_context(text, s, e), a.line, a.start, a.end,
                                  source=source, explain=explain))
                next_id += 1
            else:
                # Cased as written, so the edit's annotation matches the change it makes.
                edits.append(Edit(a.line, a.start, a.end, a.match,
                                  match_case(a.match, a.replacement), a.check))
        elif adjudicate_style and a.check.rsplit(".", 1)[-1] == "Numbers":
            built = styleitems.candidate(a.check, a.match, style)
            if built is None:
                review.append(a)
                continue
            cand, rule, explain = built
            items.append(Item(next_id, a.match, (cand, "KEEP"), rule,
                              sentence_context(text, s, e), a.line, a.start, a.end, source="style",
                              explain=explain))
            next_id += 1
        elif a.check.endswith(".Ambiguous"):
            cand = candidates.lookup(target, a.match, oxford)
            if cand is None:
                review.append(a)
                continue
            items.append(Item(next_id, a.match, cand.options, cand.rule,
                              sentence_context(text, s, e), a.line, a.start, a.end,
                              explain=cand.explain))
            next_id += 1
        else:
            review.append(a)
    return edits, items, review


TIERS = ("variety", "guide", "ambiguous", "numbers", "serial-comma", "abbreviations", "punctuation")
VALE_TIERS = frozenset(TIERS[:4])
# The guide's fields that Options.guide_overrides may set, with the values each takes.
OVERRIDABLE = {
    "serial_comma": ("require", "omit"),
    "quote_punctuation": ("inside", "logical"),
    "characters": ("typographic", "keyboard"),
    "uk_spelling": ("ise", "oxford"),
    "spell_out_below": "a positive whole number or None",
}


def _check_overrides(overrides: dict[str, object]) -> None:
    """Raise ValueError for an unknown key or a value the guide field doesn't take."""
    unknown = set(overrides) - set(OVERRIDABLE)
    if unknown:
        raise ValueError(f"unknown guide overrides: {', '.join(sorted(unknown))}")
    for key, value in overrides.items():
        allowed = OVERRIDABLE[key]
        if key == "spell_out_below":
            # bool is an int in Python, so True would pass as 1 without this check
            ok = value is None or (type(value) is int and value > 0)
        else:
            ok = value in allowed
            allowed = " or ".join(f'"{a}"' for a in allowed)
        if not ok:
            raise ValueError(f"guide override {key} is {value!r}; it takes {allowed}")


def tier_of(check: str) -> str:
    rule = check.rsplit(".", 1)[-1]
    if rule == "Ambiguous":
        return "ambiguous"
    if rule == "Numbers":
        return "numbers"
    if check.startswith(("ToUS.", "ToUK.")):
        return "variety"
    return "guide"


@dataclass
class Options:
    target: str
    style: str | None = None
    oxford_ize: bool = False          # the same as guide_overrides={"uk_spelling": "oxford"}
    accept: list[str] | None = None
    abbreviation_nouns: str = "default"
    min_confidence: float = 0.7
    batch_size: int = 20
    parallel: int = 4
    verbose: bool = False
    skip: frozenset[str] = frozenset()
    require_vale: bool = True
    replay_cache: bool = False
    # False when the text's variety is unclear: the outer quote marks and the order
    # of a date are left as written, since each variety has its own
    variety_conventions: bool = True
    # Tiers whose picks become questions, the pick as the suggestion, instead of
    # being applied. "punctuation" here covers only a comma or full stop at a closing quote.
    offer: frozenset[str] = frozenset()
    # Guide fields to override, in the guide's own vocabulary: serial_comma,
    # quote_punctuation, characters, uk_spelling, spell_out_below
    guide_overrides: dict[str, object] = field(default_factory=dict)


@dataclass
class Result:
    text: str
    changes: list[Change]
    review: list[ReviewItem]
    skipped: list[Skipped]
    guide: str
    applied: list[Edit]
    rejected: list[Edit]
    decisions: list[Decision]
    review_alerts: list[Alert]        # exactly what the CLI's report and change log list for review
    stats: Stats
    unasked: int


def _annotations(applied: list[Edit], decided: dict[Edit, Decision],
                 model_used: bool) -> list[Annotation]:
    """Label each applied edit with the decision that made it, if any."""
    out = []
    for e in applied:
        d = decided.get(e)
        if d is not None:
            out.append(Annotation(e.original, e.replacement, d.item.source or "adjudicated",
                                  d.reason, "cache" if d.cached else ("model" if model_used else "rule"),
                                  d.confidence))
        else:
            out.append(Annotation(e.original, e.replacement, e.source,
                                  decided_by="model" if model_used and e.source == "adjudicated" else "rule"))
    return out


def _offsets(text: str, item: Item) -> tuple[int, int]:
    """The item's span in text. Item columns are 1-based and end-inclusive."""
    return to_offsets(text, Edit(item.line, item.start, item.end, "", "", ""))


def fix(text: str, options: Options, endpoint: Endpoint | None, cache: Cache) -> Result:
    """Regularise text to options.target and the style guide; no I/O on the caller's files."""
    o = options
    guide = o.style or styleguides.DEFAULT_FOR[o.target]
    overrides = ({"uk_spelling": "oxford"} if o.oxford_ize else {}) | o.guide_overrides
    _check_overrides(overrides)
    g = dataclasses.replace(styleguides.get(guide), **overrides, overridden=frozenset(overrides))
    oxford = g.uk_spelling == "oxford"
    title = g.title or "Style"          # names checks; the guide "none" has no title
    ask_inside = "punctuation" in o.offer
    skipped: list[Skipped] = []
    alerts: list[Alert] = []
    if not VALE_TIERS <= o.skip:
        try:
            alerts = run_vale_text(text, o.target, g, oxford, o.accept)
        except ValeNotFound:
            if o.require_vale:
                raise
            skipped.append(Skipped("variety spelling, style-guide rules, ambiguous words and numerals",
                                   "Vale not found", "brew install vale"))
    alerts = [a for a in alerts if tier_of(a.check) not in o.skip]
    ep = endpoint
    asking = ep is not None or o.replay_cache
    edits, items, review = partition(text, alerts, o.target, g, oxford,
                                     adjudicate_style=asking)
    # partition's only style items are numerals
    tiers = {it.id: "numbers" for it in items if it.source == "style"}
    if "serial-comma" in o.skip:
        series, style_edits = [], {}
    else:
        series, style_edits = styleitems.series_items(text, g, next_id=len(items) + 1)
    if "punctuation" in o.skip:
        quotes, quote_edits = [], {}
    else:
        quotes, quote_edits = styleitems.quote_items(text, g, o.target,
                                                     next_id=len(items) + len(series) + 1,
                                                     variety=o.variety_conventions,
                                                     ask_inside=ask_inside)
    style_edits |= quote_edits
    tiers |= {it.id: "serial-comma" for it in series} | {it.id: "punctuation" for it in quotes}
    if asking:
        items += series + quotes
    else:
        for it in series:
            review.append(Alert(it.line, it.start, it.end, f"{title}.SerialComma",
                                it.word, f"{styleguides.owner(g, 'serial_comma')}: check the comma before "
                                f"'and'/'or' in '{it.word[:60]}'.", "suggestion", "", []))
        for it in quotes:
            if g.quote_punctuation == "inside":
                mark = "comma" if it.word[-1] == "," else "period"
                where = f"after '{it.word[-60:]}' goes inside the quotation marks."
            else:
                mark = "comma" if it.word[-2] == "," else "full stop"
                where = (f"in '{it.word[-60:]}' goes outside the quotation marks unless it "
                         "belongs to the quotation.")
            review.append(Alert(it.line, it.start, it.end, f"{title}.QuotePunctuation", it.word,
                                f"{styleguides.owner(g, 'quote_punctuation')}: the {mark} {where}",
                                "suggestion", "", []))
    if "abbreviations" in o.skip:
        ab_edits, ab_items, ab_warnings = [], [], []
    else:
        ab_edits, ab_items, ab_warnings = abbreviations.plan(text, guide, o.abbreviation_nouns,
                                                             next_id=len(items) + 1)
    edits += ab_edits
    if asking:
        items += ab_items
    else:
        for it in ab_items:
            review.append(Alert(it.line, it.start, it.end, f"{title}.Abbreviation", it.word,
                                f"'{it.word}': sentence end, name, or initials? Needs a model to decide.",
                                "suggestion", "", []))
    for line, phrase in ab_warnings:
        review.append(Alert(line, 1, 1, f"{title}.AbbreviationNoun", phrase,
                            f"'{phrase}': {title} writes the noun out as 'the United States' and keeps "
                            f"the abbreviation for adjectives. --abbreviation-nouns enforce applies it.",
                            "suggestion", "", []))
    decisions = adjudicate(ep, o.target, items, cache, o.batch_size, o.parallel, o.verbose)
    decided: dict[Edit, Decision] = {}
    for d in decisions:
        d.withhold(o.min_confidence)
        if tiers.get(d.item.id) in o.offer:
            d.offer()
        # With no model, capitalised deterministic swaps are still applied.
        if d.choice is None and ep is None and not o.replay_cache and d.item.source == "capitalized":
            d.choice, d.reason = d.item.options[0], "applied without adjudication"
        rep = d.replacement
        if not rep:
            continue
        if d.item.id in style_edits and rep == d.item.options[0]:
            e = style_edits[d.item.id]
            edit = Edit(e.line, e.start, e.end, e.original, e.replacement, "adjudicated")
        elif d.item.id in style_edits:
            # A user's own text replaces the whole span. The original comes from the body,
            # since a quote item's word is curled and the body may not be.
            s, t = _offsets(text, d.item)
            edit = Edit(d.item.line, d.item.start, d.item.end, text[s:t], rep, "adjudicated")
        else:
            edit = Edit(d.item.line, d.item.start, d.item.end, d.item.word, rep, "adjudicated")
        edits.append(edit)
        decided[edit] = d

    new_text, rejected = apply_edits(text, edits)
    if "punctuation" in o.skip:
        stats = Stats()
    else:
        new_text, stats = normalize(new_text, o.target, g, o.variety_conventions, ask_inside)
    applied = [e for e in edits if e not in rejected]
    # A word the model chose to keep was seen already; every other occurrence of it
    # that the tables know was its own edit or question.
    kept = {d.item.word for d in decisions if d.choice == "KEEP"}
    review += spellcheck.review_spellings(new_text, o.target, set(o.accept or ()) | kept)

    unasked = len(items) if ep is None and not o.replay_cache else 0
    review_items = [ReviewItem(a.line, "alert", a.message, a.check, "stylefix") for a in review]
    for d in decisions:
        if d.choice is None:
            s, e = _offsets(text, d.item)
            review_items.append(question(d, o.target, d.item.line, s, e,
                                         f"'{d.item.word}': {d.reason}", "stylefix"))
    changes = derive_changes(text, new_text, _annotations(applied, decided, ep is not None), "punctuation")
    for c in changes:
        c.pass_ = "stylefix"
    return Result(new_text, changes, review_items, skipped, guide, applied, rejected,
                  decisions, review, stats, unasked)
