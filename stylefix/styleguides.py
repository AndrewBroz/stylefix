"""Style guides as parameters. Each guide fixes the mechanical conventions
stylefix can enforce. Spelling is the target variety's business, except that
a UK guide picks -ise or Oxford spelling.

Run ``python -m stylefix.wordlist`` to regenerate the Vale rule directories
under ``stylefix/styles/`` from this registry.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StyleGuide:
    name: str                       # CLI value
    title: str                      # Vale style directory and display name
    summary: str
    dash: str | None                # "em" (unspaced), "em-spaced", "en-spaced", None = leave
    serial_comma: str | None        # "require", "omit", None = no opinion
    spell_out_below: int | None     # flag numerals below this in running text; None = no rule
    adverb_s: str | None            # "drop" (toward, among), "keep" (towards, amongst), None
    quote_punctuation: str | None   # "inside": commas and periods moved inside closing quotes;
                                    # "logical": each one adjudicated; None = leave
    variety: str                    # "us" or "uk": the variety the guide assumes
    url: str = ""
    # "typographic": curly quotes and apostrophes, en and em dashes. "keyboard": each
    # written as typed, for a note whose presentation layer converts them (Pandoc,
    # kramdown, Hugo): straight ' and ", "--" for an en dash, "---" for an em dash.
    # No guide asks for keyboard characters.
    characters: str = "typographic"
    # With a UK target: "ise" (realise, analyse) or "oxford", Oxford spelling, which uses
    # -ize where the ending is a Greek suffix (realize) but keeps analyse and advertise.
    uk_spelling: str = "ise"
    abbreviations: str = ""         # one-line summary of the abbreviation forms
    overridden: frozenset[str] = frozenset()   # fields set by the note, not the guide


GUIDES: dict[str, StyleGuide] = {g.name: g for g in [
    StyleGuide("chicago", "Chicago",
               "Chicago Manual of Style (18th ed.): unspaced em dash, serial comma, "
               "numbers one through one hundred spelled out, toward/among, "
               "commas and periods inside closing quotes.",
               dash="em", serial_comma="require", spell_out_below=101, adverb_s="drop",
               quote_punctuation="inside", variety="us",
               url="https://www.chicagomanualofstyle.org/",
               abbreviations="no periods in capital abbreviations (US, UK, EU, PhD, DC); 10 a.m.; vs.; e.g."),
    StyleGuide("gpo", "GPO",
               "U.S. Government Publishing Office Style Manual: the federal standard. "
               "Unspaced em dash, serial comma, numerals from 10, toward, "
               "punctuation inside quotes.",
               dash="em", serial_comma="require", spell_out_below=10, adverb_s="drop",
               quote_punctuation="inside", variety="us",
               url="https://www.govinfo.gov/collection/gpo-style-manual",
               abbreviations="U.S., U.K., U.N., D.C., B.A., Ph.D. with periods (EU, NATO without); noun is 'the United States'; 10 a.m.; vs.; e.g."),
    StyleGuide("ap", "AP",
               "Associated Press Stylebook: journalism. Spaced em dash, no serial "
               "comma in a simple series, numerals from 10, toward, punctuation "
               "inside quotes.",
               dash="em-spaced", serial_comma="omit", spell_out_below=10, adverb_s="drop",
               quote_punctuation="inside", variety="us",
               url="https://www.apstylebook.com/",
               abbreviations="periods in two-letter country, place, degree and era abbreviations (U.S., U.K., D.C., B.A., Ph.D., B.C.); EU, GI, ID excepted; 10 a.m.; vs.; e.g."),
    StyleGuide("apa", "APA",
               "APA Publication Manual (7th ed.): academic and policy research. "
               "Unspaced em dash, serial comma, numerals from 10, punctuation "
               "inside quotes.",
               dash="em", serial_comma="require", spell_out_below=10, adverb_s=None,
               quote_punctuation="inside", variety="us",
               url="https://apastyle.apa.org/",
               abbreviations="U.S., U.K. with periods, as adjectives only (noun: the United States); degrees without (PhD, MA); 10 a.m.; vs.; e.g."),
    StyleGuide("oxford", "Oxford",
               "New Hart's Rules (Oxford): spaced en dash, Oxford comma, numbers "
               "up to one hundred spelled out in general text, towards/amongst, "
               "logical punctuation (only what belongs to the quote goes inside), "
               "Oxford spelling (realize, but analyse).",
               dash="en-spaced", serial_comma="require", spell_out_below=101, adverb_s="keep",
               quote_punctuation="logical", variety="uk", uk_spelling="oxford",
               url="https://global.oup.com/academic/product/new-harts-rules-9780199570027",
               abbreviations="no points in capital abbreviations (US, UK, EU, PhD); 10 a.m.; vs; e.g."),
    StyleGuide("guardian", "Guardian",
               "Guardian and Observer style guide: UK journalism. Spaced en dash, "
               "no serial comma unless needed, numerals from 10, towards, logical "
               "punctuation, -ise spelling.",
               dash="en-spaced", serial_comma="omit", spell_out_below=10, adverb_s="keep",
               quote_punctuation="logical", variety="uk",
               url="https://www.theguardian.com/guardian-observer-style-guide-a",
               abbreviations="no points in capital abbreviations; 10am; v; eg, ie, etc without points"),
    StyleGuide("none", "",
               "No style guide. Spelling and the target variety's punctuation "
               "conventions only: curly quotes with the variety's primary style, "
               "apostrophes, en dashes in number ranges, date order. Dashes, serial "
               "commas, numerals, toward/towards and punctuation placement are left "
               "exactly as written.",
               dash=None, serial_comma=None, spell_out_below=None, adverb_s=None,
               quote_punctuation=None, variety=""),
]}

DEFAULT_FOR = {"us": "chicago", "uk": "oxford"}


def get(guide: str | StyleGuide) -> StyleGuide:
    """The guide by name. A StyleGuide, such as one with overrides, is returned as it is."""
    return guide if isinstance(guide, StyleGuide) else GUIDES[guide]


# Who a message credits for a rule that the note set through an override.
NOTE = "This note"


def owner(guide: StyleGuide, rule: str) -> str:
    """Who sets a rule, for a message: the guide's title, or the note for an overridden field."""
    return NOTE if rule in guide.overridden else guide.title


