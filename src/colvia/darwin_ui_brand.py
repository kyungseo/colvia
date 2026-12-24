'''Reuse the verified release icon in macOS dialogs owned by osascript.'''
import json
from pathlib import Path

from .updates.notice_app import LEGACY_PREFIX, PREFIX


def icon_prelude():
    root = Path(__file__).resolve().parents[2]
    resource = 'Contents/Resources/Colvia.icns'
    icon = next(
        (path for path in (root / (PREFIX + resource), root / (LEGACY_PREFIX + resource))
         if path.is_file()),
        root / 'assets/brand/colvia.icns',
    )
    return ('ObjC.import("AppKit");\nvar colviaIcon = $.NSImage.alloc.initWithContentsOfFile(' +
            json.dumps(str(icon), ensure_ascii=True) + ');\n' +
            'if (!colviaIcon.isNil()) $.NSApplication.sharedApplication.setApplicationIconImage(colviaIcon);\n' +
            'function colviaAlertIcon() { return colviaIcon.isNil() ? ' +
            '$.NSImage.alloc.initWithSize($.NSMakeSize(1,1)) : colviaIcon; }\n')


EDIT_MENU_PRELUDE = r'''
function colviaInstallEditMenu(app) {
    var mainMenu = $.NSMenu.alloc.init;
    mainMenu.addItem($.NSMenuItem.alloc.initWithTitleActionKeyEquivalent('Colvia',null,''));
    var editItem = $.NSMenuItem.alloc.initWithTitleActionKeyEquivalent(text('편집','Edit'),null,'');
    var editMenu = $.NSMenu.alloc.initWithTitle(text('편집','Edit'));
    [[text('잘라내기','Cut'),'cut:','x'],[text('복사','Copy'),'copy:','c'],[text('붙여넣기','Paste'),'paste:','v'],
     [text('모두 선택','Select All'),'selectAll:','a']].forEach(function(command) {
        editMenu.addItem($.NSMenuItem.alloc.initWithTitleActionKeyEquivalent(
            command[0],command[1],command[2]));
    });
    editItem.submenu=editMenu;
    mainMenu.addItem(editItem);
    app.mainMenu=mainMenu;
}
'''
