// The OS supplies only a random event ID. The managed reader supplies all displayed text.
#import <AppKit/AppKit.h>
#import <CoreServices/CoreServices.h>
#import <UserNotifications/UserNotifications.h>
#import <poll.h>
#import <errno.h>
#import <math.h>
#import <unistd.h>
#import <pwd.h>
#import <limits.h>
#import <sys/stat.h>
#import <fcntl.h>
#import <util.h>

static NSApplication *prepareApplication(void) {
    NSApplication *app = NSApplication.sharedApplication;
    NSURL *icon = [NSBundle.mainBundle URLForResource:@"Colvia" withExtension:@"icns"];
    if (icon) {
        NSImage *image = [[NSImage alloc] initWithContentsOfURL:icon];
        if (image) app.applicationIconImage = image;
    }
    return app;
}

static NSString *const missing = @"이 알림의 기록을 열 수 없습니다. 프로젝트 채팅에서 맡긴 작업의 질문이나 결과를 확인해 주세요.";

static NSString *const detailTimeout = @"작업 기록 조회 시간이 초과됐습니다.";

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
        NSTimeInterval left = end - NSProcessInfo.processInfo.systemUptime;
        if (left <= 0) break;
        int ms = (int)fmin(INT_MAX, ceil(left * 1000));
        struct pollfd item = {fd, POLLIN, 0};
        int ready = poll(&item, 1, ms);
        // A signal or an early wakeup must not be reported as a missing result.
        if (ready == 0 || (ready < 0 && errno == EINTR)) continue;
        if (ready < 0 || (item.revents & (POLLERR | POLLNVAL))) break;
        char bytes[8192];
        ssize_t count = read(fd, bytes, sizeof(bytes));
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) { complete = count == 0; break; }
        [data appendBytes:bytes length:(NSUInteger)count];
    }
    // EOF does not prove exit: the reader may close stdout and remain alive.
    while (complete && reader.running && NSProcessInfo.processInfo.systemUptime < end)
        [NSThread sleepForTimeInterval:0.01];
    // Even a successful EOF can be delivered after the deadline.
    if (!complete || reader.running || NSProcessInfo.processInfo.systemUptime >= end) {
        if (reader.running) [reader terminate];
        return NSProcessInfo.processInfo.systemUptime >= end ? detailTimeout : missing;
    }
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if (reader.terminationStatus == 3) return receiverMissing;
    return reader.terminationStatus == 0 && text.length ? text : missing;
}

static NSString *uiText(BOOL korean, NSString *ko, NSString *en) {
    return korean ? ko : en;
}

static NSTask *managedReader(NSArray<NSString *> *arguments) {
    NSURL *bin = NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent;
    NSTask *reader = [NSTask new];
    reader.executableURL = [bin URLByAppendingPathComponent:@"colvia-manage"];
    // The verified receiver can start with no HOME, including when posting.
    NSString *root = bin.URLByDeletingLastPathComponent.path;
    reader.arguments = [@[@"--management-root", root] arrayByAddingObjectsFromArray:arguments];
    return reader;
}

static BOOL readKoreanLanguage(void) {
    if (!receiverReady(YES)) return NO;
    NSString *text = readDetailTask(managedReader(@[@"--json", @"language"]), 3);
    NSData *data = [text dataUsingEncoding:NSUTF8StringEncoding];
    id value = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    return [value isKindOfClass:NSDictionary.class] && [value[@"language"] isEqual:@"ko"];
}

static NSString *readDetail(NSString *event) {
    if (!validID(event)) return missing;
    if (!receiverReady(YES)) return receiverMissing;
    return readDetailTask(managedReader(@[@"notice-detail", @"--event", event, @"--chat-view"]), 25);
}

static NSString *const loading = @"작업 기록을 확인하고 있습니다.";

static NSDictionary *noticeEnvelope(NSString *text) {
    NSData *data = [text dataUsingEncoding:NSUTF8StringEncoding];
    id value = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    return [value isKindOfClass:NSDictionary.class] ? value : nil;
}

