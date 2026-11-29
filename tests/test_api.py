import json
from pathlib import Path

import pytest

from adjudicate import Cache, apply_changes
from adjudicate.llm import Endpoint
from stylefix import api

SAMPLE = (Path(__file__).parent.parent / "examples" / "sample.md").read_text()


def test_fix_does_no_file_io_on_callers_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = api.fix(SAMPLE, api.Options(target="us"), None, Cache(None))
    assert list(tmp_path.iterdir()) == []
    assert r.text != SAMPLE


def test_changes_reproduce_the_output():
    r = api.fix(SAMPLE, api.Options(target="us"), None, Cache(None))
    assert apply_changes(SAMPLE, r.changes) == r.text
    assert {c.decided_by for c in r.changes} <= {"rule", "model", "cache"}


def test_unasked_counts_items_without_a_model():
    r = api.fix("The license was granted.\n", api.Options(target="uk"), None, Cache(None))
    assert r.unasked == 1
    assert any(i.kind == "undecided" for i in r.review)


def test_tier_of():
    assert api.tier_of("ToUK.Ambiguous") == "ambiguous"
    assert api.tier_of("Chicago.Numbers") == "numbers"
    assert api.tier_of("ToUS.Variants") == "variety"
    assert api.tier_of("Oxford.Towards") == "guide"


def test_cli_still_writes_the_same_file(tmp_path):
    from stylefix.cli import load_accept_lists, main
    src = tmp_path / "doc.md"
    src.write_text(SAMPLE)
    out = tmp_path / "out.md"
    assert main([str(src), "--target", "us", "-o", str(out), "--llm", "none", "--no-cache"]) == 0
    accept = load_accept_lists(None, False)                 # what the CLI uses
    assert out.read_text() == api.fix(SAMPLE, api.Options(target="us", accept=accept),
                                      None, Cache(None)).text


def test_no_model_fallbacks_are_labelled_rule():
    r = api.fix(SAMPLE, api.Options(target="us"), None, Cache(None))
    assert not any(c.decided_by == "model" for c in r.changes)
    centre = [c for c in r.changes if c.before.lower() == "centre"]
    assert centre and all(c.decided_by == "rule" for c in centre)


