"""Analisi di una catena di opzioni (dati CBOE ritardati). Solo libreria standard."""
import re, datetime, math
from statistics import NormalDist

_ND = NormalDist()

OCC = re.compile(r"^(.+?)(\d{6})([CP])(\d{8})$")


def f(x, d=0.0):
    try:
        v = float(x)
        return v if v == v else d
    except (TypeError, ValueError):
        return d


def _date_of(x):
    try:
        return datetime.date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


# Giorni di borsa chiusa NYSE 2026-2027 (oltre ai fine settimana)
HOLIDAYS = {datetime.date(*d) for d in [
    (2026, 1, 1), (2026, 1, 19), (2026, 2, 16), (2026, 4, 3), (2026, 5, 25), (2026, 6, 19), (2026, 7, 3), (2026, 9, 7), (2026, 11, 26), (2026, 12, 25),
    (2027, 1, 1), (2027, 1, 18), (2027, 2, 15), (2027, 3, 26), (2027, 5, 31), (2027, 6, 18), (2027, 7, 5), (2027, 9, 6), (2027, 11, 25), (2027, 12, 24)]}


def last_session(d):
    """Ultima giornata di borsa aperta fino al giorno d compreso."""
    while d.weekday() >= 5 or d in HOLIDAYS:
        d -= datetime.timedelta(days=1)
    return d


def parse_chain(doc):
    """Documento CBOE -> (spot, data_di_riferimento, contratti). Un documento con la chiave "deribit" è una catena cripto."""
    if doc.get("deribit"):
        return parse_deribit(doc)
    data = doc.get("data") or {}
    spot = f(data.get("current_price")) or f(data.get("close"))
    ts = str(doc.get("timestamp") or "")
    try:
        asof = datetime.date.fromisoformat(ts[:10])
    except ValueError:
        asof = datetime.date.today()
    out = []
    for o in data.get("options") or []:
        m = OCC.match(str(o.get("option", "")))
        if not m:
            continue
        y, mo, d = int(m.group(2)[:2]) + 2000, int(m.group(2)[2:4]), int(m.group(2)[4:])
        try:
            exp = datetime.date(y, mo, d)
        except ValueError:
            continue
        bid, ask, last = f(o.get("bid")), f(o.get("ask")), f(o.get("last_trade_price"))
        mid = (bid + ask) / 2 if bid > 0 and ask > 0 else last
        out.append({"exp": exp, "type": m.group(3), "k": int(m.group(4)) / 1000.0, "bid": bid, "ask": ask, "mid": mid,
                    "iv": f(o.get("iv")), "oi": int(f(o.get("open_interest"))), "vol": int(f(o.get("volume"))),
                    "delta": f(o.get("delta")), "gamma": f(o.get("gamma")), "sym": o.get("option"),
                    "ltt": _date_of(o.get("last_trade_time")), "m": 100})
    return spot, asof, out


DERIBIT = re.compile(r"^(BTC|ETH)-(\d{1,2})([A-Z]{3})(\d{2})-([0-9d]+)-([CP])$")
_MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}


def _bs_delta_gamma(S, K, iv, T, kind):
    if S <= 0 or K <= 0 or iv <= 0 or T <= 0:
        return 0.0, 0.0
    sd = iv * math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sd * sd) / sd
    delta = _ND.cdf(d1) if kind == "C" else _ND.cdf(d1) - 1.0
    return delta, math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (S * sd)


def parse_deribit(doc):
    """Catena Deribit (BTC/ETH) -> (spot, data, contratti) nello stesso formato della CBOE.
    Differenze: 1 contratto = 1 moneta (m=1), premi quotati in moneta (convertiti in $ con l'indice), scadenza alle 08:00 UTC,
    delta e gamma ricalcolati con Black-Scholes dalla IV di mark perché l'elenco riassuntivo non li contiene."""
    d = doc.get("deribit") or {}
    spot = f(d.get("index"))
    ts = str(doc.get("timestamp") or "")
    try:
        now = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if now.tzinfo is None:
            now = now.replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        now = datetime.datetime.now(datetime.timezone.utc)
    asof = now.astimezone(datetime.timezone.utc).date()
    out = []
    for o in d.get("book") or []:
        m = DERIBIT.match(str(o.get("instrument_name", "")))
        if not m or m.group(3) not in _MON:
            continue
        try:
            exp = datetime.date(2000 + int(m.group(4)), _MON[m.group(3)], int(m.group(2)))
            k = float(m.group(5).replace("d", "."))
        except ValueError:
            continue
        iv = f(o.get("mark_iv")) / 100.0
        und = f(o.get("underlying_price")) or spot
        bid, ask, mark = f(o.get("bid_price")) * spot, f(o.get("ask_price")) * spot, f(o.get("mark_price")) * spot
        mid = (bid + ask) / 2 if bid > 0 and ask > 0 else mark
        exp_dt = datetime.datetime(exp.year, exp.month, exp.day, 8, tzinfo=datetime.timezone.utc)
        T = max((exp_dt - now).total_seconds() / 86400.0, 0.02) / 365.0
        delta, gamma = _bs_delta_gamma(und, k, iv, T, m.group(6))
        out.append({"exp": exp, "type": m.group(6), "k": k, "bid": bid, "ask": ask, "mid": mid, "iv": iv,
                    "oi": f(o.get("open_interest")), "vol": f(o.get("volume")), "delta": delta, "gamma": gamma,
                    "sym": o.get("instrument_name"), "ltt": None, "m": 1})
    return spot, asof, out


def max_pain(cs):
    ks = sorted({c["k"] for c in cs})
    best, bp = None, None
    for k in ks:
        pay = sum(c["oi"] * max(0.0, k - c["k"]) for c in cs if c["type"] == "C") + \
              sum(c["oi"] * max(0.0, c["k"] - k) for c in cs if c["type"] == "P")
        if bp is None or pay < bp:
            best, bp = k, pay
    return best


def bs_gamma(S, K, iv, T):
    """Gamma di Black-Scholes (tassi e dividendi a zero)."""
    if S <= 0 or K <= 0 or iv <= 0 or T <= 0:
        return 0.0
    sd = iv * math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sd * sd) / sd
    return math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (S * sd)


GRID = [0.85 + 0.005 * i for i in range(61)]          # da -15% a +15% rispetto al prezzo, passo 0,5%


def gex_curve(cs, spot, asof):
    """Gamma netta (milioni di $ per 1%) se il prezzo valesse spot*m, per ogni m della griglia.
    Ipotesi classica: call +, put - (chi fa mercato è dall'altra parte dei clienti)."""
    out = [0.0] * len(GRID)
    for c in cs:
        if c["oi"] <= 0 or c["iv"] <= 0 or abs(c["k"] / spot - 1) > 0.3:   # gli strike lontani pesano quasi zero
            continue
        T = max((c["exp"] - asof).days, 0.5) / 365.0
        sign = 1 if c["type"] == "C" else -1
        for i, m in enumerate(GRID):
            S = spot * m
            out[i] += sign * bs_gamma(S, c["k"], c["iv"], T) * c["oi"] * c["m"] * S * S * 0.01 / 1e6
    return out


def zero_gamma(curve, spot):
    """Prezzo in cui la gamma netta cambia segno (il più vicino al prezzo attuale), oppure None."""
    best = None
    for i in range(len(curve) - 1):
        a, b = curve[i], curve[i + 1]
        if a == 0 or (a < 0) != (b < 0):
            x = GRID[i] if a == 0 else GRID[i] + (GRID[i + 1] - GRID[i]) * (0 - a) / (b - a)
            p = spot * x
            if best is None or abs(p - spot) < abs(best - spot):
                best = p
    return None if best is None else round(best, 2)


def gex_of(c, spot):
    """Esposizione gamma di un contratto in milioni di $ per un movimento dell'1% (gamma del feed x OI x 100 x prezzo^2 x 1%)."""
    return c["gamma"] * c["oi"] * c["m"] * spot * spot * 0.01 / 1e6


def walls(cs, spot):
    """Muri per GEX (gamma x open interest) e strike con più open interest. Si sommano i contratti con lo stesso strike (utile
    quando si uniscono più scadenze). Lo strike al denaro è compreso."""
    agg = {}
    for c in cs:
        if c["oi"] <= 0:
            continue
        a = agg.setdefault((c["type"], c["k"]), [0, 0.0])
        a[0] += c["oi"]; a[1] += gex_of(c, spot)
    ks = sorted({k for _, k in agg})
    lo = [k for k in ks if k <= spot]; hi = [k for k in ks if k >= spot]
    alo = lo[-1] if lo else spot; ahi = hi[0] if hi else spot
    calls = {k: v for (t, k), v in agg.items() if t == "C" and k >= alo}
    puts = {k: v for (t, k), v in agg.items() if t == "P" and k <= ahi}

    def top(d, i):
        return max(d, key=lambda k: d[k][i]) if d else None
    cw, pw, co, po = top(calls, 1), top(puts, 1), top(calls, 0), top(puts, 0)
    return {"call_wall": cw, "put_wall": pw,
            "call_oi_top": None if co is None else {"k": co, "oi": calls[co][0]},
            "put_oi_top": None if po is None else {"k": po, "oi": puts[po][0]}}


def ratio(a, b):
    return None if b == 0 else round(a / b, 2)


# ---------- Riassunto a parole (voce e Gemini): solo i numeri già calcolati, niente previsioni ----------
_MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"]


def _it(x, d=2):
    """Numero all'italiana (virgola decimale, spazio ogni 3 cifre); senza decimali sopra 20000 e sui valori interi."""
    if x is None:
        return "n/d"
    if abs(x) >= 20000:
        d = 0
    s = ("%.*f" % (d, x))
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    neg = s.startswith("-")
    ip, _, fp = s.lstrip("-").partition(".")
    ip = "{:,}".format(int(ip)).replace(",", ".") if len(ip) > 4 else ip
    return ("-" if neg else "") + ip + ("," + fp if fp else "")


def _data_it(iso):
    try:
        d = datetime.date.fromisoformat(iso)
        return "%d %s %d" % (d.day, _MESI[d.month - 1], d.year)
    except Exception:
        return iso


