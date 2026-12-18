#pragma once

#include "relay_session.h"

#include <stddef.h>

bool decode_relay_http(int http_status, const char* body, size_t body_len, char* snap, size_t snap_cap,
                       RelayPoll* out);
