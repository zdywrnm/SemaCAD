#pragma once

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef void (*SemaCADRequestSafeTermination)(void *context);

int semacad_updater_initialize(
    SemaCADRequestSafeTermination request_safe_termination,
    void *context
);
int semacad_updater_check_for_updates(void);
bool semacad_updater_can_check_for_updates(void);
bool semacad_updater_automatically_checks_for_updates(void);
int semacad_updater_set_automatically_checks_for_updates(bool enabled);
int semacad_updater_set_has_unsaved_documents(bool has_unsaved_documents);
int semacad_updater_resume_postponed_install(void);
const char *semacad_updater_last_error(void);

#ifdef __cplusplus
}
#endif