def _dist_it(level, spot):
    if level is None or not spot:
        return ""
    p = 100.0 * (level / spot - 1)
    if abs(p) < 0.05:
        return "praticamente sul prezzo"
    return "%s%% %s il prezzo" % (_it(abs(p), 1), "sopra" if p > 0 else "sotto")


BRIEF_NUM = ("spot", "giorni", "iv_atm_pct", "movimento_atteso_pct", "sd1_basso", "sd1_alto", "sd2_basso", "sd2_alto", "put_wall", "call_wall",
             "put_wall_distanza_pct", "call_wall_distanza_pct", "put_wall_dentro_1sd", "call_wall_dentro_1sd", "strike_piu_put_aperte", "put_aperte_li",
             "strike_piu_call_aperte", "call_aperte_li", "max_pain", "zero_gamma", "gex_netto_mln", "put_call_volumi", "put_call_volumi_tutta_catena",
             "skew_25d_punti")
BRIEF_STR = {"symbol": r"[A-Z0-9.\-^]{1,10}", "data_dati": r"\d{4}-\d{2}-\d{2}", "scadenza": r"\d{4}-\d{2}-\d{2}",
             "lettura_flussi_catena": r"(rialzista|ribassista|neutro / misto)"}


def make_brief(symbol, spot, trade_date, crypto, p, label, skew=None, pc_all=None):
    """Riassunto parlato di una scadenza. Restituisce {'text': ..., 'facts': {...}}.
    'facts' contiene solo numeri e poche etichette: è ciò che viene mandato a Gemini (mai il testo libero di terzi)."""
    nome = {"BTC": "Bitcoin", "ETH": "Ethereum"}.get(symbol, symbol)
    unit = " " + symbol if crypto else " contratti"
    dte = p["dte"]
    when = "scade oggi" if dte <= 0 else "scade domani" if dte == 1 else "scade tra %d giorni" % dte
    cv, pv = p.get("cvol") or 0, p.get("pvol") or 0
    pcv = round(pv / cv, 2) if cv else None
    pw, cw, mp, zg = p.get("put_wall"), p.get("call_wall"), p.get("max_pain"), p.get("zero_gamma")
    facts = {"symbol": symbol, "crypto": bool(crypto), "spot": round(spot, 2), "data_dati": str(trade_date), "scadenza": p["exp"], "giorni": dte,
             "iv_atm_pct": p.get("atm_iv"), "movimento_atteso_pct": p.get("move_pct"),
             "sd1_basso": p.get("sd1_dn"), "sd1_alto": p.get("sd1_up"), "sd2_basso": p.get("sd2_dn"), "sd2_alto": p.get("sd2_up"),
             "put_wall": pw, "call_wall": cw, "put_wall_distanza_pct": None if pw is None else round(100 * (pw / spot - 1), 1),
             "call_wall_distanza_pct": None if cw is None else round(100 * (cw / spot - 1), 1),
             "put_wall_dentro_1sd": p.get("put_wall_in"), "call_wall_dentro_1sd": p.get("call_wall_in"),
             "strike_piu_put_aperte": (p.get("put_oi_top") or {}).get("k"), "put_aperte_li": (p.get("put_oi_top") or {}).get("oi"),
             "strike_piu_call_aperte": (p.get("call_oi_top") or {}).get("k"), "call_aperte_li": (p.get("call_oi_top") or {}).get("oi"),
             "max_pain": mp, "zero_gamma": zg, "gex_netto_mln": p.get("gex_net"),
             "put_call_volumi": pcv, "put_call_volumi_tutta_catena": pc_all, "skew_25d_punti": skew, "lettura_flussi_catena": label}
    ty = str(trade_date)[:4]
    ed = _data_it(p["exp"])
    if ed.endswith(" " + ty):
        ed = ed[:-5]
    t = ["%s, prezzo %s dollari, dati del %s." % (nome, _it(spot), _data_it(str(trade_date))),
         "Scadenza del %s, %s." % (ed, when)]
    if p.get("move_pct") is not None:
        t.append("Il mercato prezza un movimento di circa più o meno %s%%%s." % (
            _it(p["move_pct"], 1), (", con volatilità implicita al %s%%" % _it(p["atm_iv"], 1)) if p.get("atm_iv") else ""))
    if p.get("sd1_dn") is not None:
        t.append("Prima deviazione standard da %s a %s, circa 68 casi su 100. Seconda da %s a %s, circa 95 su 100, se la volatilità implicita è giusta." % (
            _it(p["sd1_dn"]), _it(p["sd1_up"]), _it(p["sd2_dn"]), _it(p["sd2_up"])))
    def _lv(nome_lv, v):
        if v is None:
            return "Non c'è un %s chiaro." % nome_lv
        d = _dist_it(v, spot)
        return "%s a %s%s." % (nome_lv.capitalize(), _it(v), (", " + d) if d else "")
    t.append(_lv("put wall", pw))
    t.append(_lv("call wall", cw))
    if pw is not None and cw is not None and cw > pw:
        tol = 0.001 * spot
        if abs(spot - cw) <= tol:
            t.append("Il prezzo è proprio sul call wall.")
        elif abs(spot - pw) <= tol:
            t.append("Il prezzo è proprio sul put wall.")
        elif spot > cw:
            t.append("Il prezzo è già sopra il call wall.")
        elif spot < pw:
            t.append("Il prezzo è già sotto il put wall.")
        else:
            dc, dp = cw - spot, spot - pw
            t.append("Il prezzo è tra i due muri, %s." % (
                "più vicino al call wall" if dc < dp else "più vicino al put wall" if dc > dp else "esattamente a metà"))
    inn = []
    if p.get("put_wall_in") is not None and p.get("put_wall_in") != pw:
        inn.append("il put wall è a %s" % _it(p["put_wall_in"]))
    if p.get("call_wall_in") is not None and p.get("call_wall_in") != cw:
        inn.append("il call wall è a %s" % _it(p["call_wall_in"]))
    if inn:
        t.append("Dentro la prima deviazione standard " + " e ".join(inn) + ".")
    po, co = p.get("put_oi_top"), p.get("call_oi_top")
    if po and co:
        t.append("Più contratti aperti: put a %s (%s%s), call a %s (%s%s)." % (
            _it(po["k"]), _it(po["oi"], 0), unit, _it(co["k"]), _it(co["oi"], 0), unit))
    if mp is not None:
        t.append("Max pain a %s." % _it(mp))
    if zg is not None:
        t.append("Zero gamma a %s, %s." % (_it(zg), _dist_it(zg, spot)))
    else:
        t.append("Zero gamma non individuato entro il 15%% dal prezzo.")
    g = p.get("gex_net")
    if g is not None and g != 0:
        t.append("Gamma netta %s: %s." % (
            "positiva" if g > 0 else "negativa",
            "di solito le coperture frenano i movimenti" if g > 0 else "le coperture possono amplificare i movimenti"))
    if pcv is not None and cv + pv >= 100:
        t.append("Rapporto put call sui volumi di questa scadenza: %s." % _it(pcv))
    if label:
        t.append("Lettura dei flussi sull'intera catena: %s." % label.replace(" / ", " o "))
    t.append("Sono riferimenti statistici su dati ritardati, non previsioni né consigli di investimento.")
    return {"text": " ".join(t), "facts": {k: v for k, v in facts.items() if v is not None}}


# ---------- Dati aggiuntivi per il commento: contesto di volatilità, normalità dei rendimenti (χ²), Wyckoff ----------
EXTRA_NUM = ("iv_30g", "skew25", "ala_put10", "ala_call10", "term_front_30g", "rv10", "rv20", "rv60", "rv20_percentile_anno", "iv_su_rv20",
             "premio_iv_rv20", "chiusure_oltre_1sd_pct", "chiusure_oltre_2sd_pct", "giorni_oltre_2sd", "giorni_campione_touch",
             "iv_percentile_storico", "skew_percentile_storico", "storico_giorni", "norm_giorni", "norm_asimmetria_valore", "norm_asimmetria_z",
             "norm_curtosi", "norm_curtosi_z", "norm_giorni_sotto_meno2sd", "norm_giorni_sopra_piu2sd", "norm_giorni_attesi_2sd_lato",
             "norm_giorni_oltre_3sd", "norm_chi2_forma_p", "norm_chi2_iv_p", "norm_realizzata_su_implicita", "wy_punteggio", "wy_ret20_pct",
             "wy_quota_volume_rialzista_pct", "wy_forza_relativa_spy", "wy_volume_ultimo_su_media", "wy_posizione_60g_pct")
WY_PHASES = ("Distribuzione (possibile)", "Rialzo con segnali di debolezza", "Rialzo (markup)", "Accumulazione (possibile)",
             "Ribasso con segnali di forza", "Ribasso (markdown)", "Intervallo laterale / indefinito")
EXTRA_ENUM = {"norm_code_pesanti": ("si", "no"), "norm_asimmetria_estremi": ("ribassi", "rialzi", "nessuna"),
              "norm_iv": ("sottostima", "sovrastima", "forma", "ok"), "wy_fase": WY_PHASES, "wy_bias": ("rialzista", "ribassista", "neutro"),
              "wy_fiducia": ("bassa", "media", "alta"), "wy_trend": ("su", "giu", "misto")}


def clean_extra(f):
    """Tiene solo i campi attesi, numeri finiti e valori di elenchi chiusi: nulla di libero passa da qui."""
    out = {}
    if not isinstance(f, dict):
        return out
    for k in EXTRA_NUM:
        v = f.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) < 1e7:
            out[k] = v
    for k, ok in EXTRA_ENUM.items():
        if f.get(k) in ok:
            out[k] = f[k]
    return out


