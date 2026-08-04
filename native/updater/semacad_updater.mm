#include "semacad_updater.h"

#import <AppKit/AppKit.h>
#import <Sparkle/Sparkle.h>

#include <string>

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

NSBundle *semaCADHostBundle()
{
    NSString *executable = [NSProcessInfo processInfo].arguments.firstObject;
    if (executable.length == 0) {
        return nil;
    }
    NSURL *cursor = [NSURL fileURLWithPath:executable].URLByDeletingLastPathComponent;
    while (cursor.path.length > 1) {
        if ([cursor.pathExtension caseInsensitiveCompare:@"app"] == NSOrderedSame) {
            return [NSBundle bundleWithURL:cursor];
        }
        cursor = cursor.URLByDeletingLastPathComponent;
    }
    return nil;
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
                gLastError = "Unable to locate the semaCAD application bundle";
                return -3;
            }
            gUpdaterDelegate.userDriver = [[SPUStandardUserDriver alloc]
                initWithHostBundle:hostBundle
                delegate:nil];
            gUpdaterDelegate.updater = [[SPUUpdater alloc]
                initWithHostBundle:hostBundle
                applicationBundle:hostBundle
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
