#!/usr/bin/env python3
"""Laboratorio dell'avversario: quanto conta chi affronti, misurato sulla stagione in corso.

La pagina Formazione playoff stima i punti di una giornata come
    media = (1 − f) · proiezione ESPN + f · forma (ultime 5 partite giocate).
Il peso f si sceglie sulla prima parte della stagione e si prova sulle ultime quattro giornate
(vedi form_weight): a dicembre 2026 il 35% usato prima era peggio in tutti i ruoli.
La proiezione ESPN conosce già l'avversario, la forma no. Qui si verifica sulle giornate
giocate se e quanto correggere, con due misure dell'avversario:

  fd  difesa per ruolo: punti PPR concessi al ruolo dalla difesa avversaria nelle giornate
      precedenti (metà stagione, metà ultime 4) diviso la media della lega, ristretto verso 1
      con poche partite. Fonte: nflverse stats_player_week (tutti i giocatori NFL).
  vr  Vegas: punti attesi della squadra (totale e spread di chiusura, nflverse games.csv)
      diviso i punti che la squadra ha segnato in media nelle giornate precedenti. Per un
      D/ST si usa quello dell'attacco avversario.

Per ogni ruolo si stima, con minimi quadrati (ridge) sugli scarti dalla formula di base:
    punti − base ≈ a·P·(vr−1) + b·F·(fd−1) + c·F·(vr−1) + d·P·(fd−1)
dove P è la proiezione ESPN pre-partita (espn_week_N.json) e F la forma prima di quella
giornata. Il termine d è il controllo del doppio conteggio: se ESPN ha già messo dentro la
difesa, d resta vicino a zero e non viene usato.

Validazione: si stima sulle giornate fino a quattro prima dell'ultima e si prova sulle
ultime quattro; si tiene il sottoinsieme di termini che riduce l'errore quadratico sulle
giornate di prova di almeno l'1%, poi lo si ristima su tutto. Lo stesso per l'oscillazione:
σ · (1 + g·(vr−1)), tenuto solo se migliora la verosimiglianza sulle giornate di prova.

Uscita (console.json → "mlab"): coefficienti per ruolo, esito della validazione, fattori
difesa di oggi e i punti attesi Vegas delle prossime giornate.
"""
import csv, json, math, os, statistics
from collections import defaultdict
from itertools import combinations

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
BUILD = os.path.join(ROOT, "data", "build")
ABBR = {"LA": "LAR", "WAS": "WSH", "JAC": "JAX", "SD": "LAC", "OAK": "LV", "STL": "LAR"}
ab = lambda t: ABBR.get(t, t)
POS4 = ("QB", "RB", "WR", "TE")
POSS = POS4 + ("K", "DST")
TEST_WEEKS = 4


def f(v):
    try:
        return float(v) if v not in (None, "", "NA") else None
    except ValueError:
        return None


