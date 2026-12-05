#include "kb.h"

// Default board hook for layer_state changes: keep the new mask.
uint8_t kb_layer_state_set(uint8_t state)
{
    return state;
}
