// Put in front of the server's files with "-include tools/pool/journal.h": some of its calls to Rivet go through journal.c.
#pragma once
#include "rivetkit.h"
#ifndef JOURNAL
typedef struct rk_runtime RT_;
typedef struct rk_error ER_;
rk_status j_wait(RT_ *, uint64_t, rk_completion *, size_t, uint64_t, size_t *, uint64_t *, ER_ **);
rk_status j_execute(RT_ *, uint64_t, rk_str, const rk_sql_value *, size_t, uint64_t, ER_ **);
rk_status j_batch(RT_ *, uint64_t, const rk_sql_statement *, size_t, uint64_t, ER_ **);
rk_status j_begin(RT_ *, uint64_t, uint64_t, rk_str, uint64_t, ER_ **);
rk_status j_tx_execute(RT_ *, uint64_t, rk_str, const rk_sql_value *, size_t, uint64_t, ER_ **);
rk_status j_commit(RT_ *, uint64_t, uint64_t, ER_ **);
rk_status j_reply_bytes(RT_ *, uint64_t, rk_bytes, ER_ **);
rk_status j_shutdown(RT_ *, uint64_t, uint64_t, ER_ **);
rk_status j_reply_error(RT_ *, uint64_t, rk_str, rk_str, rk_str, rk_str, ER_ **);
#define rk_cq_wait j_wait
#define rk_sql_execute j_execute
#define rk_sql_execute_batch j_batch
#define rk_sql_begin_transaction j_begin
#define rk_sql_tx_execute j_tx_execute
#define rk_sql_tx_commit j_commit
#define rk_reply_bytes j_reply_bytes
#define rk_reply_error j_reply_error
#define rk_registry_shutdown j_shutdown
#endif