static NSDictionary *noticeView(id value) {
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

static BOOL validSession(id value) {
    if (![value isKindOfClass:NSString.class] || [value length] != 36) return NO;
    NSString *session = value;
    NSUUID *parsed = [[NSUUID alloc] initWithUUIDString:session];
    return parsed && [session isEqualToString:parsed.UUIDString.lowercaseString] &&
           [@"89ab" containsString:[session substringWithRange:NSMakeRange(19,1)]];
}

static NSDictionary *noticeChat(id value) {
    if (![value isKindOfClass:NSDictionary.class]) return nil;
    NSDictionary *chat = value;
    NSString *client = chat[@"client"], *dir = chat[@"directory"];
    if (chat.count != 3 || ![@[@"codex-app", @"codex-cli", @"claude-desktop", @"claude-cli"] containsObject:client ?: NSNull.null] ||
        !validSession(chat[@"session_id"]) || ![dir isKindOfClass:NSString.class] ||
        ![dir hasPrefix:@"/"] || dir.length > PATH_MAX ||
        [dir rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) return nil;
    return chat;
}

// These are the fixed, prompt-free arguments of the supported provider entry points.
static NSArray<NSString *> *resumeArguments(NSDictionary *chat) {
    NSString *idValue = chat[@"session_id"], *client = chat[@"client"];
    if ([client isEqualToString:@"codex-cli"]) return @[@"resume", idValue];
    if ([client isEqualToString:@"claude-cli"]) return @[@"--resume", idValue];
    if ([client isEqualToString:@"claude-desktop"]) return @[@"--desktop", @"--resume", idValue];
    return nil;
}

static NSURL *codexThreadURL(NSDictionary *chat) {
    return [NSURL URLWithString:[@"codex://threads/" stringByAppendingString:chat[@"session_id"]]];
}

// A detach or move invalidates the existing button without rerunning the managed reader.
// Linked Git worktree locators need their own verified path before this can admit them.
static NSArray *noticeConnection(NSString *directory) {
    if (![resolvedPath(directory) isEqualToString:directory]) return nil;
    struct stat folder, locator;
    if (lstat(directory.fileSystemRepresentation, &folder) || !S_ISDIR(folder.st_mode)) return nil;
    NSString *path = [directory stringByAppendingPathComponent:@".colvia-link.json"];
    if (lstat(path.fileSystemRepresentation, &locator)) {
        if (errno != ENOENT) return nil;
        path = [directory stringByAppendingPathComponent:@".git/colvia/connection.json"];
        if (lstat(path.fileSystemRepresentation, &locator)) return nil;
    }
    if (!S_ISREG(locator.st_mode) || ![resolvedPath(path) isEqualToString:path]) return nil;
    return @[@(folder.st_dev), @(folder.st_ino), path, @(locator.st_dev), @(locator.st_ino),
             @(locator.st_ctimespec.tv_sec), @(locator.st_ctimespec.tv_nsec), @(locator.st_size)];
}

static BOOL startQuietProcess(NSTask *task) {
    task.standardInput = NSFileHandle.fileHandleWithNullDevice;
    task.standardOutput = NSFileHandle.fileHandleWithNullDevice;
    task.standardError = NSFileHandle.fileHandleWithNullDevice;
    return [task launchAndReturnError:nil];
}

static int waitForProcess(NSTask *task, NSTimeInterval timeout) {
    NSTimeInterval deadline = NSProcessInfo.processInfo.systemUptime + timeout;
    while (task.running && NSProcessInfo.processInfo.systemUptime < deadline)
        [NSThread sleepForTimeInterval:0.02];
    if (task.running) { [task terminate]; return -1; }
    return task.terminationStatus;
}

// Claude's handoff requires a TTY. It takes no prompt, so never write to the master.
static int startDesktopResume(NSTask *task) {
    int master, slave;
    if (openpty(&master, &slave, NULL, NULL, NULL) != 0) return -1;
    if (fcntl(master, F_SETFD, FD_CLOEXEC) < 0 || fcntl(slave, F_SETFD, FD_CLOEXEC) < 0) {
        close(master);
        close(slave);
        return -1;
    }
    NSFileHandle *terminal = [[NSFileHandle alloc] initWithFileDescriptor:slave closeOnDealloc:YES];
    task.standardInput = terminal;
    task.standardOutput = terminal;
    task.standardError = terminal;
    BOOL started = [task launchAndReturnError:nil];
    [terminal closeFile];
    if (!started) { close(master); return -1; }
    return master;
}

static BOOL finishDesktopResume(NSTask *task, int master) {
    NSTimeInterval deadline = NSProcessInfo.processInfo.systemUptime + 12;
    // Drain terminal output without recording it. The user receives only a
    // success/failure instruction and no assertion of exact navigation.
    while (task.running && NSProcessInfo.processInfo.systemUptime < deadline) {
        struct pollfd item = {master, POLLIN, 0};
        int ready = poll(&item, 1, 50);
        if (ready < 0 && errno != EINTR) break;
        if (ready > 0 && (item.revents & POLLIN)) {
            char bytes[4096];
            if (read(master, bytes, sizeof(bytes)) <= 0) break;
        } else if (ready > 0) {
            break;
        }
    }
    int status = waitForProcess(task, MAX(0, deadline - NSProcessInfo.processInfo.systemUptime));
    close(master);
    return status == 0;
}

static BOOL verifiedProvider(NSURL *url, NSString *identifier, NSString *team) {
    if (!url.isFileURL) return NO;
    NSTask *check = [NSTask new];
    check.executableURL = [NSURL fileURLWithPath:@"/usr/bin/codesign"];
    NSString *requirement = [NSString stringWithFormat:
        @"=anchor apple generic and identifier \"%@\" and certificate leaf[subject.OU] = \"%@\"", identifier, team];
    check.arguments = @[@"--verify", @"--strict", @"-R", requirement, url.path];
    return startQuietProcess(check) && waitForProcess(check, 4) == 0;
}

static BOOL qualifiedNoticeClient(NSString *client) {
    // Enable only after exact installed navigation is qualified for this release.
#ifdef COLVIA_NOTICE_RETURN_CODEX_APP_VERIFIED
    if ([client isEqualToString:@"codex-app"]) return YES;
#endif
#ifdef COLVIA_NOTICE_RETURN_CLAUDE_DESKTOP_VERIFIED
    if ([client isEqualToString:@"claude-desktop"]) return YES;
#endif
#ifdef COLVIA_NOTICE_RETURN_CODEX_CLI_VERIFIED
    if ([client isEqualToString:@"codex-cli"]) return YES;
#endif
#ifdef COLVIA_NOTICE_RETURN_CLAUDE_CLI_VERIFIED
    if ([client isEqualToString:@"claude-cli"]) return YES;
#endif
    return NO;
}


// Each explicit click hands Terminal a fixed script. A private, short-lived ticket
// carries the argument values to the selected receiver, never through shell text.
static NSString *terminalTicketRoot(void) {
#ifdef COLVIA_FIXTURE_APP
    return resolvedPath(NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent.path);
#else
    char path[PATH_MAX];
    size_t length = confstr(_CS_DARWIN_USER_TEMP_DIR, path, sizeof(path));
    return length > 0 && length <= sizeof(path) ? resolvedPath(@(path)) : nil;
#endif
}

static NSString *const terminalCommand = @"resume.command";
static NSString *const terminalLauncher = @"launcher";
static NSString *const terminalTarget = @"target.json";

static int openTerminalFolder(NSString *path) {
    int folder = open(path.fileSystemRepresentation,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if (folder < 0) return -1;
    struct stat state;
    if (!fstat(folder,&state) && state.st_uid == getuid() && (state.st_mode & 07777) == 0700) return folder;
    close(folder);
    return -1;
}

static void removeTerminalTicket(NSString *path) {
    int folder = openTerminalFolder(path);
    if (folder < 0) return;
    for (NSString *name in @[terminalTarget,terminalCommand,terminalLauncher])
        unlinkat(folder,name.fileSystemRepresentation,0);
    close(folder);
    rmdir(path.fileSystemRepresentation);
}

static NSString *createTerminalTicket(NSDictionary *chat, BOOL korean) {
    NSString *base = terminalTicketRoot();
    if (!base) return nil;
    char path[PATH_MAX];
    NSString *template = [base stringByAppendingPathComponent:@"colvia-resume.XXXXXXXX"];
    if (strlcpy(path, template.fileSystemRepresentation, sizeof(path)) >= sizeof(path) || !mkdtemp(path)) return nil;
    NSString *folder = @(path);
    NSString *receiver = [expectedReceiver() stringByAppendingPathComponent:@"Contents/MacOS/ColviaWork"];
    NSArray *connection = noticeConnection(chat[@"directory"]);
    NSData *route = connection ? [NSJSONSerialization dataWithJSONObject:@{@"chat":chat,
        @"connection":connection, @"korean":@(korean),
        @"expires":@(NSProcessInfo.processInfo.systemUptime+90)} options:0 error:nil] : nil;
    NSFileManager *files = NSFileManager.defaultManager;
    NSData *script = [@"#!/bin/sh\n"
        "launcher=$(/usr/bin/readlink \"${0%/*}/launcher\") || exit 1\n"
        "exec \"$launcher\" --resume-terminal \"$0\"\n" dataUsingEncoding:NSUTF8StringEncoding];
    if (!receiver || !route.length || route.length > 16384 ||
        symlink(receiver.fileSystemRepresentation,[folder stringByAppendingPathComponent:terminalLauncher].fileSystemRepresentation) ||
        ![files createFileAtPath:[folder stringByAppendingPathComponent:terminalTarget] contents:route
                     attributes:@{NSFilePosixPermissions:@0600}] ||
        ![files createFileAtPath:[folder stringByAppendingPathComponent:terminalCommand] contents:script
                     attributes:@{NSFilePosixPermissions:@0700}]) {
        removeTerminalTicket(folder);
        return nil;
    }
    return folder;
}

static BOOL privateTerminalFile(int f, mode_t mode) {
    struct stat st;
    return f >= 0 && !fstat(f,&st) && st.st_uid == getuid() && (st.st_mode & 07777) == mode &&
        S_ISREG(st.st_mode) && st.st_nlink == 1 && st.st_size > 0 && st.st_size <= 16384;
}

static NSDictionary *takeTerminalTicket(NSString *command) {
    NSString *folder = command.stringByDeletingLastPathComponent;
    if (![command.lastPathComponent isEqual:terminalCommand] ||
        ![folder.stringByDeletingLastPathComponent isEqual:terminalTicketRoot()] ||
        ![folder.lastPathComponent hasPrefix:@"colvia-resume."] ||
        ![resolvedPath(folder) isEqual:folder]) return nil;
    int home = openTerminalFolder(folder);
    if (home < 0) return nil;
    int ticket = openat(home,terminalTarget.fileSystemRepresentation,O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
    NSDictionary *route = nil;
    BOOL consumed = privateTerminalFile(ticket,0600) && unlinkat(home,terminalTarget.fileSystemRepresentation,0) == 0;
    if (consumed) {
        char bytes[16385];
        ssize_t length = read(ticket,bytes,sizeof(bytes));
        if (length > 0 && length <= 16384) {
            NSData *data = [NSData dataWithBytes:bytes length:(NSUInteger)length];
            id decoded = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            if ([decoded isKindOfClass:NSDictionary.class]) route = decoded;
        }
        unlinkat(home,terminalCommand.fileSystemRepresentation,0);
        unlinkat(home,terminalLauncher.fileSystemRepresentation,0);
    }
    if (ticket >= 0) close(ticket);
    close(home);
    if (consumed) rmdir(folder.fileSystemRepresentation);
    return route;
}

static NSString *terminalProvider(NSString *client) {
    BOOL codex = [client isEqual:@"codex-cli"];
    NSString *exe = codex ? @"codex" : @"claude";
    struct passwd user, *found = NULL;
    char storage[65536];
    if (getpwuid_r(getuid(),&user,storage,sizeof(storage),&found) || !found || !user.pw_dir) return nil;
    NSString *home = @(user.pw_dir);
    NSMutableOrderedSet<NSString *> *directories = [NSMutableOrderedSet orderedSet];
    NSString *path = NSProcessInfo.processInfo.environment[@"PATH"];
    if (path) [directories addObjectsFromArray:[path componentsSeparatedByString:@":"]];
    [directories addObjectsFromArray:@[[home stringByAppendingPathComponent:@".local/bin"], @"/opt/homebrew/bin", @"/usr/local/bin"]];
    for (NSString *directory in directories) {
        if (![directory hasPrefix:@"/"]) continue;
        NSString *candidate = resolvedPath([directory stringByAppendingPathComponent:exe]);
        if (codex && [candidate hasSuffix:@"/lib/node_modules/@openai/codex/bin/codex.js"]) {
            NSString *package = candidate.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent;
            candidate = resolvedPath([package stringByAppendingPathComponent:
                 @"node_modules/@openai/codex-darwin-arm64/vendor/aarch64-apple-darwin/bin/codex"]);
        }
        if (!candidate || (codex && ![candidate.lastPathComponent isEqual:exe]) ||
            access(candidate.fileSystemRepresentation,X_OK)) continue;
        if (verifiedProvider([NSURL fileURLWithPath:candidate], codex ? @"codex" : @"com.anthropic.claude-code",
                             codex ? @"2DC432GLL2" : @"Q6L2SF6YDW")) return candidate;
    }
    return nil;
}

static int resumeInTerminal(NSString *command) {
    if (getuid() != geteuid() || !isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO) || !receiverReady(YES)) return 3;
    NSDictionary *route = takeTerminalTicket(command);
    NSDictionary *chat = noticeChat(route[@"chat"]);
    NSArray *connection = route[@"connection"];
    NSNumber *expires = route[@"expires"];
    BOOL korean = [route[@"korean"] isEqual:@YES];
    if (chat && qualifiedNoticeClient(chat[@"client"]) && [chat[@"client"] hasSuffix:@"-cli"] &&
        [expires isKindOfClass:NSNumber.class] && expires.doubleValue > NSProcessInfo.processInfo.systemUptime &&
        expires.doubleValue <= NSProcessInfo.processInfo.systemUptime+90 &&
        [connection isKindOfClass:NSArray.class] && [noticeConnection(chat[@"directory"]) isEqual:connection]) {
        NSString *provider = terminalProvider(chat[@"client"]);
        NSArray *args = resumeArguments(chat);
        if (provider && args.count == 2 && expires.doubleValue > NSProcessInfo.processInfo.systemUptime &&
            [noticeConnection(chat[@"directory"]) isEqual:connection]) {
            int project = open([chat[@"directory"] fileSystemRepresentation],O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
            if (project >= 0) {
                struct stat st;
                BOOL sameFolder = !fstat(project,&st) &&
                    [connection[0] isEqual:@(st.st_dev)] && [connection[1] isEqual:@(st.st_ino)] && fchdir(project) == 0;
                close(project);
                if (sameFolder) {
                    const char *argv[] = {provider.fileSystemRepresentation,[args[0] UTF8String],[args[1] UTF8String],NULL};
                    execv(argv[0],(char *const *)argv);
                }
            }
        }
    }
    fputs(uiText(korean,@"원래 대화를 열지 못했습니다. 평소 도구에서 해당 프로젝트의 대화를 직접 열거나 알림 상세에서 Work를 확인하세요.\n",
                @"Could not resume the original chat. Open it from your agent or use the Work details in the notification.\n").UTF8String,stderr);
    return 1;
}

static void launchNoticeChat(NSDictionary *chat, BOOL korean, void (^commit)(dispatch_block_t), void (^done)(BOOL)) {
    NSString *client = chat[@"client"];
    NSWorkspace *workspace = NSWorkspace.sharedWorkspace;
    if ([client hasSuffix:@"-cli"]) {
        NSURL *app = [workspace URLForApplicationWithBundleIdentifier:@"com.apple.Terminal"];
        if (![resolvedPath(app.path) isEqual:@"/System/Applications/Utilities/Terminal.app"]) { done(NO); return; }
        commit(^{
            NSString *folder = createTerminalTicket(chat,korean);
            if (!folder) { done(NO); return; }
            NSURL *script = [NSURL fileURLWithPath:[folder stringByAppendingPathComponent:terminalCommand]];
            [workspace openURLs:@[script] withApplicationAtURL:app
                  configuration:[NSWorkspaceOpenConfiguration configuration]
                completionHandler:^(NSRunningApplication *opened, NSError *error) {
                    if (error || !opened) removeTerminalTicket(folder);
                    done(!error && opened != nil);
                }];
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,90*NSEC_PER_SEC),dispatch_get_main_queue(),^{
                removeTerminalTicket(folder);
            });
        });
        return;
    }
    if ([client isEqualToString:@"codex-app"]) {
        NSString *identifier = @"com.openai.codex";
        NSURL *app = [workspace URLForApplicationWithBundleIdentifier:identifier];
        if (!verifiedProvider(app, identifier, @"2DC432GLL2")) { done(NO); return; }
        commit(^{
            [workspace openURLs:@[codexThreadURL(chat)] withApplicationAtURL:app
                  configuration:[NSWorkspaceOpenConfiguration configuration]
                completionHandler:^(NSRunningApplication *opened, NSError *error) {
                    done(!error && opened != nil);
                }];
        });
        return;
    }
    if ([client isEqualToString:@"claude-desktop"]) {
        NSString *identifier = @"com.anthropic.claudefordesktop";
        NSURL *app = [workspace URLForApplicationWithBundleIdentifier:identifier];
        if (!verifiedProvider(app, identifier, @"Q6L2SF6YDW")) { done(NO); return; }
        struct passwd account, *found = NULL;
        char buffer[65536];
        if (getpwuid_r(getuid(), &account, buffer, sizeof(buffer), &found) || !found || !account.pw_dir) {
            done(NO); return;
        }
        NSString *home = [NSString stringWithUTF8String:account.pw_dir];
        NSString *path = resolvedPath([home stringByAppendingPathComponent:@".local/bin/claude"]);
        if (!path || ![path hasPrefix:[home stringByAppendingPathComponent:@".local/share/claude/versions/"]]) {
            done(NO); return;
        }
        NSURL *tool = [NSURL fileURLWithPath:path];
        if (!verifiedProvider(tool, @"com.anthropic.claude-code", @"Q6L2SF6YDW")) { done(NO); return; }
        NSTask *resume = [NSTask new];
        resume.executableURL = tool;
        resume.currentDirectoryURL = [NSURL fileURLWithPath:chat[@"directory"] isDirectory:YES];
        resume.arguments = resumeArguments(chat);
        commit(^{
            int terminal = startDesktopResume(resume);
            if (terminal < 0) { done(NO); return; }
            dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
                done(finishDesktopResume(resume, terminal));
            });
        });
        return;
    }
    done(NO);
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

static NSStackView *noticeSections(NSString *text, NSDictionary *view, BOOL korean) {
    NSColor *label = NSColor.labelColor, *secondary = NSColor.secondaryLabelColor;
    if (!view) {
        if ([text isEqualToString:loading])
            return noticeStack(@[noticeLabel(uiText(korean, @"작업 기록 확인 중", @"Checking the Work record…"),
                                            23, NSFontWeightSemibold, label)], 12);
        NSString *reason;
        if ([text isEqualToString:receiverMissing]) {
            reason = uiText(korean, @"설치된 알림 앱과의 연결을 확인할 수 없습니다.",
                                     @"Colvia could not verify the installed notification app.");
        } else if ([text isEqualToString:detailTimeout]) {
            reason = uiText(korean, detailTimeout, @"Colvia timed out while reading the Work record.");
        } else {
            reason = uiText(korean, @"이 알림에 연결된 작업 기록을 읽을 수 없습니다.",
                                     @"Colvia could not read the Work record linked to this notification.");
        }
        return noticeStack(@[
            noticeLabel(uiText(korean, @"알림을 열 수 없어요", @"Could not open this notification"), 23, NSFontWeightSemibold, label),
            noticeLabel(reason, 14, NSFontWeightRegular, label),
            noticeLabel(uiText(korean, @"이 알림을 여는 동안 파일을 변경하지 않았습니다.",
                               @"Opening this notification did not change any files."), 14, NSFontWeightRegular, secondary),
            noticeLabel(uiText(korean, @"프로젝트에서 작업 결과를 확인해 주세요.",
                               @"Check the Work result in your project."), 14, NSFontWeightRegular, label),
        ], 10);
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
        noticeLabel(uiText(korean, @"문서 변경과 검토판", @"Document changes and review version"), 13, NSFontWeightSemibold, label),
        noticeLabel(view[@"source_impact"], 14, NSFontWeightRegular, label),
        noticeLabel(view[@"review"], 14, NSFontWeightRegular, label),
    ])];
    NSMutableArray<NSView *> *files = [NSMutableArray arrayWithObject:
        noticeLabel(uiText(korean, @"결과 파일", @"Result files"), 13, NSFontWeightSemibold, label)];
    for (NSString *name in view[@"files"]) {
        NSTextField *row = noticeLabel(name, 14, NSFontWeightRegular, label);
        row.lineBreakMode = NSLineBreakByCharWrapping;
        [files addObject:row];
    }
    if ([view[@"additional_files"] integerValue]) {
        NSString *format = uiText(korean, @"파일 %@개가 더 있습니다. 프로젝트에서 확인하세요.",
                                  @"Additional files in the project: %@.");
        NSString *overflow = [NSString stringWithFormat:format, view[@"additional_files"]];
        [files addObject:noticeLabel(overflow, 13, NSFontWeightRegular, secondary)];
    }
    if (files.count > 1) [sections addObject:noticeCard(files)];
    [sections addObject:noticeCard(@[
        noticeLabel(uiText(korean, @"다음에 할 일", @"What to do next"), 13, NSFontWeightSemibold, label),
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

static NSString *noticeEventIdentifier(UNNotificationRequest *request) {
    NSString *event = request.content.userInfo[@"id"];
    return [request.content.categoryIdentifier isEqualToString:@"work"] &&
        validID(event) && [event isEqualToString:request.identifier] ? event : nil;
}

@interface WorkWindow : NSObject <NSApplicationDelegate, NSWindowDelegate, UNUserNotificationCenterDelegate>
@property(strong) NSWindow *window;
@property(strong) NSScrollView *scroll;
@property(strong) NSButton *closeButton;
@property(strong) NSBox *chatFeedback;
@property(copy) NSString *noticeEvent;
@property(copy) NSDictionary *chat;
@property(copy) NSArray *chatConnection;
@property(strong) NSButton *chatButton;
@property(strong) NSTextField *chatStatus;
@property BOOL korean;
@property NSUInteger sequence;
@property BOOL sizingDetail;
@property BOOL userSizedDetail;
@end

@implementation WorkWindow
- (void)applicationWillFinishLaunching:(NSNotification *)note {
    [UNUserNotificationCenter currentNotificationCenter].delegate = self;
}
- (void)makeWindow {
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,640,580)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.releasedWhenClosed = NO;
    self.window.contentMinSize = NSMakeSize(350,190);
    self.window.delegate = self;
    NSView *body = [NoticeWindowBody new];
    self.window.contentView = body;
    self.scroll = [NSScrollView new];
    self.scroll.hasVerticalScroller = YES;
    self.scroll.drawsBackground = NO;
    NSButton *close = [NSButton buttonWithTitle:@"" target:self.window action:@selector(performClose:)];
    self.closeButton = close;
    close.keyEquivalent = @"\033";
    close.bezelColor = NSColor.controlAccentColor;
    self.chatButton = [NSButton buttonWithTitle:@"" target:self action:@selector(openOriginalChat:)];
    self.chatButton.bezelStyle = NSBezelStyleRounded;
    self.chatButton.hidden = YES;
    NSStackView *actions = [NSStackView stackViewWithViews:@[close, self.chatButton]];
    actions.orientation = NSUserInterfaceLayoutOrientationHorizontal;
    actions.alignment = NSLayoutAttributeCenterY;
    actions.spacing = 8;
    NSBox *divider = [NSBox new];
    divider.boxType = NSBoxSeparator;
    for (NSView *view in @[self.scroll, actions, divider]) {
        view.translatesAutoresizingMaskIntoConstraints = NO;
        [body addSubview:view];
    }
    [close.widthAnchor constraintGreaterThanOrEqualToConstant:80].active = YES;
    for (NSButton *button in @[close, self.chatButton])
        [button setContentCompressionResistancePriority:NSLayoutPriorityRequired forOrientation:NSLayoutConstraintOrientationHorizontal];
    [NSLayoutConstraint activateConstraints:@[
        [self.scroll.topAnchor constraintEqualToAnchor:body.topAnchor],
        [self.scroll.leadingAnchor constraintEqualToAnchor:body.leadingAnchor],
        [self.scroll.trailingAnchor constraintEqualToAnchor:body.trailingAnchor],
        [self.scroll.bottomAnchor constraintEqualToAnchor:divider.topAnchor],
        [divider.leadingAnchor constraintEqualToAnchor:body.leadingAnchor],
        [divider.trailingAnchor constraintEqualToAnchor:body.trailingAnchor],
        [divider.bottomAnchor constraintEqualToAnchor:actions.topAnchor constant:-10],
        [actions.bottomAnchor constraintEqualToAnchor:body.bottomAnchor constant:-12],
        [actions.leadingAnchor constraintGreaterThanOrEqualToAnchor:body.leadingAnchor constant:24],
        [actions.trailingAnchor constraintEqualToAnchor:body.trailingAnchor constant:-24],
    ]];
    self.window.initialFirstResponder = close;
    [self.window center];
}
- (void)present:(NSString *)text {
    self.window.title = uiText(self.korean, @"Colvia · 작업", @"Colvia · Work");
    self.closeButton.title = uiText(self.korean, @"닫기", @"Close");
    [self clearChat];
    NSView *content = [NoticeDocumentView new];
    NSDictionary *payload = noticeEnvelope(text);
    NSDictionary *view = noticeView(payload[@"view"]);
    NSDictionary *chat = view ? noticeChat(payload[@"chat"]) : nil;
    NSStackView *sections = noticeSections(text, view, self.korean);
    if (chat) [self addChat:chat toSections:sections];
    if (view) {
        NSTextField *note = noticeLabel(uiText(self.korean, @"결과 수락은 프로젝트에서 합니다.",
            @"Accept the result in the project."), 12, NSFontWeightRegular, NSColor.secondaryLabelColor);
        note.selectable = NO;
        [sections addArrangedSubview:note];
        [note.widthAnchor constraintEqualToAnchor:sections.widthAnchor].active = YES;
    }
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
    if (!self.userSizedDetail && ![text isEqualToString:loading])
        [self fitDetail:sections withRecord:view != nil];
    [self.scroll.contentView scrollToPoint:NSZeroPoint];
    [self.scroll reflectScrolledClipView:self.scroll.contentView];
    if (self.window.firstResponder == content || self.window.firstResponder == self.window)
        [self.window makeFirstResponder:self.window.initialFirstResponder];
}
- (void)fitDetail:(NSView *)sections withRecord:(BOOL)withRecord {
    NSRect area = (self.window.screen ?: NSScreen.mainScreen).visibleFrame;
    CGFloat maximum = (area.size.height > 100) ? MIN(620, area.size.height - 64) : 620;
    NSSize size = self.window.contentView.bounds.size;
    CGFloat footer = size.height - self.scroll.frame.size.height;
    CGFloat height = ceil(NSHeight(sections.frame) + 48 + footer);
    height = MIN(maximum, MAX(withRecord ? 320 : 190, height));
    if (fabs(height - size.height) <= 1) return;
    self.sizingDetail = YES;
    NSRect frame = self.window.frame;
    [self.window setContentSize:NSMakeSize(size.width, height)];
    CGFloat top = NSMaxY(frame);
    if (NSHeight(area) > 100)
        top = MIN(NSMaxY(area), MAX(top, NSMinY(area) + NSHeight(self.window.frame)));
    [self.window setFrameTopLeftPoint:NSMakePoint(NSMinX(frame), top)];
    [self.window.contentView layoutSubtreeIfNeeded];
    self.sizingDetail = NO;
}
- (void)windowDidResize:(NSNotification *)note {
    if (!self.sizingDetail) self.userSizedDetail = YES;
}
- (void)clearChat {
    self.chat = nil;
    self.chatConnection = nil;
    self.chatButton.enabled = NO;
    self.chatButton.hidden = YES;
    self.chatButton.bezelColor = nil;
    self.closeButton.bezelColor = NSColor.controlAccentColor;
    self.chatFeedback = nil;
    self.chatStatus = nil;
}
- (NSString *)chatFallback {
    return uiText(self.korean,
        @"원래 대화를 직접 여세요. 대화를 찾을 수 없다면 같은 프로젝트의 다른 대화에서 이 Work를 열 수 있습니다.",
        @"Open the original chat in your agent. If you cannot find it, open this Work from another chat in the same project.");
}
- (BOOL)qualifiesChat:(NSDictionary *)chat {
    return qualifiedNoticeClient(chat[@"client"]);
}
- (void)launchChat:(NSDictionary *)chat commit:(void (^)(dispatch_block_t))commit completion:(void (^)(BOOL))done {
    launchNoticeChat(chat, self.korean, commit, done);
}
- (void)addChat:(NSDictionary *)chat toSections:(NSStackView *)sections {
    self.chatStatus = noticeLabel(@"", 13, NSFontWeightRegular, NSColor.secondaryLabelColor);
    self.chatStatus.selectable = NO;
    self.chatFeedback = noticeCard(@[self.chatStatus]);
    [sections addArrangedSubview:self.chatFeedback];
    [self.chatFeedback.widthAnchor constraintEqualToAnchor:sections.widthAnchor].active = YES;
    self.chatConnection = noticeConnection(chat[@"directory"]);
    if (!self.chatConnection || ![self qualifiesChat:chat]) {
        self.chatStatus.stringValue = [self chatFallback];
        return;
    }
    self.chat = chat;
    NSString *title = [chat[@"client"] hasSuffix:@"-cli"]
        ? uiText(self.korean, @"터미널에서 이어 열기", @"Resume in terminal")
        : uiText(self.korean, @"원래 대화 열기", @"Open original chat");
    self.chatButton.title = title;
    self.chatButton.enabled = YES;
    self.chatButton.hidden = NO;
    self.chatButton.bezelColor = NSColor.controlAccentColor;
    self.closeButton.bezelColor = nil;
    self.chatFeedback.hidden = YES;
}
- (void)openOriginalChat:(NSButton *)button {
    if (button != self.chatButton || !button.enabled || !self.chat || !validID(self.noticeEvent)) return;
    button.enabled = NO;
    button.bezelColor = nil;
    self.closeButton.bezelColor = NSColor.controlAccentColor;
    const NSUInteger generation = self.sequence;
    NSDictionary *chat = self.chat;
    NSArray *connection = self.chatConnection;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        void (^finish)(BOOL) = ^(BOOL requested) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (generation != self.sequence || self.chat != chat) return;
                self.chatStatus.stringValue = requested
                    ? uiText(self.korean,
                        @"열린 대화를 확인하세요. 열리지 않았다면 같은 프로젝트의 다른 대화에서 이 Work를 조회하세요.",
                        @"Check the chat that opened. If it did not open, view this Work in another chat in the same project.")
                    : [self chatFallback];
                self.chatFeedback.hidden = NO;
            });
        };
        void (^commit)(dispatch_block_t) = ^(dispatch_block_t action) {
            dispatch_async(dispatch_get_main_queue(), ^{
                // The provider may have taken time to verify. Bind the actual
                // launch to the still-displayed event and current connection.
                if (generation != self.sequence || self.chat != chat) return;
                if (!receiverReady(YES) || ![noticeConnection(chat[@"directory"]) isEqual:connection]) {
                    finish(NO); return;
                }
                action();
            });
        };
        [self launchChat:chat commit:commit completion:finish];
    });
}
- (void)show:(NSString *)event {
    const NSUInteger generation = ++self.sequence;
    self.noticeEvent = event;
    [self clearChat];
    if (self.window.visible) self.scroll.documentView = nil;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        BOOL korean = readKoreanLanguage();
        dispatch_async(dispatch_get_main_queue(), ^{
            if (generation != self.sequence) return;
            self.korean = korean;
            // Notification posting and launch stay in agent mode until a detail is opened.
            if (NSApp.activationPolicy != NSApplicationActivationPolicyRegular)
                [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
            if (!self.window) [self makeWindow];
            [self present:loading];
            [self.window makeKeyAndOrderFront:nil];
            [NSApp activateIgnoringOtherApps:YES];
        });
        NSString *value = readDetail(event);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (generation == self.sequence) [self present:value];
        });
    });
}
- (void)windowWillClose:(NSNotification *)note {
    ++self.sequence;
    self.noticeEvent = nil;
    [self clearChat];
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender { return YES; }
- (void)userNotificationCenter:(UNUserNotificationCenter *)center willPresentNotification:(UNNotification *)notice
         withCompletionHandler:(void (^)(UNNotificationPresentationOptions))done {
    UNNotificationRequest *request = notice.request;
    BOOL workNotice = noticeEventIdentifier(request) != nil;
    done(workNotice ? UNNotificationPresentationOptionBanner | UNNotificationPresentationOptionList : 0);
}
- (void)userNotificationCenter:(UNUserNotificationCenter *)center didReceiveNotificationResponse:(UNNotificationResponse *)r
         withCompletionHandler:(void (^)(void))done {
    BOOL opensDetail = [r.actionIdentifier isEqualToString:@"view"] ||
        [r.actionIdentifier isEqualToString:UNNotificationDefaultActionIdentifier];
    NSString *event = opensDetail ? noticeEventIdentifier(r.notification.request) : nil;
    if (!event) {
        done();
        // A cold launch for an invalid response has no window to close. Leave
        // any active or concurrently queued valid response alone.
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            if (!self.window && !self.noticeEvent) [NSApp terminate:nil];
        });
        return;
    }
    dispatch_async(dispatch_get_main_queue(), ^{ [self show:event]; done(); });
}
@end

