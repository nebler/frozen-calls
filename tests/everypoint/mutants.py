#!/usr/bin/env python3
"""Puts each mistake back that was once fixed, or plants a new one, and checks that a test notices.

usage: mutants.py [NAME]...     Exits with 1 if a mistake is not noticed, or if its place in the code is gone.
Each one is built in a copy of this checkout. WORKERS=n (default 3) copies at a time.
"""
import os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
KIT = os.path.abspath(os.environ.get("KIT", ROOT + "/build/rivet/rivetkit-blood/rivet/native"))
F, R = "tests/everypoint/faults.py", "tests/everypoint/run.py"
# name, file, text, what replaces it, the test that must fail
MUTANTS = [
    ("frames are never taken", "runner/wall.c", "if (c->frames && m->len <= WALL_FRAME) {", "if (0) {", [F, "split call is saved"]),
    ("frames are taken unasked", "runner/wall.c", "if (c->frames && m->len <= WALL_FRAME) {", "if (m->len <= WALL_FRAME) {", [F, "split call is saved"]),
    ("a frame is not in its row", "runner/store.c", "                    k->c.frame,\n                    k->c.nframe,", "                    0, 0,", [F, "split call is saved"]),
    ("a saved frame is not read", "runner/store.c", "    if (r.frame) {", "    if (0) {", [F, "split call is saved"]),
    ("a frame goes on in the new image", "runner/store.c", "    k->c.image = r.image;\n", "", [F, "frame of another"]),
    ("a frame goes on with its last request as the answer", "runner/wall.c", "            memcpy(m->box, c->late, c->nlate);\n", "", [F, "split call is saved"]),
    ("an interrupted call forgets its answer", "runner/wall.c", "        c->len = BOXALL;\n        out(c);", "        c->len = BOXALL;\n        forget_frame(c);\n        out(c);", [F, "interrupted anywhere"]),
    ("frames are offered for ever", "runner/wall.c", "if (e == 4 && !c->offered && m->len) {", "if (e == 4 && m->len) {", [F, "hold the server"]),
    ("an answer that is not there is given for ever", "runner/wall.c", "} else if (e == 5 && c->late) {", "} else if (e == 5) {", [F, "hold the server"]),
    ("a refused frame is a crash", "runner/dispatch.c", "else if (k->c.why == WHY_BAD_FRAME || k->c.why == WHY_OTHER_FRAME)", "else if (0)", [F, "changed frame"]),
    ("the length of a frame is not checked", "runner/row.c", "if (n > (size - HEAD - 8) / (frame ? 1 : CHANGE)", "if (!frame && n > (size - HEAD - 8) / CHANGE", [F, "changed frame"]),
    ("any unknown kind is a frame", "runner/row.c", "        format &= ~FRAME;", "        format &= 0xffffffffffff;", [F, "changed frame"]),
    ("a frame stays for the next stop", "runner/wall.c", "            forget_frame(c);\n            c->late = copy(in, n);", "            c->late = copy(in, n);", [F, "only while it waits"]),
    ("a frame's row says memory", "runner/row.c", "(r->frame ? FRAME : 0)", "0", [F, "only while it waits"]),
    ("another program's frame ends the call", "runner/dispatch.c", "if (k->c.why == WHY_OTHER_FRAME &&", "if (0 &&", [F, "changed frame"]),
    ("another program's frame loses its wake-up", "runner/dispatch.c", "                leaves(k->a, k->id, 0);\n                tell_error(", "                tell_error(", [F, "changed frame"]),
    ("a frame goes out before its request is checked", "runner/kernel.c", "    record = p, record_n = n, record_op = 0;\n", "    memcpy((char *)mail.box, p, n);\n    mail.len = n;\n    __asm__ volatile(\"hvc #4\" ::: \"memory\");\n", [F, "takes its frame along"]),
    ("a frame stays behind when its request is refused", "runner/kernel.c", "        record = 0, record_n = 0;\n        *(volatile", "        *(volatile", [F, "takes its frame along"]),
    ("a seal is not checked", "runner/row.c", "if (v != SEAL_GOOD)", "if (v == SEAL_OTHER_KEY)", [F, "changed row with a seal"]),
    ("a seal is not checked, every byte", "runner/row.c", "if (v != SEAL_GOOD)", "if (v == SEAL_OTHER_KEY)", [F, "as its page says"]),
    ("a missing key ends the call", "runner/row.c", "v == SEAL_OTHER_KEY ? \"other_key\" : \"seal\"", "\"seal\"", [F, "key can be replaced"]),
    ("a cut row counts as one of another key", "runner/row.c", "v == SEAL_OTHER_KEY && cut(p, size, &r->owner, frame, counted)", "0", [F, "changed row with a seal"]),
    ("a cut frame counts as one of another key", "runner/row.c", "v == SEAL_OTHER_KEY && cut(", "v == SEAL_OTHER_KEY && !frame && cut(", [F, "frame has a seal"]),
    ("a cut row under another key, every length", "runner/row.c", "get(p + HEAD + n * one) != size", "get(p + HEAD + n * one) > size", [F, "as its page says"]),
    ("a cut row without a seal stays", "runner/row.c", "cut(p, size, &r->owner, frame, counted) ? \"length\" : \"no_seal\"", "\"no_seal\"", [F, "changed row with a seal"]),
    ("the length of an unknown stage is judged", "runner/row.c", "memcmp(p + 8, mine, 32) || stage > 1 + (u)counted", "memcmp(p + 8, mine, 32)", [F, "changed row with a seal"]),
    ("the length of another actor's row is judged", "runner/row.c", "memcmp(p + 8, mine, 32) || stage", "stage", [F, "changed row with a seal"]),
    ("the size of the changes is not compared first", "runner/row.c", "n > size / one || get(p", "get(p", [F, "as its page says"]),
    ("rows without a seal are always taken", "runner/row.c", "row_keys.n && !row_unsealed", "0", [F, "changed row with a seal"]),
    ("a row without a seal ends the call", "runner/row.c", "!strcmp(why, \"no_seal\") || ", "", [F, "key can be replaced"]),
    ("the seal is checked before the namespace", "runner/row.c", "        if (memcmp(p + 8, r->owner.space, 16)) // before the seal: the key belongs to a namespace\n            return \"other_namespace\";\n", "", [F, "changed row with a seal"]),
    ("the seal leaves out the last byte", "runner/row.c", "&(struct piece){start, o - start}", "&(struct piece){start, o - start - 1}", [F, "as its page says"]),
    ("a row is sealed with the last key", "runner/seal.c", "memcpy(out, k->key[0].id, SEAL_ID);\n    make(k->key[0].secret", "memcpy(out, k->key[k->n - 1].id, SEAL_ID);\n    make(k->key[k->n - 1].secret", [F, "key can be replaced"]),
    ("a call with another key has no wake-up", "runner/store.c", "else if (row_stays(why) &&", "else if (strcmp(why, \"other_key\") && row_stays(why) &&", [F, "key can be replaced"]),
    ("a server starts with half a key", "runner/settings.c", "    if (bad) {", "    if (0) {", [F, "cannot be used"]),
    ("a missing key is not mentioned", "runner/server.c", "if (!row_keys.n)", "if (0)", [F, "cannot be used"]),
    ("an old call runs in the new image", "runner/store.c", "    k->c.image = r.image;\n", "", [F, "own image"]),
    ("an old call is saved as one of the new image", "runner/store.c", "                    k->c.image,\n", "                    0,\n", [F, "own image"]),
    ("the machine keeps the image it has", "runner/wall.c", "    if (im == here)\n        return;\n    if (here) {", "    if (im == here || nall && here)\n        return;\n    if (here) {", [F, "own image"]),
    ("another image's data stays in place", "runner/wall.c", "    W = (u *)(im->ram + im->ro);\n    base = im->base;", "    W = (u *)(im->ram + im->ro);\n    if (!base) base = im->base;", [F, "take turns"]),
    ("changes are checked by the size of the new image", "runner/row.c", "wall_fits(image, change,", "wall_fits(0, change,", [F, "rollback"]),
    ("the sum of an image is not checked", "runner/images.c", "return memcmp(sum, b + n - SUM, SUM) ? \"wrong sum\" : 0;", "return 0;", [F, "missing or damaged"]),
    ("an image is taken by its name", "runner/images.c", "wall_image_id(im) != id", "0", [F, "missing or damaged"]),
    ("nobody looks for the image again", "runner/dispatch.c", "&& arrived(a))", "&& 0)", [F, "missing or damaged"]),
    ("reading again continues calls twice", "runner/dispatch.c", "if (a->at == a->nwas || a->was[a->at].id != a->last)", "if (0)", [F, "missing or damaged"]),
    ("a server without a store starts", "runner/images.c", "    return !done;", "    return 0;", [F, "missing or damaged"]),
    ("a damaged image is kept", "runner/images.c", "    int good = there && !judge(there, n);", "    int good = there != 0;", [F, "missing or damaged"]),
    ("start gives up when its turn ends", "runner/server.c", "while (d.state == W_PREEMPTED);", "while (0);", [F, "busy machine"]),
    ("no range check", "runner/row.c", "if (!frame && !wall_fits(image, change, (uint32_t)n))", "if (0)", [F, "every damaged"]),
    ("no range check, whole server", "runner/row.c", "if (!frame && !wall_fits(image, change, (uint32_t)n))", "if (0)", [F, "harms"]),
    ("range one too far", "runner/wall.c", "u next = BOXALL / 8, end", "u next = BOXALL / 8 - 1, end", [F, "every damaged"]),
    ("too much input is cut off", "runner/wall.c", "    if (c->state != W_PREEMPTED && n > BOXCAP) {", "    if (n > BOXCAP)\n        n = 0;\n    if (0) {", [F, "does not check"]),
    ("registers accepted", "runner/wall.c", "c.i >= end)", "c.i >= end + 100)", [F, "every damaged"]),
    ("order not checked", "runner/wall.c", "        next = (u)c.i + 1;\n", "", [F, "every damaged"]),
    ("a copy continues the calls", "runner/row.c", "if (memcmp(p + 24, r->owner.actor, 16))", "if (0)", [F, "belong to"]),
    ("a copied namespace continues the calls", "runner/row.c", "    // Whose it is comes first: \"not yours\" matters more than \"you cannot run it\".\n    if (memcmp(p + 8, r->owner.space, 16))", "    if (0)", [F, "belong to"]),
    ("a row stands in for another", "runner/row.c", "if (get(p + 48) != r->id || get(p + 56) != r->due)", "if (get(p + 56) != r->due)", [F, "belong to"]),
    ("a changed time goes unnoticed", "runner/row.c", "if (get(p + 48) != r->id || get(p + 56) != r->due)", "if (get(p + 48) != r->id)", [F, "belong to"]),
    ("a nameless actor starts", "runner/dispatch.c", "if (owner_ask(rt, a->h, &a->owner))", "if (owner_ask(rt, a->h, &a->owner) && 0)", [F, "belong to"]),
    ("no wake-up at the start", "runner/dispatch.c", "            beat(a, c->reply);", "            submit(newcall(a, c->reply), AT_LOAD), a->wake_up = THERE;", [F, "wake up"]),
    ("the wake-up is not put back", "runner/dispatch.c", "durable && !can_wake(a)", "0", [F, "wake up"]),
    ("the wake-up goes too early", "runner/dispatch.c", "if (a->calls > a->beats || a->waiting ||", "if (a->waiting ||", [F, "wake up"]),
    ("the wake-up forgets other builds", "runner/dispatch.c", "if (a->calls > a->beats || a->waiting ||", "if (a->calls > a->beats ||", [F, "wake up"]),
    ("nobody hears that the actor sleeps", "runner/server.c", " | RK_CALLBACK_ON_SLEEP", "", [F, "wake up"]),
    ("sleep is answered before the job is gone", "runner/dispatch.c", "submit(newcall(a, reply), AT_EARLIEST);", "rk_reply_unit(rt, reply, 0); drop(newcall(a, 0));", [F, "wake up"]),
    ("the job goes with sleep, unasked", "runner/settings.c", '"FROZEN_SLEEP_REMOVES_JOB", 0, 0, 1', '"FROZEN_SLEEP_REMOVES_JOB", 1, 0, 1', [F, "wake up"]),
    ("sleep is not answered", "runner/dispatch.c", "a->wake_up = REMOVED;\n        if (k->reply)\n            rk_reply_unit(rt, k->reply, 0);\n", "a->wake_up = REMOVED;\n", [F, "wake up"]),
    ("the wake-up never goes", "runner/dispatch.c", "    a->wake_up = LEAVING;", "    return;", [F, "wake up"]),
    ("a damaged row is left lying", "runner/dispatch.c", "if (why && row_stays(why))", "if (why)", [F, "belong to"]),
    ("a copy's rows are recorded as damaged", "runner/dispatch.c", "if (why && row_stays(why))", "if (0)", [F, "belong to"]),
    ("left-over bytes accepted", "runner/row.c", "if (len != size - at - 8)", "if (len > size - at - 8)", [F, "every damaged"]),
    ("count not checked", "runner/row.c", "if (n > (size - HEAD - 8) / (frame ? 1 : CHANGE) || frame && n > WALL_FRAME)", "if (0)", [F, "every damaged"]),
    ("large input is empty", "runner/dispatch.c", "if (in.n > WALL_BOX)", "if (in.n > WALL_BOX) in.n = 0; if (0)", [F, "input at"]),
    ("large answer of the database is empty", "runner/answer.c", "if (ans.n > WALL_BOX)\n", "if (ans.n > WALL_BOX) ans.n = 0, num(&ans, 0); if (0)\n", [F, "database answer"]),
    ("large request is dropped", "runner/kernel.c", "*(volatile u *)mail.box = 1;", "return 0;", [F, "request at"]),
    ("large result looks fine", "runner/wall.c", "c->state = !k || k > BOXCAP ? W_TOO_LARGE :", "c->state = k > BOXCAP ? W_TOO_LARGE :", [F, "does not check"]),
    ("impossible length looks fine", "runner/wall.c", "c->state = !k || k > BOXCAP ? W_TOO_LARGE :", "c->state = !k ? W_TOO_LARGE :", [F, "does not check"]),
    ("lost commit is a failed write", "runner/dispatch.c", "    step(k, e, c);\n", "    if (k->at == AT_COMMIT && c->status) read_answer(c), k->pend.n = 0, raw(&k->pend, ans.p, ans.n), e = EV_DONE;\n    step(k, e, c);\n", [F, "each request done but reported"]),
    ("lost commit is taken for done", "runner/step.c", "        return after_failure(AT_READ_BACK, failures);\n    case AT_SAVE_WAIT", "        return go_to(DO_ANSWER, AT_COMPUTE, 0);\n    case AT_SAVE_WAIT", [F, "each request not done"]),
    # the end in the commit of the last write (docs/ending.md)
    ("the end has a commit of its own", "runner/store.c", "set.join_end && k->saved", "0 && k->saved", [F, "budget"]),
    ("a busy machine separates the end", "runner/ahead.c", "c.state == W_PREEMPTED && c.cpu", "0 && c.cpu", [F, "budget"]),
    ("a call has one more commit", "runner/dispatch.c", "k->id && ns > SHORT_WAIT)", "k->id && ns > SHORT_WAIT / 200)", [F, "budget"]),
    ("an end is joined although more follows", "runner/ahead.c", "if (c.state != W_DOOR || first != 27)", "if (c.state == W_DOOR && first != 27)\n            k->end.n = 0, k->end_wait = wait, ends = 1;\n        if (c.state != W_DOOR || first != 27)", [F, "joined end is stopped"]),
    ("a clock after the last write says that no time went by", "runner/ahead.c", "        if (c.state != W_DOOR || first != 27)\n            break;", "        static u at[2];\n        if (c.state == W_DOOR && first == 23) {\n            at[1] = k->clock, in = (char *)at, n = 16;\n            continue;\n        }\n        if (c.state != W_DOOR || first != 27)\n            break;", [F, "keeps its time"]),
    ("the answer comes before the waits are over", "runner/dispatch.c", "    if (k->end_wait)\n        wait_until(", "    if (0)\n        wait_until(", [F, "keeps its time"]),
    ("an error at the end counts as an answer", "runner/ahead.c", "c.state == W_DONE && !first", "c.state == W_DONE", [F, "budget"]),
    ("a finished call runs again", "runner/store.c", "s = rk_sql_tx_execute(rt, k->tx, GONE, &id, 1, (u)k, 0);", "s = rk_sql_tx_execute(rt, k->tx, S(\"DELETE FROM _frozen WHERE id = -?\"), &id, 1, (u)k, 0);", [F, "joined end is stopped"]),
    ("the end is outside the transaction of the write", "runner/store.c", "s = rk_sql_tx_execute(rt, k->tx, GONE, &id, 1, (u)k, 0);", "s = rk_sql_execute(rt, k->a->h, GONE, &id, 1, 0, 0) ? RK_STATUS_ERROR : rk_sql_tx_execute(rt, k->tx, S(\"SELECT ?\"), &id, 1, (u)k, 0);", [F, "joined end is stopped"]),
    ("an end in doubt is told as a loss", "runner/dispatch.c", "k->ends ? ENDS : k->saved", "k->ends && e == EV_DONE ? ENDS : k->saved", [F, "joined end and a failing"]),
    ("an end in doubt is taken for done", "runner/step.c", "        return after_failure(AT_READ_BACK, failures);\n    case AT_SAVE_WAIT", "        return saved == ENDS ? go_to(DO_END, AT_COMPUTE, 0) : after_failure(AT_READ_BACK, failures);\n    case AT_SAVE_WAIT", [F, "joined end and a failing"]),
    ("a plan in an end that was in doubt is forgotten", "runner/dispatch.c", " || k->at == AT_READ_BACK && x.act == DO_END)", ")", [F, "plan in the last write"]),
    ("the first save is joined as well", "runner/store.c", "set.join_end && k->saved && ends_ahead(k)", "set.join_end && ends_ahead(k)", [F, "joined end and a failing"]),
    ("a call goes on with the end it did not have", "runner/store.c", "    k->ends = 0;\n", "", [F, "joined end and a failing"]),
    # what a saved call may not ask of the connection (runner/query.c)
    ("last_insert_rowid() is let through without a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((!k->kept) && !strcmp(code, \"use_returning\") && strstr(why, \"last_insert_rowid()\") == why)) {", [F, "statement before"]),
    ("changes() is let through without a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((!k->kept) && !strcmp(code, \"use_returning\") && strstr(why, \"changes()\") == why)) {", [F, "statement before"]),
    ("total_changes() is let through without a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((!k->kept) && !strcmp(code, \"use_returning\") && strstr(why, \"total_changes()\") == why)) {", [F, "statement before"]),
    ("PRAGMA foreign_keys is let through without a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((!k->kept) && !strcmp(code, \"no_such_setting\") && strstr(why, \"PRAGMA foreign_keys \") == why)) {", [F, "setting that"]),
    ("PRAGMA defer_foreign_keys is let through without a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((!k->kept) && !strcmp(code, \"no_such_setting\") && strstr(why, \"PRAGMA defer_foreign_keys \") == why)) {", [F, "setting that"]),
    ("PRAGMA query_only is let through without a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((!k->kept) && !strcmp(code, \"no_such_setting\") && strstr(why, \"PRAGMA query_only \") == why)) {", [F, "setting that"]),
    ("a ROLLBACK is let through without a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((!k->kept) && !strcmp(code, \"no_transactions\") && strstr(why, \"a saved\") == why)) {", [F, "transaction of the server"]),
    ("last_insert_rowid() is let through with a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((k->kept) && !strcmp(code, \"use_returning\") && strstr(why, \"last_insert_rowid()\") == why)) {", [F, "statement before"]),
    ("changes() is let through with a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((k->kept) && !strcmp(code, \"use_returning\") && strstr(why, \"changes()\") == why)) {", [F, "statement before"]),
    ("total_changes() is let through with a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((k->kept) && !strcmp(code, \"use_returning\") && strstr(why, \"total_changes()\") == why)) {", [F, "statement before"]),
    ("PRAGMA foreign_keys is let through with a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((k->kept) && !strcmp(code, \"no_such_setting\") && strstr(why, \"PRAGMA foreign_keys \") == why)) {", [F, "setting that"]),
    ("PRAGMA defer_foreign_keys is let through with a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((k->kept) && !strcmp(code, \"no_such_setting\") && strstr(why, \"PRAGMA defer_foreign_keys \") == why)) {", [F, "setting that"]),
    ("PRAGMA query_only is let through with a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((k->kept) && !strcmp(code, \"no_such_setting\") && strstr(why, \"PRAGMA query_only \") == why)) {", [F, "setting that"]),
    ("a ROLLBACK is let through with a number", "runner/store.c", "if ((k->id || k->kept) && query_refused(q, &code, why)) {", "if ((k->id || k->kept) && query_refused(q, &code, why) && !((k->kept) && !strcmp(code, \"no_transactions\") && strstr(why, \"a saved\") == why)) {", [F, "transaction of the server"]),
    ("without saving these are refused as well", "runner/store.c", "(k->id || k->kept) && query_refused", "query_refused", [F, "statement before"]),
    ("a setting that nobody knows is let through", "runner/query.c", "    *code = \"no_such_setting\";", "    if (strcasecmp(name, \"foreign_keys\") && strcasecmp(name, \"defer_foreign_keys\") && strcasecmp(name, \"query_only\"))\n        return 0;\n    *code = \"no_such_setting\";", [F, "setting that"]),
    ("a setting that lasts is refused", "runner/query.c", '"user_version",\n        ', "", [F, "belongs to the connection"]),
    ("write without a transaction", "runner/step.c", ": after_failure(AT_BEGIN, failures);", ": go_to(DO_SEND, AT_STATEMENT, failures);", [F, "no transaction"]),
    ("a failed load means none", "runner/step.c", "DO_START, AT_COMPUTE, 0) : after_failure(AT_LOAD, failures);", "DO_START, AT_COMPUTE, 0) : go_to(DO_END, AT_COMPUTE, 0);", [F, "saved calls that"]),
    ("commit forgets the save", "runner/step.c", "return go_to(DO_SEND, AT_SAVE, failures);", "return go_to(DO_SEND, AT_COMMIT, failures);", [F, "decisions"]),
    ("storage failures shown to the actor", "runner/store.c", "                   ? EV_BROKEN\n", "                   ? EV_WRONG\n", [F, "each request not done"]),
    ("a failure vanishes", "runner/store.c", "    if (!k->failed)\n        return rk_sql_execute", "    if (1)\n        return rk_sql_execute", [F, "after a write"]),
    ("answer before it is recorded", "runner/dispatch.c", "    else if (k->saved)\n        submit(k, AT_RECORD);", "    else if (k->saved) {\n        if (k->reply) rk_reply_bytes(rt, k->reply, (rk_bytes){(const uint8_t *)k->pend.p, k->pend.n}, 0), k->reply = 0;\n        submit(k, AT_RECORD);\n    }", [F, "nobody hears"]),
    ("answer before it is recorded, stopped between", "runner/dispatch.c", "    else if (k->saved)\n        submit(k, AT_RECORD);", "    else if (k->saved) {\n        if (k->reply) rk_reply_bytes(rt, k->reply, (rk_bytes){(const uint8_t *)k->pend.p, k->pend.n}, 0), k->reply = 0;\n        submit(k, AT_RECORD);\n    }", [F, "of an end"]),
    ("damage is not noticed", "runner/row.c", "if (get(p + size) != row_sum(p, size))", "if (0)", [F, "harms"]),
    ("the sum leaves out the end", "runner/row.c", "    memcpy(&w, p, n);\n    h =", "    h =", [F, "every damaged"]),
    ("long wait cut", "runner/dispatch.c", "if (ns > set.max_wait_ns) {", "if (ns > set.max_wait_ns) ns = set.max_wait_ns; if (0) {", [F, "hour"]),
    ("clock of the machine", "runner/dispatch.c", "num(&ans, own_clock(k));", "num(&ans, now());", [F, "clock"]),
    ("computing time starts again", "runner/store.c", "    k->c.cpu = r.cpu;", "    k->c.cpu = 0;", [F, "computing time"]),
    ("waits for ever with work to do", "runner/server.c", "any_ready() ? 1 : 200", "any_ready() ? 0 : 200", [F, "many requests"]),
    ("waits for ever when a time has come", "runner/server.c", "next_due() <= t ? 1 :", "next_due() <= t ? 0 :", [F, "a crowd"]),
    ("leaves when the actors are told", "runner/dispatch.c", "if (e == RK_REGISTRY_SERVE_ENDED) {", "if (e == RK_REGISTRY_SERVE_ENDED || e == RK_REGISTRY_SHUTDOWN_DONE) {", [F, "leaves at once"]),
    ("a waiting call holds its actor", "runner/dispatch.c", "if (a->leaving && a->resting == a->calls && !soon(a))", "if (0)", [F, "does not hold"]),
    ("short waits are sent away too", "runner/dispatch.c", " && !soon(a))", ")", [F, "short calls"]),
    ("any wait is short", "runner/dispatch.c", "if (k->due < end)", "if (end)", [F, "does not hold"]),
    ("a busy call holds its actor", "runner/dispatch.c", "if (!k->a->leaving || ", "if (1 || ", [F, "does not hold"]),
    ("one waiting call sends all away", "runner/dispatch.c", "a->resting == a->calls && !soon(a))", "a->resting && !soon(a))", [F, "does not hold"]),
    ("waits for Rivet for ever", "runner/server.c", "now() - since > set.leave_ns", "0", [F, "without rivet"]),
    ("a failed wall is a crash", "runner/wall.c", "} else if (e == -2 || e == -3) {", "} else if (0) {", [F, "wall itself"]),
    ("a failed wall ends a saved call", "runner/dispatch.c", "fprintf(stderr, \"one: a computer failed (%d); its call is %s\\n\", k->c.why, k->saved ? \"continued\" : \"refused\");", "if (k->saved) { fail(k, S(\"wall\"), S(\"failed\"), S(\"\")); return; }", [F, "wall itself"]),
    ("a busy actor takes every turn", "runner/queue.c", "    if ((a->ready_first = k->next))\n        line_up(a);", "    if ((a->ready_first = k->next)) {\n        a->after = head, head = a;\n        if (!tail) tail = a;\n    }", [F, "go round"]),
    ("requests do not give way", "runner/dispatch.c", "if (asked == 64)", "if (0)", [F, "many requests"]),
    ("only the first page is read", "runner/dispatch.c", "    return q->row_count < set.page;", "    return 1;", [F, "pages"]),
    ("no limit on calls", "runner/dispatch.c", "if (a->calls > set.actor_calls)", "if (0)", [F, "limits have"]),
    ("no limit on memory", "runner/dispatch.c", "if (a->bytes > (long)set.actor_bytes)", "if (0)", [F, "limits have"]),
    ("a request leaves before it is saved", "runner/dispatch.c", "                submit(k, AT_SAVE_SEND);\n                return WAITING;", "                effect_send(k);\n                return ANSWERED;", [F, "one number"]),
    ("a resumed call counts again", "runner/dispatch.c", "    k->sending = 1;\n", "    k->sending = 1;\n    k->effects++;\n", [F, "one number"]),
    ("the count is not read back", "runner/store.c", "    k->effects = r.effects;\n", "", [F, "one number"]),
    ("a number of the wrong call", "runner/effect.c", "    sha256_add(&s, &call, 8);", "    call++, sha256_add(&s, &call, 8);", [F, "one number"]),
    ("the request on the row is not sent", "runner/store.c", "    k->sending = r.answered == 2;", "    k->sending = 0;", [F, "one number"]),
    ("the largest event does not fit in a row", "runner/row.c", "len > WALL_BOX + SPARE", "len > WALL_BOX", [F, "one number"]),
    ("in the history: the count is not read back", "runner/store.c", "    k->effects = r.effects;\n", "", [F, "history of requests"]),
    ("in the history: the request on the row is not sent", "runner/store.c", "    k->sending = r.answered == 2;", "    k->sending = 0;", [F, "history of requests"]),
    ("a request leaves before it is saved and after it", "runner/dispatch.c", "                submit(k, AT_SAVE_SEND);\n                return WAITING;", "                effect_send(k);\n                submit(k, AT_SAVE_SEND);\n                return WAITING;", [F, "history of requests"]),
    ("any request is sent from a row", "runner/row.c", "get(p + at + 8) != BROADCAST", "0", [F, "cannot judge"]),
    ("a request without a count", "runner/row.c", "if (counted && !effects)", "if (0)", [F, "row with a request"]),
    ("an unknown stage is damage", "runner/row.c", "return \"other_stage\"", "return \"stage\"", [F, "cannot judge"]),
    ("an unknown format is damage", "runner/row.c", "!strcmp(why, \"format\") || ", "", [F, "cannot judge"]),
    ("an unknown bit of the format counts for nothing", "runner/row.c", "    u format = get(p);\n", "    u format = get(p) & ~(0xfcull << 48);\n", [F, "cannot judge"]),
    ("a row that stays does not keep the job", "runner/store.c", "else if (row_stays(why) &&", "else if (0 &&", [F, "cannot judge"]),
    ("an unnumbered event", "runner/dispatch.c", "            deny(S(\"wall\"), S(\"bad_event\"), S(\"the arguments of an event have to be a CBOR array of a known length\"));\n            return ANSWERED;", "", [F, "row with a request"]),
    ("two planned calls get one number", "runner/plan.c", "++k->effects, number)", "k->effects + 1, number)", [F, "written once"]),
    ("the job goes while a call waits for later", "runner/step.c", "go_to(DO_SEND, AT_SLOWER, 0)", "go_to(DO_SEND, AT_NO_WAKE_UP, 0)", [F, "written once"]),
    ("the slower job is enough for a new call", "runner/dispatch.c", "        a->wake_up = REMOVED;", "        a->wake_up = THERE;", [F, "wait for later"]),
    ("a job that stays has its usual period", "runner/dispatch.c", "        a->wake_up = REMOVED;", "        a->wake_up = k->at == AT_EARLIEST ? THERE : REMOVED;", [F, "wait for later"]),
    ("the job comes long after the call is due", "runner/plan.c", "return ms > longest ? longest", "return ms > 0 ? longest", [F, "wait for later"]),
    ("a row that is not there counts as written", "runner/plan.c", "sql->row_count != 1)", "sql->row_count > 1)", [F, "cannot be planned"]),
    ("the beat stays where it was after planning", "runner/dispatch.c", "    if (plan_saved(k))\n        beat(k->a, 0);", "    plan_saved(k);", [F, "wait for later"]),
    ("the job gets its usual period whatever waits", "runner/store.c", "(int64_t)plan_beat(k->a)", "(int64_t)set.wake_ms", [F, "never moves past"]),
    ("a call that is due gets the usual period", "runner/plan.c", "return a->earliest ? plan_period(a->earliest, wallclock(), set.wake_ms)", "return a->earliest > wallclock() ? plan_period(a->earliest, wallclock(), set.wake_ms)", [F, "has its beat"]),
    ("the earliest call counts only while it is not due", "tests/everypoint/planned.c", "WHERE begun IS NULL ORDER", "WHERE begun IS NULL AND due = (SELECT max(due) FROM _planned) ORDER", [F, "has its beat"]),
    ("a start sets the job before it knows what waits", "runner/dispatch.c", "            beat(a, c->reply);", "            submit(newcall(a, c->reply), AT_WAKE_UP);", [F, "never moves past"]),
    ("two changes of the job at a time", "runner/dispatch.c", "sets_job(p) && a->setting)", "0)", [F, "one change of the job"]),
    ("a change of the job that fails is forgotten", "runner/dispatch.c", "e == EV_BROKEN && ++k->failures < MAX_FAILURES)", "0)", [F, "one change of the job"]),
    ("a call planned while the job is moved", "runner/dispatch.c", "    if (a->beats) {\n        a->beat_more = 1;\n", "    if (a->beats) {\n", [F, "one change of the job"]),
    ("an answer from before a call was planned", "runner/plan.c", "k->planned != k->a->planned", "0", [F, "one change of the job"]),
    ("anybody can call the action of the job", "runner/dispatch.c", "v->has_scheduled_fire && v->name.len == strlen(WAKE_UP)", "v->name.len == strlen(WAKE_UP)", [F, "only the job wakes"]),
    ("a row is added while no repeating job is confirmed", "runner/dispatch.c", "k->planning = !can_wake(k->a);", "k->planning = 0;", [F, "written once"]),
    ("a time that does not fit", "runner/plan.c", "ms > MOST || how != AT", "how != AT", [F, "cannot be planned"]),
    ("a saved answer goes to any request", "runner/wall.c", "e == 5 && m->len != c->bound", "0", [F, "belongs to one"]),
    ("a call may go on without its answer", "runner/wall.c", " || e == 2 || e == 3 && !m->trap)", ")", [F, "belongs to one"]),
    ("a frame waits past another request", "runner/kernel.c", "op != record_op && op >= 21 && op <= 23)", "op != record_op)", [F, "belongs to one"]),
    ("a clock takes the frame along", "runner/kernel.c", "op != record_op && op >= 21 && op <= 23)", "0)", [F, "stop for a frame"]),
    ("a statement is sent again", "runner/kernel.c", "        __asm__ volatile(\"hvc #5\" ::: \"memory\");\n        return mail.len;", "", [F, "stop for a frame"]),
    ("calls start before the alarm is stored", "runner/dispatch.c", "(a->alarm_stored || !set.alarm_stored)", "1", [F, "has the alarm"]),
    ("an old alarm counts for a new job", "runner/dispatch.c", "a->wake_up = THERE, a->alarm_stored = 0;", "a->wake_up = THERE;", [F, "has the alarm"]),
    ("calls run on after their actor ended", "runner/dispatch.c", "            n = k->sister;\n            drop(k);", "            n = k->sister;", [F, "ends here"]),
]


