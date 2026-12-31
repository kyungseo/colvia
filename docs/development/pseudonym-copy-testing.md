# Test pseudonymous copies

Use small synthetic documents with known answers. Keep source documents, answer keys and restored results outside the connected project. Never put customer data, real credentials or private paths in test cases or reports. A preview, an approved copy and a restored file are separate results. Record each one you actually checked.

## On every change

Run the automated fixture matrix in `test_r16_formats` with the document readers available. Exercise each of TXT, Markdown, CSV, DOCX, XLSX, PPTX and PDF in all four combinations of Korean and English document and interface languages (28 cases). A translated interface over the same document covers only half the matrix.

1. Verify that each expected input occurs at the intended position in the extracted text. Record missing text, changed digits, missing cells and skipped pages separately. A missing source value cannot count as successful protection.
2. Compare the copy with an independent answer key. Count exposed required values and incorrectly replaced or masked controls by occurrence and category. Check the alias type, repeated values, distinct values and irreversible masks. Verify that names and tokens cannot leak through a partial match or an overlapping edit.
3. Keep cases that exposed a defect. Include legacy text encodings, empty table cells, merged and wrapped rows, excluded text boxes, an empty notes template, actual speaker notes, a PDF sentence ending before a table heading and numbers selected with and without units. Include a nearby valid case such as a real domain at a line break.
4. Run the affected editing, approval, restoration and compatibility tests. Separate a missing reader or skipped test from a passing result. Retain the input version, run mode and outcome without storing the source text in the report.

## When a screen changes

Use the [desktop window standard](interface-guidelines.md#desktop-window-standard). On both macOS and Windows, open a Korean document and an English document in the corresponding interfaces. Include the changed control with a mismatched document language if it depends on the content.

- Record actual mouse clicks, a drag, undo, redo, cancel and close. Note the starting selection, expected target, visible response and remaining count. A scripted response, a process exit or a screenshot alone cannot establish a mouse result.
- Select two list entries and then a highlighted phrase. Clear the selection and try a failed search. Check focus, color cues, reading position, expanded groups, stable geometry and rapid clicks. Verify that an action cannot reuse a previous selection.
- Use the list to select an entire amount. Press inside the selection, hold for at least 0.3 seconds and drag across just a few digits. Repeat in both directions and with an immediate drag. Verify the menu acts on the new range. In the location list and name results, start a new selection inside an existing one. Record physical and remote input separately.
- Toggle a location off and back on. Check that only the skip label is highlighted, even if the same words appear in the text. When revealing originals, check that only the label for showing the original is highlighted. Verify the labels after switching pages and in high contrast.
- Select a numeric value without its unit. For a group operation, exclude a row, check each distinct replacement and undo the entire operation once. Verify that unrelated or locked items remain unchanged. Cancel before applying and compare the document again.
- Select a row by clicking its text and repeat by dragging. Confirm that selecting the row alone does not change its inclusion. Toggle it, check the label and total, and verify that an excluded amount remains visible and is labelled as an amount. Test a drag that crosses a line break. Verify the actual selection before applying any change.
- Follow the priority order through the final item and back to the first. Check the position within the group and the full list. Scroll the approved copy, wait for scrolling to settle, then open and cancel the copy preview. Repeat through editing. Compare the first visible passage before and after each round trip, including when the outer pane also scrolls. When text reflows, compare the visible source location. Verify that a different copy starts with its own position.

## Before release

Use the candidate build. Record the build, operating system, actual architecture, screen language, document language, authoring application, file type and outcome for each run. Record Windows x64 and Windows ARM64 separately. Never infer that a test on one covers the other.

| Coverage | Evidence required |
|---|---|
| Formats | Open all seven formats on each OS. Include a workbook with empty cells and a slide deck with and without presenter text. Compare the displayed omissions with the actual content. |
| Converted documents | Save a synthetic document in Hancom Hangul and export it to DOCX. Compare the original paragraphs, table cells and numbers with the exported file and its preview. Record the editor version, any differences introduced on export and any additional differences in the preview. Direct HWP input remains outside this check. The export check was deferred from 0.7.1 to 0.7.3. Record it as untested for 0.7.1. |
| PDF producers | Check separate PDF exports from Word, Chrome and LibreOffice. Compare page count, exact digits, headers, body text, tables and omission locations. Include a scan and a password-protected file. Check the warning or refusal without attempting to unlock the file. |
| Editing | Use a long document, alternate scaling and high contrast. Confirm readable text and distinct selection and masking cues. Compare the approved copy with the text actually saved or copied. |
| Reply restoration | Restore a synthetic answer from the correct copy. Try a different copy, a shortened marker and a damaged marker. Check the saved result, confirm irreversible masks stay hidden and verify the original was not modified. |
| Compatibility | Reopen a prior approved copy and a saved draft. Check the original review text, saved positions and restored result. Never silently substitute the latest extraction for an old approval. |

### From a copy to a live chat and back

With permission to use the clipboard and a live chat, choose synthetic meeting notes in the file picker. Review and approve the copy. Use the copy button and paste into a new chat. Check the pasted text against the approved copy before sending. Stop if the wrong text, an original name or a masked value appears.

Ask for a summary and a table of owners, actions and deadlines without instructions about aliases. Copy the entire reply using the chat’s copy button. Compare the displayed reply with the pasted text. Restore names on the device, save the result outside the project and reopen it.

- Check each owner against the expected action and deadline. Count intact, changed and missing markers separately. A marker missing from the reply cannot trigger a restoration warning.
- If a required marker changed or disappeared, repeat once with a request to preserve every marker exactly. Keep both outcomes. Record which steps required human input.
- Distinguish a fixed input, simulated clipboard or prepared reply from a complete run. Repeat the full route in both languages on the release candidate.

### Protected work through result files

Exercise each supported route below with synthetic material in an isolated project. Record the tool version and the actual architecture next to each result. A local preview or a simulated provider does not qualify a live route.

| OS | Tool | Record |
|---|---|---|
| macOS | Claude Code | Actual Mac architecture and result |
| Windows | Codex | x64 or ARM64 and result |
| Windows | Claude Code | x64 or ARM64 and result |

Check cancellation before approval. In a separate run approve only the reviewed copy, verify what the agent received, request a result file, review a revision and restore names locally. Reopen the saved result and compare its contents with the approved revision. Verify that the original, name mapping and speaker notes stayed local and that masked values never returned. Record untested steps and unresolved differences explicitly.


## Interpret and record a run

Keep one row per distinct case. Record a synthetic case ID, candidate revision and local content digest, expected occurrences, extracted occurrences, visible residues, incorrect changes, result and evidence location. For UI cases include the action, input method, elapsed time and final state. Keep evidence private when it contains user or machine details.

- Compare at the intended occurrence. The first search match for a short number can refer to another field. Include repeated digits in ordinary text, amounts and percentages, as well as mixed-unit amounts.
- Compare each saved result with the approved text. Check the default extension of a Markdown copy, reopen an older copy and confirm that changing the interface language does not change its contents.
- A false positive on ordinary text, a wrong alias category, a missed identifier and a missing page are different failures. Report each with its denominator. Never use repeated runs of one document as evidence of general detection accuracy.
- Mark each case passed, failed, blocked or untested. Investigate silent omissions, unintended disclosure and failed restoration before release. Preserve failed runs and report previously known limitations separately. Link reruns to the affected case and reuse evidence only when its behavior and inputs are unchanged.