static UNMutableNotificationContent *noticeBanner(NSString *event, BOOL korean) {
    UNMutableNotificationContent *content = [UNMutableNotificationContent new];
    // The compact system banner and the single Notification Center card can show only the app icon.
    content.title = uiText(korean, @"Colvia · 맡긴 작업을 확인해 주세요", @"Colvia · Review your Work");
    content.body = uiText(korean, @"알림을 열면 작업 상태와 다음에 할 일을 볼 수 있어요.",
                         @"Open this notification to see the status and next steps.");
    content.categoryIdentifier = @"work";
    content.userInfo = @{@"id":event};
    return content;
}

enum { NoticeFailure = 1, NoticeReceiverUnverified = 3, NoticeRegistrationFailed = 4,
       NoticePermissionDenied = 5, NoticeAuthorizationTimeout = 6, NoticePermissionUndecided = 7 };

static int permissionStatus(UNAuthorizationStatus status) {
    if (status == UNAuthorizationStatusAuthorized || status == UNAuthorizationStatusProvisional) return 0;
    if (status == UNAuthorizationStatusDenied) return NoticePermissionDenied;
    if (status == UNAuthorizationStatusNotDetermined) return NoticePermissionUndecided;
    return NoticeFailure;
}

static int waitForNoticeResult(const int *result, NSTimeInterval seconds, int timeoutResult) {
    NSProcessInfo *process = NSProcessInfo.processInfo;
    NSTimeInterval deadline = process.systemUptime + seconds;
    while (*result < 0 && process.systemUptime < deadline)
        [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
    return *result < 0 ? timeoutResult : *result;
}

static int authorizeNotice(void) {
    if (!receiverReady(NO)) return NoticeReceiverUnverified;
    if (LSRegisterURL((__bridge CFURLRef)NSBundle.mainBundle.bundleURL, true) != noErr)
        return NoticeRegistrationFailed;
    if (!receiverReady(YES)) return NoticeReceiverUnverified;
    prepareApplication();
    UNUserNotificationCenter *center = UNUserNotificationCenter.currentNotificationCenter;
    __block int result = -1;
    [center requestAuthorizationWithOptions:UNAuthorizationOptionAlert completionHandler:^(BOOL granted, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (error) result = NoticeFailure;
            else if (!granted) result = NoticePermissionDenied;
            else result = receiverReady(YES) ? 0 : NoticeReceiverUnverified;
        });
    }];
    return waitForNoticeResult(&result, 25, NoticeAuthorizationTimeout);
}

