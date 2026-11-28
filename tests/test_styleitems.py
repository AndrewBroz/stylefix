from stylefix.styleguides import get
from stylefix.styleitems import candidate, number_words


def test_number_words():
    assert [number_words(n) for n in (1, 10, 15, 20, 21, 99, 100)] == \
        ["one", "ten", "fifteen", "twenty", "twenty-one", "ninety-nine", "one hundred"]


def test_serial_comma_candidates():
    rep, rule, _ = candidate("Chicago.SerialComma", "attacks, intentional and unintentional", get("chicago"))
    assert rep == "attacks, intentional, and unintentional" and "KEEP only if" in rule
    rep, rule, _ = candidate("AP.SerialComma", "red, white, and blue", get("ap"))
    assert rep == "red, white and blue"
    rep, *_ = candidate("Guardian.SerialComma",
                       "stronger cybersecurity defences, more trustworthy and reliable consumer products, "
                       "financial stability, and more predictable AI deployments", get("guardian"))
    assert rep.endswith("financial stability and more predictable AI deployments")
    rep, *_ = candidate("Guardian.SerialComma", "1) cybersecurity, 2) model containment, or 3) monitoring", get("guardian"))
    assert rep == "1) cybersecurity, 2) model containment or 3) monitoring"
    rep, *_ = candidate("Chicago.SerialComma", "harm business, financial stability and US leadership", get("chicago"))
    assert rep == "harm business, financial stability, and US leadership"
    assert candidate("Chicago.SerialComma", "odd text", get("chicago")) is None


def test_number_candidates():
    rep, rule, _ = candidate("Chicago.Numbers", " 10 ", get("chicago"))
    assert rep == " ten " and "percentages" in rule
    assert candidate("GPO.Numbers", " 10 ", get("gpo")) is None      # numerals from 10
    assert candidate("GPO.Numbers", " 4 ", get("gpo"))[0] == " four "


def test_find_series_handles_markup_entities_numbers():
    from adjudicate import apply_edits
    from stylefix.styleitems import find_series
    text = ("Labs must monitor, detect, and correct&#32;**unsanctioned AI actions**. "
            "Undermined by **inadequate 1) cybersecurity, 2) model containment, or 3) monitoring** of harm. "
            "Defences, more trustworthy and reliable products, financial stability, and more predictable deployments. "
            "Reviewed the budget, and the timeline.\n")
    found = find_series(text, get("guardian"))
    cands = [f.candidate for f in found]
    assert any("monitor, detect and correct&#32;**unsanctioned" in c for c in cands)
    assert any("2) model containment or 3) monitoring" in c for c in cands)
    assert any("financial stability and more predictable" in c for c in cands)
    new, skipped = apply_edits(text, [f.edit for f in found])
    assert not skipped
    assert "monitor, detect and correct&#32;**unsanctioned AI actions**." in new
    assert "**inadequate 1) cybersecurity, 2) model containment or 3) monitoring**" in new
    assert "Reviewed the budget, and the timeline" in new          # two items: not a series
    # the reverse direction
    found = find_series(new, get("chicago"))
    new2, skipped = apply_edits(new, [f.edit for f in found])
    assert not skipped and "monitor, detect, and correct&#32;**unsanctioned" in new2
    assert "2) model containment, or 3) monitoring**" in new2


def test_guardian_oxford_comma_follows_the_guide():
    """The three verdicts from the memo, scored against the Guardian entry."""
    g = get("guardian")
    # compound item adjacent to the final 'and': kept, mechanically
    assert candidate("Guardian.SerialComma",
                     "for defection on model development and release safety, including potential "
                     "tariffs and sanctions, and gating chip access on compliance", g) is None
    # an 'and' inside the LAST item: straightforward list, comma offered for removal
    rep, rule, _ = candidate("Guardian.SerialComma",
                          "leak financial data, jeopardize stock market stability, and damage the US AI "
                          "advantage and reputation", g)
    assert rep.endswith("stability and damage the US AI advantage and reputation")
    # an 'and' in the FIRST item: straightforward list
    rep, rule, _ = candidate("Guardian.SerialComma",
                          "more trustworthy and reliable consumer products, financial stability, and "
                          "more predictable AI deployments", g)
    assert rep.endswith("financial stability and more predictable AI deployments")
    assert "Martin Amis" in rule and "toast and marmalade" in rule
    # the guide's own examples
    assert candidate("Guardian.SerialComma", "cereal, kippers, bacon, eggs, toast and marmalade, and tea", g) is None
    rep, *_ = candidate("Guardian.SerialComma", "ham, eggs, and chips", g)
    assert rep == "ham, eggs and chips"


