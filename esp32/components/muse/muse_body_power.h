#pragma once

#include <stdbool.h>

/* Switches the StackChan body's 5 V on (its LEDs). False if it couldn't be done safely: it stays off. */
bool muse_body_power_on(void);
