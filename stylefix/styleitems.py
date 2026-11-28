"""Style-guide questions that become adjudication items: one concrete edit
versus KEEP, decided from the sentence.

Serial commas are detected here, in Python over the raw prose, rather
than by a Vale rule: Vale strips inline markup from its match text and
misses a series that runs into bold or contains an HTML entity. Each
decision is applied as a one-character edit at the comma's raw position,
so markup inside the series is never touched."""

from __future__ import annotations

import re
from dataclasses import dataclass

from adjudicate import HTML_ENTITY, Edit, Item, protected_spans, sentence_context

from .styleguides import StyleGuide, style_name

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
         "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def number_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else "-" + _ONES[n % 10])
    if n == 100:
        return "one hundred"
    raise ValueError(n)


# The series as Vale matched it: items may be multi-word, numbered or
# emphasised. The conjunction that matters is the last one.
_SERIAL_MISSING = re.compile(r"^(.*[^,\s])( (?:and|or) [^,]+)$", re.S)
_SERIAL_PRESENT = re.compile(r"^(.*[^\s]),( (?:and|or) [^,]+)$", re.S)
_NUMBER = re.compile(r"^(\s)(\d{1,3})(\s)$")

# A series item: up to eight words, where a word may carry markup or an
# HTML entity, but never sentence punctuation or a comma.
_W = r"(?:&#?\w+;|[^\s,.;:!?])+"
_ITEM = rf"{_W}(?:[ \t]+{_W}){{0,7}}"
# Every conjunction is examined on its own: the items are found by looking
# back from it, so two series in one sentence are two questions.
_CONJ_NO_COMMA = re.compile(r"(?<=[^,\s]) (?:and|or) ")
_CONJ_COMMA = re.compile(r", (?:and|or) ")
_PRECEDING_ITEMS = re.compile(rf"{_ITEM}, {_ITEM}$")
_LAST_ITEM = re.compile(rf"^{_W}(?:[ \t]+{_W}){{0,2}}")     # context only; the edit is at the comma
_SENTENCE_BREAK = re.compile(r"[.;:!?]\s|\n")
# An item after a comma that starts with its own conjunction ("walk, or dance or sing"):
# the comma already stands before "or", and the list repeats the conjunction.
_CONJUNCTION_ITEM = re.compile(r", (?:and|or) ")
# "how and under what conditions", "when and where": the conjunction pairs
# question words inside one item; it is not a series.
_PAIRED_QUESTION = re.compile(r"\b(?:how|when|where|why|whether|if|what|which|who|whom)$", re.I)


# Each serial-comma question carries an explain for the person answering and a
# rule for the model, which goes on from the explain and does not repeat it.
REQUIRE_EXPLAIN = ("{t} puts a comma before the last 'and' or 'or' in a list of three or more "
                   "(ham, eggs, and chips).")
REQUIRE_RULE = (
    "Grammar first: 'X, Y and Z' with a single conjunction is a three-item series; a two-item "
    "series has no comma at all, so 'Y and Z are one item' is not a reason to KEEP unless the text "
    "actually reads 'X and Y and Z'. If an item next to the final conjunction is itself compound "
    "('alerts, halting and correction mechanisms'; 'toast and marmalade and tea'), that is the very "
    "case the serial comma exists for: choose the version with the comma. KEEP only if the first "
    "comma introduces an aside or restatement rather than a list ('attacks, intentional and "
    "unintentional'; 'my parents, Martin Amis and JK Rowling' where the names ARE the parents), "
    "or if the conjunction joins two independent clauses, or if a later ', and'/', or' in the "
    "same sentence closes a larger list and this conjunction merely joins two parts of one item "
    "('which to involve, how and under what conditions reporting is shared, and at which parts').")

