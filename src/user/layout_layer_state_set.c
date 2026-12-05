#include "user_layout.h"

// Default layout hook for layer_state changes: keep the new mask.
uint8_t layout_layer_state_set(uint8_t state)
{
    return state;
}
