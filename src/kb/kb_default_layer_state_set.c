#include "kb.h"

// Default board hook for default_layer_state changes: keep the new mask.
uint8_t kb_default_layer_state_set(uint8_t state)
{
    return state;
}