def extra_text(f):
    """Paragrafo parlato con volatilità, normalità e Wyckoff, scritto solo con i numeri ricevuti e corto per essere ascoltato. '' se non c'è nulla."""
    g = f.get
    t = []
    if g("iv_30g") is not None:
        s = "Volatilità: IV a 30 giorni %s%%" % _it(f["iv_30g"], 1)
        if g("rv20") is not None:
            s += ", realizzata a 20 giorni %s%%" % _it(f["rv20"], 1)
            q = g("iv_su_rv20")
            if q is not None:
                s += ", rapporto %s: %s" % (_it(q), "premio alto" if q >= 1.3 else "premio sottile" if q <= 0.95 else "premio nella norma")
        t.append(s + ".")
    if g("skew25") is not None:
        t.append("Skew a 25 delta %s punti: %s." % (_it(f["skew25"], 1), "put più care delle call" if f["skew25"] > 0 else "call più care delle put"))
    if g("term_front_30g") is not None and abs(f["term_front_30g"]) > 3:
        t.append("IV vicina %s quella a 30 giorni: %s." % ("sopra" if f["term_front_30g"] > 0 else "sotto", "tensione a breve" if f["term_front_30g"] > 0 else "calma a breve"))
    if g("iv_percentile_storico") is not None and g("storico_giorni"):
        t.append("IV al %d° percentile dello storico salvato (%d giorni)." % (round(f["iv_percentile_storico"]), round(f["storico_giorni"])))
    if g("chiusure_oltre_1sd_pct") is not None and g("giorni_campione_touch"):
        t.append("Chiusure oltre 1 sigma %s%% (atteso 32), oltre 2 sigma %s%% (atteso 4,6)." % (_it(f["chiusure_oltre_1sd_pct"], 1), _it(g("chiusure_oltre_2sd_pct"), 1)))
    if g("norm_giorni"):
        s = "Rendimenti su %d giorni: asimmetria %s, curtosi %s" % (round(f["norm_giorni"]), _it(g("norm_asimmetria_valore")), _it(g("norm_curtosi"), 1))
        if g("norm_giorni_sotto_meno2sd") is not None and g("norm_giorni_sopra_piu2sd") is not None:
            s += "; giorni oltre meno 2 sigma %d, oltre più 2 sigma %d (attesi %s per lato)" % (
                round(f["norm_giorni_sotto_meno2sd"]), round(f["norm_giorni_sopra_piu2sd"]), _it(g("norm_giorni_attesi_2sd_lato"), 1))
        t.append(s + ".")
        fl = []
        if g("norm_code_pesanti") == "si":
            fl.append("code più pesanti della normale, le fasce a 2 sigma sottostimano gli estremi")
        if g("norm_asimmetria_estremi") == "ribassi":
            fl.append("forti ribassi più frequenti dei forti rialzi")
        elif g("norm_asimmetria_estremi") == "rialzi":
            fl.append("forti rialzi più frequenti dei forti ribassi")
        if g("norm_iv") == "sottostima":
            fl.append("la IV sembra sottostimare il rischio realizzato")
        elif g("norm_iv") == "sovrastima":
            fl.append("la IV sembra alta rispetto ai movimenti recenti")
        elif g("norm_iv") == "forma":
            fl.append("la IV si adatta male alla forma dei movimenti recenti")
        t.append(("Chi quadro: " + "; ".join(fl) + ".") if fl else "Chi quadro: nessuna deviazione chiara, ma il test vede poco le code moderate.")
    if g("wy_fase"):
        s = "Wyckoff, la lettura meno affidabile: fase %s" % f["wy_fase"]
        if g("wy_bias"):
            s += ", inclinazione %s" % f["wy_bias"] + (", fiducia %s" % f["wy_fiducia"] if g("wy_fiducia") else "")
        extra = []
        if g("wy_ret20_pct") is not None:
            extra.append("20 sedute %s%%" % _it(f["wy_ret20_pct"], 1))
        if g("wy_quota_volume_rialzista_pct") is not None:
            extra.append("volume rialzista %d%%" % round(f["wy_quota_volume_rialzista_pct"]))
        if g("wy_forza_relativa_spy") is not None:
            extra.append("forza relativa sull'S&P 500 %s punti" % _it(f["wy_forza_relativa_spy"], 1))
        t.append(s + ("; " + ", ".join(extra) if extra else "") + ".")
    return " ".join(t)


def analyse(doc, symbol, today=None):
    crypto = bool(doc.get("deribit"))
    ppy = 365.0 if crypto else 252.0              # giorni di negoziazione in un anno: le cripto scambiano sempre
    spot, ts_date, cs = parse_chain(doc)
    # La data del file CBOE è quella in cui è stato generato, non della seduta: nel fine settimana indica sabato/domenica.
    # La seduta vera è l'ultimo scambio registrato nei contratti; se manca, l'ultimo giorno di borsa aperta.
    ltts = [c["ltt"] for c in cs if c["ltt"] and c["vol"] > 0 and c["ltt"] <= ts_date]
    trade_date = ts_date if crypto else (max(ltts) if ltts else last_session(ts_date))
    # I giorni alla scadenza si contano da oggi (se i dati sono di venerdì e siamo domenica, mancano due giorni in meno).
    asof = ts_date if crypto else max(trade_date, today or datetime.date.today())
    if spot <= 0 or not cs:
        raise ValueError("La catena di opzioni di %s è vuota o non valida." % symbol)
    cs = [c for c in cs if c["exp"] >= asof]
    cv = sum(c["vol"] for c in cs if c["type"] == "C"); pv = sum(c["vol"] for c in cs if c["type"] == "P")
    co = sum(c["oi"] for c in cs if c["type"] == "C"); po = sum(c["oi"] for c in cs if c["type"] == "P")
    cprem = sum(c["vol"] * c["mid"] * c["m"] for c in cs if c["type"] == "C")
    pprem = sum(c["vol"] * c["mid"] * c["m"] for c in cs if c["type"] == "P")
    exps = sorted({c["exp"] for c in cs})
    per = []
    curves = []
    # azioni: prime 10 scadenze. Cripto: Deribit ha giornaliere, settimanali, mensili e trimestrali fino a un anno,
    # quindi le prime 10 coprono solo un paio di mesi: si mostrano tutte (i totali "insieme" restano sulle prime 10).
    exps_show = exps if crypto else exps[:10]
    for i_e, e in enumerate(exps_show):
        ec = [c for c in cs if c["exp"] == e]
        calls = {c["k"]: c for c in ec if c["type"] == "C"}; puts = {c["k"]: c for c in ec if c["type"] == "P"}
        both = sorted(set(calls) & set(puts), key=lambda k: abs(k - spot))
        atm_iv = move = None
        if both:
            k = both[0]
            ivs = [x for x in (calls[k]["iv"], puts[k]["iv"]) if x > 0]
            atm_iv = round(100 * sum(ivs) / len(ivs), 1) if ivs else None
            st = calls[k]["mid"] + puts[k]["mid"]
            move = round(100 * st / spot, 2) if st > 0 else None
        w = walls(ec, spot)
        cwall, pwall = w["call_wall"], w["put_wall"]
        curve = gex_curve(ec, spot, asof)
        gnet = round(sum((1 if c['type'] == 'C' else -1) * gex_of(c, spot) for c in ec), 1)
        if i_e < 10:
            curves.append(curve)
        sd = None
        if atm_iv:
            sd = spot * (atm_iv / 100.0) * math.sqrt(max((e - asof).days, 0.5) / 365.0)   # 1 deviazione standard in $
        win = walls([c for c in ec if abs(c["k"] - spot) <= sd], spot) if sd else None   # muri solo entro ±1σ
        per.append({"exp": e.isoformat(), "dte": (e - asof).days, "call_wall": cwall, "put_wall": pwall,
                    "call_wall_in": win["call_wall"] if win else None, "put_wall_in": win["put_wall"] if win else None,
                    "call_oi_top": w["call_oi_top"], "put_oi_top": w["put_oi_top"],
                    "sd1": None if sd is None else round(sd, 2),
                    "sd1_up": None if sd is None else round(spot + sd, 2), "sd1_dn": None if sd is None else round(spot - sd, 2),
                    "sd2_up": None if sd is None else round(spot + 2 * sd, 2), "sd2_dn": None if sd is None else round(spot - 2 * sd, 2),
                    "zero_gamma": zero_gamma(curve, spot),
                    "gex_net": gnet,
                    "cvol": sum(c["vol"] for c in ec if c["type"] == "C"), "pvol": sum(c["vol"] for c in ec if c["type"] == "P"),
                    "coi": sum(c["oi"] for c in ec if c["type"] == "C"), "poi": sum(c["oi"] for c in ec if c["type"] == "P"),
                    "atm_iv": atm_iv, "move_pct": move, "max_pain": max_pain(ec)})
    tot = [c for c in cs if c["exp"] in set(exps[:10])]
    tw = walls(tot, spot)
    totals = {"call_wall": tw["call_wall"], "put_wall": tw["put_wall"], "call_oi_top": tw["call_oi_top"], "put_oi_top": tw["put_oi_top"], "max_pain": max_pain(tot), "zero_gamma": zero_gamma([sum(v) for v in zip(*curves)], spot) if curves else None}
    # muri di open interest sulla prima scadenza con almeno 5 giorni (o la prima)
    near = next((e for e in exps if (e - asof).days >= 5), exps[0])
    nc = [c for c in cs if c["exp"] == near]
    wall_c = sorted([c for c in nc if c["type"] == "C" and c["k"] >= spot], key=lambda c: -c["oi"])[:3]
    wall_p = sorted([c for c in nc if c["type"] == "P" and c["k"] <= spot], key=lambda c: -c["oi"])[:3]
    # attività insolita: tanto volume rispetto all'open interest, con premio rilevante
    minvol = 5 if crypto else 300          # per le cripto il volume è in monete (5 BTC ≈ mezzo milione di $)
    un = [c for c in cs if c["vol"] >= minvol and c["vol"] >= c["oi"] and c["vol"] * c["mid"] * c["m"] >= 50000]
    un.sort(key=lambda c: -c["vol"] * c["mid"])
    unusual = [{"sym": c["sym"], "type": c["type"], "k": c["k"], "exp": c["exp"].isoformat(), "vol": c["vol"], "oi": c["oi"],
                "premium": round(c["vol"] * c["mid"] * c["m"]), "iv": round(c["iv"] * 100, 1)} for c in un[:12]]
    # dati per strike (grafici): solo gli strike entro il 25% dal prezzo, prime 6 scadenze
    by_exp = {}
    win_pct = 0.45 if crypto else 0.25          # le cripto hanno muri molto più lontani dal prezzo (per esempio -25% o più)
    for e in exps_show:
        rows = {}
        for c in cs:
            if c["exp"] != e or abs(c["k"] / spot - 1) > win_pct:
                continue
            r = rows.setdefault(c["k"], {"k": c["k"], "coi": 0, "poi": 0, "cvol": 0, "pvol": 0, "civ": None, "piv": None, "cg": 0.0, "pg": 0.0})
            if c["type"] == "C":
                r["coi"], r["cvol"], r["civ"] = c["oi"], c["vol"], (round(c["iv"] * 100, 1) if c["iv"] > 0 else None)
                r["cg"] = round(gex_of(c, spot), 3)
            else:
                r["poi"], r["pvol"], r["piv"] = c["oi"], c["vol"], (round(c["iv"] * 100, 1) if c["iv"] > 0 else None)
                r["pg"] = round(-gex_of(c, spot), 3)
        by_exp[e.isoformat()] = [rows[k] for k in sorted(rows)]
    # skew intorno a 30 giorni: IV put con delta ~ -0.25 meno IV call con delta ~ +0.25
    skew = None
    tgt = min(exps, key=lambda e: abs((e - asof).days - 30))
    tc = [c for c in cs if c["exp"] == tgt and c["iv"] > 0]
    pc = [c for c in tc if c["type"] == "P" and c["delta"] < 0]; cc = [c for c in tc if c["type"] == "C" and c["delta"] > 0]
    if pc and cc:
        p25 = min(pc, key=lambda c: abs(c["delta"] + 0.25)); c25 = min(cc, key=lambda c: abs(c["delta"] - 0.25))
        if abs(p25["delta"] + 0.25) < 0.12 and abs(c25["delta"] - 0.25) < 0.12:
            skew = round((p25["iv"] - c25["iv"]) * 100, 1)
    # esposizione gamma stimata (ipotesi classica: i clienti comprano call e put, chi fa mercato è dall'altra parte)
    gex = 0.0
    for c in cs:
        if (c["exp"] - asof).days <= 45:
            gex += (1 if c["type"] == "C" else -1) * c["gamma"] * c["oi"] * c["m"] * spot * spot * 0.01
    # lettura
    score, why = 0, []
    pcv = ratio(pv, cv)
    if pcv is not None and cv + pv >= 1000:
        if pcv < 0.7: score += 1; why.append("volume call prevalente (put/call %.2f)" % pcv)
        elif pcv > 1.1: score -= 1; why.append("volume put prevalente (put/call %.2f)" % pcv)
        else: why.append("volume call e put equilibrati (put/call %.2f)" % pcv)
    if cprem + pprem > 0:
        sh = cprem / (cprem + pprem)
        if sh > 0.6: score += 1; why.append("il %d%% del premio scambiato è su call" % round(sh * 100))
        elif sh < 0.4: score -= 1; why.append("il %d%% del premio scambiato è su put" % round((1 - sh) * 100))
    if skew is not None:
        if skew > 8: score -= 1; why.append("le put costano molto più delle call (skew %+.1f punti): cautela" % skew)
        elif skew < 2: score += 1; why.append("skew basso (%+.1f): poca paura di ribassi" % skew)
    label = "rialzista" if score >= 2 else "ribassista" if score <= -2 else "neutro / misto"
    briefs = {p["exp"]: make_brief(symbol, spot, trade_date, crypto, p, label, skew, pcv) for p in per}
    # --- Modalità intraday: solo gli strike vicini al prezzo, scadenze entro 7 giorni (max 5) ---
    intraday = None
    # IV per la deviazione di un giorno: prima scadenza con almeno 3 giorni, perché la IV delle scadenze di oggi/domani è gonfiata
    iv_front = next((p["atm_iv"] for p in per if p["atm_iv"] and p["dte"] >= 3), None) or next((p["atm_iv"] for p in per if p["atm_iv"]), None)
    daily = spot * (iv_front / 100.0) * math.sqrt(1 / ppy) if iv_front else spot * 0.01     # 1 deviazione standard di un giorno di borsa
    wpct = min(max(2 * daily / spot, 0.02), 0.10)                                               # finestra: ±2σ giornaliere, tra 2% e 10%
    lo_k, hi_k = spot * (1 - wpct), spot * (1 + wpct)
    irows, allc = [], []
    for p in ([x for x in per if x["dte"] <= 7][:5] or per[:1]):
        e = datetime.date.fromisoformat(p["exp"])
        ec = [c for c in cs if c["exp"] == e and lo_k <= c["k"] <= hi_k]
        if not ec:
            continue
        allc += ec
        w = walls(ec, spot)
        irows.append({"exp": p["exp"], "dte": p["dte"], "call_wall": w["call_wall"], "put_wall": w["put_wall"],
                      "call_oi_top": w["call_oi_top"], "put_oi_top": w["put_oi_top"],
                      "gex_net": round(sum((1 if c["type"] == "C" else -1) * gex_of(c, spot) for c in ec), 1),
                      "zero_gamma": zero_gamma(gex_curve(ec, spot, asof), spot), "max_pain_full": p["max_pain"]})
    if len(irows) >= 2:                      # muro composito: gamma e contratti di tutte le scadenze vicine sommati per strike
        w = walls(allc, spot)
        irows.insert(0, {"exp": "insieme", "dte": None, "call_wall": w["call_wall"], "put_wall": w["put_wall"],
                         "call_oi_top": w["call_oi_top"], "put_oi_top": w["put_oi_top"],
                         "gex_net": round(sum((1 if c["type"] == "C" else -1) * gex_of(c, spot) for c in allc), 1),
                         "zero_gamma": zero_gamma(gex_curve(allc, spot, asof), spot), "max_pain_full": None})
    if irows:
        intraday = {"window_pct": round(wpct * 100, 1), "lo": round(lo_k, 2), "hi": round(hi_k, 2), "daily_sd": round(daily, 2), "iv": iv_front,
                    "sd1_dn": round(spot - daily, 2), "sd1_up": round(spot + daily, 2), "sd2_dn": round(spot - 2 * daily, 2), "sd2_up": round(spot + 2 * daily, 2),
                    "rows": irows}
    return {"symbol": symbol, "spot": round(spot, 2), "asof": ts_date.isoformat(), "trade_date": trade_date.isoformat(), "ref": asof.isoformat(), "ts": doc.get("timestamp"),
            "pc_vol": pcv, "pc_oi": ratio(po, co), "cvol": cv, "pvol": pv, "coi": co, "poi": po,
            "call_premium": round(cprem), "put_premium": round(pprem),
            "expiries": per, "totals": totals, "intraday": intraday, "near_exp": near.isoformat(),
            "wall_calls": [{"k": c["k"], "oi": c["oi"]} for c in wall_c], "wall_puts": [{"k": c["k"], "oi": c["oi"]} for c in wall_p],
            "crypto": crypto, "mult": 1 if crypto else 100, "volctx": vol_context(cs, spot, asof, iv_front), "unusual": unusual, "unusual_count": len(un), "by_exp": by_exp, "briefs": briefs, "skew": skew, "gex": round(gex / 1e6, 1), "score": score, "label": label, "why": why,
            "contracts": len(cs)}


