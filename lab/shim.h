// Put in front of every file of the server with "clang -include lab/shim.h": the server's calls to Rivet go through lab/shim.c,
// which writes down what happened and carries out faults. The server's own source is not changed.
#pragma once
#include "rivetkit.h"
#ifndef LAB_SHIM
enum rk_status lab_cq_wait(struct rk_runtime *, uint64_t, struct rk_completion *, size_t, uint64_t, size_t *, uint64_t *, struct rk_error **);
enum rk_status lab_sql_execute(struct rk_runtime *, uint64_t, struct rk_str, const struct rk_sql_value *, size_t, uint64_t, struct rk_error **);
enum rk_status lab_begin(struct rk_runtime *, uint64_t, uint64_t, struct rk_str, uint64_t, struct rk_error **);
enum rk_status lab_tx_execute(struct rk_runtime *, uint64_t, struct rk_str, const struct rk_sql_value *, size_t, uint64_t, struct rk_error **);
enum rk_status lab_commit(struct rk_runtime *, uint64_t, uint64_t, struct rk_error **);
enum rk_status lab_batch(struct rk_runtime *, uint64_t, const struct rk_sql_statement *, size_t, uint64_t, struct rk_error **);
enum rk_status lab_cron_every(struct rk_runtime *, uint64_t, struct rk_str, int64_t, struct rk_str, struct rk_bytes, bool, int64_t, uint64_t, struct rk_error **);
enum rk_status lab_cron_delete(struct rk_runtime *, uint64_t, struct rk_str, uint64_t, struct rk_error **);
enum rk_status lab_register(struct rk_runtime *, uint64_t, struct rk_str, uint64_t, struct rk_error **);
enum rk_status lab_serve(struct rk_runtime *, uint64_t, const struct rk_serve_config *, uint64_t, struct rk_error **);
enum rk_status lab_reply_bytes(struct rk_runtime *, uint64_t, struct rk_bytes, struct rk_error **);
enum rk_status lab_reply_error(struct rk_runtime *, uint64_t, struct rk_str, struct rk_str, struct rk_str, struct rk_str, struct rk_error **);
enum rk_status lab_broadcast(struct rk_runtime *, uint64_t, struct rk_str, struct rk_bytes, struct rk_error **);
#define rk_actor_ctx_broadcast lab_broadcast
#define rk_cq_wait lab_cq_wait
#define rk_sql_execute lab_sql_execute
#define rk_sql_begin_transaction lab_begin
#define rk_sql_tx_execute lab_tx_execute
#define rk_sql_tx_commit lab_commit
#define rk_sql_execute_batch lab_batch
#define rk_cron_every lab_cron_every
#define rk_cron_delete lab_cron_delete
#define rk_registry_serve lab_serve
#define rk_registry_register lab_register
#define rk_reply_bytes lab_reply_bytes
#define rk_reply_error lab_reply_error
#endif
