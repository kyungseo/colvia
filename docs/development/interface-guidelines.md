# Colvia interface guidelines

People should be able to start with one short request. Colvia handles the steps and asks for decisions in the chosen display language. Use these guidelines when changing notifications, desktop windows, the knowledge portal or command output. Keep [user guides](user-documentation.md) aligned with the actions people can take.

## Display language

Let people choose Automatic, 한국어 or English. Apply their explicit Colvia choice across projects and retain it through updates. In Automatic, use the operating system's display language. Use Korean for Korean language tags such as `ko-KR` and English for other or unavailable languages. Region, keyboard, shell, browser, chat and document language do not change this choice.

- Use the same choice for the portal, local windows, notifications, prompts, human-readable output, recovery steps and accessibility labels. Keep an explicit report language local to that report. The agent can explain the next step in the language of the conversation.
- Offer a visible language switch in the portal. Preserve the query, selected source and reading position. A link must never change a saved preference or grant access to a folder or chat excerpt.
- Translate product-owned strings at the point of display. Preserve user text, filenames, search terms, evidence, masking decisions, restored content and identifiers. Use stable action codes for decisions. Keep machine-readable contracts independent of translated labels.

## What people need to know

Lead with the outcome, the effect on their files and one safe next action. Put technical details and identifiers behind the summary. Use stable status codes for scripts. Show the outcome of this attempt separately from the state of the whole Work.

For example, if the original is intact and an earlier review still exists, say “수정을 마치지 못했습니다. 원본은 그대로이고 새 검토판은 없습니다. 이전 검토판을 열어 이어갈 수 있습니다.” If the operation may have taken effect, say what remains unknown and how to check before repeating it. Never infer that the original is intact from an error alone.

| Surface | Interaction |
| --- | --- |
| System notification | Use a short message safe for a locked screen. Omit names, paths, project details and excerpts. Opening a notification only shows its details. |
| Work detail | Identify the revision the person opened and flag any newer version. Keep missing, unavailable and changed results distinct. A late response must not replace a more recent selection. |
| Pseudonymous copy | Show the next task in the title. Group repeated values and let people inspect individual occurrences. Show the change count, preview and undo path. Distinguish local edits from sharing the reviewed copy. Changes that affect the preview require renewed confirmation. |
| Knowledge portal | Show the search scope and whether chat excerpts are enabled. Adding a local folder does not grant chat access. Explain future additions and exclusions where the scope changes. Keep the query, selected result and reading position on return. Distinguish a match from a confirmed decision or accepted revision. |
| Approval | Name the action, target and effect immediately before confirmation. Closing, returning, pressing Enter during text composition and opening a notification must never grant authority. |

## Layout and input

- Prefer native controls, system fonts and the existing app identity. Use title, body and supporting text, with one prominent action. Start with 20–24 logical units of padding and 8–12 between controls. Keep status readable without color.
- Use persistent labels. A placeholder can show an example but must never contain a real name, path or secret. Keep required instructions visible after typing. Explain disabled actions, empty results and partial results beside the affected control.
- Focus the first useful field. Show focus and support Tab, Shift+Tab, Space, platform editing shortcuts, paste, Korean text composition and an unambiguous cancel path. Preserve input after recoverable errors. Never copy protected content automatically.
- Keep essential controls reachable with long filenames, small windows, larger text and light or dark appearance. Retain a readable fallback when rich presentation is unavailable.

## Desktop window standard

Use the same order of decisions across both desktop implementations. Keep the native window frame, text editing, focus indicators, scrolling, file picker, permission prompts and platform shortcuts. Do not draw imitations of system controls. The operating system owns its notifications and file dialogs. Colvia owns the action that opens them, the purpose, the selection boundary and the result.