def test_without_vale_the_python_tiers_still_run(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(api.ValeNotFound):
        api.fix(SAMPLE, api.Options(target="us"), None, Cache(None))
    r = api.fix('He said "hi" -- then left.\n', api.Options(target="us", require_vale=False),
                None, Cache(None))
    assert r.skipped and r.skipped[0].why == "Vale not found"
    assert "—" in r.text                                # punctuation still normalised


def test_skip_punctuation_leaves_quotes():
    r = api.fix('He said "hi".\n', api.Options(target="us", skip=frozenset({"punctuation"})),
                None, Cache(None))
    assert '"hi"' in r.text



@pytest.mark.parametrize("target", ["us", "uk"])
def test_without_variety_conventions_quote_style_and_dates_stay(target):
    # a text whose variety is unclear keeps its quotes and date order as written
    text = "She called it \u2018the best weekend\u2019, then \u201cthe worst\u201d, on 5 December 2026 and December 6, 2026.\n"
    opts = api.Options(target=target, require_vale=False, variety_conventions=False,
                       skip=frozenset(api.VALE_TIERS))
    assert api.fix(text, opts, None, Cache(None)).text == text
    straight = api.fix('He said "hi".\n', opts, None, Cache(None)).text
    assert straight == "He said \u201chi\u201d.\n"                   # still curled, in its own form

def test_skip_all_vale_tiers_does_not_need_vale(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    r = api.fix("Text.\n", api.Options(target="us", skip=api.VALE_TIERS), None, Cache(None))
    assert r.skipped == []


def test_replay_cache_answers_from_cache(tmp_path):
    from adjudicate import Decision, Item
    text = "The license was granted.\n"
    first = api.fix(text, api.Options(target="uk", replay_cache=True), None, Cache(None))
    [it] = [d.item for d in first.decisions]
    cache = Cache(tmp_path / "c.json")
    cache.put(Cache.key("uk", it), Decision(it, "licence", 0.95, "noun"))
    r = api.fix(text, api.Options(target="uk", replay_cache=True), None, cache)
    assert "licence" in r.text
    [c] = [c for c in r.changes if c.after == "licence"]
    assert c.decided_by == "cache"


def test_replay_cache_gates_style_items():
    from adjudicate import Decision
    text = "We bought apples, pears and plums.\n"
    opts = dict(target="us", style="chicago")
    off = api.fix(text, api.Options(**opts), None, Cache(None))
    assert off.text == text and off.decisions == []
    assert any(i.kind == "alert" and "SerialComma" in i.check for i in off.review)

    on = api.fix(text, api.Options(**opts, replay_cache=True), None, Cache(None))
    assert on.text == text and on.unasked == 0
    assert any(i.kind == "undecided" for i in on.review)

    [it] = [d.item for d in on.decisions]
    cache = Cache(None)
    cache.put(Cache.key("us", it), Decision(it, it.options[0], 0.95, "serial comma"))
    r = api.fix(text, api.Options(**opts, replay_cache=True), None, cache)
    assert "pears, and plums" in r.text
    [c] = [c for c in r.changes if "," in c.after and c.after != c.before]
    assert c.decided_by == "cache"


SERIES = "We bought apples, pears and plums.\n"
CHICAGO = dict(target="us", style="chicago", skip=api.VALE_TIERS)


def _undecided(r):
    return [i for i in r.review if i.kind == "undecided"]


def test_undecided_items_are_questions():
    r = api.fix(SERIES, api.Options(**CHICAGO, replay_cache=True), None, Cache(None))
    [d] = r.decisions
    [q] = _undecided(r)
    assert SERIES[q.start:q.end] == d.item.word
    assert q.options == ("We bought apples, pears, and plums",)
    assert q.suggestion is None and q.confidence is None
    assert q.key == Cache.key("us", d.item)
    assert q.check == "style" and q.pass_ == "stylefix"


class FakeEndpoint(Endpoint):
    """Answers every batch with the given decisions."""

    def __init__(self, decisions):
        super().__init__(url="http://x/v1", model="fake", name="fake")
        self.decisions = decisions

    def chat(self, system, user, timeout=120.0, json_mode=True):
        return json.dumps({"decisions": self.decisions})


def test_low_confidence_pick_is_suggestion():
    ep = FakeEndpoint([{"id": 1, "choice": "We bought apples, pears, and plums",
                        "confidence": 0.3, "reason": "a list"}])
    r = api.fix(SERIES, api.Options(**CHICAGO), ep, Cache(None))
    assert r.text == SERIES
    [q] = _undecided(r)
    assert q.suggestion == "We bought apples, pears, and plums" and q.confidence == 0.3
    assert q.reason == "a list"
    assert "low confidence (0.30)" in q.message


def test_offsets_are_code_points():
    text = "😀 é. We bought apples, pears and plums.\n"
    r = api.fix(text, api.Options(**CHICAGO, replay_cache=True), None, Cache(None))
    [q] = _undecided(r)
    assert text[q.start:q.end] == "We bought apples, pears and plums"


def test_user_answer_applied_on_replay():
    opts = api.Options(**CHICAGO, replay_cache=True)
    [q] = _undecided(api.fix(SERIES, opts, None, Cache(None)))
    cache = Cache(None)
    cache.put_user(q.key, "We bought apples and plums")
    r = api.fix(SERIES, opts, None, cache)
    assert r.text == "We bought apples and plums.\n"
    assert _undecided(r) == []
    assert [c.decided_by for c in r.changes] == ["cache"]

    cache.put_user(q.key, "KEEP")
    r = api.fix(SERIES, opts, None, cache)
    assert r.text == SERIES and _undecided(r) == []


def test_user_answer_to_quote_item_replaces_its_span():
    # The item's word is curled; the body still has straight quotes.
    text = 'He called it "rubbish," and left.\n'
    opts = api.Options(target="uk", skip=api.VALE_TIERS, replay_cache=True)
    [q] = _undecided(api.fix(text, opts, None, Cache(None)))
    cache = Cache(None)
    cache.put_user(q.key, "rubbish,")
    assert api.fix(text, opts, None, cache).text == "He called it rubbish, and left.\n"


def test_user_answer_to_plain_item_replaces_its_word():
    text = "The license was granted.\n"
    opts = api.Options(target="uk", replay_cache=True)
    [q] = _undecided(api.fix(text, opts, None, Cache(None)))
    cache = Cache(None)
    cache.put_user(q.key, "permit")
    r = api.fix(text, opts, None, cache)
    assert r.text == "The permit was granted.\n" and _undecided(r) == []
    assert [(c.before, c.after, c.decided_by) for c in r.changes] == [("license", "permit", "cache")]


def test_same_edit_twice_keeps_each_decisions_label():
    text = "The license was granted. The license expired.\n"
    ep = FakeEndpoint([{"id": 1, "choice": "licence", "confidence": 0.9, "reason": "first"},
                       {"id": 2, "choice": "licence", "confidence": 0.8, "reason": "second"}])
    r = api.fix(text, api.Options(target="uk"), ep, Cache(None))
    assert [(c.reason, c.confidence) for c in r.changes] == [("first", 0.9), ("second", 0.8)]


def test_replay_cache_gates_capitalised_fallback():
    on_text = lambda rc: api.fix(SAMPLE, api.Options(target="us", replay_cache=rc),
                                 None, Cache(None))
    off, on = on_text(False), on_text(True)
    assert "Center" in off.text
    assert any(c.before == "Centre" and c.decided_by == "rule" for c in off.changes)
    assert "Centre" in on.text and not any(c.before == "Centre" for c in on.changes)


def test_nothing_inside_obsidian_constructs_is_touched():
    text = ("See [[Programme Notes|the programme note]] and ![[colour-wheel.png]] about the colour.\n"
            "Tagged #policy/colour and %%a private colour remark%% with ^colour-1\n")
    r = api.fix(text, api.Options(target="us", require_vale=True), None, Cache(None))
    for piece in ("[[Programme Notes|the programme note]]", "![[colour-wheel.png]]", "#policy/colour",
                  "%%a private colour remark%%", "^colour-1"):
        assert piece in r.text, piece
    assert "about the color." in r.text
    assert not any("colour" in (i.message or "") and i.line == 2 for i in r.review)


def test_second_run_still_sees_quotes_after_curled_apostrophes():
    text = "As the Defence Ministry's report put it, \"the colour scheme was unauthorised\".\n"
    opts = api.Options(target="us", style="chicago")
    once = api.fix(text, opts, None, Cache(None)).text
    assert "Ministry’s" in once and "colour scheme was unauthorised" in once
    assert api.fix(once, opts, None, Cache(None)).text == once


def test_front_matter_after_a_byte_order_mark_is_left_alone():
    head = "\ufeff---\ntitle: \"Colour programme\" -- draft\ntags: [colour]\n---\n"
    r = api.fix(head + "\nThe colour programme -- ok.\n", api.Options(target="us", style="chicago"),
                None, Cache(None))
    assert r.text == head + "\nThe color program—ok.\n"


@pytest.mark.parametrize("text", ["It arrived on 3 September.\n", "Due September 3 at noon.\n",
                                  "Filed 3 Sept and 4 Oct.\n", "On 3/9/2026 we met.\n",
                                  "Since 2026-10-12.\n", "The 9th of May.\n"])
def test_numerals_in_dates_are_not_flagged(text):
    r = api.fix(text, api.Options(target="uk", style="oxford"), None, Cache(None))
    assert not [a for a in r.review_alerts if a.check.endswith("Numbers")]
    assert not [i for i in r.review if i.check.endswith("Numbers")]


def test_numerals_elsewhere_still_flagged():
    r = api.fix("We hired 3 people.\n", api.Options(target="uk", style="oxford"), None, Cache(None))
    assert [a for a in r.review_alerts if a.check.endswith("Numbers")]


@pytest.mark.parametrize("text", ["These 3 may be wrong.\n", "Only 3 may attend.\n", "I will march 4 miles.\n"])
def test_lower_case_may_and_march_are_not_months(text):
    r = api.fix(text, api.Options(target="uk", style="oxford"), None, Cache(None))
    assert [a for a in r.review_alerts if a.check.endswith("Numbers")]


@pytest.mark.parametrize("text", ["It was on 3 May.\n", "Due May 3 at noon.\n"])
def test_capitalised_may_is_a_month(text):
    r = api.fix(text, api.Options(target="uk", style="oxford"), None, Cache(None))
    assert not [a for a in r.review_alerts if a.check.endswith("Numbers")]


SHORT_SOURCES = ("ax", "ce", "ec", "eq", "et", "fe", "pe", "te")


def test_et_al_survives_a_uk_target_through_fix():
    text = "Smith et al. found the behaviour per se was rare.\n"
    r = api.fix(text, api.Options(target="uk"), None, Cache(None))
    assert "et al." in r.text and "aet" not in r.text


def test_et_al_survives_a_uk_target_through_the_cli(tmp_path):
    from stylefix.cli import main
    src = tmp_path / "doc.md"
    src.write_text("Smith et al. found the behaviour per se was rare.\n")
    out = tmp_path / "out.md"
    assert main([str(src), "--target", "uk", "-o", str(out), "--llm", "none", "--no-cache"]) == 0
    assert out.read_text() == src.read_text()


@pytest.mark.parametrize("word", SHORT_SOURCES)
@pytest.mark.parametrize("target", ["uk", "us"])
def test_short_fragments_are_left_alone(word, target):
    text = f"The label {word} stays as written here.\n"
    r = api.fix(text, api.Options(target=target), None, Cache(None))
    assert r.text == text


def test_a_normal_swap_still_converts():
    r = api.fix("The color was bright.\n", api.Options(target="uk"), None, Cache(None))
    assert "colour" in r.text


def test_logical_punctuation_goes_to_review_without_a_model():
    text = 'He called it "rubbish," and left.\n'
    r = api.fix(text, api.Options(target="uk", require_vale=False, skip=api.VALE_TIERS),
                None, Cache(None))
    assert r.text == "He called it ‘rubbish,’ and left.\n"
    assert any(i.kind == "alert" and i.check == "Oxford.QuotePunctuation" for i in r.review)


def test_logical_punctuation_decision_moves_the_comma():
    from adjudicate import Decision
    text = 'He called it "rubbish," and left. She said, "I agree."\n'
    opts = api.Options(target="uk", require_vale=False, skip=api.VALE_TIERS, replay_cache=True)
    first = api.fix(text, opts, None, Cache(None))
    [it] = [d.item for d in first.decisions]           # the full sentence asks nothing
    cache = Cache(None)
    cache.put(Cache.key("uk", it), Decision(it, it.options[0], 0.95, "a quoted word"))
    r = api.fix(text, opts, None, cache)
    assert r.text == "He called it ‘rubbish’, and left. She said, ‘I agree.’\n"
    assert apply_changes(text, r.changes) == r.text
    assert any(c.decided_by == "cache" and c.check == "style" for c in r.changes)


def test_skip_punctuation_skips_logical_punctuation():
    text = 'He called it "rubbish," and left.\n'
    r = api.fix(text, api.Options(target="uk", require_vale=False,
                                  skip=api.VALE_TIERS | {"punctuation"}), None, Cache(None))
    assert r.text == text and not r.review


def test_us_direction_still_moves_punctuation_inside():
    r = api.fix("He called it 'rubbish', and left.\n",
                api.Options(target="us", require_vale=False, skip=api.VALE_TIERS), None, Cache(None))
    assert r.text == "He called it “rubbish,” and left.\n"


# --- offer and guide overrides ------------------------------------------------

import dataclasses  # noqa: E402

from stylefix import styleguides, styleitems  # noqa: E402


def test_offered_serial_comma_is_a_question_with_the_models_pick(tmp_path):
    # a cached confident pick, as a plain run would have made it
    text = "Red, white and blue.\n"
    [it], _ = styleitems.series_items(text, styleguides.get("chicago"))
    cache = Cache(tmp_path / "c.json")
    cache.data[Cache.key("us", it)] = {"word": it.word, "choice": it.options[0], "confidence": 1.0,
                                       "reason": "series", "context": it.context}   # stylefix's scope is the target
    r = api.fix(text, api.Options(target="us", require_vale=False, replay_cache=True,
                                  offer=frozenset({"serial-comma"})), None, cache)
    assert r.text == text
    [q] = [i for i in r.review if i.options]
    assert q.suggestion == "Red, white, and blue"


def test_inside_guide_moves_are_questions_when_punctuation_is_offered():
    r = api.fix('He said "hi", then left.\n', api.Options(target="us", require_vale=False,
                replay_cache=True, offer=frozenset({"punctuation"})), None, Cache(None))
    assert "“hi”," in r.text                                   # not moved inside
    assert any(i.options == ("“hi,”",) for i in r.review)


def test_guide_overrides_switch_the_serial_comma_rule():
    o = api.Options(target="uk", style="guardian", require_vale=False, replay_cache=True,
                    guide_overrides={"serial_comma": "require"})
    r = api.fix("Ham, eggs and chips.\n", o, None, Cache(None))
    assert any(i.options == ("Ham, eggs, and chips",) for i in r.review)


def test_an_unknown_guide_override_is_an_error():
    with pytest.raises(ValueError):
        api.fix("Text.\n", api.Options(target="us", require_vale=False, skip=api.VALE_TIERS,
                                       guide_overrides={"dash": "em"}), None, Cache(None))


@pytest.mark.parametrize("key, value, allowed", [
    ("serial_comma", "always", '"require" or "omit"'),
    ("quote_punctuation", None, '"inside" or "logical"'),
    ("uk_spelling", "ize", '"ise" or "oxford"'),
    ("spell_out_below", 0, "a positive whole number or None"),
    ("spell_out_below", "10", "a positive whole number or None"),
    ("spell_out_below", True, "a positive whole number or None"),
])
def test_a_guide_override_with_a_bad_value_is_an_error(key, value, allowed):
    with pytest.raises(ValueError, match=f"{key} is .*; it takes {allowed}"):
        api.fix("Text.\n", api.Options(target="us", require_vale=False, skip=api.VALE_TIERS,
                                       guide_overrides={key: value}), None, Cache(None))


def test_good_guide_override_values_are_accepted():
    for overrides in ({"serial_comma": "omit"}, {"quote_punctuation": "logical"}, {"uk_spelling": "ise"},
                      {"spell_out_below": 10}, {"spell_out_below": None}):
        api.fix("Text.\n", api.Options(target="us", require_vale=False, skip=api.VALE_TIERS,
                                       guide_overrides=overrides), None, Cache(None))


def test_an_offered_confident_keep_is_left_alone(tmp_path):
    # a cached confident KEEP: offer has no change to ask about
    text = "Red, white and blue.\n"
    [it], _ = styleitems.series_items(text, styleguides.get("chicago"))
    cache = Cache(tmp_path / "c.json")
    cache.data[Cache.key("us", it)] = {"word": it.word, "choice": "KEEP", "confidence": 0.97,
                                       "reason": "a title", "context": it.context}
    r = api.fix(text, api.Options(target="us", require_vale=False, replay_cache=True,
                                  offer=frozenset({"serial-comma"})), None, cache)
    assert r.text == text and not r.changes
    assert not [i for i in r.review if i.options]


def test_offered_logical_punctuation_keeps_the_mark_and_suggests_the_pick():
    from adjudicate import Decision
    text = 'He called it "rubbish," and left.\n'
    opts = api.Options(target="uk", require_vale=False, skip=api.VALE_TIERS, replay_cache=True,
                       offer=frozenset({"punctuation"}))
    [it] = [d.item for d in api.fix(text, opts, None, Cache(None)).decisions]
    cache = Cache(None)
    cache.put(Cache.key("uk", it), Decision(it, it.options[0], 0.95, "a quoted word"))
    r = api.fix(text, opts, None, cache)
    assert r.text == "He called it ‘rubbish,’ and left.\n"
    [q] = [i for i in r.review if i.options]
    assert q.suggestion == "‘rubbish’,"


def test_a_users_answer_still_applies_when_offered():
    text = "Red, white and blue.\n"
    opts = api.Options(target="us", require_vale=False, skip=api.VALE_TIERS, replay_cache=True,
                       offer=frozenset({"serial-comma"}))
    [it] = [d.item for d in api.fix(text, opts, None, Cache(None)).decisions]
    cache = Cache(None)
    cache.put_user(Cache.key("us", it), it.options[0], it.word, it.context)
    assert api.fix(text, opts, None, cache).text == "Red, white, and blue.\n"


def test_an_accepted_inside_move_puts_the_comma_inside():
    text = 'He said "hi", then left.\n'
    opts = api.Options(target="us", require_vale=False, skip=api.VALE_TIERS, replay_cache=True,
                       offer=frozenset({"punctuation"}))
    [it] = [d.item for d in api.fix(text, opts, None, Cache(None)).decisions]
    cache = Cache(None)
    cache.put_user(Cache.key("us", it), it.options[0], it.word, it.context)
    r = api.fix(text, opts, None, cache)
    assert r.text == "He said “hi,” then left.\n"
    assert apply_changes(text, r.changes) == r.text


def test_inside_moves_offered_without_a_model_are_review_alerts():
    r = api.fix('He said "hi", then left.\n', api.Options(target="us", require_vale=False,
                skip=api.VALE_TIERS, offer=frozenset({"punctuation"})), None, Cache(None))
    assert r.text == "He said “hi”, then left.\n"
    [a] = [i for i in r.review if i.check == "Chicago.QuotePunctuation"]
    assert "inside" in a.message


def test_offered_numbers_are_questions(monkeypatch):
    from adjudicate import Decision
    from stylefix.vale_runner import Alert
    text = "We saw 3 birds.\n"
    alert = Alert(1, 7, 9, "Chicago.Numbers", " 3 ", "", "suggestion", "", [])
    monkeypatch.setattr(api, "run_vale_text", lambda *a, **k: [alert])
    opts = api.Options(target="us", replay_cache=True, offer=frozenset({"numbers"}))
    [it] = [d.item for d in api.fix(text, opts, None, Cache(None)).decisions]
    cache = Cache(None)
    cache.put(Cache.key("us", it), Decision(it, it.options[0], 1.0, "a count"))
    r = api.fix(text, opts, None, cache)
    assert r.text == text
    [q] = [i for i in r.review if i.options]
    assert q.suggestion == " three "


def test_vale_runs_with_the_effective_guide(monkeypatch):
    seen = []
    monkeypatch.setattr(api, "run_vale_text", lambda text, target, guide, *a: seen.append(guide) or [])
    api.fix("Text.\n", api.Options(target="us", guide_overrides={"spell_out_below": 10}),
            None, Cache(None))
    assert seen == [dataclasses.replace(styleguides.get("chicago"), spell_out_below=10,
                                        overridden=frozenset({"spell_out_below"}))]


def test_build_config_writes_rules_for_an_overridden_guide(tmp_path):
    from stylefix.vale_runner import build_config
    g = dataclasses.replace(styleguides.get("none"), spell_out_below=10)
    ini = build_config(tmp_path, "us", g, False).read_text()
    assert "BasedOnStyles = ToUS, Style" in ini
    numbers = (tmp_path / "styles" / "Style" / "Numbers.yml").read_text()
    assert "below 10" in numbers
    assert (tmp_path / "styles" / "ToUS").is_symlink()


def test_build_config_uses_the_packaged_rules_for_an_unchanged_guide(tmp_path):
    from stylefix.vale_runner import STYLES_DIR, build_config
    ini = build_config(tmp_path, "us", styleguides.get("chicago"), False).read_text()
    assert f"StylesPath = {STYLES_DIR}" in ini and "BasedOnStyles = ToUS, Chicago" in ini


def test_an_overridden_serial_comma_is_the_notes_rule_not_the_guides():
    o = api.Options(target="uk", style="guardian", require_vale=False, skip=api.VALE_TIERS,
                    replay_cache=True, guide_overrides={"serial_comma": "require"})
    [d] = api.fix("Ham, eggs and chips.\n", o, None, Cache(None)).decisions
    assert d.item.explain.startswith("This note puts a comma before the last")
    assert "Guardian" not in d.item.explain + d.item.rule
    plain = dataclasses.replace(o, guide_overrides={}, style="oxford")
    [d] = api.fix("Ham, eggs and chips.\n", plain, None, Cache(None)).decisions
    assert d.item.explain.startswith("Oxford style puts a comma")         # unchanged


def test_an_overridden_none_guide_names_the_note():
    g = dataclasses.replace(styleguides.get("none"), spell_out_below=10,
                            overridden=frozenset({"spell_out_below"}))
    numbers = styleguides.vale_rules(g)["Numbers.yml"]
    assert 'message: "This note spells out numbers below 10' in numbers
    [it] = api.partition("We saw 3 birds.\n",
                         [api.Alert(1, 7, 9, "Style.Numbers", " 3 ", "", "suggestion", "", [])],
                         "us", g, adjudicate_style=True)[1]
    assert it.explain.startswith("This note spells out whole numbers from one to nine")
    o = api.Options(target="us", style="none", require_vale=False, skip=api.VALE_TIERS,
                    guide_overrides={"serial_comma": "require"})
    [a] = [i for i in api.fix("Ham, eggs and chips.\n", o, None, Cache(None)).review
           if i.check.endswith("SerialComma")]
    assert a.message.startswith("This note: check the comma")


# --- references: straight marks, emphasised titles, names after abbreviations -----

def test_keyboard_quote_marks_are_kept_and_curly_ones_straightened():
    text = 'He said "it works" and it’s “fine”. Don\'t.\n'
    opts = api.Options(target="us", require_vale=False, skip=api.VALE_TIERS,
                       guide_overrides={"characters": "keyboard"})
    r = api.fix(text, opts, None, Cache(None))
    assert r.text == 'He said "it works" and it\'s "fine." Don\'t.\n'
    assert apply_changes(text, r.changes) == r.text


def test_keyboard_marks_follow_the_varietys_primary_quotes():
    opts = api.Options(target="uk", require_vale=False, skip=api.VALE_TIERS,
                       guide_overrides={"characters": "keyboard"})
    r = api.fix('He said "it works".\n', opts, None, Cache(None))
    assert r.text == "He said 'it works'.\n"


def test_an_unknown_characters_value_is_refused():
    with pytest.raises(ValueError, match="characters"):
        api.fix("x\n", api.Options(target="us", guide_overrides={"characters": "smart"}),
                None, Cache(None))


@pytest.mark.parametrize("text, word", [
    ("Parzen, *Ann. Math. Stat.* 33, 1962.\n", "Math"),        # emphasised title
    ("See *the color purple* again.\n", "color"),                # emphasised, lower case
    ("Parzen, Ann. Math. Stat. 33, 1962.\n", "Math"),          # after an abbreviation
])
def test_a_variety_spelling_in_a_title_is_asked_not_applied(text, word):
    r = api.fix(text, api.Options(target="uk", replay_cache=True), None, Cache(None))
    assert r.text == text
    assert [d.item.word for d in r.decisions] == [word]
    assert "name or a title" in r.decisions[0].item.rule


def test_a_table_edit_is_labelled_with_its_check():
    r = api.fix("I agree. Math is fun.\n", api.Options(target="uk"), None, Cache(None))
    assert [(c.before, c.after, c.check) for c in r.changes] == [("Math", "Maths", "ToUK.Variants2")]


def test_a_kept_word_is_not_listed_again_as_a_variant_spelling():
    from adjudicate import Decision
    text = "The Center for AI Safety met.\n"
    opts = api.Options(target="uk", replay_cache=True)
    [it] = [d.item for d in api.fix(text, opts, None, Cache(None)).decisions]
    cache = Cache(None)
    cache.put(Cache.key("uk", it), Decision(it, "KEEP", 0.95, "a name"))
    r = api.fix(text, opts, None, cache)
    assert r.text == text and not any("Center" in i.message for i in r.review)


@pytest.mark.parametrize("target, text, want", [
    ("us", "It works - mostly, pages 5-6. It’s—fine.\n", "It works---mostly, pages 5--6. It's---fine.\n"),
    ("uk", "It works -- mostly, pages 5–6.\n", "It works -- mostly, pages 5--6.\n"),
])
def test_keyboard_characters_write_dashes_as_typed(target, text, want):
    opts = api.Options(target=target, require_vale=False, skip=api.VALE_TIERS,
                       guide_overrides={"characters": "keyboard"})
    r = api.fix(text, opts, None, Cache(None))
    assert r.text == want
    assert apply_changes(text, r.changes) == r.text
    again = api.fix(r.text, opts, None, Cache(None))
    assert again.text == r.text and again.changes == []
