// One server process per core: they share nothing, and Rivet gives every actor to one of them.
#pragma once
// With FROZEN_PROCESSES above 1 this process only starts that many servers, starts one again that has died, and does
// not return. In a server it returns at once.
void processes_run(char **argv);
int processes_alone(void); // in a server: the process that started it is gone, so nobody could stop it any more
