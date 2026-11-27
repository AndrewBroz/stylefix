"""Every question kind carries explain: plain prose for the person answering."""

import pytest

from stylefix import abbreviations, candidates, styleitems
from stylefix.api import partition
from stylefix.styleguides import get
from stylefix.vale_runner import Alert


def _alert(text, word, check, replacement=""):
    col = text.index(word) + 1
    return Alert(1, col, col + len(word) - 1, check, word, "", "suggestion",
                 "replace" if replacement else "", [replacement] if replacement else [])


def _partition(text, alert, target="uk", guide="oxford", oxford=False):
    _, items, _ = partition(text + "\n", [alert], target, guide, oxford, adjudicate_style=True)
    assert len(items) == 1, items
    return items[0]


def every_kind():
    """(name, item) for one realistic input of each question kind."""
    out = []
    t = "You need a license to drive."
    out.append(("sense-split uk", _partition(t, _alert(t, "license", "ToUK.Ambiguous"))))
    t = "Format the hard disc first."
    out.append(("sense-split us", _partition(t, _alert(t, "disc", "ToUS.Ambiguous"), "us", "chicago")))
    t = "The hawk built an aery on the cliff."
    out.append(("sense-split varcon", _partition(t, _alert(t, "aery", "ToUK.Ambiguous"))))
    t = "We studied Color theory."
    out.append(("capitalized uk", _partition(t, _alert(t, "Color", "ToUK.Variants", "colour"))))
    t = "We studied Colour theory."
    out.append(("capitalized us",
                _partition(t, _alert(t, "Colour", "ToUS.Variants", "color"), "us", "chicago")))
    t = 'The report said "the color was poor" today.'
    out.append(("quoted uk", _partition(t, _alert(t, "color", "ToUK.Variants", "colour"))))
    t = "They glarkize the data."
    out.append(("pattern uk", _partition(t, _alert(t, "glarkize", "ToUK.PatIze"))))
    t = "They glarkise the data."
    out.append(("pattern us", _partition(t, _alert(t, "glarkise", "ToUS.PatIse"), "us", "chicago")))
    t = "We tried 3 options."
    out.append(("numerals", _partition(t, _alert(t, " 3 ", "Chicago.Numbers"), "us", "chicago")))
    for guide, text in (("chicago", "We bought ham, eggs and chips.\n"),
                        ("guardian", "We bought ham, eggs, and chips.\n"),
                        ("ap", "We bought ham, eggs, and chips.\n")):
        items, _ = styleitems.series_items(text, get(guide))
        out.append((f"serial comma {guide}", items[0]))
    items, _ = styleitems.quote_items('He called it "rubbish," then left.\n', get("oxford"), "uk")
    out.append(("logical punctuation", items[0]))
    _, items, _ = abbreviations.plan("We live in the U.S. The policy is new.\n", "chicago")
    out.append(("abbreviation drop", items[0]))
    _, items, _ = abbreviations.plan("Exports from the US rose.\n", "gpo", "enforce")
    out.append(("abbreviation noun", items[0]))
    return out


@pytest.mark.parametrize("name,item", every_kind(), ids=lambda x: x if isinstance(x, str) else "")
def test_every_kind_has_plain_explain(name, item):
    assert item.explain.strip(), name
    for banned in ("KEEP", "[[", "choose", "Choose", "option", "marked text"):
        assert banned not in item.explain, (name, banned, item.explain)
    # The explain is written once: the model's rule does not repeat it.
    assert item.explain not in item.rule


def test_sense_split_explains_name_the_variety():
    uk = candidates.lookup("uk", "license")
    assert uk.explain == ("In British English, 'licence' is the noun (a driving licence) and "
                          "'license' is the verb (to license software).")
    assert candidates.lookup("us", "disc").explain.startswith("In American English, ")
    assert candidates.lookup("uk", "aery").explain.startswith("In British English, ")
    assert candidates.lookup("uk", "colour") is None


def test_every_table_entry_has_an_explain():
    for target, table in candidates.TABLES.items():
        for word, cand in table.items():
            assert cand.explain.startswith(("In British English, ", "In American English, ")), word
            assert "KEEP" not in cand.explain


def test_variety_spelling_question_is_one_text():
    explain, rule = candidates.spelling_question("uk", False, "Colour", "capitalized")
    assert explain == ("In British English this is spelt 'Colour'. It is capitalised mid-sentence "
                       "here, so it may be a name or a title, which keeps its own spelling.")
    explain, _ = candidates.spelling_question("us", False, "color", "quoted")
    assert explain.startswith("In American English this is spelled 'color'. ")
    it = dict(every_kind())["capitalized uk"]
    assert (it.explain, it.rule) == candidates.spelling_question("uk", False, "Colour", "capitalized")


def test_style_explains_name_the_style():
    kinds = dict(every_kind())
    assert kinds["numerals"].explain.startswith("Chicago style ")
    assert kinds["serial comma chicago"].explain.startswith("Chicago style ")
    assert kinds["serial comma guardian"].explain.startswith("Guardian style ")
    assert kinds["logical punctuation"].explain.startswith("Oxford style ")
    assert kinds["abbreviation drop"].explain.startswith("Chicago style ")
    assert kinds["abbreviation noun"].explain.startswith("GPO style ")


def test_eval_items_carry_the_api_text():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).parent.parent / "scripts" / "eval_adjudicator.py"
    spec = importlib.util.spec_from_file_location("eval_adjudicator", path)
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    items = ev.build_items() + ev.build_quote_items()
    assert all(it.explain and "KEEP" not in it.explain for it in items)
    labour = next(it for it in items if it.word == "Labour")
    assert (labour.explain, labour.rule) == candidates.spelling_question("us", False, "Labor", "capitalized")