def vol_context(cs, spot, asof, iv_front=None):
    """Contesto di volatilità da una scadenza di circa 30 giorni: IV al denaro, skew a 25 delta, ali a 10 delta, struttura a termine.
    Non ricostruisce la densità implicita (troppo rumorosa agli estremi): confronta solo le IV di strike scelti per delta."""
    exps = sorted({c["exp"] for c in cs if (c["exp"] - asof).days >= 7})
    if not exps:
        exps = sorted({c["exp"] for c in cs if (c["exp"] - asof).days >= 2})
    if not exps:
        return None
    e = min(exps, key=lambda x: abs((x - asof).days - 30))
    ec = [c for c in cs if c["exp"] == e and c["iv"] > 0]
    calls = {c["k"]: c for c in ec if c["type"] == "C"}; puts = {c["k"]: c for c in ec if c["type"] == "P"}
    both = sorted(set(calls) & set(puts), key=lambda k: abs(k - spot))
    if not both:
        return None
    k = both[0]
    atm = 100 * (calls[k]["iv"] + puts[k]["iv"]) / 2
    # CBOE dà iv in decimali (0.45) o in percentuale? analyse() la usa come 100*media: quindi decimali.

    def at_delta(kind, target, tol):
        cand = [c for c in ec if c["type"] == kind and c["delta"] != 0 and abs(abs(c["delta"]) - target) <= tol]
        if not cand:
            return None
        c = min(cand, key=lambda c: abs(abs(c["delta"]) - target))
        return {"k": c["k"], "iv": round(100 * c["iv"], 1), "delta": round(abs(c["delta"]), 2)}
    p25, c25 = at_delta("P", 0.25, 0.10), at_delta("C", 0.25, 0.10)
    p10, c10 = at_delta("P", 0.10, 0.06), at_delta("C", 0.10, 0.06)
    out = {"exp": e.isoformat(), "dte": (e - asof).days, "atm_iv": round(atm, 1), "iv_front": iv_front,
           "p25": p25, "c25": c25, "p10": p10, "c10": c10,
           "skew25": round(p25["iv"] - c25["iv"], 1) if p25 and c25 else None,
           "wing_put": round(p10["iv"] - atm, 1) if p10 else None,
           "wing_call": round(c10["iv"] - atm, 1) if c10 else None,
           "term": round(iv_front - atm, 1) if iv_front else None}
    return out


def _gammaq(a, x):
    """Funzione gamma incompleta regolarizzata superiore Q(a, x) (serie e frazione continua)."""
    if x <= 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1:
        ap, d, tot = a, 1.0 / a, 1.0 / a
        for _ in range(500):
            ap += 1; d *= x / ap; tot += d
            if abs(d) < abs(tot) * 1e-12:
                break
        return max(0.0, 1.0 - tot * math.exp(-x + a * math.log(x) - gln))
    b = x + 1 - a; c = 1e300; d = 1.0 / b; h = d
    for i in range(1, 500):
        an = -i * (i - a); b += 2
        d = an * d + b; d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c; c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d; dl = d * c; h *= dl
        if abs(dl - 1) < 1e-12:
            break
    return min(1.0, math.exp(-x + a * math.log(x) - gln) * h)


def chi2_sf(stat, df):
    """P-value del chi-quadro: probabilità di ottenere un valore almeno così grande se i dati fossero davvero normali."""
    return _gammaq(df / 2.0, stat / 2.0)


