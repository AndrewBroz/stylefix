# Logical punctuation at closing quotes — design

## Problem

Oxford (New Hart's Rules) and the Guardian use logical punctuation: a comma
or full stop goes inside the closing quotation mark only if it belongs to
the quoted material. Text written in US style puts it inside every time.
stylefix used to leave the UK direction alone, because whether a comma
belongs to the quote cannot be known mechanically. The model can judge it
from the sentence, as it does for serial commas and numerals.

## Scope

- Guides whose `quote_punctuation` is `"logical"`: `oxford` and `guardian`.
  The field replaces the boolean `punctuation_inside_quotes`; `"inside"` is
  the US move (unchanged, mechanical) and `None` leaves placement alone
  (`none`).
- Each comma or full stop immediately before a closing quote (`”` or `’`,
  at any nesting level) in prose. Code, links and other protected spans are
  skipped.
- The tier is part of `punctuation`: `skip={"punctuation"}` turns it off.

## Detection

Detection runs on a view of the original text in which quotes are curled
and nested as the punctuation pass would leave them
(`conventions.curled_quotes`). That pass changes one character for one
character, so a position in the view is the same position in the raw text.
A `’` after `.` or `,` and not followed by a letter or digit is a closing
quote, not an apostrophe. The opening quote is the nearest earlier `“` (for
`”`) or `‘` (for `’`) in the same paragraph; without one, nothing is asked.

## Clear cases, settled without the model

Each is kept as written, with no item:

1. **Ellipsis.** `...’`: the stop is part of an ellipsis inside the quote.
2. **Abbreviation.** `‘the U.S.’`, `‘etc.’`: the point belongs to the
   abbreviation; moving it would strand the abbreviation without one.
3. **A quoted sentence ends the sentence.** A full stop, the outer sentence
   ends at the closing quote, the quotation starts with a capital, and it
   is introduced as speech or writing (at the start of the sentence, after
   a comma or colon, or after a reporting verb). Hart's keeps the stop
   inside here.
4. **Speech before a reporting clause.** `‘I’m leaving,’ she said`: the
   comma stands for the quoted sentence's own full stop and stays inside.

Everything else (single words, scare quotes, titles, fragments worked into
the sentence, quotations that end mid-sentence) is a question.

## The item

One concrete edit versus KEEP, like serial commas and numerals. The word is
the quotation from its opening quote through the punctuation and closing
quote, in the curled view; the candidate swaps the last two characters. The
rule text states the guide's logical-punctuation rule with examples of
both readings. The decision is applied as a two-character edit at the raw
position (`,"` becomes `",`), so markup is never touched; the punctuation
pass then curls the quote as usual.

Without a model (`--llm none`, no endpoint, and no `replay_cache`) each hit
is listed for review as `<Guide>.QuotePunctuation`.

## Evaluation

`scripts/eval_adjudicator.py` gains gold cases built through the real
detector: punctuation that belongs to the quote, punctuation that belongs
to the outer sentence, single words and scare quotes, and quoted full
sentences. Their accuracy is reported on its own line.

## Version

A new behaviour for two guides: 0.9.0. prosefix pins `stylefix>=0.8.1,<0.9`
and needs its pin raised to take it.