static NSString *settingName(UNNotificationSetting setting) {
    switch (setting) {
        case UNNotificationSettingEnabled: return @"enabled";
        case UNNotificationSettingDisabled: return @"disabled";
        case UNNotificationSettingNotSupported: return @"not-supported";
    }
    return @"unknown";
}

static NSString *styleName(UNAlertStyle style) {
    switch (style) {
        case UNAlertStyleNone: return @"none";
        case UNAlertStyleBanner: return @"banner";
        case UNAlertStyleAlert: return @"alert";
    }
    return @"unknown";
}

static BOOL writeNotificationSettings(UNNotificationSettings *settings) {
    NSString *authorization = @"unknown";
    switch (settings.authorizationStatus) {
        case UNAuthorizationStatusAuthorized: authorization = @"authorized"; break;
        case UNAuthorizationStatusProvisional: authorization = @"provisional"; break;
        case UNAuthorizationStatusDenied: authorization = @"denied"; break;
        case UNAuthorizationStatusNotDetermined: authorization = @"not-determined"; break;
        default: break;
    }
    NSData *raw = [NSJSONSerialization dataWithJSONObject:@{
        @"version": @1, @"authorization": authorization,
        @"alert_setting": settingName(settings.alertSetting),
        @"alert_style": styleName(settings.alertStyle),
        @"notification_center_setting": settingName(settings.notificationCenterSetting)
    } options:0 error:nil];
    return raw && fwrite(raw.bytes, 1, raw.length, stdout) == raw.length && fputc('\n', stdout) != EOF;
}

