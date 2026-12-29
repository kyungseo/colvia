"""Windows copy review protocol, independent of the desktop and clipboard."""
import re
import unittest

from colvia.platforms.windows_copy_review import WINDOWS, _WINDOWS_SOURCE


def body(name):
    return re.split(r'\bfunction ' + re.escape(name) + r'(?=[ (])', _WINDOWS_SOURCE, maxsplit=1)[1].split(
        '\nfunction ', 1)[0]


class WindowsCopyReviewTests(unittest.TestCase):
    def test_command_preserves_literal_clipboard_source(self):
        marker = "Add-Type -TypeDefinition @'\n"
        close = "\n'@\n"
        clipboard = _WINDOWS_SOURCE.split(marker, 1)[1].split(close, 1)[0]
        self.assertEqual(WINDOWS.split(marker, 1)[1].split(close, 1)[0], clipboard)
        self.assertLess(len(WINDOWS), len(_WINDOWS_SOURCE))

    def test_action_contract(self):
        routes = {key: value.split() for key, value in
                  re.findall(r"(?m)^ +(\w+) += '([a-zA-Z ]+)'$", body('CheckFrame'))}
        for key, actions in {
            'review': 'search searchOriginal returnSearch next previous nextOpen nextCheck undo redo',
            'batch': 'applyOne applyAll reset skip back',
            'confirmKeep': 'applyAll back',
            'approved': 'reviewSave editAgain reviewVisible',
            'confirmSave': 'save editAgain reviewVisible back',
            'clipboard': 'copyNow editAgain reviewVisible',
        }.items():
            with self.subTest(mode=key):
                self.assertLessEqual(set(actions.split()), set(routes[key]))
        self.assertNotIn('reviewSave', routes['confirmSave'])
        self.assertEqual([name for name, actions in routes.items() if 'copyNow' in actions], ['clipboard'])
        self.assertIn("elseif ($id -eq 'save')", body('Decide'))
        self.assertNotIn('reviewSave', body('Decide'))
        self.assertIn('$page.saveName', body('PickSave'))
        self.assertIn('all=$false', body('Reply'))
        self.assertNotIn('CheckBox', WINDOWS)

    def test_no_implicit_edit_on_empty_or_stale_selection(self):
        decide = body('Decide')
        self.assertIn("$a -eq $b -and $id -in 'inspect','alias','mask','keep','skip'", decide)
        self.assertNotIn('SelectMarker', decide)
        self.assertIn('add_MouseClick({ param($sender,$hit) SelectMarker $hit })', body('ShowFrame'))
        self.assertIn('$doc.Select($doc.SelectionStart,0)', body('ClearTarget'))
        self.assertIn('ClearTarget', decide.split('IsNullOrWhiteSpace($value)', 1)[1].split('return', 1)[0])
        self.assertIn('add_TextChanged({ ClearTarget })', body('Navigation'))
        self.assertIn('if ($frame.findOriginal) { $findOriginal } else { $findCopy }', body('FindKey'))

    def test_pending_exceptions_and_hidden_candidates_have_distinct_colours(self):
        colours = dict(re.findall(r'(?m)^ +(\w+) = \[Drawing.Color\]::FromArgb\(([\d,]+)\)', _WINDOWS_SOURCE))
        self.assertEqual(colours['conflict'], colours['alias'])
        self.assertEqual(colours['business'], colours['amount'])
        names = ('pending', 'excepted', 'amount', 'ratio', 'uncertain', 'alias', 'mask', 'kept', 'disclosed')
        self.assertEqual(len(names), len({colours[key] for key in names}))

    def test_main_and_owned_forms_retire_private_controls_before_waiting(self):
        self.assertEqual(WINDOWS.count('[Windows.Forms.Form]::new()'), 2)
        self.assertIn('$dialog.Show($form)', body('ShowOwned'))
        self.assertNotIn('$form.ShowDialog()', WINDOWS)
        advance = body('Advance')
        self.assertLess(body('Retire').index('$surface.Dispose()'), body('Retire').index('$waiting.Refresh()'))
        self.assertLess(advance.index('else { Retire }'), advance.rindex('SendReply $result'))
        self.assertLess(advance.index('else { CloseOwned }'), advance.index('SendReply $result'))
        self.assertIn('$reader.ReadLineAsync()', body('SendReply'))
        self.assertIn('CheckFrame $next', advance)
        self.assertLess(advance.index('$script:pendingCopy = $null'), advance.index('WriteVerified $expected'))
        self.assertIn('$ordinal)', advance)

    def test_symbol_font_is_local_to_read_only_text_and_does_not_rewrite_it(self):
        paint = body('PaintDocument')
        symbols = body('PaintSymbols')
        show = body('ShowFrame')
        self.assertIn("if ($frame.mode -cne 'paste') { PaintDocument }", show)
        self.assertNotIn('LanguageOption', WINDOWS)
        self.assertIn("NewReviewFace 'Malgun Gothic'", _WINDOWS_SOURCE)
        self.assertIn("NewReviewFace 'Segoe UI Symbol'", _WINDOWS_SOURCE)
        self.assertIn("NewReviewFace 'Segoe UI Emoji'", _WINDOWS_SOURCE)
        self.assertIn('$symbolFont,$symbolBold,$emojiFont,$emojiBold,', WINDOWS)
        rule = re.search(r"\$pattern='([^']+)'", symbols)[1].replace('(?<delimiter>', '(?:')
        for special in ('⟦', '⟧', '🌷', '😀', '👩🏽\u200d💻'):
            utf16 = special.encode('utf-16le')
            units = ''.join(chr(int.from_bytes(utf16[i:i+2], 'little'))
                            for i in range(0, len(utf16), 2))
            self.assertIsNotNone(re.fullmatch(rule, units))
        self.assertNotRegex('한글 and English 123', rule)
        self.assertNotIn('$doc.Font =', paint)
        self.assertIn('$view.Select($run.Index,$run.Length)', symbols)
        order = ['$doc.ReadOnly = $true', '$doc.Text = $frame.text', '$ordinal)',
                 'foreach ($m in $frame.marks)', 'PaintSymbols $doc $frame.text', '$doc.Select($at[0], $length)']
        self.assertEqual([paint.index(item) for item in order], sorted(paint.index(item) for item in order))
        self.assertEqual(paint.count('$doc.Text ='), 1)

    def test_search_field_keeps_native_input_and_has_one_accessible_label(self):
        search, navigation = body('RefreshSearch'), body('Navigation')
        self.assertIn('[ColviaReviewInput]::new()', navigation)
        self.assertIn('$queryBox.Controls.Add($query)', navigation)
        self.assertIn("$query.AccessibleName=L '검색어' 'Search text'", navigation)
        self.assertIn('$query.AccessibleDescription=', search)
        self.assertIn('$findOriginal.NotifyDefault($original)', search)
        self.assertIn('$findCopy.NotifyDefault(!$original)', search)
        self.assertNotIn('queryLabel', WINDOWS)
        self.assertIn('$dialogStatus.Text=$dialogStatus.AccessibleName=\'\'', body('ShowOwned'))

    def test_hidden_panel_has_current_window_bounds_before_every_layout(self):
        frame = body('ShowFrame')
        order = ['$surface.Visible = $false', '$form.Controls.Add($surface)',
                 '$surface.Bounds = $form.ClientRectangle', '  Arrange',
                 '$surface.Visible = $true', 'PositionFrame']
        positions = [frame.index(step) for step in order]
        self.assertEqual(positions, sorted(positions))

    def test_choices_use_the_current_selection_and_keep_the_review_visible(self):
        check, show = body('CheckFrame'), body('ShowFrame')
        self.assertIn("choices = 'quickAlias aliasOne alias inspect mask keep cancel'", check)
        self.assertIn('nextMatch options approve cancel', check)
        self.assertIn('$f.text -or $f.title -or $f.hint -or $f.marks.Count', check)
        self.assertIn("if ($toolbar -and $pair[0] -cnotin 'approve','cancel') { continue }", body('ReviewButtons'))
        self.assertIn('$doc.add_MouseUp(', show)
        self.assertIn('SelectMarker $h', show)
        self.assertIn('Decide $options', show)
        self.assertIn("'skip','options','pickName'", body('Decide'))
        self.assertIn("IsNullOrWhiteSpace($doc.SelectedText)", body('Decide'))
        self.assertIn("'previous','nextMatch','nextOpen'", body('Decide'))
        self.assertIn('$at -ge $a -and $at -lt $a+$n', body('SelectMarker'))
        self.assertIn('$doc.Select($a,0)', body('SelectMarker'))
        advance = body('Advance')
        self.assertIn("if ($result.action -eq 'options')", advance)
        self.assertIn('$surface.Enabled=$false', advance)
        self.assertIn("if ($next.mode -ne 'review')", advance)
        self.assertIn("if ($menu.Visible) { return }", advance)
        self.assertIn("if (SameSelection) { $menu.Tag } else { 'cancel' }", advance)
        self.assertIn('Reply $id', advance)
        self.assertIn('$menu.Dispose()', advance)
        self.assertIn('$doc.SelectionStart -eq $a -and $doc.SelectionLength -eq $n', body('SameSelection'))
        self.assertIn('$ordinal)', body('SameSelection'))

    def test_native_menu_cannot_reenable_copy_cut_or_text_dragging(self):
        actions = body('Choices')
        for expected in ('if (!$pick)', 'if (SameSelection)', '[Windows.Forms.ContextMenuStrip]::new()',
                         "$menu.Tag='cancel'", '$page.actions', 'DoubleClickTime', 'DoubleClickSize',
                         '$e.ClickedItem.Tag', '$doc.GetPositionFromCharIndex($pick.start)'):
            self.assertIn(expected, actions)
        for forbidden in ('clipboard', 'copyNow', '.Copy(', '.Cut(', '.Paste(', '.PerformClick('):
            self.assertNotIn(forbidden, actions)
        paint = body('PaintDocument')
        for guard in ('$doc.ContextMenuStrip = $emptyMenu', '$doc.ShortcutsEnabled = $false',
                      '$doc.EnableAutoDragDrop = $false', '$doc.AllowDrop = $false',
                      "$key.Control -and $key.KeyCode -in 'C','X','Insert'",
                      "$key.Shift -and $key.KeyCode -eq 'Delete'", '$key.SuppressKeyPress = $true'):
            self.assertIn(guard, paint)

    def test_preview_copy_shortcut_is_suppressed_and_explained_inline(self):
        review = body('ReviewKey')
        shortcut = review.split("if ($key.Control -and $key.KeyCode -eq 'C')", 1)[1].split(
            "if ($key.Control -and $key.KeyCode -in 'Z','Y')", 1)[0]
        self.assertIn('modifiers == Keys.Control && (key == Keys.Z || key == Keys.Y || key == Keys.F || key == Keys.C)', WINDOWS)
        self.assertIn("$frame.mode -cne 'review'", review.split(shortcut, 1)[0])
        self.assertLess(shortcut.index('if (!$doc.Focused -or $key.Window -ne $doc.Handle) { return }'),
                        shortcut.index('$key.SuppressKeyPress=$true'))
        self.assertLess(shortcut.index('$key.SuppressKeyPress=$true'), shortcut.index('ShowStatus'))
        self.assertIn('검토 중에는 복사할 수 없습니다. 사본을 만든 뒤 복사하세요.', shortcut)
        self.assertIn('You can copy text after you create the local copy.', shortcut)
        for forbidden in ('WriteVerified', '.Copy(', 'MessageBox', 'ShowOwned', 'Decide'):
            self.assertNotIn(forbidden, shortcut)

    def test_drag_compares_text_indices_even_when_the_view_scrolls(self):
        show = body('ShowFrame')
        down = show.split('$doc.add_MouseDown(', 1)[1].split('$doc.add_MouseUp(', 1)[0]
        self.assertIn('Index=$s.GetCharIndexFromPosition($h.Location)', down)
        marker = body('SelectMarker')
        self.assertIn('$from=$press.Index', marker)
        self.assertNotIn('$press.Point', marker)
        self.assertLess(marker.index('if ($from -ne $to)'), marker.index('if (!$doc.TextLength)'))
        self.assertIn('return', marker.split('if ($from -ne $to)', 1)[1].split('if (!$doc.TextLength)', 1)[0])

    def test_search_return_is_navigation_and_only_safe_back_replaces_cancel(self):
        check, show = body('CheckFrame'), body('ReviewButtons')
        self.assertEqual(check.count('returnSearch'), 1)
        self.assertNotIn("$id -eq 'returnSearch'", body('Decide'))
        self.assertIn("'batch','nameHits'", show)
        self.assertIn("$frame.actions.Where({$_[0] -ceq 'back'}).Count", show)
        self.assertIn("if ($back -and $pair[0] -eq 'cancel') { continue }", show)
        self.assertIn("$btn.Tag -eq 'cancel' -or ($back -and $btn.Tag -eq 'back')", show)
        self.assertIn('RejectPointer $id $keyboard', body('Decide'))
        self.assertIn('Decide $form.CancelButton', WINDOWS)
        self.assertIn('if (!$seen.cancel)', check)

    def test_search_return_keeps_a_single_view_offset_and_clears_the_selection(self):
        decide, position = body('Decide'), body('PositionFrame')
        self.assertIn("'approve','cancel','names','nextName'", decide)
        self.assertIn("'search','searchOriginal','names','nextName'", decide)
        self.assertIn("!$frame.actions.Where({$_[0] -eq 'returnSearch'}).Count", decide)
        self.assertIn('$script:reading=$viewStart', decide)
        self.assertIn('$script:reading=$null\n  $script:viewStart=0', body('Advance'))
        self.assertIn("$f.locate -and $f.mode -cne 'review'", body('CheckFrame'))
        self.assertIn('$readAnchor=$frame.locate -and !$n', position)
        restore = position.split('if ($readAnchor -or (!$frame.locate -and !$reused -and $viewStart))', 1)[1]
        sequence = ['$doc.Select($doc.TextLength,0)', 'if ($readAnchor)',
                    '[int]$reading); $n=0', '$script:reading=$null', '$doc.Select($a,$n)']
        offsets = [restore.index(item) for item in sequence]
        self.assertEqual(sorted(offsets), offsets)
        self.assertIn('$doc.ScrollToCaret()', restore[offsets[-1]:])
        self.assertNotIn('$doc.Select(', restore.split('$doc.Select($a,$n)', 1)[1])

    def test_only_non_editing_navigation_can_reuse_a_verified_review(self):
        advance = body('Advance')
        navigation = advance.split('$result.action -cin ', 1)[1].split(')', 1)[0]
        self.assertEqual(set(re.findall(r"'([a-zA-Z]+)'", navigation)),
                         {'search', 'searchOriginal', 'next', 'previous', 'nextOpen', 'nextCheck',
                          'returnSearch', 'nextName', 'nextMatch'})
        self.assertIn('$script:navPending=$script:busy=$true', advance)
        checks = ('CheckFrame $next', 'if (SameReview $next)', '$script:frame=$next',
                  'PositionFrame', '$script:navPending=$script:busy=$false')
        positions = [advance.index(step) for step in checks]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('if ($navPending -or $ownedPending) { Retire }', advance)
        self.assertIn('if ($navPending -or $ownedPending) { Retire }', body('StopWindow'))

    def test_reused_view_allows_consecutive_navigation_without_unlocking_edits(self):
        decide, advance = body('Decide'), body('Advance')
        guard = body('RejectPointer')
        bypass = guard.split('$id -cnotin ', 1)[1].split(')', 1)[0]
        self.assertEqual(set(re.findall(r"'(\w+)'", bypass)),
                         {'search', 'searchOriginal', 'next', 'previous', 'nextOpen', 'nextCheck',
                          'returnSearch', 'nextName', 'nextMatch'})
        self.assertIn('(!$reused -or $id -cne $lastAction', guard)
        self.assertIn('DoubleClickTime', guard)
        self.assertLess(decide.index('$script:answer -or $script:busy'), decide.index('if (RejectPointer'))
        self.assertIn('$script:reused=$script:navPending=$script:ownedPending=$false', body('Retire'))
        self.assertLess(advance.index('if (SameReview $next)'), advance.index('$script:reused=$true'))
        self.assertNotIn('CollapseAll', advance)

    def test_only_positions_with_exclusion_can_select_a_row_in_the_batch_window(self):
        handler = body('ShowFrame').split("elseif ($frame.mode -eq 'nameHits'", 1)[1]
        self.assertIn("($frame.mode -eq 'batch' -and $frame.actions.Where({$_[0] -ceq 'skip'}).Count)", handler)
        click = handler.split('$doc.add_MouseClick(', 1)[1].split('})', 1)[0]
        self.assertEqual(click, '{ param($sender,$hit) SelectMarker $hit ')

    def test_review_keeps_the_left_list_position_through_other_frames(self):
        retire = body('Retire')
        self.assertIn('GroupIndex=$group.Index; GroupId=$group.Name', retire)
        self.assertIn('$listTop.ChildIndex=$top.Index', retire)
        self.assertIn('$listTop.Start=$top.Tag[0]', retire)
        self.assertIn('$group=FindListGroup $listTop.GroupId', body('RestoreListTop'))
        self.assertIn('$tree.Nodes.Find($id,$false)', body('FindListGroup'))
        self.assertIn('$node=$tree.Nodes.Add([string]$frame.groupIds[$i],$group[0])', body('Navigation'))
        show = body('ShowFrame')
        self.assertLess(show.index('$surface.Visible = $true'), show.index('RestoreListTop'))
        self.assertIn('$script:listOpen=$script:listTop=$null', body('Advance'))

    def test_review_actions_and_feedback_stay_immediately_above_the_body(self):
        for name in ('PrimaryToolbarActions', 'ToolbarActions', 'ArrangeToolbar', 'CopyToolbar'):
            with self.subTest(name=name):
                self.assertNotIn("'options'", body(name))
                self.assertNotIn("'nextMatch'", body(name))
        selection = body('ArrangeSelection')
        self.assertIn('$optionX=$right-$optionWidth', selection)
        self.assertIn('$nextX=$optionX-$gap-$nextWidth', selection)
        self.assertIn('$options.SetBounds($optionX,$buttonY,$optionWidth,$buttonHeight)', selection)
        arrange = body('Arrange')
        self.assertLess(arrange.index('ArrangeSelection'), arrange.index('$doc.SetBounds'))
        self.assertIn('$btn.Visible=$btn.Enabled=$true', body('ReviewButtons'))
        self.assertIn('ShowStatus $frame.status', body('PositionFrame'))

    def test_the_export_warning_and_identical_saved_copy_position_have_separate_slots(self):
        actions = body('PinActions')
        self.assertIn("$frame.mode -ceq 'clipboard' -and $status.Text", actions)
        self.assertIn('$status.GetPreferredSize(', actions)
        self.assertLess(actions.index('$status.SetBounds'), actions.index('$pane.SetBounds'))
        owned = body('ShowOwned')
        self.assertLess(owned.index('$layout.Controls.Add($dialogStatus,0,3)'),
                        owned.index('$layout.Controls.Add($bar,0,4)'))
        self.assertIn('$layout.scroll.AutoScrollMinSize', body('ArrangeOwned'))
        retire, show = body('Retire'), body('ShowFrame')
        self.assertIn('[ColviaReadingPosition]::Capture($doc)', retire)
        self.assertIn('PositionFrame (CopyPosition $frame)', show)
        self.assertIn('$copyAnchors[$code]', body('CopyPosition'))
        self.assertIn('[ColviaReadingPosition]::Restore($doc,$anchor)', body('PositionFrame'))
        self.assertNotIn('$frame.text', body('CopyCode'))

    def test_a_name_retry_is_used_only_by_the_next_names_frame(self):
        advance, show = body('Advance'), body('ShowOwned')
        self.assertEqual(advance.count('$script:draft=$result.text'), 1)
        self.assertIn("if ($result.action -ceq 'lookUp') { $script:draft=$result.text }", advance)
        self.assertLess(advance.index('$draft=$script:draft'), advance.index('$script:draft=$script:read=$null'))
        self.assertLess(advance.index('$script:draft=$script:read=$null'), advance.index('CheckFrame $next'))
        self.assertIn('if ($null -ne $draft) { $draft } else { $page.text }', show)
        self.assertIn('OwnedInput $page', show)

    def test_action_bar_stays_outside_scroll_and_checks_event_ownership(self):
        show, arrange = body('ShowFrame'), body('Arrange')
        buttons = body('ReviewButtons')
        primary = buttons.split('$primary=@{', 1)[1].split('}', 1)[0]
        self.assertNotRegex(primary, r"= *(?:'back'|'cancel')")
        self.assertIn("$btn.Tag -in 'back','cancel'", buttons)
        self.assertIn('$surface.Controls.Add($btn)', buttons)
        self.assertIn('$pane.Controls.Add($btn)', buttons)
        self.assertLess(arrange.index('PinActions'), arrange.index('foreach ($c in $tools)'))
        self.assertIn('$pane.AutoScrollMinSize', arrange)
        self.assertNotIn('$form.Size', show)
        self.assertNotIn('$form.Location', show)
        self.assertIn('if (!$surface -or !$surface.Contains($this)) { return }', buttons)
        self.assertLess(show.index('PositionFrame'), show.index('$lastDecision.Restart()'))
        self.assertLess(show.index('$lastDecision.Restart()'), show.index('$script:busy=$false'))

    def test_owned_dialog_wraps_and_lays_out_hidden_surface_before_show(self):
        show = body('ShowOwned')
        self.assertIn('ArrangeOwned $dialog', show)
        hidden = show.split('if (!$surface.Visible)', 1)[1]
        sequence = ['$surface.Bounds=$form.ClientRectangle', 'Arrange', '$surface.Visible=$true',
                    '$dialog.Show($form)']
        offsets = [hidden.index(item) for item in sequence]
        self.assertEqual(sorted(offsets), offsets)
        self.assertIn('$bar.SetColumnSpan($btn,3)', body('ArrangeOwned'))

    def test_unchanged_navigation_retains_scroll_without_a_full_redraw(self):
        advance, position = body('Advance'), body('PositionFrame')
        self.assertIn('if ($top) { $tree.TopNode=$top }', body('MatchTree'))
        self.assertNotIn('MatchTree', advance)
        self.assertIn('DescribeSelection', position)
        self.assertIn('if (!$reused) { $surface.Refresh() }', position)
        self.assertIn('if ($readAnchor -or (!$frame.locate -and !$reused -and $viewStart))', position)
        self.assertIn('if ($searching -and !$n -and (Boundary $frame.text $viewStart))', position)