| Region | Design and implementation |
| --- | --- |
| Window | Use the Colvia icon and a localized task title. Start at a size proportionate to the task, bounded by the current working area. Never size a short form as a document viewer. Respect text scaling and allow resizing. |
| Heading | Use a single short action title, a concise hint, and a status only when it changes the next decision. Let user text wrap. Keep paths and technical IDs out of the title. |
| Work area | Place the active content on an elevated system surface against a quiet neutral background. Separate related groups by spacing or a subtle boundary. On Windows use a responsive layout panel and native fields, buttons and lists. On macOS use AppKit groups, scroll views and controls. Use system colors in contrast modes. |
| Actions | Keep the next decision and cancel path reachable when content scrolls. Show one emphasized available action. Editing tools stay beside their inputs. Keep the platform's native order where practical. Do not style disabled actions as primary. |
| Feedback | Give feedback in place. Distinguish a suggestion, a draft, a local change and a confirmed operation with text. Do not rely on a color, placeholder, transient banner or separate alert to show how to correct a field. |

Use logical units. Start with 20–24 around the window, 12–16 inside a group, 8–12 between related controls and 4–8 between a label and its field. Use the OS body face at the user's preferred scale and a semibold heading at roughly 1.5 times the body size. Use one accent family for actions, system error colors or a contrasting text and symbol for errors, and semantic backgrounds. Retain the platform focus ring and selection color. Preserve system high contrast over decorative color. Test dark appearance where supported and verify a readable native fallback elsewhere.

### Keep the review window stable

- Size the window for the task when it opens. Within that task, keep its position, size and maximized state across steps, including protected Work review. Respect manual resizing. Keep the content and actions fitted to the current window, including when a drag ends during a page transition. Never resize the window in response to a content layout change. If the available screen changes, bring inaccessible controls back within reach. Leave system file dialogs to the operating system.
- Anchor Back or Close at one end of the action area and the primary decision at the other. Reserve space for each. In the copy editor, keep only Close or Back and the primary decision in the bottom row. Reserve stable slots for editing, navigation and search above the document. Disable unavailable actions. On narrower screens, move less frequent tools into More based on available space, never on which actions are enabled. Preserve keyboard order and use the safe exit for Escape.
- Never let a second click from the previous step confirm, copy, save or publish. Reject stale actions as well as repeated activation while a reply is pending. A sensitive action needs a fresh, deliberate gesture.
- When navigation leaves the document unchanged, keep its rendered content, reading position and expanded groups. Update selection and controls in place. Scroll to a new position only when requested or needed to show the selected item or an error. Clear stale selections before allowing an edit.
- Keep expanded groups by their identity when counts or titles change. If a match is still visible elsewhere after an edit, keep its priority. Distinguish visible text, names kept by choice and items to review. A visit alone does not resolve an item.
- For paged choices, distinguish page counts from the total on the action button. Update the total as boxes change. Reserve room for the longest label, including singular and plural forms. Apply a clear-all action to its stated scope and disable adding zero items. Preserve exclusions when the list reopens during the same review.
- Put sharing restrictions before optional details on both copy and save screens. Verify that the warning and the intended action remain readable together in both languages.

### Review a copy with the keyboard or pointer

