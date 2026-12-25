#include "user_sleep.h"

// No sleep.
user_sleep_mode_t user_sleep_supported(void)
{
    return USER_SLEEP_NONE;
}