def _chi_equiprob(z, k):
    """Chi-quadro con k fasce equiprobabili sotto la normale standard: ogni fascia ha n/k osservazioni attese."""
    edges = [_ND.inv_cdf(i / k) for i in range(1, k)]
    obs = [0] * k
    for v in z:
        obs[sum(1 for e in edges if v > e)] += 1
    exp = len(z) / k
    return sum((o - exp) ** 2 / exp for o in obs), obs, exp


def _pfmt(p):
    return "<0,001" if p < 0.001 else ("=%.3f" % p).replace(".", ",")


def normality_check(bars, iv_pct=None, k=10, window=250, ppy=252):
    """Controllo della normalità dei rendimenti giornalieri (ultimi `window` giorni).
    1) forma: chi-quadro con media e deviazione stimate sui dati (gradi di libertà k-3) + asimmetria, curtosi, code;
    2) calibrazione della IV: chi-quadro con la deviazione giornaliera implicita di oggi (gradi di libertà k-1).
    Il chi-quadro è un test generale (con 250 giorni vede poco le code moderate): per questo l'avviso richiede che
    almeno due misure concordino. Serve solo come contesto statistico."""
    c = [float(b["c"]) for b in bars if b.get("c")]
    r = [c[i] / c[i - 1] - 1 for i in range(1, len(c))][-window:]
    n = len(r)
    if n < 60:
        return None
    mu = sum(r) / n
    sd = math.sqrt(sum((v - mu) ** 2 for v in r) / (n - 1))
    if sd <= 0:
        return None
    z = [(v - mu) / sd for v in r]
    skew = sum(v ** 3 for v in z) / n
    kurt = sum(v ** 4 for v in z) / n - 3.0
    se_s, se_k = math.sqrt(6.0 / n), math.sqrt(24.0 / n)
    x2, obs, exp = _chi_equiprob(z, k)
    df = k - 3
    p_exp = 1 - _ND.cdf(2.0)                      # 2,28% per coda
    dn2, up2 = sum(1 for v in z if v < -2), sum(1 for v in z if v > 2)
    dn3, up3 = sum(1 for v in z if v < -3), sum(1 for v in z if v > 3)
    # istogramma per il grafico: z da -4 a +4, fasce di 0,5σ (gli estremi raccolgono le code)
    edges = [-4 + 0.5 * i for i in range(17)]
    hist = []
    for i in range(16):
        lo, hi = edges[i], edges[i + 1]
        cnt = sum(1 for v in z if (v >= lo or i == 0) and (v < hi or i == 15))
        pr = _ND.cdf(hi if i < 15 else 99) - _ND.cdf(lo if i > 0 else -99)
        hist.append({"lo": lo, "hi": hi, "obs": cnt, "exp": round(n * pr, 2)})
    out = {"n": n, "sd_day_pct": round(100 * sd, 2), "mean_pct": round(100 * mu, 3), "skew": round(skew, 2), "kurt": round(kurt, 2),
           "skew_z": round(skew / se_s, 1), "kurt_z": round(kurt / se_k, 1),
           "shape": {"k": k, "df": df, "chi2": round(x2, 1), "p": round(chi2_sf(x2, df), 4), "obs": obs, "exp": round(exp, 1)},
           "tails": {"dn2": dn2, "up2": up2, "exp2": round(n * p_exp, 1), "dn3": dn3, "up3": up3, "exp3": round(n * (1 - _ND.cdf(3.0)), 2)},
           "hist": hist, "calib": None, "alerts": []}
    al = out["alerts"]
    heavy = out["kurt_z"] >= 2.5 and (dn2 + up2) >= 1.5 * out["tails"]["exp2"]
    if heavy:
        al.append({"kind": "code", "level": "warn", "text": "Code più pesanti della normale: curtosi in eccesso %+.1f e %d giorni oltre ±2σ contro i %.0f attesi. I movimenti estremi sono stati più frequenti di quanto dica la curva a campana: le fasce ±2σ sono meno 'sicure' del 95%%." % (kurt, dn2 + up2, out["tails"]["exp2"])})
    if out["skew_z"] <= -2.5 and dn2 >= 4 and dn2 >= 1.5 * max(up2, 1):
        al.append({"kind": "asimm", "level": "bad", "text": "Asimmetria negativa (%+.2f): i giorni di forte ribasso sono stati più numerosi di quelli di forte rialzo (%d oltre -2σ contro %d oltre +2σ)." % (skew, dn2, up2)})
    elif out["skew_z"] >= 2.5 and up2 >= 4 and up2 >= 1.5 * max(dn2, 1):
        al.append({"kind": "asimm", "level": "ok", "text": "Asimmetria positiva (%+.2f): i giorni di forte rialzo sono stati più numerosi di quelli di forte ribasso (%d oltre +2σ contro %d oltre -2σ). Per chi è corto di call è il lato di rischio." % (skew, up2, dn2)})
    if out["shape"]["p"] < 0.01 and not al:
        al.append({"kind": "forma", "level": "warn", "text": "Il chi-quadro rifiuta la normalità (p%s) ma curtosi e asimmetria da sole non indicano un problema chiaro: la differenza può stare nella parte centrale della distribuzione." % _pfmt(out["shape"]["p"])})
    if iv_pct and iv_pct > 0:
        sdi = iv_pct / 100.0 / math.sqrt(ppy)
        zi = [v / sdi for v in r]                  # media zero e σ dato: nessun parametro stimato
        xi, oi, ei = _chi_equiprob(zi, k)
        dfi = k - 1
        pi_ = chi2_sf(xi, dfi)
        f1 = 100.0 * sum(1 for v in zi if abs(v) > 1) / n
        f2 = 100.0 * sum(1 for v in zi if abs(v) > 2) / n
        out["calib"] = {"iv": iv_pct, "sd_pct": round(100 * sdi, 2), "k": k, "df": dfi, "chi2": round(xi, 1), "p": round(pi_, 4), "obs": oi, "exp": round(ei, 1),
                        "f1": round(f1, 1), "f2": round(f2, 1), "ratio_sd": round(sd / sdi, 2)}
        if pi_ < 0.05:
            if sd / sdi > 1.15:
                al.append({"kind": "iv", "level": "bad", "text": "La IV di oggi (%.0f%%) descrive male i movimenti recenti: la volatilità realizzata è %.0f%% di quella implicita (p%s). Le opzioni sembrano sottostimare il rischio." % (iv_pct, 100 * sd / sdi, _pfmt(pi_))})
            elif sd / sdi < 0.85:
                al.append({"kind": "iv", "level": "ok", "text": "La IV di oggi (%.0f%%) è più alta dei movimenti recenti: la volatilità realizzata è %.0f%% di quella implicita (p%s). Le opzioni sembrano care rispetto a come si è mosso il titolo." % (iv_pct, 100 * sd / sdi, _pfmt(pi_))})
            elif pi_ < 0.01:
                al.append({"kind": "iv", "level": "warn", "text": "La IV di oggi si adatta male alla forma dei movimenti recenti (p%s), anche se il livello medio di volatilità è simile: guarda le code." % _pfmt(pi_)})
    out["power_note"] = "In una simulazione con 250 giorni il chi-quadro riconosce circa il 70% dei casi di code molto grasse e solo il 12-15% di quelli con code moderate: un esito 'non rifiuta' non dimostra che la normale vada bene."
    return out


def realized_context(bars, iv_pct, ppy=252):
    """bars: barre giornaliere {t,c} crescenti. iv_pct: IV (in %) della scadenza vicina, usata per la deviazione di un giorno.
    Volatilità realizzata, premio di volatilità e frequenza con cui il titolo ha davvero superato ±1σ e ±2σ giornaliere."""
    c = [float(b["c"]) for b in bars if b.get("c")]
    if len(c) < 30:
        raise ValueError("Servono almeno 30 barre giornaliere per calcolare la volatilità realizzata.")
    r = [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    sr = [c[i] / c[i - 1] - 1 for i in range(1, len(c))]

    def rv(x):
        if len(x) < 5:
            return None
        m = sum(x) / len(x)
        return 100 * math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1)) * math.sqrt(ppy)
    rv10, rv20, rv60, rvy = rv(r[-10:]), rv(r[-20:]), rv(r[-60:]), rv(r[-250:])
    roll = [rv(r[i - 20:i]) for i in range(20, len(r) + 1)]
    pct = None
    if len(roll) >= 100:
        pct = round(100 * sum(1 for v in roll[:-1] if v <= roll[-1]) / (len(roll) - 1))
    out = {"n_bars": len(c), "rv10": round(rv10, 1) if rv10 else None, "rv20": round(rv20, 1) if rv20 else None,
           "rv60": round(rv60, 1) if rv60 else None, "rv_year": round(rvy, 1) if rvy else None, "rv20_pct": pct,
           "iv": iv_pct, "vrp": None, "ratio": None, "touch": None, "reads": []}
    if iv_pct and rv20:
        out["vrp"] = round(iv_pct - rv20, 1); out["ratio"] = round(iv_pct / rv20, 2)
    if iv_pct:
        sd = iv_pct / 100 / math.sqrt(ppy)
        w = sr[-250:]; n = len(w)
        n1 = sum(1 for v in w if abs(v) > sd); n2 = sum(1 for v in w if abs(v) > 2 * sd)
        nd = sum(1 for v in w if v < -2 * sd)
        out["touch"] = {"n": n, "sd_pct": round(100 * sd, 2), "n1": n1, "n2": n2, "n2_down": nd, "f1": round(100 * n1 / n, 1), "f2": round(100 * n2 / n, 1),
                        "exp1": 31.7, "exp2": 4.6}
    rec = []
    for i in range(max(1, len(bars) - 10), len(bars)):
        cc, pc = float(bars[i]["c"]), float(bars[i - 1]["c"])
        rec.append({"d": str(bars[i].get("t", ""))[:10], "c": round(cc, 2), "pct": round(100 * (cc / pc - 1), 2)})
    out["recent"] = rec                      # per controllare a mano i dati contro il broker
    out["normality"] = normality_check(bars, iv_pct, ppy=ppy)
    rd = out["reads"]
    if out["ratio"] is not None:
        q = out["ratio"]
        if q >= 1.3:
            rd.append("La IV (%.0f%%) è %.1f volte la volatilità realizzata a 20 giorni (%.0f%%): il mercato paga un premio alto rispetto a quanto il titolo si è mosso. Storicamente è la situazione più favorevole a chi vende opzioni, ma può anche anticipare un evento (earnings, notizie)." % (iv_pct, q, rv20))
        elif q <= 0.95:
            rd.append("La IV (%.0f%%) è sotto la volatilità realizzata a 20 giorni (%.0f%%): le opzioni costano poco rispetto ai movimenti recenti, il premio incassato da chi vende è sottile." % (iv_pct, rv20))
        else:
            rd.append("La IV (%.0f%%) è vicina alla volatilità realizzata a 20 giorni (%.0f%%): premio nella norma, nessun eccesso evidente." % (iv_pct, rv20))
    t = out["touch"]
    if t:
        if t["f1"] >= 31.7 + 8:
            rd.append("Negli ultimi %d giorni il titolo ha chiuso oltre ±1σ il %.0f%% delle volte (atteso circa 32%%): con la IV di oggi i movimenti recenti sarebbero stati sottostimati." % (t["n"], t["f1"]))
        elif t["f1"] <= 31.7 - 8:
            rd.append("Negli ultimi %d giorni il titolo ha chiuso oltre ±1σ solo il %.0f%% delle volte (atteso circa 32%%): con la IV di oggi i movimenti sarebbero stati sovrastimati." % (t["n"], t["f1"]))
        else:
            rd.append("Chiusure oltre ±1σ negli ultimi %d giorni: %.0f%% (atteso circa 32%%): in linea." % (t["n"], t["f1"]))
        if t["n2"] > 0 and t["f2"] > 4.6 * 1.6:
            rd.append("Oltre ±2σ: %d casi su %d (%.1f%%, atteso 4,6%%): le code sono state più pesanti della curva a campana." % (t["n2"], t["n"], t["f2"]))
        elif t["n2"] < 5:
            rd.append("Oltre ±2σ: %d casi su %d. Sono pochi eventi, quindi questa percentuale è poco affidabile." % (t["n2"], t["n"]))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Stress test e ribilanciamento dopo un crollo (simulazione educativa, nessun ordine reale). Solo libreria standard.
