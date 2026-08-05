#include "semacad_updater.h"

#import <AppKit/AppKit.h>
#import <Sparkle/Sparkle.h>

#include <dlfcn.h>
#include <mach-o/dyld.h>

#include <string>
#include <vector>

namespace {
std::string gLastError;

bool requireMainThread()
{
    if ([NSThread isMainThread]) {
        return true;
    }
    gLastError = "Sparkle bridge must be called on the main thread";
    return false;
}

NSBundle *validatedApplicationBundleAtOrAbovePath(NSString *path)
{
    if (path.length == 0) {
        return nil;
    }

    NSString *canonicalPath = path.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    BOOL isDirectory = NO;
    BOOL exists = [[NSFileManager defaultManager]
        fileExistsAtPath:canonicalPath
             isDirectory:&isDirectory];
    NSURL *cursor = [NSURL fileURLWithPath:canonicalPath isDirectory:exists && isDirectory];
    if (!exists || !isDirectory) {
        cursor = cursor.URLByDeletingLastPathComponent;
    }

    while (cursor.path.length > 1) {
        if ([cursor.pathExtension caseInsensitiveCompare:@"app"] == NSOrderedSame) {
            NSBundle *bundle = [NSBundle bundleWithURL:cursor];
            NSString *identifier = bundle.bundleIdentifier;
            NSString *build = [[bundle objectForInfoDictionaryKey:@"CFBundleVersion"] description];
            if (identifier.length > 0 && build.length > 0) {
                return bundle;
            }
        }
        cursor = cursor.URLByDeletingLastPathComponent;
    }
    return nil;
}

NSBundle *semaCADHostBundle()
{
    // The Qt launcher replaces the conventional Contents/MacOS process with
    // semaCAD's inner CAD executable. Resolve the image that contains this
    // bridge first; it remains inside Contents/Frameworks regardless of which
    // executable currently owns the process.
    Dl_info imageInfo = {};
    if (dladdr(reinterpret_cast<const void *>(&semaCADHostBundle), &imageInfo) != 0
        && imageInfo.dli_fname != nullptr) {
        NSBundle *bundle = validatedApplicationBundleAtOrAbovePath(
            [NSString stringWithUTF8String:imageInfo.dli_fname]
        );
        if (bundle != nil) {
            return bundle;
        }
    }

    // Keep the actual process image as a defensive fallback for unusual test
    // loaders where dladdr cannot report the bridge image.
    uint32_t executableSize = 0;
    _NSGetExecutablePath(nullptr, &executableSize);
    if (executableSize > 0) {
        std::vector<char> executable(executableSize);
        if (_NSGetExecutablePath(executable.data(), &executableSize) == 0) {
            NSBundle *bundle = validatedApplicationBundleAtOrAbovePath(
                [NSString stringWithUTF8String:executable.data()]
            );
            if (bundle != nil) {
                return bundle;
            }
        }
    }

    // argv[0] is intentionally last: the launcher is allowed to rewrite it.
    return validatedApplicationBundleAtOrAbovePath(
        [NSProcessInfo processInfo].arguments.firstObject
    );
}

bool bundleHasIdentityAndBuild(NSBundle *bundle)
{
    if (bundle == nil) {
        return false;
    }
    NSString *identifier = bundle.bundleIdentifier;
    NSString *build = [[bundle objectForInfoDictionaryKey:@"CFBundleVersion"] description];
    return identifier.length > 0 && build.length > 0;
}

NSBundle *semaCADRunningApplicationBundle(NSBundle *hostBundle)
{
    // semaCAD's outer bundle is the update target, but FreeCAD's launcher
    // transfers execution to Contents/Resources/bin/freecad. AppKit therefore
    // identifies the live process with that inner runtime bundle. Sparkle must
    // wait for the bundle that actually owns the process; otherwise it sees no
    // running application and installs without invoking the dirty-document
    // postpone delegate.
    NSBundle *runtimeBundle = [NSBundle mainBundle];
    if (!bundleHasIdentityAndBuild(hostBundle) || !bundleHasIdentityAndBuild(runtimeBundle)) {
        return nil;
    }

    NSString *hostPath = hostBundle.bundlePath.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    NSString *runtimePath = runtimeBundle.bundlePath.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    if ([runtimePath isEqualToString:hostPath]) {
        return runtimeBundle;
    }

    NSString *hostPrefix = [hostPath stringByAppendingString:@"/"];
    if (![runtimePath hasPrefix:hostPrefix]) {
        return nil;
    }
    return runtimeBundle;
}
}

@interface SemaCADUpdaterDelegate : NSObject <SPUUpdaterDelegate>

@property(nonatomic, strong) SPUUpdater *updater;
@property(nonatomic, strong) SPUStandardUserDriver *userDriver;
@property(nonatomic, assign) BOOL hasUnsavedDocuments;
@property(nonatomic, assign) SemaCADRequestSafeTermination requestSafeTermination;
@property(nonatomic, assign) void *requestContext;
@property(nonatomic, copy, nullable) void (^pendingInstallHandler)(void);

@end

@implementation SemaCADUpdaterDelegate

- (NSSet<NSString *> *)allowedChannelsForUpdater:(SPUUpdater *)updater
{
    (void)updater;
    return [NSSet setWithObject:@"beta"];
}

