"""Deterministic discrete-event fleet simulation. Internal times in ms. SIMULATION, not a measurement."""
import bisect
import heapq
import math
import random
from collections import deque

from .calibration import SERVICE

POLICIES = ["B0", "B1", "B2", "B3", "B4", "B5"]
POLICY_NAMES = {"B0": "local-only", "B1": "remote-only", "B2": "estimated fastest", "B3": "fixed reserve",
                "B4": "foreground-informed admission", "B5": "remote-first, local fallback"}
TINY, NANO, JET = SERVICE["pi_tiny_t4"], SERVICE["pi_nano_t4"], SERVICE["jetson_cuda_tiny"]
RESERVE_MS = NANO.p95 + 2.0
B3_DEPTH_ALLOW = 2
FLOW_FIELDS = ["req", "veh", "kind", "node", "model", "t_send", "t_arr", "t_start", "t_end", "t_resp", "outcome"]
REQ_FIELDS = ["req", "veh", "t_release", "t_deadline", "outcome", "via", "t_commit"]


def rng_for(seed, name):
    return random.Random("fleetmesh-sim:%s:%s" % (seed, name))


class World:
    """Policy-independent workload: vehicle paths, releases, foreground schedules (shared by all policies)."""

    def __init__(self, sc, seed):
        self.sc, self.seed = sc, seed
        M = sc.map_m
        c = M / 2
        n = sc.n_helpers
        if n == 1:
            self.helpers = [(c, c)]
        else:
            self.helpers = [(c, c)] + [
                (c + 0.35 * M * math.cos(2 * math.pi * i / (n - 1) + 0.6),
                 c + 0.35 * M * math.sin(2 * math.pi * i / (n - 1) + 0.6)) for i in range(n - 1)]
        self.paths, self.periods = [], []
        step = 250.0
        ng = max(int(M // step), 1)
        end_ms = (sc.duration_s + 5) * 1000
        for v in range(sc.n_veh):
            vr = rng_for(seed, "veh%d" % v)
            if M < 100:
                self.paths.append([(0.0, M / 2, M / 2), (end_ms, M / 2, M / 2)])
            else:
                gx, gy = vr.randint(0, ng), vr.randint(0, ng)
                pts = [(0.0, gx * step, gy * step)]
                t, last = 0.0, None
                while t < end_ms:
                    opts = [(dx, dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                            if 0 <= gx + dx <= ng and 0 <= gy + dy <= ng
                            and (last is None or (dx, dy) != (-last[0], -last[1]))]
                    dx, dy = vr.choice(opts)
                    gx, gy, last = gx + dx, gy + dy, (dx, dy)
                    t += step / vr.uniform(6, 14) * 1000
                    pts.append((t, gx * step, gy * step))
                self.paths.append(pts)
            self.periods.append(vr.uniform(*sc.period_ms))
        self.times = [[p[0] for p in path] for path in self.paths]
        rel = []
        for v in range(sc.n_veh):
            vr = rng_for(seed, "rel%d" % v)
            t = vr.uniform(0, self.periods[v])
            while t < sc.duration_s * 1000:
                rel.append((t, v))
                mult = 1.0
                for ts, m in sc.load_profile:
                    if t >= ts * 1000:
                        mult = m
                t += self.periods[v] / mult * vr.uniform(0.95, 1.05)
        rel.sort()
        self.releases = rel
        self.fg = []          # per helper: [(release_ms, service_ms)]
        for h in range(n):
            fr = rng_for(seed, "fg%d" % h)
            t = fr.uniform(0, sc.fg_period_ms)
            lst = []
            while t < sc.duration_s * 1000:
                lst.append((t, JET.sample(fr)))
                t += sc.fg_period_ms + fr.uniform(-5, 5)
            self.fg.append(lst)
        self.fg_times = [[x[0] for x in l] for l in self.fg]

    def pos(self, v, t):
        ts, path = self.times[v], self.paths[v]
        i = min(max(bisect.bisect_right(ts, t) - 1, 0), len(path) - 2)
        t0, x0, y0 = path[i]
        t1, x1, y1 = path[i + 1]
        f = min(max((t - t0) / (t1 - t0), 0.0), 1.0)
        return x0 + (x1 - x0) * f, y0 + (y1 - y0) * f


class Att:
    __slots__ = ("req", "kind", "node", "model", "t_send", "t_arr", "t_start", "t_end", "t_resp", "outcome", "svc")

    def __init__(self, req, kind, node, model, t):
        self.req, self.kind, self.node, self.model, self.t_send = req, kind, node, model, t
        self.t_arr = self.t_start = self.t_end = self.t_resp = self.outcome = self.svc = None


class Req:
    def __init__(self, i, v, t0, dl):
        self.id, self.veh, self.t0, self.dl = i, v, t0, dl
        self.done = False
        self.via = None
        self.t_commit = None
        self.atts = []
        self.local_launched = False
        self.retried = False
        self.late = False
        self.cands = []
        self.no_helper = False


class Helper:
    def __init__(self, i, pos, seed):
        self.i, self.pos = i, pos
        self.up = True
        self.epoch = 0
        self.q = deque()
        self.run = None
        self.bq = 0
        self.max_bq = 0
        self.fg_inflight = 0
        self.busy_b = self.busy_f = 0.0
        self.down_ms = 0.0
        self.down_since = None
        self.rng = rng_for(seed, "svc_h%d" % i)
        self.fg_rel = self.fg_miss = self.fg_done = self.fg_drop = self.fg_lost = 0
        self.borrowed_done = 0


class Job:
    __slots__ = ("kind", "att", "rel", "svc", "t_start")

    def __init__(self, kind, att=None, rel=0.0, svc=0.0):
        self.kind, self.att, self.rel, self.svc, self.t_start = kind, att, rel, svc, None


class Veh:
    def __init__(self, i, seed):
        self.i = i
        self.lq = []
        self.run = None
        self.rng = rng_for(seed, "svc_v%d" % i)
        self.tel = {}      # helper -> report from last reply
        self.net = {}      # helper -> EWMA network overhead (ms)
        self.suspect = {}  # helper -> suspect-until (ms)


class Sim:
    def __init__(self, sc, policy, seed, world=None):
        assert policy in POLICIES
        self.sc, self.policy, self.seed = sc, policy, seed
        self.w = world or World(sc, seed)
        self.hel = [Helper(i, p, seed) for i, p in enumerate(self.w.helpers)]
        self.veh = [Veh(i, seed) for i in range(sc.n_veh)]
        self.netrng = rng_for(seed, "net:" + policy)
        self.heap, self.seq, self.now = [], 0, 0.0
        self.reqs = []
        self.bin = {"offered": {}, "timely": {}, "fg_rel": {}, "fg_miss": {}}
        self.qseries = [[] for _ in self.hel]   # per helper [waiting_total, waiting_borrowed, busy]
        self.events_out = []
        self.degr = []
        self.end_ms = sc.duration_s * 1000 + 2000

    def at(self, t, fn, *a):
        self.seq += 1
        heapq.heappush(self.heap, (t, self.seq, fn, a))

    def _inc(self, key, s, d=1):
        self.bin[key][s] = self.bin[key].get(s, 0) + d

    def run_all(self):
        sc = self.sc
        for e in sc.events:
            if e["kind"] == "fail":
                self.at(e["t"] * 1000, self.h_fail, e["helper"], e["dur"] * 1000)
                self.events_out.append({"t": e["t"], "kind": "helper_fail", "helper": e["helper"], "dur": e["dur"]})
                self.events_out.append({"t": e["t"] + e["dur"], "kind": "helper_recover", "helper": e["helper"]})
            else:
                sc_ = e.get("scope", "all")
                self.degr.append((e["t"] * 1000, (e["t"] + e["dur"]) * 1000, sc_,
                                  e.get("lat_mult", 1.0), e.get("bw_mult", 1.0), e.get("loss_add", 0.0)))
                self.events_out.append({"t": e["t"], "kind": "link_degrade", "scope": sc_, "dur": e["dur"],
                                        "lat_mult": e.get("lat_mult", 1.0), "bw_mult": e.get("bw_mult", 1.0),
                                        "loss_add": e.get("loss_add", 0.0)})
        for h, lst in enumerate(self.w.fg):
            for (t, svc) in lst:
                self.at(t, self.fg_release, h, t, svc)
        for i, (t, v) in enumerate(self.w.releases):
            self.at(t, self.release, i, v, t)
        k = 0
        while k * 100.0 <= self.end_ms:
            self.at(k * 100.0, self.sample_q)
            k += 1
        while self.heap:
            t, _, fn, a = heapq.heappop(self.heap)
            if t > self.end_ms:
                break
            self.now = t
            fn(t, *a)
        for h in self.hel:
            if h.down_since is not None:
                h.down_ms += self.end_ms - h.down_since
        return self

    def sample_q(self, t):
        for h in self.hel:
            self.qseries[h.i].append([len(h.q), h.bq, 1 if h.run else 0])

    # ---- network
    def dist(self, v, h, t):
        x, y = self.w.pos(v, t)
        hx, hy = self.hel[h].pos
        return math.hypot(x - hx, y - hy)

    def degr_at(self, t, h):
        lm = bm = 1.0
        la = 0.0
        for t0, t1, scope, l, b, a in self.degr:
            if t0 <= t < t1 and (scope == "all" or scope == h):
                lm *= l
                bm *= b
                la += a
        return lm, bm, la

    def link_ms(self, v, h, t, nbytes, est=False):
        sc = self.sc
        d = self.dist(v, h, t)
        lm, bm, la = (1.0, 1.0, 0.0) if est else self.degr_at(t, h)
        lat = (sc.base_ms + sc.per_km_ms * d / 1000) * lm
        bw = sc.bw_mbps * bm * max(0.3, 1 - 0.7 * min(d / sc.range_m, 1.0))
        ser = nbytes * 8 / (bw * 1e3)
        if est:
            return lat + ser
        lat *= self.netrng.lognormvariate(0, sc.jitter_sigma)
        p = min(sc.loss + la, 0.9)
        n = 0
        while n < 4 and self.netrng.random() < p:
            lat += sc.rto_ms
            n += 1
        return lat + ser

    # ---- requester side
    def cands(self, v, t):
        sc = self.sc
        ds = sorted((self.dist(v, h.i, t), h.i) for h in self.hel)
        return [h for d, h in ds if d <= sc.range_m][:sc.max_cands]

    def tel_depth(self, v, h, t):
        tel = self.veh[v].tel.get(h)
        if tel and t - tel["t"] <= 1000:
            return tel["depth"] + tel["fgb"], tel["svc"]
        return 1.0, JET.p95   # conservative calibrated estimate (one job ahead, p95 service) when stale or missing

    def est_remote(self, v, h, t):
        net = self.veh[v].net.get(h)
        if net is None:
            net = self.link_ms(v, h, t, self.sc.req_bytes, est=True) + self.link_ms(v, h, t, self.sc.resp_bytes, est=True)
        depth, svc = self.tel_depth(v, h, t)
        return net + depth * svc + svc

    def local_wait(self, v, t):
        ve = self.veh[v]
        w = 0.0
        if ve.run:
            w += max(ve.run.t_start + (TINY if ve.run.model == "tiny" else NANO).p50 - t, 0)
        return w + len(ve.lq) * TINY.p50

    def pick_model(self, req, t):
        w = self.local_wait(req.veh, t)
        if t + w + TINY.p95 < req.dl:
            return "tiny"
        if t + w + NANO.p95 < req.dl:
            return "nano"
        return None

    def release(self, t, i, v, t0):
        req = Req(i, v, t0, t0 + self.sc.deadline_ms)
        self.reqs.append(req)
        self._inc("offered", int(t // 1000))
        P = self.policy
        if P == "B0":
            self.launch_local(req, t, "tiny")
            return
        req.cands = [h for h in self.cands(v, t) if self.veh[v].suspect.get(h, 0) <= t]
        if P == "B1":
            if not req.cands:
                req.no_helper = True
                return
            self.send_remote(req, req.cands[0], t)
            return
        remote = sorted((self.est_remote(v, h, t), h) for h in req.cands)
        loc_model = self.pick_model(req, t)
        if P == "B2":
            loc_est = self.local_wait(v, t) + (NANO.p50 if loc_model == "nano" else TINY.p50)
            if remote and (loc_model is None or remote[0][0] < loc_est):
                self.send_remote(req, remote[0][1], t)
            else:
                self.launch_local(req, t, loc_model or "tiny")
            return
        ok = []
        for e, h in remote:
            if P in ("B3", "B4"):
                depth, _ = self.tel_depth(v, h, t)
                if t + e > req.dl - RESERVE_MS or depth > B3_DEPTH_ALLOW:
                    continue
                if P == "B4" and not self.fg_guard(h, v, t):
                    continue
            ok.append(h)
        if ok:
            self.send_remote(req, ok[0], t)
            self.at(max(req.dl - RESERVE_MS, t), self.timer, req)
        else:
            self.launch_local(req, t, loc_model or "tiny")

    def fg_guard(self, h, v, t):
        """B4 recheck at dispatch: would the borrowed job (queue estimate from stale reports, p95 service)
        run across a foreground release so that foreground slack is lost? Uses the foreground schedule."""
        sc = self.sc
        arrive = t + self.link_ms(v, h, t, sc.req_bytes, est=True)
        depth, _ = self.tel_depth(v, h, t)
        fin = arrive + depth * JET.p50 + JET.p95
        lst, ts = self.w.fg[h], self.w.fg_times[h]
        k = bisect.bisect_left(ts, arrive)
        while k < len(lst) and lst[k][0] < fin:
            if fin + JET.p95 - lst[k][0] > sc.fg_deadline_ms:
                return False
            k += 1
        return True

    def timer(self, t, req):
        if not req.done and not req.local_launched:
            self.fallback(req, t)

    def fallback(self, req, t):
        m = self.pick_model(req, t)
        if m:
            self.launch_local(req, t, m)

    def send_remote(self, req, h, t):
        att = Att(req, "R", h, "jetson_tiny", t)
        req.atts.append(att)
        self.at(t + self.link_ms(req.veh, h, t, self.sc.req_bytes), self.h_arrive, att)

    def launch_local(self, req, t, model):
        att = Att(req, "L", -1, model, t)
        req.atts.append(att)
        req.local_launched = True
        ve = self.veh[req.veh]
        if ve.run is not None and len(ve.lq) >= self.sc.local_wait_cap:
            att.outcome = "dropped"
            return
        ve.lq.append(att)
        self.local_start(t, ve)

    def local_start(self, t, ve):
        while ve.run is None and ve.lq:
            att = ve.lq.pop(0)
            req = att.req
            D = TINY if att.model == "tiny" else NANO
            if req.done:
                att.outcome = "superseded"
                continue
            if t + D.p50 >= req.dl:
                att.outcome = "expired"
                continue
            att.t_start = t
            att.svc = D.sample(ve.rng)
            ve.run = att
            self.at(t + att.svc, self.local_done, ve, att)

    def local_done(self, t, ve, att):
        att.t_end = att.t_resp = t
        ve.run = None
        self.result(att, t)
        self.local_start(t, ve)

    def result(self, att, t):
        req = att.req
        if t < req.dl and not req.done:
            req.done = True
            req.via = att.kind + ":" + att.model
            req.t_commit = t
            att.outcome = "ok"
            self._inc("timely", int(t // 1000))
        elif t >= req.dl:
            att.outcome = "late"
            req.late = True
        else:
            att.outcome = "redundant"

    def on_failure(self, req, att, status, t):
        att.outcome = status
        if req.done or t >= req.dl:
            return
        P = self.policy
        ve = self.veh[req.veh]
        if status == "unavailable":
            ve.suspect[att.node] = t + self.sc.suspect_ms
        lim = req.dl - (RESERVE_MS if P in ("B3", "B4", "B5") else 0.0)
        if status == "unavailable" and not req.retried:
            req.retried = True   # at most one budget-gated remote retry, only on UNAVAILABLE
            for h in req.cands:
                if h != att.node and ve.suspect.get(h, 0) <= t and t + self.est_remote(req.veh, h, t) < lim:
                    self.send_remote(req, h, t)
                    return
        if P != "B1" and not req.local_launched:
            self.fallback(req, t)

    def recv(self, t, att, status, tel):
        req = att.req
        att.t_resp = t
        ve = self.veh[req.veh]
        h = att.node
        ve.tel[h] = dict(t=t, depth=tel[0], fgb=tel[1], svc=tel[2] or JET.p95)
        if att.t_arr is not None and att.t_end is not None:
            net = (t - att.t_send) - (att.t_end - att.t_arr)
            ve.net[h] = net if h not in ve.net else 0.7 * ve.net[h] + 0.3 * net
        if status == "ok":
            self.result(att, t)
        else:
            self.on_failure(req, att, status, t)

    # ---- helper side
    def reply(self, t, att, status):
        h = self.hel[att.node]
        tel = (h.bq + (1 if h.run and h.run.kind == "b" else 0),
               sum(1 for j in h.q if j.kind == "f") + (1 if h.run and h.run.kind == "f" else 0),
               att.svc)
        self.at(t + self.link_ms(att.req.veh, att.node, t, self.sc.resp_bytes), self.recv, att, status, tel)

    def h_wait_est(self, h, t):
        w = max(h.run.t_start + JET.p50 - t, 0) if h.run else 0.0
        return w + len(h.q) * JET.p50

    def h_arrive(self, t, att):
        h = self.hel[att.node]
        req = att.req
        att.t_arr = t
        if not h.up:
            self.reply(t, att, "unavailable")
            return
        if h.bq >= self.sc.bq_bound or t + self.h_wait_est(h, t) + JET.p50 + 0.2 >= req.dl:
            self.reply(t, att, "rejected")
            return
        h.q.append(Job("b", att))
        h.bq += 1
        h.max_bq = max(h.max_bq, h.bq)
        self.h_start(t, h)

    def h_start(self, t, h):
        while h.up and h.run is None and h.q:
            job = h.q.popleft()
            if job.kind == "b":
                h.bq -= 1
                att = job.att
                if t + JET.p50 >= att.req.dl:
                    self.reply(t, att, "expired")
                    continue
                job.svc = JET.sample(h.rng)
                att.svc = job.svc
                att.t_start = t
            job.t_start = t
            h.run = job
            self.at(t + job.svc, self.h_done, h, h.epoch, job)

    def h_done(self, t, h, epoch, job):
        if epoch != h.epoch:
            return
        h.run = None
        if job.kind == "b":
            h.busy_b += job.svc
            h.borrowed_done += 1
            job.att.t_end = t
            self.reply(t, job.att, "ok")
        else:
            h.busy_f += job.svc
            h.fg_inflight -= 1
            h.fg_done += 1
            if t - job.rel >= self.sc.fg_deadline_ms:
                h.fg_miss += 1
                self._inc("fg_miss", int(job.rel // 1000))
        self.h_start(t, h)

    def fg_release(self, t, hi, rel, svc):
        h = self.hel[hi]
        if not h.up:
            return
        h.fg_rel += 1
        s = int(rel // 1000)
        self._inc("fg_rel", s)
        if h.fg_inflight >= self.sc.fg_cap:
            h.fg_miss += 1
            h.fg_drop += 1
            self._inc("fg_miss", s)
            return
        h.fg_inflight += 1
        h.q.append(Job("f", rel=rel, svc=svc))
        self.h_start(t, h)

    def h_fail(self, t, hi, dur):
        h = self.hel[hi]
        h.up = False
        h.epoch += 1
        h.down_since = t
        jobs = list(h.q) + ([h.run] if h.run else [])
        h.q.clear()
        h.run = None
        h.bq = 0
        for j in jobs:
            if j.kind == "b":
                self.at(t + self.sc.detect_ms, self.lost_notify, j.att)
            else:   # excluded from the foreground miss-rate denominator (reported separately)
                h.fg_lost += 1
                h.fg_rel -= 1
                self._inc("fg_rel", int(j.rel // 1000), -1)
        h.fg_inflight = 0
        self.at(t + dur, self.h_recover, hi)

    def lost_notify(self, t, att):
        att.t_resp = t
        self.on_failure(att.req, att, "unavailable", t)
        att.outcome = "lost"

    def h_recover(self, t, hi):
        h = self.hel[hi]
        h.up = True
        h.down_ms += t - h.down_since
        h.down_since = None

    def final_outcome(self, r):
        if r.done:
            return "timely"
        if r.late:
            return "late"
        if r.no_helper:
            return "no_helper"
        for a in reversed(r.atts):
            if a.outcome:
                return a.outcome
        return "unfinished"