static int observeOrPostNotice(NSString *event, BOOL describeSettings) {
    if (event && !validID(event)) return NoticeFailure;
    if (!receiverReady(YES)) {
        // An actual send can restore registration of the verified canonical app.
        // The standalone status query never changes Launch Services.
        if (!event || !receiverReady(NO) ||
            LSRegisterURL((__bridge CFURLRef)NSBundle.mainBundle.bundleURL, true) != noErr ||
            !receiverReady(YES)) return NoticeReceiverUnverified;
    }
    prepareApplication();
    UNUserNotificationCenter *center = UNUserNotificationCenter.currentNotificationCenter;
    __block int result = -1;
    [center getNotificationSettingsWithCompletionHandler:^(UNNotificationSettings *settings) {
        dispatch_async(dispatch_get_main_queue(), ^{
            result = settings ? permissionStatus(settings.authorizationStatus) : NoticeFailure;
            if (describeSettings && (result == 0 || result == NoticePermissionDenied || result == NoticePermissionUndecided)) {
                if (!receiverReady(YES)) result = NoticeReceiverUnverified;
                else if (!writeNotificationSettings(settings)) result = NoticeFailure;
                return;
            }
            if (result != 0) return;
            if (!receiverReady(YES)) { result = NoticeReceiverUnverified; return; }
            if (!event) return;

            BOOL korean = readKoreanLanguage();
            UNNotificationAction *action = [UNNotificationAction actionWithIdentifier:@"view"
                title:uiText(korean, @"보기", @"View") options:UNNotificationActionOptionForeground];
            [center setNotificationCategories:[NSSet setWithObject:[UNNotificationCategory categoryWithIdentifier:@"work"
                actions:@[action] intentIdentifiers:@[] options:UNNotificationCategoryOptionNone]]];
            UNNotificationRequest *request = [UNNotificationRequest requestWithIdentifier:event
                content:noticeBanner(event, korean)
                trigger:[UNTimeIntervalNotificationTrigger triggerWithTimeInterval:2 repeats:NO]];
            result = -1;
            [center addNotificationRequest:request withCompletionHandler:^(NSError *error) {
                dispatch_async(dispatch_get_main_queue(), ^{ result = error ? NoticeFailure : 0; });
            }];
        });
    }];
    return waitForNoticeResult(&result, event ? 25 : 5, NoticeFailure);
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc == 2 && strcmp(argv[1],"--check-receiver") == 0) {
            BOOL ready = receiverReady(YES);
            if (getenv("COLVIA_RECEIVER_STATUS_ONLY")) return ready ? 0 : 3;
            BOOL korean = ready && readKoreanLanguage();
            NSString *status = ready
                ? uiText(korean, @"설치한 알림 앱과 연결이 일치합니다. 실제 알림은 눌러서 확인하세요.",
                                @"Receiver selection matches. Open a notification to check the actual click.")
                : uiText(korean, receiverMissing, @"Receiver selection is unavailable. Use the project inbox and check the installed notification app.");
            puts(status.UTF8String);
            return ready ? 0 : 3;
        }
        if (argc == 3 && strcmp(argv[1],"--resume-terminal") == 0)
            return resumeInTerminal([NSString stringWithUTF8String:argv[2]]);
        if (argc == 2 && strcmp(argv[1],"--authorize") == 0) return authorizeNotice();
        if (argc == 2 && strcmp(argv[1],"--authorization-status") == 0) return observeOrPostNotice(nil, NO);
        if (argc == 2 && strcmp(argv[1],"--notification-settings") == 0) return observeOrPostNotice(nil, YES);
        if (argc == 3 && strcmp(argv[1],"--post") == 0) {
            NSString *event = [NSString stringWithUTF8String:argv[2]];
            return event ? observeOrPostNotice(event, NO) : NoticeFailure;
        }
        NSApplication *app = prepareApplication();
        WorkWindow * __attribute__((objc_precise_lifetime)) delegate = [WorkWindow new];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
