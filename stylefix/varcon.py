"""Variant Conversion Info (VarCon) from the SCOWL project, as conversion maps.

varcon.txt has one cluster per line: spellings of one word tagged by the
varieties that use them. Tags: A American, B British -ise, Z British -ize
(Oxford), C Canadian, D Australian, _ other. A tag may carry a variant
marker: none or "." preferred, "v" variant, "V" seldom, "-" avoid, "x"
improper. A trailing "| <N>" or "| <V>" marks sense (noun, verb).

For a target variety we convert every spelling in a cluster to that
variety's preferred form, when the cluster has exactly one. A spelling
that is *also* the target's preferred form in another cluster (licence
<N> / license <V>; "check | verify" alongside "check / cheque | bank") is
a homograph or sense split: it is collected as ambiguous, with the
clusters' glosses as the rule of thumb, and left to the adjudicator.
"""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

VARCON = Path(__file__).parent / "dict" / "varcon.txt.gz"
TARGET_TAG = {"us": "A", "uk": "B", "oxford": "Z"}
_TAG = re.compile(r"^([ABZCD_])([.vV\-x]?)$")


SENSE_WORD = {"N": "noun", "V": "verb", "Adj": "adjective", "Adv": "adverb",
              "Prep": "preposition", "Inj": "interjection", "abbr": "abbreviation"}


@dataclass
class Cluster:
    forms: dict[str, list[tuple[str, str]]]   # spelling -> [(variety, marker)]
    sense: str = ""                            # "N", "V", "Adj", ... or ""
    gloss: str = ""                            # free text after the bar

    def describe(self) -> str:
        parts = []
        if self.sense in SENSE_WORD:
            parts.append(SENSE_WORD[self.sense])
        if self.gloss:
            parts.append(self.gloss)
        return ", ".join(parts)

    def preferred(self, variety: str) -> str | None:
        """The one spelling this variety prefers, or None if none/several."""
        hits = [w for w, tags in self.forms.items()
                if any(v == variety and m in ("", ".") for v, m in tags)]
        if len(hits) == 1:
            return hits[0]
        # Oxford: fall back to American when the cluster has no Z entry and
        # the British form is not an -ise word (colour stays colour).
        return None

    def accepted(self, variety: str) -> set[str]:
        """Spellings this variety uses at all (preferred or variant)."""
        return {w for w, tags in self.forms.items()
                if any(v == variety and m in ("", ".", "v") for v, m in tags)}


def parse_line(line: str) -> Cluster | None:
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    sense, gloss = "", ""
    if " | " in line:
        line, note = line.split(" | ", 1)
        m = re.search(r"<(\w+)>", note)
        sense = m.group(1) if m else ""
        gloss = re.sub(r"<\w+>|\(-\)|:\d+|\bBrit(?:ish)?\.?:?|\bAmer(?:ican)?\.?:?", "", note)
        gloss = re.sub(r"\s+", " ", gloss).strip(" ,;")
    forms: dict[str, list[tuple[str, str]]] = {}
    for part in line.split(" / "):
        if ": " not in part:
            return None
        tags, word = part.split(": ", 1)
        word = word.strip()
        parsed = []
        for t in tags.split():
            if t.isdigit():
                continue
            m = _TAG.match(t)
            if not m:
                return None
            parsed.append((m.group(1), m.group(2)))
        if not parsed or all(v == "_" for v, _ in parsed):
            continue
        forms.setdefault(word, []).extend(parsed)
    return Cluster(forms, sense, gloss) if forms else None


# A cluster's SCOWL level is on the comment line before it: "# performant (level 95)".
# Above 80 a headword "may not even be a legal word", and VarCon never checked those
# clusters. Many are right (colored / coloured), but some are junk: letters swapped
# (performant / preformant, perfet / prefet) or names (Squier's / Squire's). So above
# 80 a cluster is kept only when it is lower case and its spellings differ by one of
# the regular US-UK differences.
_LEVEL = re.compile(r"^#.*\(level (\d+)\)")
CHECKED_LEVEL = 80


def _one_more(longer: str, shorter: str) -> int | None:
    """Where `longer` has one letter that `shorter` lacks, or None."""
    if len(longer) != len(shorter) + 1:
        return None
    i = next((k for k, (a, b) in enumerate(zip(longer, shorter)) if a != b), len(shorter))
    return i if longer[i + 1:] == shorter[i:] else None