# ---------------------------------------------------------------------------------------------------------------------
def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(S, K, T, iv, r=0.0, kind="P"):
    """Prezzo Black-Scholes di una call ("C") o put ("P") europea. A scadenza (T<=0) vale il valore intrinseco."""
    if T <= 0 or iv <= 0 or S <= 0 or K <= 0:
        return max(0.0, S - K) if kind == "C" else max(0.0, K - S)
    sd = iv * math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * iv * iv) * T) / sd
    d2 = d1 - sd
    disc = math.exp(-r * T)
    if kind == "C":
        return S * norm_cdf(d1) - K * disc * norm_cdf(d2)
    return K * disc * norm_cdf(-d2) - S * norm_cdf(-d1)


# strike di default in % del prezzo: (acquistata, venduta)
HEDGE_DEFAULTS = {"bps": (0.95, 0.80), "backspread": (0.85, 0.95)}
HEDGES = ("none", "bps", "backspread", "delta")


def _skewed_iv(S, K, iv, skew):
    """IV di uno strike: IV base + skew (punti di volatilità, in decimale) ogni 10% di strike sotto il prezzo."""
    return max(0.01, iv + skew * max(0.0, (S - K) / S) / 0.10)


def _legs_value(legs, S, T, iv, skew, r, slip, dirn):
    """Valore per azione della struttura. dirn=+1 apertura (si paga l'ask), dirn=-1 chiusura (si incassa il bid).
    legs: (segno, strike, quantità): segno +1 acquistata, -1 venduta. slip = frazione di prezzo persa tra denaro e lettera."""
    tot = 0.0
    for sign, K, qty in legs:
        p = bs_price(S, K, T, _skewed_iv(S, K, iv, skew), r, "P")
        tot += sign * qty * p * (1 + dirn * slip * sign)
    return tot


def _check(name, v, lo, hi):
    if not isinstance(v, (int, float)) or v != v or v < lo or v > hi:
        raise ValueError("%s deve essere tra %s e %s." % (name, lo, hi))
    return float(v)


def simulate_crash_rebalance(spot, shares, iv, shock, iv_jump=0.15, hedge="bps", reinvest=0.5, dte=45, crash_days=5,
                             long_pct=None, short_pct=None, contracts=None, r=0.04, slip=0.0, skew=0.0, hedge_ratio=0.5,
                             cost_basis=None, leverage=1.0):
    """Simula un crollo e il ribilanciamento in tre passi: 1) stato iniziale, 2) shock e copertura, 3) chiusura e riallocazione.
    shock è negativo (es. -0.2 = -20%); iv e iv_jump sono decimali (0.35 = 35%). Restituisce un dizionario con i passi,
    la curva P&L al variare dello shock e il punto di pareggio della copertura. Non invia ordini: è un calcolo."""
    spot = _check("Il prezzo", spot, 0.01, 1e7); shares = _check("Il numero di azioni", shares, 1, 1e9)
    iv = _check("La IV", iv, 0.01, 5.0); shock = _check("Lo shock", shock, -0.9, 0.0)
    iv_jump = _check("Il salto di IV", iv_jump, 0.0, 1.5); reinvest = _check("La quota reinvestita", reinvest, 0.0, 1.0)
    dte = int(_check("I giorni a scadenza", dte, 7, 365)); crash_days = int(_check("I giorni fino al crollo", crash_days, 0, dte - 1))
    slip = _check("Lo slippage", slip, 0.0, 0.5); skew = _check("Lo skew", skew, 0.0, 0.5); r = _check("Il tasso", r, 0.0, 0.2)
    hedge_ratio = _check("La quota di delta hedge", hedge_ratio, 0.0, 1.0)
    cost = None if cost_basis is None else _check("Il prezzo di carico", cost_basis, 0.01, 1e7)
    leverage = _check("La leva", leverage, 1.0, 30.0)
    if hedge not in HEDGES:
        raise ValueError("Copertura non valida: scegli tra %s." % ", ".join(HEDGES))
    n_con = max(0.01, shares / 100.0) if contracts is None else _check("I contratti", contracts, 0.001, 1e7)
    legs, lp, sp = [], None, None
    if hedge in HEDGE_DEFAULTS:
        lp = HEDGE_DEFAULTS[hedge][0] if long_pct is None else _check("Lo strike acquistato (%)", long_pct, 0.3, 1.2)
        sp = HEDGE_DEFAULTS[hedge][1] if short_pct is None else _check("Lo strike venduto (%)", short_pct, 0.3, 1.2)
        if hedge == "bps":
            if lp <= sp: raise ValueError("Nel bear put spread la put acquistata deve avere strike più alto di quella venduta.")
            legs = [(1, spot * lp, 1), (-1, spot * sp, 1)]
        else:
            if sp <= lp: raise ValueError("Nel put ratio backspread la put venduta deve avere strike più alto delle due acquistate.")
            legs = [(-1, spot * sp, 1), (1, spot * lp, 2)]
    T0, T1 = dte / 365.0, max(dte - crash_days, 1) / 365.0

    def scenario(sh):
        s1 = spot * (1 + sh)
        loss = shares * (s1 - spot)
        if hedge == "none":
            h_cost = h_val = h_pnl = 0.0
        elif hedge == "delta":
            h_cost = h_val = 0.0
            h_pnl = -hedge_ratio * shares * (s1 - spot)                  # vendita simulata di una quota delle azioni
        else:
            h_cost = n_con * 100 * _legs_value(legs, spot, T0, iv, skew, r, slip, +1)
            jump = iv_jump * (min(1.0, sh / shock) if shock < 0 else 0.0)      # il salto di IV cresce con lo shock, fino al valore scelto
            h_val = n_con * 100 * _legs_value(legs, s1, T1, iv + jump, skew, r, slip, -1)
            h_pnl = h_val - h_cost
        return s1, loss, h_cost, h_val, h_pnl

    s1, loss, h_cost, h_val, h_pnl = scenario(shock)
    v0 = shares * spot
    cash = max(0.0, h_pnl) * reinvest                                    # si reinveste solo un guadagno, mai una perdita
    new_shares = shares + cash / s1
    left = h_pnl - cash
    equity = new_shares * s1 + left                                      # = v0 + perdita + P&L copertura
    recov = (v0 - left) / new_shares                                     # prezzo a cui si torna al valore iniziale
    curve = []
    for i in range(0, 21):
        sh = -0.02 * i
        a = scenario(sh)
        curve.append({"shock": round(sh, 4), "unhedged": round(a[1], 2), "hedged": round(a[1] + a[4], 2), "hedge_pnl": round(a[4], 2)})
    scan = [(-0.005 * i, scenario(-0.005 * i)[4]) for i in range(0, 181)]
    be, seen_neg = None, False
    for sh, p in scan:
        if p < 0: seen_neg = True
        elif seen_neg: be = round(sh, 4); break
    worst = min(scan, key=lambda x: x[1])
    pos = None
    if cost:                                                             # la tua posizione rispetto al prezzo a cui hai comprato
        inv = shares * cost
        pos = {"cost_basis": round(cost, 2), "invested": round(inv, 2), "value_now": round(v0, 2), "pnl_now": round(v0 - inv, 2),
               "pnl_now_pct": round((v0 / inv - 1) * 100, 2), "pnl_unhedged_after": round(shares * s1 - inv, 2),
               "pnl_unhedged_after_pct": round((shares * s1 / inv - 1) * 100, 2), "pnl_hedged_after": round(equity - inv, 2),
               "pnl_hedged_after_pct": round((equity / inv - 1) * 100, 2), "avg_cost_after": round((inv + cash) / new_shares, 2),
               "recovery_price_cost": round((inv - left) / new_shares, 2)}
    lev = None
    if leverage > 1:                                                     # CFD o conto a margine: il margine è una frazione del valore
        basis = shares * (cost or spot)
        mg = basis / leverage
        eq_now, eq_u, eq_h = mg + (v0 - basis), mg + (shares * s1 - basis), mg + (equity - basis)
        pc = lambda e: round((e / mg - 1) * 100, 2)
        lev = {"leverage": leverage, "margin": round(mg, 2), "equity_now": round(eq_now, 2), "equity_now_pct": pc(eq_now),
               "equity_unhedged_after": round(eq_u, 2), "equity_unhedged_after_pct": pc(eq_u),
               "equity_hedged_after": round(eq_h, 2), "equity_hedged_after_pct": pc(eq_h),
               "stopout_shock": round((basis - 0.5 * mg) / v0 - 1, 4), "wipeout_shock": round((basis - mg) / v0 - 1, 4),
               "stopout_unhedged": eq_u <= 0.5 * mg, "wiped_out_unhedged": eq_u <= 0}
    warns = []
    if legs and contracts is None and abs(n_con - round(n_con)) > 1e-9:
        if shares < 100:
            warns.append("Le opzioni quotate sono a lotti da 100 azioni: con %g azioni un contratto reale coprirebbe %g volte la posizione. "
                         "Qui la copertura è simulata in proporzione (%g contratti): non è replicabile con opzioni vere." % (
                             round(shares, 2), round(100 / shares, 1), round(n_con, 4)))
        else:
            warns.append("Le opzioni quotate sono a lotti da 100 azioni: la copertura è simulata in proporzione (%g contratti), "
                         "con opzioni vere dovresti arrotondare." % round(n_con, 4))
    notes = ["Modello Black-Scholes con IV unica%s: in un crollo vero gli spread bid/ask si allargano, la IV sale in modo diverso strike per strike "
             "e ci sono gap notturni. È utile per capire la logica del ribilanciamento, non per prevedere il centesimo." % (" e skew semplice" if skew > 0 else ""),
             "Il salto di IV scelto si applica per intero allo shock scelto e in proporzione per shock più piccoli."]
    if hedge == "backspread":
        notes.append("Il backspread può perdere per cali moderati: guarda la zona di perdita nel grafico.")
    if hedge == "delta":
        notes.append("Il delta hedge è simulato come vendita di una quota delle azioni: non include costi di prestito titoli o margine.")
    return {
        "inputs": {"spot": spot, "shares": shares, "iv": iv, "shock": shock, "iv_jump": iv_jump, "hedge": hedge, "reinvest": reinvest,
                   "dte": dte, "crash_days": crash_days, "contracts": round(n_con, 4) if legs else 0, "long_pct": lp, "short_pct": sp, "slip": slip, "skew": skew, "leverage": leverage},
        "legs": [{"side": "acquisto" if s > 0 else "vendita", "k": round(K, 2), "qty": round(q * n_con, 4)} for s, K, q in legs],
        "steps": [
            {"step": 1, "name": "Stato iniziale", "spot": round(spot, 2), "shares": shares, "asset_value": round(v0, 2), "hedge_cost": round(h_cost, 2)},
            {"step": 2, "name": "Shock e coperture", "spot": round(s1, 2), "asset_value": round(shares * s1, 2), "asset_pnl": round(loss, 2),
             "hedge_value": round(h_val, 2), "hedge_pnl": round(h_pnl, 2), "net_pnl": round(loss + h_pnl, 2),
             "net_pct": round((loss + h_pnl) / v0 * 100, 2), "unhedged_pct": round(loss / v0 * 100, 2)},
            {"step": 3, "name": "Chiusura e riallocazione", "cash_reinvested": round(cash, 2), "new_shares": round(new_shares, 2),
             "shares_added_pct": round((new_shares / shares - 1) * 100, 2), "avg_cost": round((v0 + cash) / new_shares, 2),
             "cash_left": round(left, 2), "equity": round(equity, 2), "recovery_price": round(recov, 2),
             "recovery_price_unhedged": round(spot, 2)}],
        "position": pos, "leverage": lev, "warnings": warns, "curve": curve, "breakeven_shock": be, "worst_hedge_shock": round(worst[0], 4), "worst_hedge_pnl": round(worst[1], 2), "notes": notes}


