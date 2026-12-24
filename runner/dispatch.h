// What happens in the server: Rivet's events, the requests of the computers, and whose turn it is.
#pragma once
#include "call.h"
enum { MAX_TYPES = 32 };
extern struct type types[MAX_TYPES]; // the kinds of actor in the image
extern int ntypes;
extern int durable; // calls are saved
void event(const rk_completion *);
void run_some(void); // calls whose time has come, and one that is ready
