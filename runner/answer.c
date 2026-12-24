#include "answer.h"
struct buf ans;
void deny(rk_str g, rk_str c, rk_str m) {
    ans.n = 0;
    num(&ans, 1);
    txt(&ans, g.ptr, g.len);
    txt(&ans, c.ptr, c.len);
    txt(&ans, m.ptr, m.len);
}
void deny_with(rk_error *e) {
    if (e) {
        deny(rk_error_group(e), rk_error_code(e), rk_error_message(e));
        rk_error_free(e);
    } else
        deny(S("rivet"), S("failed"), S("the request failed"));
}
static void pack_answer(const rk_completion *c) {
    ans.n = 0;
    if (c->status) {
        if (c->error)
            deny(rk_error_group(c->error), rk_error_code(c->error), rk_error_message(c->error));
        else
            deny_with(0);
    } else {
        const rk_op_result *o = c->payload;
        num(&ans, 0);
        if (o->kind != RK_OP_SQL_RESULT)
            return;
        const rk_sql_result *q = o->sql;
        num(&ans, q->column_count);
        for (size_t i = 0; i < q->column_count; i++)
            txt(&ans, q->columns[i].ptr, q->columns[i].len);
        num(&ans, q->row_count);
        for (size_t i = 0; i < q->row_count * q->column_count; i++) {
            const rk_sql_value *v = q->cells + i;
            num(&ans, v->kind);
            if (v->kind == RK_SQL_INTEGER)
                num(&ans, v->integer);
            else if (v->kind == RK_SQL_FLOAT)
                raw(&ans, &v->real, 8);
            else if (v->kind != RK_SQL_NULL)
                txt(&ans, v->bytes.ptr, v->bytes.len);
        }
    }
}
int read_answer(const rk_completion *c) {
    pack_answer(c);
    if (ans.n > WALL_BOX)
        deny(S("wall"), S("too_large"), S("the database's answer has more than 65472 bytes"));
    return *(u *)ans.p != 0;
}
