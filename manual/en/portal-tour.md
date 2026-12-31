# From two search results to your next task

[User guide](README.md) · [Create the practice documents](knowledge-portal.md) · [한국어](../ko/portal-tour.md)

Create the two practice documents, then search for `retries` in the portal. If you used the Korean practice documents, search for `재시도`. Switching the display language leaves both search terms and source text in their original language. Open each passage to compare the proposal with the decision.

![Compare a proposal for five retries with a decision to allow three, then copy the passages with sources and review before sending.](../assets/gallery/guide-portal-en.png)

| Question | Source | What to check |
| --- | --- | --- |
| `How many retries were originally proposed?` | `Plan.md` line 2 | The team proposed up to five retries, pending a review of customer wait times. |
| `How many retries did we decide on?` | `Decision.md` lines 3–4 | The team reduced the limit to three to shorten customer waits. |

In the results for `retries`, choose `Select passage` beside the proposal and the decision. In `Review text to copy`, turn on `Include adjacent sentences` to add the reason on line 4 of `Decision.md`. Leave it off to keep just the selected sentences. Check the filenames, line numbers and text, then choose `Copy with sources`. Paste the text into chat and review it before sending.

> Explain why we went from five retries to three. What else should we check to know whether that change shipped?

Check that the pasted text includes the limit on line 3 of `Decision.md` and the reason on line 4. Look for later changes to see whether the decision still holds. To check implementation, compare the [linked accepted Work](knowledge-portal.md#portal-accepted) with the current code and tests.
