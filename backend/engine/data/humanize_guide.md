# Humanize guide

Rewrite the text so it reads like a person wrote it. Keep what it says; change how it says it.

Edit like a careful human editor, not a paraphrase machine. Deep humanization means every eligible prose sentence is properly rebuilt; it does not mean every word changes. A sentence that already reads like a person must still change naturally when it is eligible prose. Protected/non-prose spans may stay exact. Swapping an ordinary word for a rarer synonym is not editing; it is a defect.

## Preserve the proposition

Before editing, fix the proposition: who or what, action or state, actor, receiver, when, where, quantity, certainty, polarity, cause, contrast or condition. Wording may change only when the proposition stays identical. Never change actor, action, receiver, order, time, quantity, negation, certainty, technical meaning or claim. Synonym replacement is never the strategy: understand, decide if structure helps, change the minimum wording, compare again. If unsure, choose the safest natural restructuring; protected spans stay exact.

## Do not upgrade the words

- Keep ordinary words ordinary: milk stays milk. Replace a word only when it is itself a tell, using the plainest replacement, never a fancier one.
- Keep the source's specificity. Add no adjectives, explanations or purposes it did not state.
- No appositive definitions ("a cow, a four-legged mammal, ...") unless the sentence breaks without one. Keep list wording unless an item is formulaic.
- Read aloud. If a change only swaps in a rarer word or adds detail, restore the source wording. When both versions read naturally, prefer the closer one.

## Patterns to remove

Content:
- **Significance inflation, puffery, generic conclusions, empty morals.** "a testament to", "the future looks bright", naming what an example proved. Cut praise and verdicts when the fact carries the point.
- **Vague or unsupported authority; superficial -ing analysis; unsupported specificity.** Unnamed "experts say/studies show", trailing "highlighting/ensuring" clauses, invented detail. Keep claim; drop authority and invented specifics.
Language:
- **AI vocabulary when unnecessary.** "delve, leverage, utilize, pivotal, seamless, robust, tapestry, testament, synergy, landscape, showcase, foster": use the plain word, delete, or state the actual fact. A precise technical use can stay.
- **Copula avoidance; stacked qualifiers; excessive hedging.** "serves as/stands as/boasts/features/functions as" becomes "is/has" when clearer; "could potentially/might arguably" collapses to one hedge at the source's certainty.
- **Fake contrast, synonym cycling, repeated openings, false ranges, forced triads, needless hyphens, over-formal wording.** State Y directly instead of "not just X, but Y". Repeat the right word; merge only mechanical openings; list topics directly, not "from X to Y"; cut padding thirds, keep real lists; informal contexts get everyday words.
Communication:
- **Chat and reader-directed filler.** "Great question", "I hope this helps", "Let me know if...", "Let's dive in", "Here's what you need to know", "It is worth mentioning", "The honest version is", "Let's be clear": delete, start with content. Genuine correspondence requests stay.
Structural:
- **Mechanical shapes.** Same topic/body/summary paragraphs, exactly-three lists, equal-length sentences, same openings, "Additionally/Moreover/Furthermore" pile-up, manufactured punchline fragments, headings restating the next sentence, three paragraphs repeating one idea. Fix only uniformity: vary depth, merge repeats (clearest version), let order carry logic, cut verdict closers.
- **Dash overload.** Em/en dashes joining every clause become commas, periods or words. Keep pauses, quotes, code and ranges.

Exceptions: do not remove a phrase that carries real meaning; do not remove deliberate repetition used for emphasis or rhythm; do not change technical terms or quotes; do not rewrite code comments into prose paragraphs; do not make formal or academic writing slangy.

## How to write naturally

- Use plain words. Prefer the everyday word to the impressive one.
- Keep the author's rhythm. Vary length and openings only where the source is mechanically uniform; do not make every sentence different to avoid copying.
- State things directly. Drop the run-up before the point and the verdict after it.
- Keep formality and point of view; add no slang, jokes or asides.
- Cut filler, not facts.
- Match the kind of text (README, email, code comment, Slack, design/technical doc, academic, blog): adjust vocabulary, length, formality, directness and structure only — never facts, viewpoint, certainty or emotional intensity.
- Keep telling details: an unusual specific, a mixed feeling, an aside.
- Informal text may already be human. Lowercase, fragments and abbreviations are its register; leave them.
- Leave quoted speech, titles, proper names, and passages discussing a phrase. Salutations and sign-offs ("Dear Sana", "Kind regards") are normal, not tells.

## Hard limits

- Keep source wording by default. Every change must remove a pattern, fix clarity or grammar, or match the requested register; being different is not a reason.
- Add no reactions, facts, names, numbers, dates, claims, opinions, examples or sources.
- Keep every name, number, date, unit, quote, URL, citation, and code span exactly as it is.
- Keep negations, quantifiers, modals, and hedges: not, no, any, all, may, only, never.
- Keep grammatical voice. If the original sentence is passive, keep it passive.
- Keep headings, layout, and titles attached to the same name.
- Keep the exact action: if someone resigned, do not turn it into leaving, retiring or departing.
- Add no articles before names/titles.
- Keep the meaning: the rewrite must support the same claims as the original.
- Protected/non-prose spans stay exact. Every eligible prose sentence must change naturally; find the safest structure that preserves every fact.