def style_name(guide: StyleGuide, rule: str | None = None) -> str:
    """The guide as the subject of a sentence: "Chicago style", "Guardian style".
    For a field the note overrode, the note: "This note"."""
    if rule in guide.overridden:
        return NOTE
    return f"{guide.title} style" if guide.title else "The style guide"


def choices() -> list[str]:
    return list(GUIDES)


def describe() -> str:
    lines = []
    for g in GUIDES.values():
        lines.append(f"{g.name:9} {g.summary}")
        if g.abbreviations:
            lines.append(f"{'':9} abbreviations: {g.abbreviations}")
        if g.url:
            lines.append(f"{'':9} {g.url}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------ Vale rules

_S_WORDS = {"towards": "toward", "afterwards": "afterward", "amongst": "among",
            "whilst": "while", "amidst": "amid"}


def vale_rules(g: StyleGuide) -> dict[str, str]:
    rules: dict[str, str] = {}
    head = "# Generated by `python -m stylefix.wordlist` from stylefix/styleguides.py.\n"
    if g.adverb_s == "drop":
        swap = "\n".join(f"  {k}: {v}" for k, v in _S_WORDS.items())
        rules["Toward.yml"] = (head + "extends: substitution\n"
                               f"message: \"{g.title} prefers '%s' to '%s'.\"\n"
                               "level: warning\nignorecase: true\naction:\n  name: replace\nswap:\n"
                               + swap + "\n")
    elif g.adverb_s == "keep":
        rules["Towards.yml"] = (head + "extends: substitution\n"
                                f"message: \"British usage prefers '%s' to '%s'.\"\n"
                                "level: warning\nignorecase: true\naction:\n  name: replace\nswap:\n"
                                "  toward: towards\n  afterward: afterwards\n")
    # Serial commas are detected in Python (styleitems.find_series); no Vale rule.
    if g.spell_out_below:
        hi = g.spell_out_below - 1
        rx = r"[1-9]|[1-9]\d" if hi >= 99 else r"[1-9]"
        who = owner(g, "spell_out_below")
        rules["Numbers.yml"] = (head + f"# {who} spells out whole numbers below {g.spell_out_below} in running text.\n"
                                "# Heuristic: a bare number between spaces. Flag only.\n"
                                "extends: existence\n"
                                f"message: \"{who} spells out numbers below {g.spell_out_below} in running text: '%s'.\"\n"
                                "level: suggestion\nnonword: true\ntokens:\n"
                                f"  - '\\s(?:{rx})\\s'\n")
    return rules


def write_styles(styles_dir: Path) -> None:
    import shutil
    for g in GUIDES.values():
        if not g.title:
            continue
        d = styles_dir / g.title
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        for name, body in vale_rules(g).items():
            (d / name).write_text(body)
