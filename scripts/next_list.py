"""Lista per la stagione successiva: classifica preliminare per il draft.

Per ogni QB, RB, WR e TE con partite vere:
  ppg     punti a partita nella stagione in corso (punteggio della lega), ultime 6 a parte
  ppg25   punti a partita della stagione prima (nflverse, PPR), pesati la metà
  base    media delle due, tirata verso il livello di rimpiazzo quando le partite sono poche
  età     curva per ruolo sull'età della stagione prossima (RB calano presto, QB tardi)
  pres.   partite attese su 17: meno per chi ha saltato molte partite o ha un passato di infortuni
  valore  punti stagionali attesi meno il rimpiazzo del ruolo in una lega a 4 squadre
Il risultato si salva nell'archivio della stagione (data/history/season_{anno}.json, chiave
"next"): la draft room dell'anno dopo lo legge accanto a stelle e appunti.
"""
import csv, os, statistics
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
POS = ("QB", "RB", "WR", "TE")
# quanti ne servono davvero in una lega a 4 squadre (titolari, flex e un po' di panchina)
REPL = {"QB": 6, "RB": 14, "WR": 14, "TE": 6}
KEEP = {"QB": 18, "RB": 40, "WR": 45, "TE": 16}


def age_factor(pos, age):
    """Moltiplicatore sui punti a partita per l'età della stagione prossima."""
    if age is None:
        return 1.0
    a = age + 1
    if pos == "RB":
        t = {23: 1.04, 24: 1.0, 25: 1.0, 26: 0.96, 27: 0.92, 28: 0.86}
        return 1.04 if a < 23 else t.get(a, 0.80)
    if pos == "WR":
        t = {23: 1.06, 24: 1.02, 25: 1.0, 26: 1.0, 27: 1.0, 28: 0.98, 29: 0.95, 30: 0.91}
        return 1.08 if a < 23 else t.get(a, 0.86)
    if pos == "TE":
        t = {24: 1.08, 25: 1.04, 26: 1.0, 27: 1.0, 28: 1.0, 29: 1.0, 30: 0.97, 31: 0.93}
        return 1.10 if a < 24 else t.get(a, 0.88)
    t = {33: 0.97, 34: 0.94, 35: 0.90, 36: 0.86}                 # QB
    return 1.03 if a <= 24 else 1.0 if a < 33 else t.get(a, 0.82)


def prev_ppg(season):
    """Punti PPR a partita della stagione `season` (regular season), per gsis."""
    path = os.path.join(RAW, "nflverse", f"stats_player_week_{season}.csv")
    out = defaultdict(list)
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r.get("season_type") not in (None, "", "REG"):
                continue
            try:
                out[r["player_id"]].append(float(r.get("fantasy_points_ppr") or 0))
            except ValueError:
                pass
    return {g: (statistics.mean(v), len(v)) for g, v in out.items() if v}


def played(pos, r):
    return r[13] is not None or (r[1] or 0) != 0 or (r[3] or 0) > 0 or (r[7] or 0) > 0 or (r[10] or 0) > 0


