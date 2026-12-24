// The answer to a computer's request, built in `ans`: 0 and the result, or 1 and an error.
#pragma once
#include "call.h"
extern struct buf ans;
void deny(rk_str group, rk_str code, rk_str message);
void deny_with(rk_error *); // and frees it
// The storage's answer. Returns 1 if it is an error, also when it does not fit.
int read_answer(const rk_completion *);
