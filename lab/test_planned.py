#!/usr/bin/env python3
"""Tests lab/planned.py without an engine: the triggers on a SQLite of our own, one good story, and the same story damaged in eight ways,
each of which history/check.py has to name. usage: lab/test_planned.py"""
import copy, json, os, sqlite3, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import planned, judge
fine = True
db=sqlite3.connect(":memory:"); x=db.execute
x("CREATE TABLE _journal (pos INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT, call INTEGER, number TEXT, step INTEGER, life INTEGER, server TEXT, value TEXT, due INTEGER, computer BLOB, wall INTEGER)")
x("CREATE TABLE _frozen (id INTEGER PRIMARY KEY, due INTEGER, computer BLOB)")
x("CREATE TABLE log (id INTEGER PRIMARY KEY, what TEXT)")
x("CREATE TABLE _calls (number TEXT PRIMARY KEY, input BLOB, owner BLOB, state INTEGER, step INTEGER, due INTEGER, place BLOB, answer BLOB, fault_group TEXT, fault_code TEXT, fault_message TEXT, life INTEGER, build TEXT, accepted INTEGER, saved INTEGER, ended INTEGER, seal BLOB)")
for r in planned.RECORD: assert ";;" not in r; x(r)
now=time.time_ns
raw=[]
def note(w,e,**m): raw.append(dict(run="r",writer=w,seq=len(raw)+1,mono_ns=time.monotonic_ns(),wall_ns=now(),event=e,**m))
note("driver","run",versions=dict(a=1)); note("driver","plan",end_s=1,planned_steps={"1":planned.hashed(["before"]),"3":planned.hashed(["after"])},expect=["a scheduled call that ran"])
S="A/1/1"
sv=lambda e,**m: note("server",e,**(dict(server="A",actor="i",key='["r-k0"]',life=S,row="0",call="",step=0,status=0)|m))
x("INSERT INTO _journal(event,step,life,server,wall) VALUES('woke',0,1,?,?)",(S,now())); sv("woke")
note("driver","asks",key="k0",call="n",attempt=1,input=[1])
def planner(ev,step,val=None): x("INSERT INTO _journal(event,call,number,step,life,server,value,wall) VALUES(?,?,?,?,1,?,?,?)",(ev,77,"n",step,S,val,now())); sv(ev,row="77",call="n",step=step) if ev!="accepted" else 0
planner("accepted",0,"81"); x("INSERT INTO log(what) VALUES('P0')"); planner("saved",1,"P0")
D="due:"+"ab"*32; due=now()+10_000_000
x("INSERT INTO _calls VALUES(?,?,?,4,0,?,?,NULL,NULL,NULL,NULL,1,'bbb',1,1,0,NULL)",(D,b"xx",b"o",due,b"p")); planner("saved",2,"x")
x("INSERT INTO log(what) VALUES(?)",("P1 "+D,)); planner("saved",3,"P1"); planner("ended",4,"38"); 
time.sleep(0.02)
def row(state,step,d=0,ans=None): x("UPDATE _calls SET state=?,step=?,due=?,answer=?,ended=? WHERE number=?",(state,step,d,ans,now() if state else 0,D)); sv("row",key="",life="",call=D,step=step,state=state,due_ns=d)
x("INSERT INTO log(what) VALUES('before')"); row(0,1); row(0,2,now()); x("INSERT INTO log(what) VALUES('after')"); row(0,3); row(1,4,0,b"8")
time.sleep(0.01); note("driver","asked",key="k0",call="n",attempt=1,value={"output":8}); note("driver","watch_over")
note("driver","planned_tables",key="k0",tables=planned.tables([list(r) for r in x(planned.READ).fetchall()]))

def verdict(rows):
    with tempfile.TemporaryDirectory() as t:
        with open(t + "/n", "w") as f: f.write("".join(json.dumps(l) + "\n" for l in rows))
        return judge.verdict(t + "/n")
def say(name, ok, more): global fine; fine &= ok; print("ok " if ok else "BAD", name, "" if ok else more)
w, why, _ = verdict(raw); say("a good story", w == "pass", why)
def try_(name, rule, f):
    r = copy.deepcopy(raw); f(r[-1]["tables"], r); w, why, _ = verdict(r); say(f"{name}: {rule}", w == "broken" and rule in {x.split()[0] for x in why}, why)
J=lambda t,e: next(j for j in t["journal"] if j[1]==e)
try_("early", "A11", lambda t,r: J(t,"effect").__setitem__(8,now()+10**9))
try_("other input", "A22", lambda t,r: J(t,"row accepted").__setitem__(7,"00"))
def never(t,r):
    for j in t["journal"][:]:
        if j[3]==D and j[1]!="effect" or j[1]=="wrote" and j[7] in("before","after"): t["journal"].remove(j)
    t["log"]=[l for l in t["log"] if l[1] not in("before","after")]; t["calls"][0][1]=4
    r[:]=[l for l in r if l.get("call")!=D]; J(t,"effect")[8]-=2*10**9
try_("never", "A22", never)
def twice(t,r): i=t["journal"].index(J(t,"row accepted")); t["journal"].insert(i+1,list(t["journal"][i]))
try_("accepted twice", "A2", twice)
def lost(t,r): t["journal"].remove(J(t,"effect"))
try_("no effect line", "A22", lost)
def again(t,r): t["log"].append([99,"before"])
try_("a write twice", "A3", again)
def gone(t,r): t["calls"]=[]
try_("the row is gone", "A2", gone)
def twicew(t,r):
    j=next(j for j in t["journal"] if j[7]=="after"); j[7]="before"; next(l for l in t["log"] if l[1]=="after")[1]="before"
try_("wrong step", "A4", twicew)
sys.exit(0 if fine else 1)