def one(m):
    name, file, old, new, how = m
    with tempfile.TemporaryDirectory() as t:
        for d in ("runner", "calls", "history", "tests/everypoint", "tests/seal"): shutil.copytree(f"{ROOT}/{d}", f"{t}/{d}")
        for d in ("frames", "order7"):
            if os.path.exists(f"{ROOT}/private/{d}"): shutil.copytree(f"{ROOT}/private/{d}", f"{t}/private/{d}") # without it the tests of frames are skipped
        os.makedirs(t + "/build/obj"); shutil.copy(ROOT + "/build/obj/waiter.a", t + "/build/obj/")
        s = open(f"{t}/{file}").read()
        if s.count(old) != 1: print(f"BAD {name}: its place occurs {s.count(old)} times in {file}"); return False
        open(f"{t}/{file}", "w").write(s.replace(old, new))
        env = dict(os.environ, KIT=KIT, WORKERS="2", STEP="27")
        b = subprocess.run([t + "/tests/everypoint/build.sh"], env=env, capture_output=True, text=True)
        if b.returncode: print(f"BAD {name}: does not build\n{b.stderr[-500:]}"); return False
        p = subprocess.run([sys.executable, f"{t}/{how[0]}", *how[1:]], env=env, capture_output=True, text=True)
        if "\n0 of 0 passed" in "\n" + p.stdout: print(f"--  {name}: skipped: no frame program"); return None
        why = [l.strip() for l in p.stdout.splitlines() if l.startswith("      ") or l.startswith("FAILED")]
        print(f"{'ok  noticed' if p.returncode else 'BAD NOT NOTICED'}: {name}" + (f" ({why[-1][:110]})" if why and p.returncode else ""), flush=True)
        return p.returncode != 0


if __name__ == "__main__":
    todo = [m for m in MUTANTS if not sys.argv[1:] or any(w in m[0] for w in sys.argv[1:])]
    with ThreadPoolExecutor(int(os.environ.get("WORKERS", 3))) as pool: done = list(pool.map(one, todo))
    ran = [d for d in done if d is not None]
    print(f"{sum(ran)} of {len(ran)} mistakes noticed" + f", {len(done) - len(ran)} skipped" * (len(ran) < len(done))); sys.exit(not all(ran) or not done)