# ---------------------------------------------------------------------------------------------------------------------
# Flussi: lettura in stile Wyckoff / VSA (volume, ampiezza della barra, posizione della chiusura) su barre giornaliere.
# È una stima dal comportamento di prezzo e volume: non vede cosa fanno davvero i grandi fondi.
# ---------------------------------------------------------------------------------------------------------------------
WY_LABEL = {
    "SC": ("Climax di vendita", 1.0), "BC": ("Climax di acquisto", -1.0),
    "ABS_UP": ("Assorbimento dell'offerta", 1.0), "ABS_DN": ("Assorbimento della domanda", -1.0),
    "SPRING": ("Spring (falsa rottura al ribasso)", 1.0), "UPTHRUST": ("Upthrust (falsa rottura al rialzo)", -1.0),
    "SOS": ("Segno di forza (rottura con volume)", 1.0), "SOW": ("Segno di debolezza (rottura con volume)", -1.0),
    "NO_SUPPLY": ("Assenza di offerta", 0.5), "NO_DEMAND": ("Assenza di domanda", -0.5)}


def _mean(a):
    return sum(a) / len(a) if a else 0.0


def wyckoff(bars, bench=None, symbol=""):
    """bars: [{t,o,h,l,c,v}] in ordine di data crescente (barre giornaliere complete). bench: stesse barre di un indice di confronto."""
    b = [x for x in (bars or []) if x.get("h") is not None and x.get("v") is not None]
    n = len(b)
    if n < 70:
        raise ValueError("Servono almeno 70 sedute di storico per questa lettura (trovate %d)." % n)
    o, h, l, c, v = ([float(x[k]) for x in b] for k in ("o", "h", "l", "c", "v"))
    d = [x["t"][:10] for x in b]
    spread = [h[i] - l[i] for i in range(n)]
    ev = []
    start = max(21, n - 60)
    for i in range(start, n):
        av, asd = _mean(v[i - 20:i]), _mean(spread[i - 20:i])
        if av <= 0 or asd <= 0: continue
        vr, sr = v[i] / av, spread[i] / asd
        cp = (c[i] - l[i]) / spread[i] if spread[i] > 0 else 0.5
        pr = c[i - 1] / c[i - 11] - 1 if i >= 11 else 0.0           # andamento delle 10 sedute precedenti
        sup, res = min(l[i - 20:i]), max(h[i - 20:i])
        up, dn = c[i] > c[i - 1], c[i] < c[i - 1]
        k = None
        if dn and vr >= 2.0 and sr >= 1.3 and cp >= 0.35 and pr < -0.03: k = "SC"
        elif up and vr >= 2.0 and sr >= 1.3 and cp <= 0.65 and pr > 0.03: k = "BC"
        elif l[i] < sup and c[i] > sup and cp >= 0.5 and vr >= 1.0: k = "SPRING"
        elif h[i] > res and c[i] < res and cp <= 0.5 and vr >= 1.0: k = "UPTHRUST"
        elif up and sr >= 1.3 and vr >= 1.5 and cp >= 0.7 and c[i] > max(h[i - 20:i - 1]): k = "SOS"
        elif dn and sr >= 1.3 and vr >= 1.5 and cp <= 0.3 and c[i] < min(l[i - 20:i - 1]): k = "SOW"
        elif vr >= 1.6 and sr <= 0.9 and cp >= 0.5 and pr < -0.02: k = "ABS_UP"
        elif vr >= 1.6 and sr <= 0.9 and cp <= 0.5 and pr > 0.02: k = "ABS_DN"
        elif dn and sr <= 0.8 and vr < 0.9 and v[i] < min(v[i - 1], v[i - 2]) and pr < 0: k = "NO_SUPPLY"
        elif up and sr <= 0.8 and vr < 0.9 and v[i] < min(v[i - 1], v[i - 2]) and pr > 0: k = "NO_DEMAND"
        if k:
            ev.append({"i": i, "d": d[i], "kind": k, "label": WY_LABEL[k][0], "bias": 1 if WY_LABEL[k][1] > 0 else -1,
                       "w": WY_LABEL[k][1], "vr": round(vr, 2), "sr": round(sr, 2), "cp": round(cp, 2), "price": round(c[i], 2),
                       "age": n - 1 - i})
    score = sum(e["w"] * (0.93 ** e["age"]) for e in ev if e["age"] <= 30)
    # flusso di denaro: Chaikin A/D e quota di volume sulle sedute rialziste
    clv = [((c[i] - l[i]) - (h[i] - c[i])) / spread[i] if spread[i] > 0 else 0.0 for i in range(n)]
    adl, run = [], 0.0
    for i in range(n):
        run += clv[i] * v[i]; adl.append(run)
    av20 = _mean(v[-20:]) or 1.0
    adl20 = (adl[-1] - adl[-21]) / (av20 * 20)                      # circa tra -1 e +1
    ret20 = c[-1] / c[-21] - 1
    upv = sum(v[i] for i in range(n - 20, n) if c[i] > c[i - 1]); dnv = sum(v[i] for i in range(n - 20, n) if c[i] < c[i - 1])
    upshare = upv / (upv + dnv) if (upv + dnv) > 0 else 0.5
    rs20 = None
    if bench and len(bench) >= 21:
        bc = [float(x["c"]) for x in bench]; rs20 = ret20 - (bc[-1] / bc[-21] - 1)
    hid = "acc" if (ret20 < -0.02 and adl20 > 0.08) else "dist" if (ret20 > 0.02 and adl20 < -0.08) else None
    sma20, sma50 = _mean(c[-20:]), _mean(c[-50:])
    lo60, hi60 = min(l[-60:]), max(h[-60:])
    pos = (c[-1] - lo60) / (hi60 - lo60) if hi60 > lo60 else 0.5
    trend = "su" if (c[-1] > sma50 and sma20 > sma50) else "giu" if (c[-1] < sma50 and sma20 < sma50) else "misto"
    sc = score + (1.0 if hid == "acc" else -1.0 if hid == "dist" else 0.0)
    if trend == "su":
        phase = "Distribuzione (possibile)" if (sc <= -1.0 and pos > 0.6) else "Rialzo con segnali di debolezza" if sc <= -1.0 else "Rialzo (markup)"
    elif trend == "giu":
        phase = "Accumulazione (possibile)" if (sc >= 1.0 and pos < 0.4) else "Ribasso con segnali di forza" if sc >= 1.0 else "Ribasso (markdown)"
    else:
        phase = "Accumulazione (possibile)" if sc >= 1.0 else "Distribuzione (possibile)" if sc <= -1.0 else "Intervallo laterale / indefinito"
    bias = "rialzista" if sc >= 1.0 else "ribassista" if sc <= -1.0 else "neutro"
    reasons = []
    recent = [e for e in ev if e["age"] <= 30]
    for e in sorted(recent, key=lambda x: x["age"])[:4]:
        reasons.append("%s il %s (volume %.1f× la media, barra %.1f× il normale)" % (e["label"], e["d"][5:], e["vr"], e["sr"]))
    if hid == "acc": reasons.append("Il prezzo scende (%.1f%% in 20 sedute) ma il flusso A/D sale: possibile accumulazione nascosta." % (ret20 * 100))
    if hid == "dist": reasons.append("Il prezzo sale (+%.1f%% in 20 sedute) ma il flusso A/D scende: possibile distribuzione nascosta." % (ret20 * 100))
    reasons.append("Volume sulle sedute rialziste: %d%% del totale delle ultime 20." % round(upshare * 100))
    if rs20 is not None: reasons.append("Rispetto all'S&P 500 (20 sedute): %+.1f punti." % (rs20 * 100))
    same = sum(1 for e in recent if e["bias"] == (1 if sc > 0 else -1)) + (1 if hid else 0) + \
        (1 if (sc > 0 and upshare > 0.55) or (sc < 0 and upshare < 0.45) else 0) + (1 if rs20 is not None and ((sc > 0 and rs20 > 0.02) or (sc < 0 and rs20 < -0.02)) else 0)
    conf = "bassa" if bias == "neutro" or same < 2 else "media" if same < 4 else "alta"
    k0 = max(0, n - 90)
    series = [{"d": d[i], "c": round(c[i], 2), "h": round(h[i], 2), "l": round(l[i], 2), "v": int(v[i]), "up": 1 if c[i] >= o[i] else 0,
               "adl": round(adl[i] - adl[k0], 0)} for i in range(k0, n)]
    s50 = [round(_mean(c[max(0, i - 49):i + 1]), 2) for i in range(k0, n)]
    for i, x in enumerate(series): x["s50"] = s50[i]
    return {"symbol": symbol, "asof": d[-1], "price": round(c[-1], 2), "phase": phase, "bias": bias, "confidence": conf, "score": round(sc, 2),
            "trend": trend, "pos60": round(pos * 100), "reasons": reasons,
            "events": [{k: e[k] for k in ("d", "kind", "label", "bias", "vr", "sr", "price", "age")} for e in sorted(ev, key=lambda x: x["age"])[:10]],
            "flow": {"ret20": round(ret20 * 100, 2), "adl20": round(adl20, 3), "up_share": round(upshare * 100), "rs20": None if rs20 is None else round(rs20 * 100, 2),
                     "vol_last": round(v[-1] / (_mean(v[-21:-1]) or 1), 2)},
            "series": series}


