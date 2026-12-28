"""Two offline counterexample sets. Synthetic data only, Python 3 standard library."""
import csv
import io
import json
import sqlite3
import zipfile
from collections import Counter
from contextlib import closing
from itertools import combinations, product


def export(kind, value):
    if kind == 'csv':
        buf = io.StringIO()
        csv.writer(buf).writerows([['id', 'version'], ['1', value]])
        return buf.getvalue().encode()
    if kind == 'zip':
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as archive:
            archive.writestr('version.txt', value)
        return buf.getvalue()
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE items(id INTEGER PRIMARY KEY, version TEXT)')
        db.execute('INSERT INTO items VALUES (1, ?)', (value,))
        return '\n'.join(db.iterdump())


def reopen(kind, payload):
    if kind == 'csv':
        return next(csv.DictReader(io.StringIO(payload.decode())))['version']
    if kind == 'zip':
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            return archive.read('version.txt').decode()
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(payload)  # Only the synthetic dump generated above.
        return db.execute('SELECT version FROM items WHERE id=1').fetchone()[0]


def handoff():
    kinds = ('csv', 'zip', 'sqlite')
    target = {k: 'v2' for k in kinds}
    claims = {k: 'done' for k in kinds}
    snapshots = {k: {'current': export(k, 'v2'), 'stale': export(k, 'v1')} for k in kinds}
    batches, items = Counter(), Counter()
    cases = []
    for combo in product(('current', 'stale', 'withheld'), repeat=3):
        outcomes = []
        for k, state in zip(kinds, combo):
            payload = snapshots[k].get(state)
            if payload is None:
                verdict = 'unknown'
            else:
                verdict = 'pass' if reopen(k, payload) == target[k] else 'mismatch'
            outcomes.append(verdict)
            items[verdict] += 1
        truth = dict(current='pass', stale='mismatch', withheld='unknown')
        assert outcomes == [truth[s] for s in combo]
        batches['receipt_only_pass'] += all(claims[k] == 'done' for k in target)
        if 'mismatch' in outcomes:
            batches['any_mismatch'] += 1
        elif 'unknown' in outcomes:
            batches['unresolved_without_mismatch'] += 1
        else:
            batches['all_verified'] += 1
        cases.append(dict(inputs=combo, results=outcomes))
    assert items == {'unknown': 27, 'mismatch': 27, 'pass': 27}
    assert batches == dict(receipt_only_pass=27, any_mismatch=19,
                           unresolved_without_mismatch=7, all_verified=1)
    return dict(kinds=kinds, batches=dict(batches), items=dict(items), cases=cases)


def shared_slot(mid, managed=True):
    # Merge two ordered writes with four ordered observations. No transaction spans samples.
    def connect():
        return sqlite3.connect('file:slot?mode=memory&cache=shared', uri=True, isolation_level=None)
    with closing(connect()) as writer, closing(connect()) as reader:
        writer.execute('CREATE TABLE slot(version TEXT, epoch INTEGER)')
        writer.execute("INSERT INTO slot VALUES ('A', 0)")
        counts, rows = Counter(), []
        for writes in combinations(range(6), 2):
            writer.execute("UPDATE slot SET version='A', epoch=0")  # New test case
            events, reads = [], []
            for step in range(6):
                if step in writes:
                    version = mid if step == writes[0] else 'A'
                    writer.execute('UPDATE slot SET version=?, epoch=epoch+?', (version, int(managed)))
                    events.append('write_' + version)
                else:
                    reads.append(reader.execute('SELECT version, epoch FROM slot').fetchone())
                    events.append(('begin', 'sample1', 'sample2', 'end')[len(reads)-1])
            (v0, e0), (v1, _), (v2, _), (v3, e3) = reads
            # The reference question concerns only the two sampled versions.
            contaminated = (v1, v2) != ('A', 'A')
            assert contaminated == (mid == 'B' and any(
                writes[0] < events.index(s) < writes[1] for s in ['sample1', 'sample2']))
            endpoints = v0 == v3 == 'A'
            epoch = endpoints and e0 == e3
            counts['schedules'] += 1
            counts['contaminated'] += contaminated
            for key, accepted in [('endpoints', endpoints), ('epoch', epoch)]:
                counts[key+'_missed'] += int(contaminated and accepted)
                counts[key+'_rejected_clean_samples'] += int(not contaminated and not accepted)
            rows.append(dict(events=events, observations=reads, contaminated=contaminated,
                             endpoints_accepted=endpoints, epoch_accepted=epoch))
        assert len(rows) == 15
        if managed:
            assert counts['epoch_missed'] == 0
        else:
            assert counts['epoch_missed'] == counts['endpoints_missed'] > 0
        expected = {
            ('B', True): (8, 3, 2, 0, 5),
            ('A', True): (0, 0, 0, 0, 12),
            ('B', False): (8, 3, 2, 3, 2),
        }
        assert tuple(counts[k] for k in (
            'contaminated', 'endpoints_missed', 'endpoints_rejected_clean_samples',
            'epoch_missed', 'epoch_rejected_clean_samples'
        )) == expected[mid, managed]
        return dict(summary=dict(counts), schedules=rows)


if __name__ == '__main__':
    print(json.dumps(dict(handoff=handoff(), aba=shared_slot('B'), aaa=shared_slot('A'),
                          uncounted=shared_slot('B', False)), ensure_ascii=False, indent=2))