def test_series_items_skip_mechanically_settled_cases():
    from stylefix.styleitems import series_items
    text = "He ate cereal, kippers, toast and marmalade, and tea. Then ham, eggs, and chips.\n"
    items, edits = series_items(text, get("guardian"))
    assert [i.word for i in items] == ["Then ham, eggs, and chips"]


def test_two_series_in_one_sentence():
    from adjudicate import apply_edits
    from stylefix.styleitems import find_series
    text = ("Procedures that create alerts, halting, and correction mechanisms during frontier AI "
            "training, testing, and deployment. Red, white, and blue; salt, pepper, and oil.\n")
    found = find_series(text, get("guardian"))
    assert len(found) == 4
    new, skipped = apply_edits(text, [f.edit for f in found])
    assert not skipped
    assert new == ("Procedures that create alerts, halting and correction mechanisms during frontier AI "
                   "training, testing and deployment. Red, white and blue; salt, pepper and oil.\n")
    back = find_series(new, get("chicago"))
    assert len(back) == 4
    new2, skipped = apply_edits(new, [f.edit for f in back])
    assert not skipped and new2 == text


def test_require_rule_states_the_grammar():
    rep, rule, _ = candidate("Chicago.SerialComma", "create alerts, halting and correction mechanisms", get("chicago"))
    assert rep == "create alerts, halting, and correction mechanisms"
    assert "two-item series has no comma" in rule
    assert "attacks, intentional and unintentional" in rule


def test_paired_question_words_are_not_a_series():
    from stylefix.styleitems import find_series
    text = ("It will include which organizations to involve, how and under what conditions reporting "
            "is shared, and at which parts levers will be deployed. Decide when and where to meet, who "
            "and why. Ham, eggs and chips.\n")
    found = find_series(text, get("chicago"))
    assert [f.candidate[-20:] for f in found] == ["ham, eggs, and chips".title()[-20:]] or \
        [f.text for f in found] == ["Ham, eggs and chips"]



def test_items_joined_by_their_own_conjunctions_are_not_a_series():
    # "walk, or dance": the comma already stands before a conjunction, and the list repeats
    # "or" between items. Neither guide has a serial comma to add or take away.
    from stylefix.styleitems import find_series
    text = ("When people speak or walk, or dance or sing or play an instrument, they move. "
            "Tea, or coffee, or juice and cake. Ham, eggs and chips.\n")
    assert [f.text for f in find_series(text, get("chicago"))] == ["Ham, eggs and chips"]
    assert find_series(text.replace("eggs and", "eggs, and"), get("guardian"))[-1].text == "Ham, eggs, and chips"
    assert len(find_series(text, get("guardian"))) == 0

# --- logical punctuation at closing quotes ------------------------------------

def _quotes(text, guide="oxford", target="uk"):
    from stylefix.styleitems import quote_items
    return quote_items(text, get(guide), target)


def test_quote_items_only_for_logical_guides():
    text = 'He called it "rubbish," and left.\n'
    for guide in ("chicago", "ap", "none"):
        assert _quotes(text, guide) == ([], {})
    items, edits = _quotes(text, "guardian")
    assert len(items) == 1