def rows(path):
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def solve(A, b):
    n = len(b)
    M = [r[:] + [b[i]] for i, r in enumerate(A)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[piv] = M[piv], M[c]
        d = M[c][c] or 1e-12
        for r in range(n):
            if r != c:
                k = M[r][c] / d
                for j in range(c, n + 1):
                    M[r][j] -= k * M[c][j]
    return [M[i][n] / (M[i][i] or 1e-12) for i in range(n)]


def ridge(X, y, lam):
    d = len(X[0])
    A = [[sum(r[i] * r[j] for r in X) + (lam if i == j else 0) for j in range(d)] for i in range(d)]
    b = [sum(r[i] * yy for r, yy in zip(X, y)) for i in range(d)]
    return solve(A, b)


# ------------------------------------------------------------------ misure dell'avversario
class Season:
    """Tutto quello che serve di una stagione NFL: Vegas, punti segnati, punti concessi per ruolo."""

    def __init__(self, season, games_rows):
        self.V = {}
        for r in games_rows:
            if r.get("season") != str(season) or r.get("game_type") != "REG":
                continue
            w, h, a = int(r["week"]), ab(r["home_team"]), ab(r["away_team"])
            tot, spr = f(r.get("total_line")), f(r.get("spread_line"))   # spread > 0: casa favorita
            ok = tot is not None and spr is not None
            self.V[(w, h)] = {"imp": (tot + spr) / 2 if ok else None, "pts": f(r.get("home_score")), "opp": a}
            self.V[(w, a)] = {"imp": (tot - spr) / 2 if ok else None, "pts": f(r.get("away_score")), "opp": h}
        pts = [v["pts"] for v in self.V.values() if v["pts"] is not None]
        self.league = statistics.mean(pts) if pts else 22.0
        self.scored = defaultdict(list)                      # squadra -> [(w, punti)]
        for (w, t), v in self.V.items():
            if v["pts"] is not None:
                self.scored[t].append((w, v["pts"]))
        self.own = {(w, v["opp"]): t for (w, t), v in self.V.items()}   # chi gioca contro 'opp'
        # punti PPR concessi per ruolo, da tutti i giocatori NFL della stagione
        self.allow = defaultdict(lambda: defaultdict(float))
        self.players = defaultdict(list)                     # (gsis, pos) -> [(w, pts, opp)]
        p = os.path.join(RAW, "nflverse", f"stats_player_week_{season}.csv")
        if os.path.exists(p):
            for r in rows(p):
                if r.get("season_type") not in (None, "", "REG"):
                    continue
                pos, opp = r.get("position"), ab(r.get("opponent_team") or "")
                if pos in POS4 and opp:
                    v = f(r.get("fantasy_points_ppr")) or 0
                    w = int(r["week"])
                    self.allow[(opp, w)][pos] += v
                    self.players[(r["player_id"], pos)].append((w, v, opp))
        self.by_def = defaultdict(list)
        self.lg_week = defaultdict(lambda: defaultdict(list))
        for (t, w), d in self.allow.items():
            self.by_def[t].append((w, d))
            for pos in POS4:
                self.lg_week[w][pos].append(d.get(pos, 0))
        for t in self.by_def:
            self.by_def[t].sort(key=lambda x: x[0])

    def team_avg(self, team, w):
        """Punti segnati a gara prima della giornata w, ristretti verso la media della lega."""
        s = [p for ww, p in self.scored.get(team, []) if ww < w]
        return (sum(s) + 3 * self.league) / (len(s) + 3)

    def vr(self, team, w):
        g = self.V.get((w, team)) or {}
        return g["imp"] / self.team_avg(team, w) if g.get("imp") else None

    def fd(self, team, pos, w):
        """Quanto concede la difesa al ruolo prima della giornata w (1 = media della lega)."""
        mine = [d.get(pos, 0) for ww, d in self.by_def.get(team, []) if ww < w]
        if not mine:
            return 1.0, 0
        lg = [v for ww, d in self.lg_week.items() if ww < w for v in d[pos]]
        L = statistics.mean(lg) if lg else 1
        raw = 0.5 * statistics.mean(mine) / L + 0.5 * statistics.mean(mine[-4:]) / L
        n = len(mine)
        return (n * raw + 4 * 1.0) / (n + 4), n


def fd_cached(S):
    cache = {}

    def get(team, pos, w):
        k = (team, pos, w)
        if k not in cache:
            cache[k] = S.fd(team, pos, w)[0]
        return cache[k]
    return get


# ------------------------------------------------------------------ 1. stagioni passate: la forma
def history_samples(seasons, games_rows):
    """Campioni (y, F, fd, vr) dalle stagioni chiuse, solo QB/RB/WR/TE rilevanti."""
    out = []
    for yy in seasons:
        S = Season(yy, games_rows)
        fdg = fd_cached(S)
        for (gs, pos), g in S.players.items():
            g.sort()
            hist = []
            for w, y, opp in g:
                F = statistics.mean(hist[-5:]) if len(hist) >= 2 else None
                hist.append(y)
                if F is None or F < 4 or w < 3 or w > 18:
                    continue
                team = S.own.get((w, opp))
                vr = S.vr(team, w) if team else None
                if vr is None:
                    continue
                out.append({"yy": yy, "pos": pos, "w": w, "y": y, "F": F, "fd": fdg(opp, pos, w), "vr": vr})
    return out


def fit_form(Sx):
    """y − F ≈ b·F·(fd−1) + c·F·(vr−1)"""
    X = [[s["F"] * (s["fd"] - 1), s["F"] * (s["vr"] - 1)] for s in Sx]
    y = [s["y"] - s["F"] for s in Sx]
    b, c = ridge(X, y, 1e-3 * len(Sx))
    return {"b": b, "c": c}


def mult(s, co):
    return max(0.6, min(1.5, 1 + co.get("b", 0) * (s["fd"] - 1) + co.get("c", 0) * (s["vr"] - 1)))


def stats_of(Sx, predf):
    if not Sx:
        return None
    e = [s["y"] - predf(s) for s in Sx]
    return {"n": len(e), "mae": round(statistics.mean(abs(x) for x in e), 3),
            "rmse": round(math.sqrt(statistics.mean(x * x for x in e)), 3)}


def fit_sigma(Sx, predf):
    """σ relativo che cresce (g > 0) o cala con i punti attesi Vegas: σ·(1 + g·(vr−1))."""
    R = [((s["y"] - predf(s)) ** 2 / max(9.0, predf(s)) ** 2, s["vr"] - 1) for s in Sx]
    qbar = statistics.mean(q for q, _ in R)
    sxx = sum(x * x for _, x in R) or 1
    g = sum(x * (q - qbar) for q, x in R) / (2 * qbar * sxx)
    return max(-1.0, min(1.5, g)), R


def loglik(R, g, ref):
    k2 = statistics.mean(q / (1 + g * x) ** 2 for q, x in ref)
    return statistics.mean(-math.log(k2 * (1 + g * x) ** 2) - q / (k2 * (1 + g * x) ** 2) for q, x in R)


def history_model(season):
    games_rows = rows(os.path.join(RAW, "nflverse", "games.csv"))
    years = [yy for yy in range(2019, season)
             if os.path.exists(os.path.join(RAW, "nflverse", f"stats_player_week_{yy}.csv"))]
    sig = "m2|" + "|".join(str(os.path.getsize(os.path.join(RAW, "nflverse", f"stats_player_week_{yy}.csv"))) for yy in years) \
        + "|" + str(os.path.getsize(os.path.join(RAW, "nflverse", "games.csv")))
    cache = os.path.join(BUILD, "mlab_model.json")
    if os.path.exists(cache):
        try:
            c = json.load(open(cache, encoding="utf-8"))
            if c.get("sig") == sig:
                return c
        except ValueError:
            pass
    H = history_samples(years, games_rows)
    tr_y, te_y = years[:-2], years[-2:]          # si stima sui primi anni, si prova sugli ultimi due
    out = {"sig": sig, "years": years, "testYears": te_y, "pos": {}}
    for pos in POS4:
        Hp = [s for s in H if s["pos"] == pos]
        tr, te = [s for s in Hp if s["yy"] in tr_y], [s for s in Hp if s["yy"] in te_y]
        co_tr = fit_form(tr)
        co = fit_form(Hp)
        out["pos"][pos] = {"b": round(co["b"], 4), "c": round(co["c"], 4),
                           "bTrain": round(co_tr["b"], 4), "cTrain": round(co_tr["c"], 4), "n": len(Hp),
                           "testBase": stats_of(te, lambda s: s["F"]),
                           "testAdj": stats_of(te, lambda s, co_tr=co_tr: s["F"] * mult(s, co_tr))}
    # oscillazione, su tutti i ruoli insieme
    P = out["pos"]
    pf = lambda s: s["F"] * mult(s, P[s["pos"]])
    tr = [s for s in H if s["yy"] in tr_y]
    te = [s for s in H if s["yy"] in te_y]
    g_tr, R_tr = fit_sigma(tr, pf)
    _, R_te = fit_sigma(te, pf)
    g, _ = fit_sigma(H, pf)
    out["sig_g"] = {"g": round(g, 3), "gTrain": round(g_tr, 3),
                    "llBase": round(loglik(R_te, 0, R_tr), 4), "llAdj": round(loglik(R_te, g_tr, R_tr), 4),
                    "n": len(H)}
    with open(cache, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    return out


# ------------------------------------------------------------------ 2. stagione in corso, con ESPN
def espn_proj(week_now):
    out = defaultdict(dict)
    for wk in range(1, week_now):
        p = os.path.join(RAW, f"espn_week_{wk}.json")
        if not os.path.exists(p):
            continue
        d = json.load(open(p, encoding="utf-8"))
        for e in (d.get("players") or []):
            pl = e.get("player") or {}
            v = next((s.get("appliedTotal") for s in pl.get("stats", [])
                      if s.get("scoringPeriodId") == wk and s.get("statSourceId") == 1), None)
            if v is not None:
                out[pl["id"]][wk] = v
    return out


def played(pos, r):
    return pos in ("K", "DST") or r[13] is not None or (r[1] or 0) != 0 or (r[3] or 0) > 0 \
        or (r[7] or 0) > 0 or (r[10] or 0) > 0


def current_samples(S, weekly, pos_of, week_now):
    proj = espn_proj(week_now)
    fdg = fd_cached(S)
    out = []
    for pid, rs in weekly.items():
        try:
            pid_i = int(pid)
        except ValueError:
            continue
        pos = pos_of.get(pid_i)
        if pos not in POSS:
            continue
        hist = []
        for r in sorted(rs, key=lambda r: r[0]):
            w = r[0]
            if w >= week_now or not played(pos, r):
                continue
            P = (proj.get(pid_i) or {}).get(w)
            F = statistics.mean(hist[-5:]) if len(hist) >= 2 else None
            hist.append(r[1] or 0)
            if P is None or P < 3 or F is None or w < 3:
                continue
            opp = ab(str(r[2] or "").replace("@", ""))
            team = S.own.get((w, opp))
            if not team:
                continue
            vr = S.vr(opp if pos == "DST" else team, w) or 1.0     # D/ST: i punti attesi dell'attacco avversario
            fd = fdg(opp, pos, w) if pos in POS4 else 1.0
            out.append({"pos": pos, "w": w, "y": r[1] or 0, "P": P, "F": F, "vr": vr, "fd": fd})
    return out


def form_weight(C, split):
    """Peso della forma recente: il migliore, sommando i ruoli, sulle giornate fino a `split`."""
    grid = [0.0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.50]
    tr, te = [s for s in C if s["w"] <= split], [s for s in C if s["w"] > split]

    def err(L, f):                                  # errore di ogni ruolo diviso quello della sola ESPN
        out = []
        for pos in POSS:
            v = [s for s in L if s["pos"] == pos]
            if len(v) >= 30:
                e = lambda k: math.sqrt(statistics.mean(((1 - k) * s["P"] + k * s["F"] - s["y"]) ** 2 for s in v))
                out.append(e(f) / e(0.0))
        return statistics.mean(out) if out else 1.0
    f = min(grid, key=lambda k: err(tr, k)) if len(tr) >= 200 else 0.10
    return f, [[k, round(err(tr, k), 4), round(err(te, k), 4)] for k in grid]


def build(season, weekly, pool, week_now):
    games_rows = rows(os.path.join(RAW, "nflverse", "games.csv"))
    S = Season(season, games_rows)
    pos_of = {p["id"]: p["pos"] for p in pool}
    C = current_samples(S, weekly, pos_of, week_now)
    Hm = history_model(season)
    coef, valid = {}, {}
    last = max((s["w"] for s in C), default=week_now - 1)
    split = last - TEST_WEEKS
    fw, fw_test = form_weight(C, split)
    base = lambda s: (1 - fw) * s["P"] + fw * s["F"]
    # QB/RB/WR/TE: correzione della forma stimata sugli anni passati, provata su tutto il 2026
    for pos in POS4:
        co = Hm["pos"][pos]
        Cp = [s for s in C if s["pos"] == pos]
        v_base = stats_of(Cp, base)
        v_form = stats_of(Cp, lambda s: (1 - fw) * s["P"] + fw * s["F"] * mult(s, co))
        v_both = stats_of(Cp, lambda s: (1 - fw) * s["P"] * mult(s, co) + fw * s["F"] * mult(s, co))
        mode = "none"
        if v_base and v_form and v_form["rmse"] < v_base["rmse"] * 0.998:
            mode = "form"
            if v_both["rmse"] < v_form["rmse"] * 0.995:
                mode = "both"
        coef[pos] = {"mode": mode, "b": co["b"], "c": co["c"]}
        valid[pos] = {"hist": co, "base": v_base, "form": v_form, "both": v_both, "mode": mode}
    # K e D/ST: solo Vegas, solo 2026 (nflverse non ha i loro punti): stima fino a 4 giornate
    # prima dell'ultima, prova sulle ultime 4, tenuto solo se migliora
    for pos in ("K", "DST"):
        Cp = [s for s in C if s["pos"] == pos]
        tr, te = [s for s in Cp if s["w"] <= split], [s for s in Cp if s["w"] > split]

        def fitkd(Sx):
            X = [[s["P"] * (s["vr"] - 1), s["F"] * (s["vr"] - 1)] for s in Sx]
            y = [s["y"] - base(s) for s in Sx]
            lam = 0.25 * sum(x * x for r in X for x in r) / 2
            a, c = ridge(X, y, lam)
            return {"a": a, "c": c}
        pk = lambda s, co: max(0.0, base(s) + co["a"] * s["P"] * (s["vr"] - 1) + co["c"] * s["F"] * (s["vr"] - 1))
        co_tr = fitkd(tr) if tr else {"a": 0, "c": 0}
        v_base, v_adj = stats_of(te, base), stats_of(te, lambda s: pk(s, co_tr))
        use = bool(v_base and v_adj and v_adj["rmse"] < v_base["rmse"] * 0.99)
        co = fitkd(Cp) if use else {"a": 0.0, "c": 0.0}
        coef[pos] = {"mode": "vegas" if use else "none", "a": round(co["a"], 4), "c": round(co["c"], 4)}
        valid[pos] = {"base": v_base, "adj": v_adj, "train": {k: round(v, 4) for k, v in co_tr.items()},
                      "mode": coef[pos]["mode"], "nTrain": len(tr)}
    # oscillazione: g dagli anni passati, tenuto se migliora anche sul 2026
    g = Hm["sig_g"]["g"]

    def pred_now(s):
        c = coef[s["pos"]]
        if s["pos"] in POS4:
            m = mult(s, c) if c["mode"] != "none" else 1
            return (1 - fw) * s["P"] * (m if c["mode"] == "both" else 1) + fw * s["F"] * m
        return max(0.0, base(s) + c.get("a", 0) * s["P"] * (s["vr"] - 1) + c.get("c", 0) * s["F"] * (s["vr"] - 1))
    _, R = fit_sigma(C, pred_now)
    ll0, ll1 = loglik(R, 0, R), loglik(R, g, R)
    sig = {"g": round(g if ll1 > ll0 + 0.001 else 0.0, 3), "gHist": g, "llBase": round(ll0, 4),
           "llAdj": round(ll1, 4), "hist": Hm["sig_g"]}
    # oggi: fattori difesa e punti attesi Vegas delle prossime giornate
    teams = sorted({t for (_, t) in S.V})
    fd_now = {t: {pos: round(S.fd(t, pos, week_now)[0], 3) for pos in POS4} for t in teams}
    avg_now = {t: round(S.team_avg(t, week_now), 2) for t in teams}
    imp = defaultdict(dict)
    for (w, t), v in S.V.items():
        if w >= week_now and v["imp"] is not None:
            imp[str(w)][t] = round(v["imp"], 2)
    return {"fw": fw, "fwTest": fw_test, "coef": coef, "valid": valid, "sig": sig, "years": Hm["years"], "testYears": Hm["testYears"],
            "split": split, "last": last, "n2026": len(C),
            "fd": fd_now, "teamAvg": avg_now, "imp": imp, "league": round(S.league, 2)}


if __name__ == "__main__":
    b = json.load(open(os.path.join(ROOT, "data", "build", "console.json"), encoding="utf-8"))
    r = build(b["season"], b["weekly"], b["pool"], b["league"]["week"])
    print(json.dumps({k: r[k] for k in ("fw", "fwTest", "coef", "valid", "sig", "split", "last", "n2026", "years")}, indent=1))
    print("imp", {w: len(v) for w, v in r["imp"].items()})