- Use the task name for the window title. Keep filenames, counts and personal information out of window titles and system menus.
- In the copy editor, repeated clicks may continue only the same navigation command in the same view. Reject the second click if the target changes, even if it would close a window. Handle keyboard Escape separately.
- Use two toolbar rows at the normal window size. Keep Undo, Redo, Previous item, Next item, Next to check, Find names or text, Next name and More in that order. Reserve a spot for Next name while stepping through a list. In the second row, put the list toggle before the search field and the two search buttons after it. Show which search Enter repeats without duplicating the button label.
- Keep document-wide commands in the toolbar. Put actions for the selection or the most recent edit immediately above the body. Reuse the status line for the selection type and location, edit result or undo message. Do not quote the source there.
- Keep Change this… at the right edge of that line, disabled until there is a selection. Show the next visible or updated occurrence to its left when available. Wrap the message before hiding either action. A group header only toggles expansion. Selecting a location or a search match highlights text without opening a menu. A direct drag or click on a mark opens the same menu as Change this….
- Track expanded groups and the first visible row by stable session identity, independent of labels and counts. Check a renamed group and an inserted row. Return to the same reading position when revisiting an unchanged saved copy.
- On the copy and save screens, separate sharing restrictions from the count of remaining items. Put clipboard or file warnings immediately above the action buttons. Check the entire message in both languages.
- Size controls for one line of text and native padding. Center the input vertically alongside its buttons. Reserve at least ten UI font heights of editable width on Windows whenever the client area allows. Wrap the row before clipping text. Check both languages and the ends of headings at the active display scale.
- On macOS, group commands under File, Edit, View and Window. On Windows, use the toolbar, More and shortcuts without a separate menu bar. Use a body font that covers Korean and English regardless of the UI language. Limit fallback fonts to unsupported symbols and emoji runs. Check the last glyph, selection and wrapping next to each font change.
- Accept separate keyboard navigation and undo commands after each completed reply. On macOS, a new press of the same Undo or Redo shortcut during a redraw may continue only in the same focused document window. Reject held keys, changes of focus, stale events and input from another view. Never extend this exception to a confirmation or an export.
- When an action makes an original visible, select only the chosen occurrence initially. Show the count across pages before disclosing more than one. Leaving a box unchecked must not create a future exclusion.
- Label counts by what is visible. Separate possible names and secrets from technical terms, business details and optional comparisons. Do not infer a review status or an edit count from scrolling or the length of the undo history.
- Route toolbar buttons, overflow items, macOS menus and shortcuts through the same enabled actions. Use Command-Z, Shift-Command-Z, Command-F and Command-G on Mac, and Ctrl-Z, Ctrl-Y, Ctrl-F and F3 on Windows. Keep field undo local to the field. Suspend document commands during text composition and while a dialog owns input.
- After Undo or Redo, report the action and affected count without quoting the original text. Show an affected occurrence even when the reader has since searched elsewhere or skipped the initial selection.
- Return focus to the document after dismissing a dialog. On Windows enable its owner before dismissing or hiding the dialog. On macOS end the sheet before opening a file chooser. If the reader cancels the chooser, restore the same confirmation without writing a file.

### Choose a dialog or an in-window task

Keep a document in view while the reader makes a short decision. Use one sheet attached to the document on macOS or one owned dialog centered over its window on Windows. Do not stack prompts. Dismiss the dialog before opening a system file picker. Keep the parent inactive while the dialog owns input. Restore its reading position, expanded groups and focus when the reader returns.

- Use a dialog to inspect an original value, keep an original value or phrase in a copy, confirm disclosure across a list, discard edits or review a save. Say exactly what the action changes. Keep a way out that changes nothing. Escape and the dialog close control take that way out. Do not make a disclosure, discard or save the default for Return. Suppress the second click from the opening gesture.
- Collect several names in one dialog. On an error, retain the draft in that dialog, identify the first invalid line and explain how to correct it. Keep results beside the copy in the main window so the reader can compare both. Closing the input cannot silently replace earlier results. When the reader explicitly edits the list, prefill only validated terms from this review and leave protected lines blank. Clear the list when requested and when leaving the review. Never persist the input or include the results in a shared copy.
- Apply an ordinary reversible single selection without an extra confirmation. Offer Undo. Explain the effect of a mask on later restoration. When a change would include text outside the selection, review the affected range first. Preserve explicit decisions for disclosure, irreversible operations and the previously agreed scope of bulk changes.

### Separate the window program from the document

On Windows, use a short, fixed startup command. Bind the exact window program to its expected length and SHA-256 before starting the renderer. Pass only that program on the first line of the private input stream. Check the complete line, encoding, size and digest before running it. Reject any mismatch without evaluating it or retrying with the next line. Use the same reader for subsequent data frames. Treat every document, reply, name and selection as data. Keep them out of command arguments, executable code, diagnostics and temporary scripts. Verify fragmented input, read-ahead, large non-ASCII documents and text resembling commands. Test on the supported Windows host with its normal protections enabled.

### Reusable interactions

