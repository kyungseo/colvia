// The OS supplies only a random event ID. The managed reader supplies all displayed text.
#import <AppKit/AppKit.h>
#import <CoreServices/CoreServices.h>
#import <UserNotifications/UserNotifications.h>
#import <poll.h>
#import <unistd.h>
#import <pwd.h>
#import <limits.h>

static NSString *const missing = @"이 알림의 기록을 열 수 없습니다. 프로젝트 채팅에서 맡긴 작업의 질문이나 결과를 확인해 주세요.";

static NSString *const receiverMissing = @"현재 설치본의 알림 앱 연결을 확인할 수 없습니다. 프로젝트 수신함에서 결과를 확인하고, 현재 설치본의 알림 연결을 점검해 주세요.";

static BOOL validID(NSString *value) {
    return [value isKindOfClass:NSString.class] && value.length == 32 &&
        [value rangeOfCharacterFromSet:[[NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"] invertedSet]].location == NSNotFound;
}

// Resolve existing paths; never trust HOME or accept a path prefix.
static NSString *resolvedPath(NSString *path) {
    char result[PATH_MAX];
    return path && realpath(path.fileSystemRepresentation, result)
        ? [NSString stringWithUTF8String:result] : nil;
}

static BOOL fixtureIdentityMatches(NSString *actual, NSString *expected) {
    return [actual hasPrefix:@"org.colvia.work.notice.fixture."] && [actual isEqualToString:expected];
}

static NSString *expectedReceiver(void) {
    if (getuid() != geteuid()) return nil;
#ifdef COLVIA_FIXTURE_APP
#ifndef COLVIA_FIXTURE_ID
#error Fixture receiver needs a fixed distinct bundle identity
#endif
    NSString *identity = NSBundle.mainBundle.bundleIdentifier;
    if (!fixtureIdentityMatches(identity, @COLVIA_FIXTURE_ID)) return nil;
    return resolvedPath(@COLVIA_FIXTURE_APP);
#else
    struct passwd entry, *found = NULL;
    char buffer[65536];
    if (getpwuid_r(getuid(), &entry, buffer, sizeof(buffer), &found) || !found || !entry.pw_dir)
        return nil;
    NSString *home = [NSString stringWithUTF8String:entry.pw_dir];
    return resolvedPath([home stringByAppendingPathComponent:@"Library/Application Support/Colvia/bin/ColviaWork.app"]);
#endif
}

// Inputs are resolved paths; NSNull means an unresolvable running bundle.
static BOOL receiverVerdict(NSString *actual, NSString *expected, NSString *selected,
                            NSArray *running, BOOL requireSelection) {
    if (!actual || !expected || ![actual isEqualToString:expected]) return NO;
    if (requireSelection && (!selected || ![selected isEqualToString:expected])) return NO;
    for (id path in running) if (![path isKindOfClass:NSString.class] || ![path isEqualToString:expected]) return NO;
    return YES;
}

static BOOL receiverReady(BOOL requireSelection) {
    NSBundle *bundle = NSBundle.mainBundle;
    NSString *expected = expectedReceiver();
    NSString *actual = resolvedPath(bundle.bundleURL.path);
    if (!actual || !expected || ![actual isEqualToString:expected]) return NO;
    NSString *identity = bundle.bundleIdentifier;
    if (!identity.length) return NO;
    NSMutableArray *running = [NSMutableArray array];
    for (NSRunningApplication *app in [NSRunningApplication runningApplicationsWithBundleIdentifier:identity]) {
        if (app.processIdentifier == getpid()) continue;
        [running addObject:resolvedPath(app.bundleURL.path) ?: (id)NSNull.null];
    }
    NSString *selected = requireSelection ? resolvedPath([[NSWorkspace sharedWorkspace]
        URLForApplicationWithBundleIdentifier:identity].path) : nil;
    return receiverVerdict(actual, expected, selected, running, requireSelection);
}

static NSString *readDetailTask(NSTask *reader, NSTimeInterval seconds) {
    NSPipe *pipe = [NSPipe pipe];
    reader.standardOutput = pipe;
    reader.standardInput = NSFileHandle.fileHandleWithNullDevice;
    reader.standardError = NSFileHandle.fileHandleWithNullDevice;
    if (![reader launchAndReturnError:nil]) return missing;
    NSMutableData *data = [NSMutableData data];
    int fd = pipe.fileHandleForReading.fileDescriptor;
    NSTimeInterval end = NSProcessInfo.processInfo.systemUptime + seconds;
    BOOL complete = NO;
    while (data.length <= 131072) {
        int ms = (int)((end - NSProcessInfo.processInfo.systemUptime) * 1000);
        struct pollfd item = {fd, POLLIN, 0};
        if (ms <= 0 || poll(&item, 1, ms) <= 0) break;
        char bytes[8192];
        ssize_t count = read(fd, bytes, sizeof(bytes));
        if (count <= 0) { complete = count == 0; break; }
        [data appendBytes:bytes length:(NSUInteger)count];
    }
    // EOF does not prove exit: the reader may close stdout and remain alive.
    while (complete && reader.running && NSProcessInfo.processInfo.systemUptime < end)
        [NSThread sleepForTimeInterval:0.01];
    if (!complete || reader.running) { if (reader.running) [reader terminate]; return missing; }
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if (reader.terminationStatus == 3) return receiverMissing;
    return reader.terminationStatus == 0 && text.length ? text : missing;
}

static NSString *readDetail(NSString *event) {
    if (!validID(event)) return missing;
    if (!receiverReady(YES)) return receiverMissing;
    NSURL *bin = NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent;
    NSTask *reader = [NSTask new];
    reader.executableURL = [bin URLByAppendingPathComponent:@"colvia-manage"];
    reader.arguments = @[@"notice-detail", @"--event", event, @"--view-model"];
    return readDetailTask(reader, 25);
}

static NSString *const loading = @"작업 기록을 확인하고 있습니다.";

static NSDictionary *noticeView(NSString *text) {
    NSData *data = [text dataUsingEncoding:NSUTF8StringEncoding];
    id value = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (![value isKindOfClass:NSDictionary.class]) return nil;
    NSDictionary *view = value;
    if (![view[@"version"] isEqual:@1]) return nil;
    for (NSString *key in @[@"tone",@"title",@"status",@"revision",@"result",@"source_impact",@"review",@"next_action"])
        if (![view[key] isKindOfClass:NSString.class]) return nil;
    NSArray *files = view[@"files"];
    NSNumber *extra = view[@"additional_files"];
    if (![files isKindOfClass:NSArray.class] || files.count > 20 ||
        ![extra isKindOfClass:NSNumber.class] || extra.integerValue < 0) return nil;
    for (id name in files) if (![name isKindOfClass:NSString.class]) return nil;
    return view;
}

static NSTextField *noticeLabel(NSString *text, CGFloat size, NSFontWeight weight, NSColor *color) {
    NSTextField *label = [NSTextField wrappingLabelWithString:text];
    label.font = [NSFont systemFontOfSize:size weight:weight];
    label.textColor = color;
    label.selectable = YES;
    label.maximumNumberOfLines = 0;
    [label setContentCompressionResistancePriority:NSLayoutPriorityDefaultLow forOrientation:NSLayoutConstraintOrientationHorizontal];
    return label;
}

static NSStackView *noticeStack(NSArray<NSView *> *children, CGFloat spacing) {
    NSStackView *stack = [NSStackView stackViewWithViews:children];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = spacing;
    for (NSView *child in children) [child.widthAnchor constraintEqualToAnchor:stack.widthAnchor].active = YES;
    return stack;
}

static NSBox *noticeCard(NSArray<NSView *> *children) {
    NSBox *box = [NSBox new];
    box.boxType = NSBoxCustom;
    box.borderWidth = 1;
    box.borderColor = NSColor.separatorColor;
    box.cornerRadius = 10;
    box.fillColor = NSColor.controlBackgroundColor;
    NSStackView *stack = noticeStack(children, 8);
    NSView *container = box.contentView;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [container addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.topAnchor constraintEqualToAnchor:container.topAnchor constant:12],
        [stack.leadingAnchor constraintEqualToAnchor:container.leadingAnchor constant:14],
        [stack.trailingAnchor constraintEqualToAnchor:container.trailingAnchor constant:-14],
        [stack.bottomAnchor constraintEqualToAnchor:container.bottomAnchor constant:-12],
    ]];
    return box;
}

static NSStackView *noticeSections(NSString *text) {
    NSColor *label = NSColor.labelColor, *secondary = NSColor.secondaryLabelColor;
    NSDictionary *view = noticeView(text);
    if (!view) {
        BOOL checking = [text isEqualToString:loading];
        NSString *explanation = checking || [text isEqualToString:receiverMissing] ? text : missing;
        return noticeStack(@[
            noticeLabel(checking ? @"작업 기록 확인 중" : @"알림을 열 수 없어요", 23, NSFontWeightSemibold, label),
            noticeLabel(explanation, 14, NSFontWeightRegular, secondary),
        ], 12);
    }
    BOOL attention = [view[@"tone"] isEqualToString:@"attention"];
    NSMutableArray<NSView *> *sections = [NSMutableArray array];
    [sections addObject:noticeLabel(view[@"status"], 13, NSFontWeightSemibold,
                                   attention ? label : NSColor.controlAccentColor)];
    if ([view[@"revision"] length])
        [sections addObject:noticeLabel(view[@"revision"], 13, NSFontWeightMedium, secondary)];
    [sections addObject:noticeLabel(view[@"title"], 24, NSFontWeightSemibold, label)];
    [sections addObject:noticeLabel(view[@"result"], 15, NSFontWeightRegular, label)];
    [sections addObject:noticeCard(@[
        noticeLabel(@"문서 변경과 검토판", 13, NSFontWeightSemibold, label),
        noticeLabel(view[@"source_impact"], 14, NSFontWeightRegular, label),
        noticeLabel(view[@"review"], 14, NSFontWeightRegular, label),
    ])];
    NSMutableArray<NSView *> *files = [NSMutableArray arrayWithObject:
        noticeLabel(@"결과 파일", 13, NSFontWeightSemibold, label)];
    for (NSString *name in view[@"files"]) {
        NSTextField *row = noticeLabel(name, 14, NSFontWeightRegular, label);
        row.lineBreakMode = NSLineBreakByCharWrapping;
        [files addObject:row];
    }
    if (files.count == 1)
        [files addObject:noticeLabel(@"이 알림에 표시할 결과 파일이 없습니다.", 13, NSFontWeightRegular, secondary)];
    if ([view[@"additional_files"] integerValue])
        [files addObject:noticeLabel([NSString stringWithFormat:@"파일 %@개가 더 있습니다. 프로젝트에서 확인하세요.",
                                     view[@"additional_files"]], 13, NSFontWeightRegular, secondary)];
    [sections addObject:noticeCard(files)];
    [sections addObject:noticeCard(@[
        noticeLabel(@"다음에 할 일", 13, NSFontWeightSemibold, label),
        noticeLabel(view[@"next_action"], 14, NSFontWeightRegular, label),
    ])];
    return noticeStack(sections, 12);
}

@interface NoticeWindowBody : NSView
@end

@implementation NoticeWindowBody
- (void)drawRect:(NSRect)dirty {
    [NSColor.windowBackgroundColor setFill];
    NSRectFill(dirty);
}
@end

@interface NoticeDocumentView : NSView
@end

@implementation NoticeDocumentView
- (BOOL)isFlipped { return YES; }
@end

@interface WorkWindow : NSObject <NSApplicationDelegate, NSWindowDelegate, UNUserNotificationCenterDelegate>
@property(strong) NSWindow *window;
@property(strong) NSScrollView *scroll;
@property NSUInteger sequence;
@end

@implementation WorkWindow
- (void)applicationWillFinishLaunching:(NSNotification *)note {
    [UNUserNotificationCenter currentNotificationCenter].delegate = self;
}
- (void)makeWindow {
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,640,580)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"Colvia · 맡긴 작업";
    self.window.releasedWhenClosed = NO;
    self.window.contentMinSize = NSMakeSize(350,280);
    self.window.delegate = self;
    NSView *body = [NoticeWindowBody new];
    self.window.contentView = body;
    self.scroll = [NSScrollView new];
    self.scroll.hasVerticalScroller = YES;
    self.scroll.drawsBackground = NO;
    NSButton *close = [NSButton buttonWithTitle:@"닫기" target:self.window action:@selector(performClose:)];
    close.keyEquivalent = @"\033";
    close.bezelColor = NSColor.controlAccentColor;
    NSTextField *footer = noticeLabel(@"이 창은 기록을 보여줍니다. 수락은 프로젝트에서 합니다.",
                                     12, NSFontWeightRegular, NSColor.secondaryLabelColor);
    footer.selectable = NO;
    NSBox *divider = [NSBox new];
    divider.boxType = NSBoxSeparator;
    for (NSView *view in @[self.scroll, close, footer, divider]) {
        view.translatesAutoresizingMaskIntoConstraints = NO;
        [body addSubview:view];
    }
    [close.widthAnchor constraintGreaterThanOrEqualToConstant:80].active = YES;
    [close setContentHuggingPriority:NSLayoutPriorityDefaultHigh forOrientation:NSLayoutConstraintOrientationHorizontal];
    [close setContentCompressionResistancePriority:NSLayoutPriorityRequired forOrientation:NSLayoutConstraintOrientationHorizontal];
    [NSLayoutConstraint activateConstraints:@[
        [self.scroll.topAnchor constraintEqualToAnchor:body.topAnchor],
        [self.scroll.leadingAnchor constraintEqualToAnchor:body.leadingAnchor],
        [self.scroll.trailingAnchor constraintEqualToAnchor:body.trailingAnchor],
        [self.scroll.bottomAnchor constraintEqualToAnchor:divider.topAnchor],
        [divider.leadingAnchor constraintEqualToAnchor:body.leadingAnchor],
        [divider.trailingAnchor constraintEqualToAnchor:body.trailingAnchor],
        [divider.bottomAnchor constraintEqualToAnchor:close.topAnchor constant:-12],
        [close.bottomAnchor constraintEqualToAnchor:body.bottomAnchor constant:-12],
        [close.trailingAnchor constraintEqualToAnchor:body.trailingAnchor constant:-24],
        [footer.leadingAnchor constraintEqualToAnchor:body.leadingAnchor constant:24],
        [footer.trailingAnchor constraintEqualToAnchor:close.leadingAnchor constant:-12],
        [footer.centerYAnchor constraintEqualToAnchor:close.centerYAnchor],
        [footer.topAnchor constraintGreaterThanOrEqualToAnchor:divider.bottomAnchor constant:4],
        [footer.bottomAnchor constraintLessThanOrEqualToAnchor:body.bottomAnchor constant:-4],
    ]];
    self.window.initialFirstResponder = close;
    [self.window center];
}
- (void)present:(NSString *)text {
    NSView *content = [NoticeDocumentView new];
    NSStackView *sections = noticeSections(text);
    sections.translatesAutoresizingMaskIntoConstraints = NO;
    content.translatesAutoresizingMaskIntoConstraints = NO;
    [content addSubview:sections];
    self.scroll.documentView = content;
    [NSLayoutConstraint activateConstraints:@[
        [content.topAnchor constraintEqualToAnchor:self.scroll.contentView.topAnchor],
        [content.leadingAnchor constraintEqualToAnchor:self.scroll.contentView.leadingAnchor],
        [content.widthAnchor constraintEqualToAnchor:self.scroll.contentView.widthAnchor],
        [sections.topAnchor constraintEqualToAnchor:content.topAnchor constant:24],
        [sections.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:24],
        [sections.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-24],
        [sections.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-24],
    ]];
    [self.window.contentView layoutSubtreeIfNeeded];
    [self.scroll.contentView scrollToPoint:NSZeroPoint];
    [self.scroll reflectScrolledClipView:self.scroll.contentView];
    if (self.window.firstResponder == content || self.window.firstResponder == self.window)
        [self.window makeFirstResponder:self.window.initialFirstResponder];
}
- (void)show:(NSString *)event {
    const NSUInteger generation = ++self.sequence;
    if (!self.window) [self makeWindow];
    [self present:loading];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        NSString *value = readDetail(event);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (generation == self.sequence) [self present:value];
        });
    });
}
- (void)windowWillClose:(NSNotification *)note { ++self.sequence; }
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender { return YES; }
- (void)userNotificationCenter:(UNUserNotificationCenter *)center didReceiveNotificationResponse:(UNNotificationResponse *)r
         withCompletionHandler:(void (^)(void))done {
    if (![r.actionIdentifier isEqualToString:@"view"] && ![r.actionIdentifier isEqualToString:UNNotificationDefaultActionIdentifier]) {
        done(); return;
    }
    NSString *event = r.notification.request.content.userInfo[@"id"];
    if (!validID(event) || ![event isEqualToString:r.notification.request.identifier]) event = nil;
    dispatch_async(dispatch_get_main_queue(), ^{ [self show:event]; done(); });
}
@end