def build(season, pool, weekly, wlab, frailty, week_now, lab=None):
    # punti attesi dalle occasioni (nfl_lab): dicono quanto della stagione si può ripetere
    lk = [m[0] for m in (lab or {}).get("pm", [])]
    lv = lambda pid, k: ((((lab or {}).get("players") or {}).get(str(pid)) or {}).get("s") or [None] * len(lk))[lk.index(k)] if k in lk else None
    prev = prev_ppg(season - 1)
    wp = (wlab or {}).get("players") or {}
    done = max(1, week_now - 1)
    rows = []
    for p in pool:
        if p["pos"] not in POS:
            continue
        lines = [r for r in (weekly.get(str(p["id"])) or []) if r[0] < week_now and played(p["pos"], r)]
        g26 = len(lines)
        pts = [r[1] or 0 for r in lines]
        ppg26 = statistics.mean(pts) if pts else None
        last = [r[1] or 0 for r in sorted(lines, key=lambda r: r[0])[-6:]]
        ppg25, g25 = prev.get(p.get("gsis") or "", (None, 0))
        if not g26 and not g25:
            continue
        rows.append({"p": p, "g26": g26, "ppg26": ppg26, "last": statistics.mean(last) if len(last) >= 4 else None,
                     "ppg25": ppg25, "g25": g25,
                     "cv": (statistics.pstdev(pts) / ppg26) if ppg26 and len(pts) >= 4 and ppg26 > 0 else None})
    # livello di rimpiazzo di ogni ruolo, sui punti a partita di quest'anno
    ref = {}
    for pos in POS:
        v = sorted((r["ppg26"] for r in rows if r["p"]["pos"] == pos and r["g26"] >= 4), reverse=True)
        ref[pos] = v[REPL[pos]] if len(v) > REPL[pos] else (v[-1] if v else 5.0)
    for r in rows:
        p, pos = r["p"], r["p"]["pos"]
        w26, w25, k = r["g26"], 0.5 * r["g25"], 3.0
        s = (w26 * (r["ppg26"] or 0) + w25 * (r["ppg25"] or 0) + k * ref[pos]) / (w26 + w25 + k)
        if r["last"] is not None:
            s = 0.8 * s + 0.2 * r["last"]
        af = age_factor(pos, p.get("age"))
        fr = (frailty or {}).get(p.get("gsis") or "") or {}
        team_g = done - (1 if (p.get("bye") or 99) < week_now else 0)
        missed = max(0, team_g - r["g26"]) if r["g26"] else None
        fragile = (fr.get("out") or 0) >= 3 or (missed is not None and missed >= 4)
        games = 16.0 * (0.88 if fragile else 0.95)
        pg = s * af
        x = wp.get(p.get("gsis") or "") or {}
        flags = []
        if af >= 1.03:
            flags.append("giovane")
        if af <= 0.92:
            flags.append("età")
        if fragile:
            flags.append("fragile")
        if "rising" in (x.get("tags") or []):
            flags.append("in crescita")
        if r["last"] is not None and r["ppg26"] and r["last"] > r["ppg26"] * 1.2 and r["last"] - r["ppg26"] > 2:
            flags.append("finale forte")
        if r["ppg25"] and r["ppg26"] and r["g25"] >= 6 and r["g26"] >= 6 and r["ppg26"] > r["ppg25"] * 1.35:
            flags.append("salto")
        ov = lv(p["id"], "fpoe")
        if ov is not None and r["g26"] >= 6 and ov >= 2.5:
            flags.append("sopra gli attesi")
        if ov is not None and r["g26"] >= 6 and ov <= -1.5:
            flags.append("sotto gli attesi")
        r.update(pg=pg, af=af, games=games, season=pg * games, fragile=fragile, flags=flags)
    out = []
    for pos in POS:
        a = sorted((r for r in rows if r["p"]["pos"] == pos), key=lambda r: -r["season"])
        rep = a[REPL[pos]]["season"] if len(a) > REPL[pos] else 0
        tier, prev_v = 1, None
        for i, r in enumerate(a[:KEEP[pos]]):
            # un salto netto di punti a partita apre un nuovo gruppo
            if prev_v is not None and prev_v - r["pg"] > max(1.2, 0.07 * prev_v):
                tier += 1
            prev_v = r["pg"]
            r.update(vorp=r["season"] - rep, posRank=i + 1, tier=tier)
            out.append(r)
    out.sort(key=lambda r: -r["vorp"])
    rnd = lambda v, d=1: None if v is None else round(v, d)
    res = []
    for i, r in enumerate(out):
        p = r["p"]
        res.append({"id": p["id"], "name": p["name"], "pos": p["pos"], "nfl": p["nfl"], "age": p.get("age"),
                    "exp": p.get("exp"), "own": p.get("own") or 0, "rank": i + 1, "posRank": r["posRank"],
                    "tier": r["tier"], "pg": rnd(r["pg"]), "pts": rnd(r["season"], 0), "vorp": rnd(r["vorp"], 0),
                    "ppg26": rnd(r["ppg26"]), "g26": r["g26"], "last": rnd(r["last"]), "ppg25": rnd(r["ppg25"]),
                    "g25": r["g25"], "af": rnd(r["af"], 2), "cv": rnd(r["cv"], 2),
                    "xfp": rnd(lv(p["id"], "xfp")), "fpoe": rnd(lv(p["id"], "fpoe")), "tdoe": rnd(lv(p["id"], "tdoe")), "flags": r["flags"]})
    return {"season": season + 1, "from": season, "week": week_now, "ref": {k: rnd(v) for k, v in ref.items()},
            "repl": REPL, "rows": res}