OMIT_EXPLAINS = {
    "guardian": ("{t} leaves out the comma before the last 'and' in a simple list (ham, eggs and "
                 "chips). It uses one where the list would otherwise be misread."),
    "ap": ("{t} leaves out the comma before the last 'and' or 'or' in a simple list (red, white and "
           "blue). It uses one when an item has its own 'and' or the items are long phrases."),
    "default": "{t} leaves out the comma before the last 'and' or 'or' in a simple list (red, white and blue).",
}
OMIT_RULES = {
    "guardian": (
        "The Guardian and Observer style guide ('Oxford comma' entry) says: a comma before the "
        "final 'and' in lists: straightforward ones ('he ate ham, eggs and chips') do not need one, "
        "but sometimes it can help the reader ('he ate cereal, kippers, bacon, eggs, toast and "
        "marmalade, and tea'), and sometimes it is essential: compare 'I dedicate this book to my "
        "parents, Martin Amis, and JK Rowling' with '... my parents, Martin Amis and JK Rowling'. "
        "Here no item adjacent to the final 'and' contains its own 'and'. Choose the version without "
        "the comma unless the last two items could be read as an apposition (the second naming or "
        "explaining the first, as with the parents), or the conjunction joins two independent "
        "clauses rather than list items; then KEEP. An 'and' elsewhere in the list does not by "
        "itself call for the comma, and neither does numbering of the items (1) ..., 2) ..., "
        "or 3) ...)."),
    "ap": (
        "Here no item adjacent to the final conjunction contains its own. Choose the version without "
        "the comma unless the items are long complex phrases or the last two could be read as one; "
        "then KEEP."),
    "default": (
        "Choose the version without it unless the last two items could be misread as one, or the "
        "conjunction joins two independent clauses; then KEEP."),
}


@dataclass
class Series:
    start: int          # absolute offsets of the matched series
    end: int
    text: str
    edit: Edit          # the one-character change that would apply the guide
    candidate: str      # the series as it would read after the change


def _line_col(text: str, pos: int) -> tuple[int, int]:
    return text.count("\n", 0, pos) + 1, pos - (text.rfind("\n", 0, pos) + 1) + 1


def _regions(text: str) -> list[tuple[int, int]]:
    """Prose regions for series detection: code, links, URLs, HTML tags and
    front matter are skipped, but an HTML entity is text (a series can
    contain one)."""
    spans = [(s, e) for s, e in protected_spans(text) if not HTML_ENTITY.fullmatch(text[s:e])]
    regions, cursor = [], 0
    for s, e in spans:
        if s > cursor:
            regions.append((cursor, s))
        cursor = max(cursor, e)
    if cursor < len(text):
        regions.append((cursor, len(text)))
    return regions


def find_series(text: str, guide: StyleGuide) -> list[Series]:
    """Every series the guide has an opinion about, with its minimal edit."""
    if guide.serial_comma not in ("require", "omit"):
        return []
    require = guide.serial_comma == "require"
    conj_rx = _CONJ_NO_COMMA if require else _CONJ_COMMA
    out: list[Series] = []
    for rs, re_ in _regions(text):
        region = text[rs:re_]
        last_end = 0
        for m in conj_rx.finditer(region):
            # the sentence so far, up to this conjunction and after the previous one
            head = region[:m.start()]
            brk = list(_SENTENCE_BREAK.finditer(head))
            cut = max(brk[-1].end() if brk else 0, last_end)
            head = head[cut:]
            last_end = m.end()
            items = _PRECEDING_ITEMS.search(head)
            if not items or _CONJUNCTION_ITEM.search(head):
                continue
            if _PAIRED_QUESTION.search(head.rstrip()):
                continue
            tail = _LAST_ITEM.match(region[m.end():])
            if not tail:
                continue
            s_abs = rs + cut + items.start()
            e_abs = rs + m.end() + tail.end()
            raw = text[s_abs:e_abs]
            conj_pos = rs + m.start()                        # offset of the comma (omit) or the gap (require)
            if require:
                pos = conj_pos                               # right after the last item, before the space
                line, col = _line_col(text, pos)
                edit = Edit(line, col, col - 1, "", ",", "style")
                k = pos - s_abs
                cand = raw[:k] + "," + raw[k:]
            else:
                pos = conj_pos                               # the comma itself
                line, col = _line_col(text, pos)
                edit = Edit(line, col, col, ",", "", "style")
                k = pos - s_abs
                cand = raw[:k] + raw[k + 1:]
            out.append(Series(s_abs, e_abs, raw, edit, cand))
    return out


