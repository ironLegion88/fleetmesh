#!/usr/bin/env python3
"""Convert raw simulator traces (not in git) into compact JS data modules for the viewer.

  python tools/build_data.py [--src <sim/out dir>] [--seed 1]

Writes data/<scenario>__<policy>.js (each calls FM.put) and data/index.js.
Visual sampling (documented in the viewer): all counters/series come from exact
per-second arrays; individual flows and miss stamps are strided samples so the
animation stays legible. Times are integer milliseconds, delta encoded.
"""
import argparse, json, math, os

DEF_SRC = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', '..',
                                        'FleetMesh-Presentation', 'sim', 'out'))
OUT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data'))
SCEN = ['city-rush-hour', 'helper-failure-t60', 'link-degradation', 'lab-pair']
POL = ['B0', 'B1', 'B2', 'B3', 'B4', 'B5']
FOUT = {None: 0, 'ok': 1, 'late': 2, 'redundant': 3, 'superseded': 4, 'rejected': 5,
        'unavailable': 6, 'lost': 7, 'expired': 8, 'dropped': 9}
ROUT = ['late', 'rejected', 'unavailable', 'lost', 'expired', 'dropped', 'no_helper', 'unfinished']
MAX_REMOTE, MAX_LOCAL, MAX_STAMPS = 9000, 3000, 3000


def ms(v):
    return -1 if v is None else int(round(v * 1000))


def stride(n, cap):
    return max(1, math.ceil(n / cap))


def build(scen, pol, seed, src, summary, fg_base):
    d = json.load(open(os.path.join(src, scen, 'seed%d' % seed, pol + '.trace.json')))
    fl = d['flows']
    nR = sum(1 for f in fl if f[2] == 'R')
    nL = len(fl) - nR
    kr, kl = stride(nR, MAX_REMOTE), stride(nL, MAX_LOCAL)
    rows = []
    for f in fl:
        req, veh, kind, node, model, ts, ta, tst, te, tr, out = f
        if kind == 'R':
            if req % kr:
                continue
            k = 2
        else:
            if req % kl:
                continue
            k = 1 if model == 'nano' else 0
        base = ms(ts)
        rows.append((base, veh, k, node, FOUT.get(out, 0),
                     -1 if ta is None else ms(ta) - base, -1 if tst is None else ms(tst) - base,
                     -1 if te is None else ms(te) - base, -1 if tr is None else ms(tr) - base))
    rows.sort()
    flat, prev = [], 0
    for r in rows:
        flat += [r[0] - prev] + list(r[1:])
        prev = r[0]
    miss = [(ms(q[3]), q[1], ROUT.index(q[4]) if q[4] in ROUT else 0) for q in d['requests'] if q[4] != 'timely']
    nm = len(miss)
    miss = sorted(miss[::stride(nm, MAX_STAMPS)])
    st, prev = [], 0
    for m in miss:
        st += [m[0] - prev, m[1], m[2]]
        prev = m[0]
    veh = []
    for v in d['nodes']['vehicles']:
        p = []
        for t, x, y in v['path']:
            p += [round(t, 2), round(x, 1), round(y, 1)]
        veh.append([v['period_ms'], p])
    qs = d['queue_series']
    hq = qs['helpers']
    nh = len(hq)
    ns = min(len(h) for h in hq)
    q = []
    for h in hq:
        arr = []
        for s in h[:ns]:
            arr += [s[0], s[1], s[2]]
        q.append(arr)
    dur = int(math.ceil(d['duration_s']))
    depth_s, busy_s = [], []
    per = int(round(1 / qs['dt_s']))
    for sec in range(dur):
        a, b = sec * per, min(ns, (sec + 1) * per)
        if a >= b:
            depth_s.append(0)
            busy_s.append(0)
            continue
        depth_s.append(round(sum(h[i][0] for h in hq for i in range(a, b)) / (nh * (b - a)), 2))
        busy_s.append(round(sum(h[i][2] for h in hq for i in range(a, b)) / (nh * (b - a)), 3))
    ps = [x for x in summary['per_seed'] if x['seed'] == seed][0]['policies'][pol]
    s1 = d['series_1s']
    return {
        'scenario': scen, 'policy': pol, 'policy_name': d['policy_name'], 'seed': seed,
        'description': d['description'], 'duration': d['duration_s'], 'size': d['map']['size_m'],
        'params': d['params'], 'runs': d['calibration_runs'], 'disclaimer': d['disclaimer'],
        'helpers': [[h['id'], h['x'], h['y']] for h in d['nodes']['helpers']],
        'events': d['events'], 'veh': veh,
        'flows': flat, 'stamps': st, 'dtq': qs['dt_s'], 'q': q, 'ns': ns,
        'depth_s': depth_s, 'busy_s': busy_s,
        's1': {k: s1[k] for k in ('offered', 'timely', 'fg_released', 'fg_missed')},
        'fg_base': fg_base,
        'samp': {'flows_total': len(fl), 'flows_kept': len(rows), 'stamps_total': nm, 'stamps_kept': len(miss)},
        'sum': {k: ps[k] for k in ('offered', 'timely_useful', 'timely_useful_rate', 'outcomes', 'timely_via',
                                   'foreground', 'foreground_interference') if k in ps},
        'sum_helpers': [{k: h[k] for k in ('helper', 'utilization', 'queue_depth_mean', 'queue_depth_max', 'down_s')}
                        for h in ps['helpers']],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default=DEF_SRC)
    ap.add_argument('--seed', type=int, default=1)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    index, total = {}, 0
    for scen in SCEN:
        summary = json.load(open(os.path.join(a.src, scen, 'summary.json')))
        b0 = json.load(open(os.path.join(a.src, scen, 'seed%d' % a.seed, 'B0.trace.json')))['series_1s']
        fg_base = [b0['fg_released'], b0['fg_missed']]
        index[scen] = {'description': summary['description'], 'policies': {}}
        for pol in POL:
            o = build(scen, pol, a.seed, a.src, summary, fg_base)
            index[scen]['policies'][pol] = {
                'name': o['policy_name'], 'rate': o['sum']['timely_useful_rate'],
                'fg_pp': o['sum'].get('foreground_interference', {}).get('fg_miss_change_pp', 0)}
            index[scen]['duration'] = o['duration']
            txt = 'FM.put(%s,%s,%s);\n' % (json.dumps(scen), json.dumps(pol), json.dumps(o, separators=(',', ':')))
            with open(os.path.join(OUT, '%s__%s.js' % (scen, pol)), 'w') as fh:
                fh.write(txt)
            total += len(txt)
            print('%-20s %s %7.0f KB flows %d/%d stamps %d/%d' % (
                scen, pol, len(txt) / 1024, o['samp']['flows_kept'], o['samp']['flows_total'],
                o['samp']['stamps_kept'], o['samp']['stamps_total']))
    with open(os.path.join(OUT, 'index.js'), 'w') as fh:
        fh.write('FM.index=%s;\n' % json.dumps(index, separators=(',', ':')))
    print('total %.1f MB' % (total / 1048576))


if __name__ == '__main__':
    main()