- (BOOL)updater:(SPUUpdater *)updater
    shouldPostponeRelaunchForUpdate:(SUAppcastItem *)item
                 untilInvokingBlock:(void (^)(void))installHandler
{
    (void)updater;
    (void)item;
    if (!self.hasUnsavedDocuments) {
        return NO;
    }
    self.pendingInstallHandler = installHandler;
    if (self.requestSafeTermination != nullptr) {
        self.requestSafeTermination(self.requestContext);
    }
    return YES;
}

@end

static SemaCADUpdaterDelegate *gUpdaterDelegate = nil;

int semacad_updater_initialize(
    SemaCADRequestSafeTermination request_safe_termination,
    void *context
)
{
    @autoreleasepool {
        if (!requireMainThread()) {
            return -2;
        }
        if (gUpdaterDelegate == nil) {
            gUpdaterDelegate = [[SemaCADUpdaterDelegate alloc] init];
            gUpdaterDelegate.requestSafeTermination = request_safe_termination;
            gUpdaterDelegate.requestContext = context;
            NSBundle *hostBundle = semaCADHostBundle();
            if (hostBundle == nil) {
                gUpdaterDelegate = nil;
                gLastError = "Unable to locate a valid semaCAD application bundle with identifier and build";
                return -3;
            }
            NSBundle *applicationBundle = semaCADRunningApplicationBundle(hostBundle);
            if (applicationBundle == nil) {
                gUpdaterDelegate = nil;
                gLastError = "Unable to locate semaCAD's running application bundle inside the update host";
                return -3;
            }
            NSLog(
                @"semaCAD updater host bundle %@ build %@; running application bundle %@ at %@",
                hostBundle.bundleIdentifier,
                [hostBundle objectForInfoDictionaryKey:@"CFBundleVersion"],
                applicationBundle.bundleIdentifier,
                applicationBundle.bundlePath
            );
            gUpdaterDelegate.userDriver = [[SPUStandardUserDriver alloc]
                initWithHostBundle:hostBundle
                delegate:nil];
            gUpdaterDelegate.updater = [[SPUUpdater alloc]
                initWithHostBundle:hostBundle
                applicationBundle:applicationBundle
                userDriver:gUpdaterDelegate.userDriver
                delegate:gUpdaterDelegate];
            NSError *startError = nil;
            if (![gUpdaterDelegate.updater startUpdater:&startError]) {
                gLastError = startError == nil
                    ? "Sparkle updater failed to start"
                    : startError.localizedDescription.UTF8String;
                gUpdaterDelegate = nil;
                return -4;
            }
        } else {
            gUpdaterDelegate.requestSafeTermination = request_safe_termination;
            gUpdaterDelegate.requestContext = context;
        }
        gLastError.clear();
        return 0;
    }
}

int semacad_updater_check_for_updates(void)
{
    @autoreleasepool {
        if (!requireMainThread() || gUpdaterDelegate == nil) {
            if (gUpdaterDelegate == nil) {
                gLastError = "Sparkle bridge is not initialized";
            }
            return -1;
        }
        [gUpdaterDelegate.updater checkForUpdates];
        return 0;
    }
}

bool semacad_updater_can_check_for_updates(void)
{
    @autoreleasepool {
        return requireMainThread()
            && gUpdaterDelegate != nil
            && gUpdaterDelegate.updater.canCheckForUpdates;
    }
}

bool semacad_updater_automatically_checks_for_updates(void)
{
    @autoreleasepool {
        return requireMainThread()
            && gUpdaterDelegate != nil
            && gUpdaterDelegate.updater.automaticallyChecksForUpdates;
    }
}

int semacad_updater_set_automatically_checks_for_updates(bool enabled)
{
    @autoreleasepool {
        if (!requireMainThread() || gUpdaterDelegate == nil) {
            if (gUpdaterDelegate == nil) {
                gLastError = "Sparkle bridge is not initialized";
            }
            return -1;
        }
        gUpdaterDelegate.updater.automaticallyChecksForUpdates = enabled;
        return 0;
    }
}

int semacad_updater_set_has_unsaved_documents(bool has_unsaved_documents)
{
    @autoreleasepool {
        if (!requireMainThread() || gUpdaterDelegate == nil) {
            if (gUpdaterDelegate == nil) {
                gLastError = "Sparkle bridge is not initialized";
            }
            return -1;
        }
        gUpdaterDelegate.hasUnsavedDocuments = has_unsaved_documents;
        return 0;
    }
}

int semacad_updater_resume_postponed_install(void)
{
    @autoreleasepool {
        if (!requireMainThread() || gUpdaterDelegate == nil) {
            if (gUpdaterDelegate == nil) {
                gLastError = "Sparkle bridge is not initialized";
            }
            return -1;
        }
        void (^handler)(void) = gUpdaterDelegate.pendingInstallHandler;
        gUpdaterDelegate.pendingInstallHandler = nil;
        gUpdaterDelegate.hasUnsavedDocuments = NO;
        if (handler != nil) {
            handler();
            return 1;
        }
        return 0;
    }
}

const char *semacad_updater_last_error(void)
{
    return gLastError.c_str();
}