def test_quote_item_is_one_swap_versus_keep_at_the_raw_position():
    from adjudicate import apply_edits
    text = 'He called it "**rubbish**," and left.\n'
    [it], edits = _quotes(text)
    assert it.word == "‘**rubbish**,’" and it.options == ("‘**rubbish**’,", "KEEP")
    assert it.source == "style" and "only if it belongs to the quoted words" in it.explain
    assert "[[‘**rubbish**,’]]" in it.context
    new, skipped = apply_edits(text, [edits[it.id]])
    assert not skipped and new == 'He called it "**rubbish**", and left.\n'


def test_quote_inside_emphasis_is_asked():
    from adjudicate import apply_edits
    text = 'He called it **"rubbish,"** and left.\n'
    [it], edits = _quotes(text)
    assert it.word == "‘rubbish,’" and it.options == ("‘rubbish’,", "KEEP")
    new, skipped = apply_edits(text, [edits[it.id]])
    assert not skipped and new == 'He called it **"rubbish",** and left.\n'


def test_full_stop_and_single_quotes_and_nesting():
    text = "She said they were 'so-called \"experts.\"' Nobody agreed.\n"
    items, _ = _quotes(text)
    words = [i.word for i in items]
    assert "“experts.”" in words


def test_clear_cases_ask_nothing():
    for text in [
        "He said, 'I am leaving.'\n",                       # quoted sentence ends the sentence
        "'I am leaving.' Then he left.\n",
        "She wrote: 'The vote is final.'\n",
        "'I am leaving,' she said.\n",                      # speech before a reporting clause
        "'Come here,' said Jane.\n",
        "He trailed off: 'and then...'\n",                  # ellipsis
        "They moved to 'the U.S.'\n",                       # abbreviation
        "Bring pens, paper, 'etc.'\n",
        "Use `\"a,\"` in code.\n",                          # protected span
        "The U.S.'s position.\n",                           # apostrophe, not a quote
    ]:
        assert _quotes(text)[0] == [], text


def test_ambiguous_cases_are_asked():
    for text in [
        "He called it 'rubbish.'\n",                        # a word: not introduced as speech
        "The so-called 'experts,' who were wrong, left.\n",
        "He said 'I am leaving.' but stayed.\n" ,           # outer sentence goes on
        "We sang 'Hey Jude,' then went home.\n",
    ]:
        assert len(_quotes(text)[0]) == 1, text


def test_quote_items_with_a_us_target_use_double_primary():
    [it], _ = _quotes("He called it 'rubbish,' and left.\n", target="us")
    assert it.word == "“rubbish,”"


# --- an inside guide's moves, asked -------------------------------------------

def test_inside_moves_are_items_only_when_asked():
    from adjudicate import apply_edits
    from stylefix.styleitems import quote_items
    text = 'He called it "rubbish", and said "go".\n'
    assert quote_items(text, get("chicago"), "us") == ([], {})
    items, edits = quote_items(text, get("chicago"), "us", ask_inside=True)
    assert [(i.word, i.options) for i in items] == [("“rubbish”,", ("“rubbish,”", "KEEP")),
                                                   ("“go”.", ("“go.”", "KEEP"))]
    assert items[0].source == "style" and "inside the closing quotation mark" in items[0].explain
    new, skipped = apply_edits(text, [edits[i.id] for i in items])
    assert not skipped and new == 'He called it "rubbish," and said "go."\n'


def test_inside_items_match_what_normalize_would_move():
    from stylefix.conventions import normalize
    from stylefix.styleitems import quote_items
    text = "The Joneses' house, 'one', and \"two!\", then `\"x\",` done.\n"
    moved = normalize(text, "us", "chicago")[1].punctuation_moved
    items, _ = quote_items(text, get("chicago"), "us", ask_inside=True)
    assert len(items) == moved == 1


def test_normalize_leaves_inside_moves_when_asked():
    from stylefix.conventions import normalize
    text = 'He said "hi", then left.\n'
    assert normalize(text, "us", "chicago")[0] == "He said “hi,” then left.\n"
    assert normalize(text, "us", "chicago", ask_inside=True)[0] == "He said “hi”, then left.\n"
    assert normalize(text, "us", get("chicago"))[0] == "He said “hi,” then left.\n"   # a guide object
