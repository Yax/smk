#include "user_layout.h"

// Default layout hook for default_layer_state changes: keep the new mask.
uint8_t layout_default_layer_state_set(uint8_t state)
{
    return state;
}