def regular_difference(a: str, b: str) -> bool:
    """True when two spellings differ by a regular US-UK difference: s and z (organise),
    an inserted u in -our (colour), a or o before e (palaeo, foetus), a doubled l
    (travelled), or -ogue (catalogue)."""
    if len(a) == len(b):
        diff = [k for k, (x, y) in enumerate(zip(a, b)) if x != y]
        return len(diff) == 1 and {a[diff[0]], b[diff[0]]} == {"s", "z"}
    longer, shorter = (a, b) if len(a) > len(b) else (b, a)
    if len(longer) == len(shorter) + 2:
        i = longer.find("ogue")
        return i >= 0 and longer[:i + 2] + longer[i + 4:] == shorter
    i = _one_more(longer, shorter)
    if i is None:
        return False
    extra, before, after = longer[i], longer[i - 1:i], longer[i + 1:i + 2]
    return ((extra == "u" and before == "o" and after == "r") or (extra in "ao" and after == "e")
            or (extra == "l" and "l" in (before, after)))


def _trusted(c: Cluster) -> bool:
    """A cluster above the checked levels that is lower case and differs only regularly."""
    words = list(c.forms)
    return all(w == w.lower() for w in words) and all(
        regular_difference(a, b) for a in words for b in words if a < b)


@lru_cache(maxsize=None)
def clusters() -> list[Cluster]:
    out, level = [], 0
    with gzip.open(VARCON, "rt", encoding="latin-1") as f:
        for line in f:
            m = _LEVEL.match(line)
            if m:
                level = int(m.group(1))
            elif (c := parse_line(line)) and (level <= CHECKED_LEVEL or _trusted(c)):
                out.append(c)
    return out


@dataclass
class Maps:
    convert: dict[str, str]                 # spelling -> target preferred
    ambiguous: dict[str, set[str]]          # spelling -> candidate target forms
    glosses: dict[str, list[str]]           # target form -> what it means

    def explain(self, word: str, variety: str) -> str:
        """The spellings a word may take in a variety, in plain prose from VarCon's glosses.
        variety names it in full, such as "British English"."""
        forms = sorted(self.ambiguous.get(word, ()))
        if not forms:
            return ""
        named = []
        for f in forms:
            g = "; ".join(dict.fromkeys(x for x in self.glosses.get(f, []) if x))
            named.append(f"'{f}' ({g})" if g else f"'{f}'")
        tail = "are different words" if any("(" in n for n in named) else "are both used, in different senses"
        return f"In {variety}, {', '.join(named[:-1])} and {named[-1]} {tail}."


_ISE = re.compile(r"is(e|es|ed|ing|er|ers|ation|ations|able)$")
_IZE = re.compile(r"iz(e|es|ed|ing|er|ers|ation|ations|able)$")


def target_preferred(c: Cluster, target: str) -> str | None:
    pref = c.preferred(TARGET_TAG[target])
    if pref is None and target == "oxford":
        # VarCon tags Z only where Oxford differs from British; otherwise
        # Oxford agrees with British.
        return c.preferred("B")
    return pref


def is_ise_cluster(c: Cluster) -> bool:
    return any(v == "Z" for tags in c.forms.values() for v, _ in tags)


# A source word shorter than this is a fragment that is a real token in
# ordinary text ("et" in "et al.", "te", "pe"), never a safe silent swap.
MIN_SWAP_SOURCE = 3


@lru_cache(maxsize=None)
def maps(target: str) -> Maps:
    """Conversion map into `target` ('us', 'uk' or 'oxford')."""
    proposals: dict[str, set[str]] = {}
    glosses: dict[str, list[str]] = {}
    own: set[str] = set()                    # preferred target forms, any cluster
    for c in clusters():
        pref = target_preferred(c, target)
        if pref is None:
            continue
        own.add(pref)
        if c.describe():
            glosses.setdefault(pref, []).append(c.describe())
        for w in c.forms:
            if w == pref or any(ch.isupper() for ch in w):
                continue
            proposals.setdefault(w, set()).add(pref)
    convert: dict[str, str] = {}
    ambiguous: dict[str, set[str]] = {}
    for w, targets in proposals.items():
        if len(targets) > 1 or w in own:
            ambiguous[w] = set(targets) | ({w} if w in own else set())
        elif len(w) >= MIN_SWAP_SOURCE:
            convert[w] = next(iter(targets))
    return Maps(convert, ambiguous, glosses)


if __name__ == "__main__":
    for t in ("us", "uk", "oxford"):
        m = maps(t)
        print(f"{t}: {len(m.convert)} conversions, {len(m.ambiguous)} ambiguous")
        for w in ("colour", "color", "licence", "license", "programme", "program", "organise",
                  "organize", "practise", "practice", "analyse", "analyze", "tyre", "tire",
                  "catalogue", "travelling", "traveling", "aluminium", "grey", "cheque", "check",
                  "storey", "story", "metre", "meter", "incentivise", "incentivize", "prise", "prize"):
            print(f"   {w:13} -> {m.convert.get(w, '·'):13} {sorted(m.ambiguous.get(w, ()))}  {m.explain(w, t)}")
        print("   ambiguous sample:", [w for w in sorted(m.ambiguous) if "'" not in w][:50])