# ---------------------------------------------------------------------------------------------------------------------
# Giornata (intraday): VWAP, opening range, profilo dei volumi, volume relativo, tipo di giornata su barre da 5 minuti.
# Solo contesto: non sono segnali di acquisto o vendita.
# ---------------------------------------------------------------------------------------------------------------------
def _et_shift(dt):
    """Ore di scarto di New York rispetto a UTC (-5 inverno, -4 estate), senza tzdata."""
    y = dt.year
    d = datetime.date(y, 3, 8)
    while d.weekday() != 6: d += datetime.timedelta(days=1)
    st = datetime.datetime(y, 3, d.day, 7, tzinfo=datetime.timezone.utc)
    e = datetime.date(y, 11, 1)
    while e.weekday() != 6: e += datetime.timedelta(days=1)
    en = datetime.datetime(y, 11, e.day, 6, tzinfo=datetime.timezone.utc)
    return -4 if st <= dt < en else -5


def intraday_read(bars, daily_sd=None, symbol=""):
    """bars: [{t,o,h,l,c,v}] da 5 minuti, ordine crescente, più giorni (serve per il volume relativo)."""
    days = {}
    for x in bars or []:
        try:
            t = datetime.datetime.fromisoformat(x["t"].replace("Z", "+00:00")).astimezone(datetime.timezone.utc)
        except (KeyError, ValueError):
            continue
        et = t + datetime.timedelta(hours=_et_shift(t))
        days.setdefault(et.date(), []).append((et.hour * 60 + et.minute, x))
    reg = {}
    for dte, lst in days.items():
        r = sorted([(m, x) for m, x in lst if 570 <= m < 960], key=lambda p: p[0])
        if len(r) >= 6: reg[dte] = r
    if not reg:
        raise ValueError("Non ci sono abbastanza barre da 5 minuti della sessione regolare.")
    ds = sorted(reg)
    today = ds[-1]
    tb = reg[today]
    o = [float(x["o"]) for _, x in tb]; h = [float(x["h"]) for _, x in tb]; l = [float(x["l"]) for _, x in tb]
    c = [float(x["c"]) for _, x in tb]; v = [float(x["v"]) for _, x in tb]
    mins = [m for m, _ in tb]
    n = len(tb)
    prev_close = None
    if len(ds) >= 2:
        prev_close = float(reg[ds[-2]][-1][1]["c"])
    # VWAP e serie
    cumpv = cumv = 0.0; vw = []
    for i in range(n):
        tp = (h[i] + l[i] + c[i]) / 3.0
        cumpv += tp * v[i]; cumv += v[i]
        vw.append(cumpv / cumv if cumv > 0 else c[i])
    last, vwap = c[-1], vw[-1]
    hi, lo, op = max(h), min(l), o[0]
    # opening range (primi 30 minuti)
    orb = [i for i in range(n) if mins[i] < 600]
    or_hi = max(h[i] for i in orb) if orb else None
    or_lo = min(l[i] for i in orb) if orb else None
    or_state = None
    if or_hi is not None and mins[-1] >= 600:
        or_state = "sopra" if last > or_hi else "sotto" if last < or_lo else "dentro"
    # profilo dei volumi (24 fasce), area di valore al 70%
    nb = 24
    step = (hi - lo) / nb if hi > lo else 0
    prof = [0.0] * nb
    if step > 0:
        for i in range(n):
            tp = (h[i] + l[i] + c[i]) / 3.0
            prof[min(nb - 1, int((tp - lo) / step))] += v[i]
    poc = vah = val = None
    if step > 0 and sum(prof) > 0:
        pi = max(range(nb), key=lambda k: prof[k])
        poc = lo + (pi + 0.5) * step
        a = b = pi; acc = prof[pi]; tot = sum(prof)
        while acc < 0.7 * tot and (a > 0 or b < nb - 1):
            up = prof[b + 1] if b < nb - 1 else -1; dn = prof[a - 1] if a > 0 else -1
            if up >= dn: b += 1; acc += prof[b]
            else: a -= 1; acc += prof[a]
        val, vah = lo + a * step, lo + (b + 1) * step
    # volume relativo allo stesso orario (media dei giorni precedenti)
    rvol = None; k = mins[-1]
    prevd = [d for d in ds[:-1]][-20:]
    cums = []
    for d in prevd:
        cv = sum(float(x["v"]) for m, x in reg[d] if m <= k)
        if cv > 0: cums.append(cv)
    if len(cums) >= 5:
        rvol = sum(v) / (sum(cums) / len(cums))
    # tipo di giornata: efficienza del movimento e attraversamenti del VWAP
    rng = hi - lo
    er = abs(last - op) / rng if rng > 0 else 0.0
    sign = [1 if c[i] > vw[i] else -1 for i in range(min(6, n - 1), n)]
    cross = sum(1 for i in range(1, len(sign)) if sign[i] != sign[i - 1])
    if n < 12: dtype = "troppo presto per classificare"
    elif er >= 0.6 and cross <= 2: dtype = "direzionale"
    elif er <= 0.35 and cross >= 4: dtype = "di range"
    else: dtype = "mista"
    # barre con volume anomalo
    med = sorted(v)[n // 2] or 1.0
    spikes = []
    for i in range(n):
        if v[i] >= 2.5 * med:
            sp = h[i] - l[i]
            spikes.append({"hm": "%02d:%02d" % (mins[i] // 60, mins[i] % 60), "vr": round(v[i] / med, 1), "price": round(c[i], 2),
                           "dir": "rialzista" if c[i] >= o[i] else "ribassista",
                           "cp": round((c[i] - l[i]) / sp, 2) if sp > 0 else 0.5})
    spikes = sorted(spikes, key=lambda s: -s["vr"])[:3]
    # pre-market della stessa giornata
    pm = [x for m, x in days[today] if m < 570]
    pm_hi = round(max(float(x["h"]) for x in pm), 2) if pm else None
    pm_lo = round(min(float(x["l"]) for x in pm), 2) if pm else None
    sdm = {}
    if daily_sd and daily_sd > 0:
        sdm = {"range_sd": round(rng / daily_sd, 2), "move_sd": round((last - prev_close) / daily_sd, 2) if prev_close else None,
               "to_vwap_sd": round((last - vwap) / daily_sd, 2)}
    step_s = max(1, n // 80)
    series = [{"hm": "%02d:%02d" % (mins[i] // 60, mins[i] % 60), "c": round(c[i], 2), "vw": round(vw[i], 2), "v": int(v[i])} for i in range(0, n, step_s)]
    if (n - 1) % step_s: series.append({"hm": "%02d:%02d" % (mins[-1] // 60, mins[-1] % 60), "c": round(c[-1], 2), "vw": round(vw[-1], 2), "v": int(v[-1])})
    return {"symbol": symbol, "date": today.isoformat(), "last_bar": "%02d:%02d" % ((mins[-1] + 5) // 60, (mins[-1] + 5) % 60),
            "bars": n, "open": round(op, 2), "high": round(hi, 2), "low": round(lo, 2), "last": round(last, 2), "prev_close": round(prev_close, 2) if prev_close else None,
            "gap_pct": round((op / prev_close - 1) * 100, 2) if prev_close else None, "vwap": round(vwap, 2),
            "vs_vwap_pct": round((last / vwap - 1) * 100, 2), "or_high": round(or_hi, 2) if or_hi else None, "or_low": round(or_lo, 2) if or_lo else None,
            "or_state": or_state, "poc": round(poc, 2) if poc else None, "vah": round(vah, 2) if vah else None, "val": round(val, 2) if val else None,
            "rvol": round(rvol, 2) if rvol else None, "day_type": dtype, "efficiency": round(er, 2), "vwap_crosses": cross, "spikes": spikes,
            "pm_high": pm_hi, "pm_low": pm_lo, "sd": sdm, "series": series}