def series_items(text: str, guide: StyleGuide, next_id: int = 1) -> tuple[list[Item], dict[int, Edit]]:
    """Adjudication items for every series, and the edit each decision applies."""
    items, edits = [], {}
    for sr in find_series(text, guide):
        built = candidate(f"{guide.title}.SerialComma", sr.text, guide)
        if built is None:                 # the guide settles it mechanically; nothing to ask
            continue
        _, rule, explain = built
        line, col = _line_col(text, sr.start)
        items.append(Item(next_id, sr.text, (sr.candidate, "KEEP"), rule,
                          sentence_context(text, sr.start, sr.end), line, col,
                          col + (sr.end - sr.start) - 1, source="style", explain=explain))
        edits[next_id] = sr.edit
        next_id += 1
    return items, edits


def candidate(check: str, match: str, guide: StyleGuide) -> tuple[str, str, str] | None:
    """(replacement, rule for the model, explain) for a style alert, or None if not adjudicable."""
    rule = check.rsplit(".", 1)[-1]
    if rule == "SerialComma":
        t = style_name(guide, "serial_comma")
        if guide.serial_comma == "require":
            m = _SERIAL_MISSING.match(match)
            if not m:
                return None
            return m.group(1) + "," + m.group(2), REQUIRE_RULE, REQUIRE_EXPLAIN.format(t=t)
        if guide.serial_comma == "omit":
            m = _SERIAL_PRESENT.match(match)
            if not m:
                return None
            # The guide's mechanical case: a compound item immediately before
            # the final conjunction ("toast and marmalade, and tea") keeps the
            # comma. No judgement needed; leave it and ask nothing.
            penultimate = m.group(1).rsplit(", ", 1)[-1]
            if re.search(r"\b(?:and|or)\b", penultimate):
                return None
            # A guide's own wording only when the rule is the guide's
            own = guide.name in OMIT_RULES and "serial_comma" not in guide.overridden
            key = guide.name if own else "default"
            return m.group(1) + m.group(2), OMIT_RULES[key], OMIT_EXPLAINS[key].format(t=t)
        return None
    if rule == "Numbers":
        m = _NUMBER.match(match)
        if not m or not guide.spell_out_below:
            return None
        n = int(m.group(2))
        if not 0 < n < guide.spell_out_below:
            return None
        t = style_name(guide, "spell_out_below")
        return (m.group(1) + number_words(n) + m.group(3),
                "Choose the spelled-out form for an ordinary count in prose ('three options', "
                "'ten years'). KEEP for percentages, measurements with units, money, dates, "
                "times, ages in technical text, page, figure, table, section and version "
                "numbers, scores, ratios, and any number in a table or a list of figures.",
                f"{t} spells out whole numbers from one to {number_words(guide.spell_out_below - 1)} "
                "in ordinary running text (three chapters), but uses figures for measurements, "
                "money, percentages and dates.")
    return None


# --- logical punctuation at closing quotes ------------------------------------
#
# Under logical punctuation (Oxford, Guardian) a comma or full stop goes inside
# the closing quote only if it belongs to the quotation. Text in US style puts
# it inside every time, so each one is a question: move it outside, or KEEP.
# Detection reads conventions.curled_quotes, where every quote is curled and
# nested as the punctuation pass will leave it, at the same offsets as the text.

LOGICAL_EXPLAIN = (
    "{t} puts a comma or full stop inside the closing quotation mark only if it belongs to the "
    "quoted words. A quoted word or phrase has it outside (he called it ‘rubbish’, then left).")
