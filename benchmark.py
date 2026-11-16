"""Deterministic synthetic histories; runs only in a temporary database."""
import argparse
import csv
import random
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--sizes',type=int,nargs='+',default=[1000,10000,100000]);parser.add_argument('--output',default='benchmark-results.csv');args=parser.parse_args()
    rng=random.Random(42);results=[]
    for size in args.sizes:
        with tempfile.TemporaryDirectory() as tmp:
            db=sqlite3.connect(str(Path(tmp)/'bench.db'))
            db.executescript('CREATE TABLE history(id INTEGER PRIMARY KEY,user_id INTEGER,start_at INTEGER,status TEXT); CREATE TABLE profiles(user_id INTEGER PRIMARY KEY,completed INTEGER,no_shows INTEGER);')
            db.executemany('INSERT INTO history VALUES(?,?,?,?)',((i,i%100,i,'no_show' if rng.random()<.25 else 'attended') for i in range(size)))
            for uid in range(100):
                row=db.execute("SELECT COUNT(*),SUM(status='no_show') FROM (SELECT status FROM history WHERE user_id=? ORDER BY start_at DESC,id DESC LIMIT 20)",(uid,)).fetchone()
                db.execute('INSERT INTO profiles VALUES(?,?,?)',(uid,*row))
            history="SELECT COUNT(*),SUM(status='no_show') FROM (SELECT status FROM history WHERE user_id=? ORDER BY start_at DESC,id DESC LIMIT 20)"
            cached='SELECT completed,no_shows FROM profiles WHERE user_id=?'
            for mode in ['unindexed','indexed','cached']:
                if mode=='indexed': db.execute('CREATE INDEX idx_history_user_time ON history(user_id,start_at DESC,id DESC)')
                query=cached if mode=='cached' else history
                times=[]
                for repeat in range(100):
                    uid=repeat%100;start=time.perf_counter_ns();actual=db.execute(query,(uid,)).fetchone();times.append((time.perf_counter_ns()-start)/1e6)
                    assert actual==db.execute(cached,(uid,)).fetchone()
                plan='; '.join(row[3] for row in db.execute('EXPLAIN QUERY PLAN '+query,(1,)))
                results.append({'rows':size,'mode':mode,'median_ms':round(statistics.median(times),5),'p95_ms':round(sorted(times)[94],5),'query_plan':plan})
            db.close()
    with open(args.output,'w',newline='') as out:
        writer=csv.DictWriter(out,fieldnames=results[0].keys());writer.writeheader();writer.writerows(results)
    for row in results:print(row)
if __name__=='__main__':main()