static int post(NSString *event) {
    if (event && !validID(event)) return 1;
    if (!receiverReady(NO)) return 3;
    if (LSRegisterURL((__bridge CFURLRef)NSBundle.mainBundle.bundleURL, true) != noErr) return 3;
    if (!receiverReady(YES)) return 3;
    [NSApplication sharedApplication];
    UNUserNotificationCenter *center = [UNUserNotificationCenter currentNotificationCenter];
    UNNotificationAction *action = [UNNotificationAction actionWithIdentifier:@"view" title:@"보기" options:UNNotificationActionOptionForeground];
    [center setNotificationCategories:[NSSet setWithObject:[UNNotificationCategory categoryWithIdentifier:@"work"
        actions:@[action] intentIdentifiers:@[] options:UNNotificationCategoryOptionNone]]];
    __block int result = -1;
    [center requestAuthorizationWithOptions:UNAuthorizationOptionAlert completionHandler:^(BOOL granted,NSError *error) {
        if (!granted || error) { dispatch_async(dispatch_get_main_queue(), ^{ result=1; }); return; }
        if (!event) { dispatch_async(dispatch_get_main_queue(), ^{ result=receiverReady(YES) ? 0 : 3; }); return; }
        UNMutableNotificationContent *content = [UNMutableNotificationContent new];
        content.title = @"Colvia · 맡긴 작업"; content.body = @"맡긴 작업에 확인할 내용이 있습니다. 눌러서 상세를 여세요.";
        content.categoryIdentifier = @"work"; content.userInfo = @{@"id":event};
        UNNotificationRequest *request = [UNNotificationRequest requestWithIdentifier:event content:content
            trigger:[UNTimeIntervalNotificationTrigger triggerWithTimeInterval:2 repeats:NO]];
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!receiverReady(YES)) { result=3; return; }
            [center addNotificationRequest:request withCompletionHandler:^(NSError *err) {
                dispatch_async(dispatch_get_main_queue(), ^{ result=err ? 1 : 0; });
            }];
        });
    }];
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:25];
    while (result < 0 && deadline.timeIntervalSinceNow > 0)
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
    return result == 0 ? 0 : (result == 3 ? 3 : 1);
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc == 2 && strcmp(argv[1],"--check-receiver") == 0) {
            BOOL ready = receiverReady(YES);
            puts(ready ? "Receiver selection matches; actual click is not verified."
                       : "Receiver selection unavailable. Use the project inbox; check the installed notification app.");
            return ready ? 0 : 3;
        }
        if (argc == 2 && strcmp(argv[1],"--authorize") == 0) return post(nil);
        if (argc == 3 && strcmp(argv[1],"--post") == 0)
            return post([NSString stringWithUTF8String:argv[2]]);
        NSApplication *app = NSApplication.sharedApplication;
        WorkWindow * __attribute__((objc_precise_lifetime)) delegate = [WorkWindow new];
        app.delegate = delegate;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular]; [app run];
    }
    return 0;
}