LOGICAL_RULE = (
    "The other option moves the mark outside. Choose that when the quotation is a word, a phrase, "
    "a title, a scare quote or a fragment worked into the surrounding sentence ('he called it "
    "‘rubbish’.'; 'the so-called ‘experts’, who were wrong'; 'we sang ‘Hey Jude’, then went home'): "
    "the mark is the surrounding sentence's. KEEP when the quotation is a complete sentence of "
    "speech or writing and the mark is its own: a full stop that ends the quoted sentence, a comma "
    "that stands in for the quoted sentence's full stop before 'she said' or similar, or a comma "
    "that is part of the quoted text itself. A quotation introduced by 'that', or one that begins "
    "with a lower-case letter, is worked into the sentence even when it is grammatically complete "
    "('Orwell wrote that ‘all animals are equal’.'): choose the version with the mark outside. "
    "Being inside a quotation is not by itself a reason to KEEP.")

# A comma or full stop, then a closing quote that is not an apostrophe ("the U.S.’s").
_PUNCT_CLOSE = re.compile(r"[.,][”’](?![\w])")
_OPENER = {"”": "“", "’": "‘"}
_REPORTING = (r"(?:said|says|say|asked|asks|replied|replies|wrote|writes|added|adds|told|tells|"
              r"answered|answers|explained|explains|insisted|insists|continued|continues|cried|"
              r"shouted|whispered|murmured|admitted|admits|argued|argues|claimed|claims|noted|notes|"
              r"warned|warns|suggested|suggests|recalled|recalls|remarked|declared|announced|"
              r"observed|went on)")
# After ",’": a reporting clause, subject first ("she said", "the minister added")
# or verb first ("said Jane").
_REPORTING_CLAUSE = re.compile(
    rf"[ \t]+(?:(?:he|she|they|I|we|you|it|(?:the|a|an|his|her|their|my|our)\s+\w+"
    rf"|[A-Z][\w’'-]*(?:\s+[A-Z][\w’'-]*)*)\s+{_REPORTING}|{_REPORTING}\s)\b")
_REPORTING_END = re.compile(rf"\b{_REPORTING}$")
_ABBREVIATION = re.compile(r"(?:\b[A-Za-z]\.)+[A-Za-z]$|\b(?:etc|vs|al|Inc|Ltd|Co|Jr|Sr)$")
_MARKUP = "*_"


def _settled(view: str, open_: int, p: int, close: int) -> bool:
    """True when the mark plainly belongs to the quotation, so nothing is asked."""
    inner = view[open_ + 1:p]
    if view[p] == ".":
        # An ellipsis: the stop belongs to it.
        if inner.endswith((".", "…")):
            return True
        # An abbreviation point ('the U.S.'): moving it would strand the abbreviation.
        if _ABBREVIATION.search(inner):
            return True
        # A quoted sentence that ends the sentence around it: Hart's keeps the stop inside.
        rest = view[close + 1:].lstrip(_MARKUP + ")]")
        ends = not rest or (rest[0].isspace() and not rest.lstrip()[:1].islower())
        starts_sentence = inner.lstrip(_MARKUP)[:1].isupper()
        if ends and starts_sentence and _introduced_as_speech(view, open_):
            return True
        return False
    # A comma before a reporting clause ("‘I’m leaving,’ she said") stands in for
    # the quoted sentence's full stop and stays inside.
    return bool(_REPORTING_CLAUSE.match(view, close + 1))


def _introduced_as_speech(view: str, open_: int) -> bool:
    """The quotation opens its sentence, or follows a comma, a colon or a reporting verb."""
    para = view.rfind("\n", 0, open_) + 1
    head = view[para:open_].rstrip(" \t" + _MARKUP)
    brk = list(_SENTENCE_BREAK.finditer(head + " "))
    head = head[brk[-1].end():] if brk else head
    return not head.strip() or head.endswith((",", ":")) or bool(_REPORTING_END.search(head))