| Task | Shared behavior |
| --- | --- |
| Choose a file | Name the required file and location. Keep the native chooser. A cancel leaves the previous state intact. Revalidate type, access and identity after selection. Give a safe way to choose again after refusal. |
| Edit names | Label the real name and its replacement. Keep an available suggestion with the replacement, separate from registered pairs. A suggestion fills one field. Add creates a list entry. Each entry has an accessible remove action. Apply updates only the reviewed draft. Never drop an unadded correction silently. |
| Mask text | Keep Find beside its query. Separate matches from marked locations. Distinguish no matches, already selected and changed results. A repeated search cannot duplicate masks. |
| Review and restore | Distinguish pages, currently changed content, any omitted information and the review position. Explain scrolling before a disabled action is available. Make the scope of a local save explicit. An applied mask survives name restoration. |
| Work notification | After the OS notification, show the requested revision, outcome, effect on files, review availability and next action. Keep a failed return to chat in the detail window. Never open an approximate match. |
| Portal and prompts | Keep query and scope visible. Separate reading, selecting, copying and sending. Recheck permission before copying. In a terminal use the same language and decision rules, state the valid choices and the effect of an empty answer. |

### Implementation and failure rules

The owner of a decision validates it. Renderers display the same decision and must not maintain separate lists of allowed names or turn labels into permissions. Use stable action IDs and a field identifier for correctable input. Keep command text constant and pass private content only over the designated local data channel. Never send a diagnostic containing typed values, document contents or credentials.

1. Start in a meaningful, safe place. Retain visible labels and accessible names, including a distinct name for each remove button. On narrow screens shrink, wrap or scroll the content without hiding the action or correction.
2. During composition, Return belongs to the input method. In a completed field it may run only the nearby Add or Find. An explicit action is required for sharing, approval, replacement or deletion. Escape and the close button take the safe exit. Support native paste, selection and backward traversal.
3. On invalid submission, keep the draft, previous valid entries and selections. Explain the cause and a supported correction beside the field. Focus that field and expose the message to accessibility APIs. Clear the error only when the state changes. An asynchronous refresh must not steal focus.
4. While a request is pending, suppress repeated activation. Match replies to the current document, scope and selection. Reject stale or malformed replies. Revalidate before applying. If the outcome is uncertain, show how to inspect it before trying again.
5. Report what happened, whether the original changed, whether a review exists and the safe next action when relevant. Distinguish a canceled operation from an unavailable window, a permission denial or a failed save. An inability to display a decision never grants approval.

### Acceptance evidence

Use a synthetic example in the packaged interface. Keep the build identity, platform, language, scale, actual before and after views, interaction result and verified file effect. For the same scenario compare both platforms by outcome and reading order. A test of source or layout alone does not establish what appeared on screen.

- Include the release icon in each test package. Check the icon that actually appears. Record pointer actions in the native window, including a double click across a transition, the resulting selection, and any file or clipboard effect. Layout calculations, programmatic actions and screenshots alone cannot pass a pointer test. Record untested effects separately. In the same session shrink, enlarge and release the window edge, then move the pointer away and click an ordinary navigation control. Verify both that the outer frame stays put and that the right action and text fit the actual content area. Stop if the edge keeps tracking the pointer after release.
- Record the window and action positions before and after resizing, navigation, and the appearance or removal of conditional tools. Return to a scrolled document with a group expanded. Verify that the document stays visible and the same group is open.
- Compare actual Windows and Mac windows side by side. Include the first preview, automatic masks, names before and after adding a pair, search and selection, edited preview with Undo, changed locations, final review, both restore decisions, banner, result and unavailable result. At the default, compact and enlarged sizes, measure the usable text viewport and button bounds after layout. Check active and disabled states after the first event loop. Verify that the capture itself contains the rendered text.
- Inspect blank, populated, invalid, corrected, long, unavailable and canceled states in each changed surface. Include two rows, remove one, then reopen. Confirm the surviving item and its order. Test a plausible unsupported input, then recover without retyping the valid field.
- Exercise keyboard-only operation, Korean composition, paste, pointer, focus after deletion, screen reader labels and errors, narrow displays, increased text size, 125%, 150% and 200% scaling and contrast. Verify no clipped instructions or overlapping actions. Check the end of a long document, a changed page, and a short document that needs no scrolling.
- Revoke access, change a source while open, repeat a click and simulate a delayed reply. Check both the message and the resulting stored state. Use the [regression guide](regression-testing.md) to identify affected paths.

For a new control, start with the platform guidance on [Windows forms](https://learn.microsoft.com/en-us/windows/apps/develop/ui/controls/forms) and [entering data on Apple platforms](https://developer.apple.com/design/human-interface-guidelines/entering-data).