# Under an inside guide (Chicago, AP, APA, GPO) the comma or full stop goes inside
# the closing quote every time. When that move is offered rather than made, each
# one is a question too: move it inside, or KEEP.

INSIDE_EXPLAIN = (
    "{t} puts a comma or {stop} inside the closing quotation mark, whether or not it belongs to "
    "the quoted words (he called it “rubbish,” then left).")
INSIDE_RULE = (
    "The other option moves the mark inside. Choose that for ordinary prose, whatever the quotation "
    "is. KEEP when the quoted text is code, a command, a file name, a key or any literal string the "
    "reader must type exactly, where a mark inside would change it.")


def _open_quote(view: str, close: int) -> int:
    """The opening quote that pairs with the closing quote at close, within its paragraph, or -1."""
    para = view.rfind("\n\n", 0, close) + 1
    opener = _OPENER[view[close]]
    open_ = view.rfind(opener, para, close)
    while open_ >= 0 and opener == "‘" and view[open_ + 1].isdigit():
        open_ = view.rfind(opener, para, open_)          # ‘90s is an apostrophe
    return open_


def _logical_swaps(text: str, view: str) -> list[tuple[int, int]]:
    """(opening quote, mark) for each comma or full stop inside a closing quote that is asked about."""
    protected = protected_spans(text)
    out = []
    for m in _PUNCT_CLOSE.finditer(view):
        p, close = m.start(), m.start() + 1
        if any(s <= p < e or s <= close < e for s, e in protected):
            continue
        open_ = _open_quote(view, close)
        if open_ >= 0 and not _settled(view, open_, p, close):
            out.append((open_, p))
    return out


def _inside_swaps(view: str, moved: str) -> list[tuple[int, int]]:
    """(opening quote, closing quote) for each move into a closing quote that normalize would make.
    moved is the view with those moves made; a move swaps two characters, so they differ there."""
    out = []
    for i, (a, b) in enumerate(zip(view, moved)):
        if a != b and a in _OPENER:
            open_ = _open_quote(view, i)
            if open_ >= 0:
                out.append((open_, i))
    return out


def quote_items(text: str, guide: StyleGuide, target: str, next_id: int = 1,
                variety: bool = True, ask_inside: bool = False) -> tuple[list[Item], dict[int, Edit]]:
    """Adjudication items for where a comma or full stop sits at a closing quote, and
    the edit each decision applies. A logical guide asks about each one inside a
    closing quote. An inside guide asks about each one just after a closing quote,
    only when ask_inside is set; otherwise normalize moves it."""
    from .conventions import curled_quotes
    view = curled_quotes(text, target, variety)
    if len(view) != len(text):          # the view must keep every offset
        return [], {}
    t = style_name(guide, "quote_punctuation")
    if guide.quote_punctuation == "logical":
        swaps, rule, explain = _logical_swaps(text, view), LOGICAL_RULE, LOGICAL_EXPLAIN.format(t=t)
    elif guide.quote_punctuation == "inside" and ask_inside:
        moved = curled_quotes(text, target, variety, move_punct=True)
        stop = "full stop" if guide.variety == "uk" else "period"
        swaps = _inside_swaps(view, moved)
        rule, explain = INSIDE_RULE, INSIDE_EXPLAIN.format(t=t, stop=stop)
    else:
        return [], {}
    items, edits = [], {}
    # Each swap trades the two characters at p and p + 1: the mark and the closing quote.
    for open_, p in swaps:
        word = view[open_:p + 2]
        line, col = _line_col(text, p)
        sline, scol = _line_col(text, open_)
        items.append(Item(next_id, word, (word[:-2] + word[-1] + word[-2], "KEEP"), rule,
                          sentence_context(view, open_, p + 2), sline, scol,
                          scol + len(word) - 1, source="style", explain=explain))
        edits[next_id] = Edit(line, col, col + 1, text[p:p + 2], text[p + 1] + text[p], "style")
        next_id += 1
    return items, edits
