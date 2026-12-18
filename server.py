"""OptionsLens: lettura delle opzioni di un titolo e scanner sulla tua lista. Solo libreria standard Python."""
import math, ssl, socket
import json, os, re, time, threading, urllib.request, urllib.error, urllib.parse, random, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import opt

HERE = os.path.dirname(os.path.abspath(__file__))
PASSWORD = os.environ.get("APP_PASSWORD", "")
DEMO = os.environ.get("DEMO_DATA") == "1"
UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"
SYMBOL = re.compile(r"^[A-Za-z0-9.\-^]{1,10}$")
INDEXES = {"SPX", "NDX", "VIX", "RUT", "DJX", "XSP"}
DEFAULT_LIST = ["QQQ", "IWM", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AMD", "NFLX", "AVGO", "JPM",
                "BAC", "XOM", "PLTR", "COIN", "SMCI", "MU"]
CACHE, CLOCK = {}, threading.Lock()
HITS, HLOCK = {}, threading.Lock()


def cboe_url(sym):
    s = sym.upper().replace("-", "")
    return "https://cdn.cboe.com/api/global/delayed_quotes/options/%s.json" % (("_" + s) if s in INDEXES else s)


def demo_doc(sym):
    rnd = random.Random(sum(map(ord, sym))); spot = 50 + rnd.random() * 400; o = []
    today = datetime.date.today()
    for dte in (2, 9, 16, 30, 58):
        e = today + datetime.timedelta(days=dte)
        for i in range(-12, 13):
            k = round(spot * (1 + i * 0.02))
            for t in "CP":
                intr = max(0, spot - k) if t == "C" else max(0, k - spot)
                mid = intr + spot * 0.02 * (1 + dte / 20) ** 0.5 * max(0.1, 1 - abs(i) / 14)
                o.append({"option": "%s%s%s%08d" % (sym, e.strftime("%y%m%d"), t, k * 1000), "bid": mid * .98, "ask": mid * 1.02,
                          "iv": 0.25 + abs(i) * 0.01 + (0.02 if t == "P" else 0), "open_interest": int(rnd.random() * 4000),
                          "volume": int(rnd.random() * 1500 * (3 if rnd.random() < .03 else 1)),
                          "delta": max(-1, min(1, (0.5 - i * 0.07) if t == "C" else (-0.5 - i * 0.07))), "gamma": 0.01, "last_trade_price": mid})
    return {"timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "data": {"current_price": spot, "options": o}}


# ---------- Opzioni cripto (BTC, ETH) da Deribit: API pubblica, senza chiavi ----------
CRYPTO_ALIAS = {"BTC": "BTC", "XBT": "BTC", "BTCUSD": "BTC", "BTC-USD": "BTC", "BITCOIN": "BTC",
                "ETH": "ETH", "ETHUSD": "ETH", "ETH-USD": "ETH", "ETHEREUM": "ETH"}


def crypto_sym(sym):
    """'BTC', 'bitcoin', 'ETH-USD'... -> 'BTC' o 'ETH'; per qualsiasi altro simbolo None (si usa la CBOE)."""
    return CRYPTO_ALIAS.get((sym or "").strip().upper())


def _no_crypto(sym):
    if crypto_sym(sym):
        raise ValueError("Per le cripto questa funzione non c'è: il mercato è aperto 24 ore su 24, quindi apertura, pre-market e VWAP di giornata non hanno senso.")


DERIBIT_API = "https://www.deribit.com/api/v2/public/"


def deribit_get(method, params):
    url = DERIBIT_API + method + "?" + urllib.parse.urlencode(params)
    last = "errore sconosciuto"
    for _ in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            j = json.loads(urllib.request.urlopen(req, timeout=25).read().decode("utf-8"))
            if "result" not in j:
                raise ValueError("risposta senza risultato")
            return j["result"]
        except urllib.error.HTTPError as e:
            last = "Deribit ha risposto %d" % e.code
        except Exception as e:
            last = "connessione a Deribit non riuscita (%s)" % type(e).__name__
        time.sleep(1.2)
    raise ValueError("Dati Deribit non disponibili ora: %s." % last)


def demo_deribit_doc(cur):
    rnd = random.Random(sum(map(ord, cur))); spot = 97000.0 if cur == "BTC" else 3600.0; step = 1000 if cur == "BTC" else 50
    now = datetime.datetime.now(datetime.timezone.utc); book = []
    for dte in (1, 3, 8, 15, 31, 60):
        e = (now + datetime.timedelta(days=dte)).date(); tag = "%d%s%s" % (e.day, e.strftime("%b").upper(), e.strftime("%y"))
        for i in range(-12, 13):
            k = round(spot * (1 + i * 0.04) / step) * step
            for t in "CP":
                iv = 52 + abs(i) * 1.6 + (3 if (t == "P" and i < 0) else 0)
                mark = max(0.0005, spot * 0.04 * math.sqrt(dte / 30.0) * max(0.1, 1 - abs(i) / 14)) / spot
                book.append({"instrument_name": "%s-%s-%d-%s" % (cur, tag, k, t), "mark_iv": iv, "mark_price": mark, "bid_price": mark * .97, "ask_price": mark * 1.03,
                             "open_interest": round(rnd.random() * (300 if cur == "BTC" else 4000), 1), "volume": round(rnd.random() * (40 if cur == "BTC" else 500), 1),
                             "underlying_price": spot * (1 + 0.0002 * dte)})
    return {"timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "deribit": {"book": book, "index": spot}}


def deribit_doc(cur):
    if DEMO:
        return demo_deribit_doc(cur)
    book = deribit_get("get_book_summary_by_currency", {"currency": cur, "kind": "option"})
    idx = deribit_get("get_index_price", {"index_name": cur.lower() + "_usd"})
    if not book:
        raise ValueError("%s: Deribit non ha restituito contratti." % cur)
    return {"timestamp": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "deribit": {"book": book, "index": idx.get("index_price") if isinstance(idx, dict) else idx}}


def crypto_bars(cur, days=300):
    """Barre giornaliere del perpetual BTC/ETH (Deribit, senza chiavi). La barra di oggi, ancora in corso, è esclusa."""
    end = int(time.time() * 1000)
    r = deribit_get("get_tradingview_chart_data", {"instrument_name": cur + "-PERPETUAL", "start_timestamp": end - days * 86400000, "end_timestamp": end, "resolution": "1D"})
    bars = [{"t": datetime.datetime.fromtimestamp(t / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "c": c}
            for t, c in zip(r.get("ticks") or [], r.get("close") or []) if c]
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    if bars and bars[-1]["t"][:10] == today:
        bars = bars[:-1]
    return bars


def get_doc(sym):
    if crypto_sym(sym):
        return deribit_doc(crypto_sym(sym))
    if DEMO:
        return demo_doc(sym)
    last = "errore sconosciuto"
    for i in range(2):
        try:
            req = urllib.request.Request(cboe_url(sym), headers={
                "User-Agent": UA, "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9",
                "Referer": "https://www.cboe.com/", "Origin": "https://www.cboe.com"})
            return json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                raise ValueError("%s: nessuna catena di opzioni trovata (il titolo ha opzioni quotate negli USA? risposta %d)." % (sym, e.code))
            last = "la fonte ha risposto %d" % e.code
        except Exception as e:
            last = "connessione non riuscita (%s)" % type(e).__name__
        time.sleep(1.5)
    raise ValueError("Dati CBOE non disponibili ora: %s. Riprova tra poco." % last)


def analyse_symbol(sym):
    sym = sym.strip().upper()
    if not SYMBOL.match(sym):
        raise ValueError("Simbolo non valido.")
    sym = crypto_sym(sym) or sym
    with CLOCK:
        hit = CACHE.get(sym)
        if hit and time.time() - hit[0] < 300:
            return hit[1]
    res = opt.analyse(get_doc(sym), sym)
    res["fetched"] = int(time.time())
    with CLOCK:
        if len(CACHE) > 300:
            CACHE.clear()
        CACHE[sym] = (time.time(), res)
    return res


def analyse_doc(sym, doc):
    sym = sym.strip().upper()
    if not SYMBOL.match(sym):
        raise ValueError("Simbolo non valido.")
    sym = crypto_sym(sym) or sym
    if not isinstance(doc, dict):
        raise ValueError("Dati non validi.")
    res = opt.analyse(doc, sym)
    res["fetched"] = int(time.time())
    return res


# ---------- Commento a parole con Gemini (facoltativo): la chiave sta solo nelle variabili d'ambiente ----------
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "")          # vuoto = alias "gemini-flash-latest" (il nome dei modelli cambia spesso)
GEMINI_BASE = os.environ.get("GEMINI_BASE", "https://generativelanguage.googleapis.com/v1beta/")
EXPLAIN_CACHE = {}
EXPLAIN_SYSTEM = (
    "Sei un analista di opzioni che commenta dati GIÀ CALCOLATI da un'app, per un operatore esperto che decide da solo se seguire o no la tua ipotesi. "
    "Puoi e devi esprimere un'ipotesi direzionale e possibili segnali, ma solo come scenari condizionati. Regole: "
    "1) usa solo i numeri forniti, non inventarne e non citare notizie, utili, eventi o dati che non ti sono stati dati; non citare gruppi di dati assenti; "
    "2) dai un'inclinazione (rialzista, ribassista o neutra) con una fiducia bassa, media o alta, e dì quali dati la sostengono "
    "(posizione del prezzo rispetto a put wall e call wall, segno della gamma netta, zero gamma, max pain, rapporto put call, skew, lettura dei flussi); "
    "se i dati sono in contrasto o troppo scarsi, dì che non c'è un vantaggio chiaro invece di forzare una direzione; "
    "3) indica una zona di prezzo plausibile come obiettivo e il livello che invaliderebbe l'ipotesi, scegliendoli tra i livelli forniti "
    "(muri, max pain, zero gamma, fasce di deviazione standard), e possibili segnali in forma 'se il prezzo fa X allora lo scenario cambia'; "
    "4) se un livello è oltre la seconda deviazione standard dì che è poco raggiungibile entro la scadenza; "
    "5) non promettere esiti, non usare toni di certezza, non indicare dimensioni di posizione né leva; "
    "6) se ci sono dati di volatilità: iv_30g è la IV a circa 30 giorni, rv10 rv20 rv60 sono le volatilità realizzate, iv_su_rv20 sopra 1,3 indica premio alto e sotto 0,95 premio sottile, "
    "skew25 positivo significa put più care delle call, term_front_30g positivo significa IV vicina sopra quella a 30 giorni; usali per dire se i premi sono ricchi o sottili e quanto sono credibili le fasce a deviazione standard; "
    "7) se ci sono dati di normalità (norm_*): code pesanti, asimmetria dei giorni estremi o una IV che non descrive i movimenti recenti rendono le fasce a 2 deviazioni standard meno prudenti, e dillo; "
    "se il test non rileva nulla di chiaro, ricorda che con 250 giorni vede poco le code moderate; "
    "8) se ci sono dati Wyckoff (wy_*): è la lettura più soggettiva, basata sul grafico giornaliero e non sulla scadenza; usala solo come contesto e mai per fissare l'obiettivo; "
    "9) dai più peso ai livelli delle opzioni della scadenza, poi alla volatilità e alla normalità, per ultimo a Wyckoff; se queste letture si contraddicono, dillo apertamente e abbassa la fiducia; "
    "10) rispondi in italiano, in prosa semplice, senza elenchi, senza markdown e senza asterischi, al massimo 220 parole, adatto a essere letto ad alta voce; "
    "11) chiudi con una frase breve: è un'ipotesi basata su livelli e dati ritardati, la decisione resta all'operatore.")


def clean_facts(body):
    """Tiene solo i campi attesi, con tipo e forma controllati: nulla di libero arriva al modello."""
    f = body.get("facts") if isinstance(body, dict) else None
    if not isinstance(f, dict):
        raise ValueError("Dati mancanti.")
    out = {}
    for k in opt.BRIEF_NUM:
        v = f.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            out[k] = v
    for k, pat in opt.BRIEF_STR.items():
        v = f.get(k)
        if isinstance(v, str) and re.fullmatch(pat, v):
            out[k] = v
    if isinstance(f.get("crypto"), bool):
        out["crypto"] = f["crypto"]
    if "spot" not in out or "scadenza" not in out:
        raise ValueError("Dati incompleti.")
    out.update(opt.clean_extra(f))
    return out


def net_reason(e):
    """Spiega in italiano perché una richiesta di rete è fallita (senza mai includere la chiave)."""
    r = getattr(e, "reason", e)
    if isinstance(r, ssl.SSLError):
        return "errore di sicurezza SSL (%s): il telefono non si fida del certificato di Google, controlla data e ora del telefono." % type(r).__name__
    if isinstance(r, socket.gaierror):
        return "il telefono non riesce a trovare l'indirizzo di Google (DNS). Controlla internet o disattiva VPN e DNS privato."
    if isinstance(r, (socket.timeout, TimeoutError)):
        return "nessuna risposta in tempo (il modello o la rete sono lenti): ho provato anche modelli più leggeri."
    if isinstance(r, ConnectionRefusedError):
        return "connessione rifiutata (rete, VPN o blocco dati in background per Termux)."
    return "%s: %s" % (type(r).__name__, str(r)[:120])


GEMINI_TIMEOUT = 40      # secondi massimi per una singola richiesta di testo
HEDGE_AFTER = 8.0        # se il primo modello non risponde entro questo tempo, parte in parallelo il successivo


def _gemini_call(model, payload, timeout=None):
    req = urllib.request.Request(GEMINI_BASE + "models/%s:generateContent" % model, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_KEY})
    with urllib.request.urlopen(req, timeout=timeout or GEMINI_TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


THINK_OFF = ({"thinkingBudget": 0}, {"thinkingLevel": "minimal"}, None)       # i modelli vecchi usano il budget, quelli nuovi il livello


def _gemini_post(model, payload):
    """Testo senza 'ragionamento' lungo. Ogni famiglia di modelli accetta una sintassi diversa: se risponde 400 prova la successiva, poi nessuna."""
    last = None
    for think in THINK_OFF:
        p = json.loads(json.dumps(payload))
        if think is not None:
            p.setdefault("generationConfig", {})["thinkingConfig"] = think
        try:
            return _gemini_call(model, p)
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
            last = e
    raise last


RETRY_WAIT = 2.0
_DISC = {"at": 0.0, "flash": None, "lite": None}


def _gemini_discover():
    """Elenca i modelli della chiave e sceglie il Flash e il Flash-Lite stabili più recenti (che sanno generare testo). Risultato tenuto 6 ore."""
    if time.time() - _DISC["at"] < 6 * 3600 and (_DISC["flash"] or _DISC["lite"]):
        return _DISC["flash"], _DISC["lite"]
    req = urllib.request.Request(GEMINI_BASE + "models?pageSize=200", headers={"x-goog-api-key": GEMINI_KEY})
    with urllib.request.urlopen(req, timeout=20) as r:
        ms = json.loads(r.read().decode("utf-8")).get("models", [])
    best = {"flash": None, "lite": None}
    for m in ms:
        mm = re.fullmatch(r"models/gemini-(\d+(?:\.\d+)?)-flash(-lite)?", m.get("name", ""))
        if mm and "generateContent" in (m.get("supportedGenerationMethods") or []):
            kind, ver = ("lite" if mm.group(2) else "flash"), float(mm.group(1))
            if best[kind] is None or ver > best[kind][0]:
                best[kind] = (ver, m["name"][len("models/"):])
    if not (best["flash"] or best["lite"]):
        raise ValueError("Nessun modello Gemini adatto trovato per questa chiave.")
    _DISC.update(at=time.time(), flash=best["flash"] and best["flash"][1], lite=best["lite"] and best["lite"][1])
    return _DISC["flash"], _DISC["lite"]


def _gemini_attempts(m, payload):
    for attempt in (0, 1):
        try:
            return _gemini_post(m, payload)
        except urllib.error.HTTPError as e:
            if e.code in (500, 502, 503, 504) and attempt == 0:
                time.sleep(RETRY_WAIT)
                continue
            raise


def _gemini_generate(payload, primary):
    """Chiede il commento a più modelli 'in gara': parte prima il modello leggero (Flash-Lite), che di solito risponde in pochi secondi;
    se non risponde entro HEDGE_AFTER secondi, o fallisce, parte anche il successivo. Vince la prima risposta valida.
    Con GEMINI_MODEL impostato usa solo quel modello. Con chiave rifiutata (401/403) si ferma subito."""
    import queue
    cands = [primary]
    if not GEMINI_MODEL:
        try:
            flash, lite = _gemini_discover()
            cands = [x for x in (lite, primary, flash) if x]
        except Exception:
            pass
    cands = list(dict.fromkeys(cands))
    q, st = queue.Queue(), {"i": 0, "pending": 0}

    def worker(m):
        try:
            q.put(("ok", _gemini_attempts(m, payload)))
        except BaseException as e:
            q.put(("err", e))

    def launch():
        threading.Thread(target=worker, args=(cands[st["i"]],), daemon=True).start()
        st["i"] += 1; st["pending"] += 1

    launch()
    last = None
    while st["pending"]:
        try:
            kind, val = q.get(timeout=HEDGE_AFTER if st["i"] < len(cands) else None)
        except queue.Empty:
            launch()
            continue
        st["pending"] -= 1
        if kind == "ok":
            return val
        last = val
        if getattr(val, "code", None) in (401, 403):
            raise val
        if st["i"] < len(cands):
            launch()
    raise last


def explain_payload(facts_json):
    return {"systemInstruction": {"parts": [{"text": EXPLAIN_SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": "Dati calcolati dall'app (JSON). Scrivi il commento:\n" + facts_json}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 2000}}


def explain(body):
    if not GEMINI_KEY:
        raise ValueError("Gemini non è attivo: manca la variabile GEMINI_API_KEY.")
    facts = clean_facts(body)
    key = json.dumps(facts, sort_keys=True)
    with CLOCK:
        hit = EXPLAIN_CACHE.get(key)
        if hit and time.time() - hit[0] < 600:
            return {"text": hit[1], "cached": True}
    payload = explain_payload(key)
    model = GEMINI_MODEL if re.fullmatch(r"[A-Za-z0-9.\-]{3,60}", GEMINI_MODEL or "") else "gemini-flash-latest"
    try:
        doc = _gemini_generate(payload, model)
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403):
            raise ValueError("Gemini ha rifiutato la richiesta (%d): controlla che la chiave GEMINI_API_KEY sia valida e attiva." % e.code)
        if e.code == 429:
            raise ValueError("Limite di richieste Gemini raggiunto (anche con i modelli di riserva): riprova tra qualche minuto.")
        if e.code == 404:
            raise ValueError("Modello Gemini non trovato (%s): controlla GEMINI_MODEL." % model)
        raise ValueError("I server di Gemini sono sovraccarichi o non rispondono (errore %d). Ho riprovato anche con altri modelli: riprova tra qualche minuto." % e.code)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ValueError("Gemini non raggiungibile: %s" % net_reason(e))
    cand = (doc.get("candidates") or [{}])[0]
    text = " ".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if isinstance(p, dict) and not p.get("thought")).strip()
    text = re.sub(r"[*#`_]+", "", text)
    text = re.sub(r"\s*\n\s*", " ", text).strip()
    if not text:
        raise ValueError("Gemini non ha prodotto un testo (%s). Riprova." % (cand.get("finishReason") or "risposta vuota"))
    with CLOCK:
        if len(EXPLAIN_CACHE) > 200:
            EXPLAIN_CACHE.clear()
        EXPLAIN_CACHE[key] = (time.time(), text)
    return {"text": text, "cached": False}


# ---------- Rete mobile: prova prima gli indirizzi IPv4 di Google (su molte reti mobili l'IPv6 non risponde e la richiesta resta appesa) ----------
_orig_getaddrinfo = socket.getaddrinfo


def _v4_first_getaddrinfo(host, *a, **k):
    res = _orig_getaddrinfo(host, *a, **k)
    if isinstance(host, str) and host.endswith("googleapis.com"):
        res = sorted(res, key=lambda r: 0 if r[0] == socket.AF_INET else 1)
    return res


socket.getaddrinfo = _v4_first_getaddrinfo


def aitest():
    """python server.py --aitest : mostra dove si ferma la connessione a Gemini (senza stampare la chiave)."""
    host = "generativelanguage.googleapis.com"
    print("Chiave GEMINI_API_KEY presente:", "sì" if GEMINI_KEY else "NO")
    try:
        infos = _orig_getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except Exception as e:
        print("DNS: FALLITO (%s: %s)" % (type(e).__name__, e)); return
    for fam, name in ((socket.AF_INET, "IPv4"), (socket.AF_INET6, "IPv6")):
        addrs = [i[4] for i in infos if i[0] == fam][:2]
        if not addrs:
            print("%s: nessun indirizzo" % name); continue
        for ad in addrs:
            t = time.time()
            try:
                socket.create_connection(ad[:2], timeout=8).close()
                print("%s %s: connessione ok in %.1f s" % (name, ad[0], time.time() - t))
            except Exception as e:
                print("%s %s: FALLITA dopo %.1f s (%s)" % (name, ad[0], time.time() - t, type(e).__name__))
    if GEMINI_KEY:
        t = time.time()
        try:
            req = urllib.request.Request(GEMINI_BASE + "models?pageSize=5", headers={"x-goog-api-key": GEMINI_KEY})
            with urllib.request.urlopen(req, timeout=20) as r:
                print("Richiesta con la chiave: ok (%d) in %.1f s" % (r.status, time.time() - t))
        except urllib.error.HTTPError as e:
            print("Richiesta con la chiave: risposta %d in %.1f s (%s)" % (e.code, time.time() - t, "chiave rifiutata" if e.code in (400, 401, 403) else "Google ha risposto"))
        except Exception as e:
            print("Richiesta con la chiave: FALLITA dopo %.1f s (%s)" % (time.time() - t, net_reason(e)))
            return
        # prove di generazione del testo: dicono quale modello è lento e se il "ragionamento" è la causa
        facts = json.dumps({"symbol": "NVDA", "spot": 123.5, "scadenza": "2026-12-25", "sd1_basso": 114.0, "sd1_alto": 133.0, "sd2_basso": 104.0,
                            "sd2_alto": 143.0, "put_wall": 120.0, "call_wall": 125.0, "max_pain": 124.0, "zero_gamma": 116.5, "gex_netto_mln": 7.1,
                            "put_call_volumi": 0.64, "lettura_flussi_catena": "neutro / misto"}, sort_keys=True)
        short = {"contents": [{"parts": [{"text": "Rispondi solo con la parola ok."}]}]}
        real = explain_payload(facts)
        try:
            flash, lite = _gemini_discover()
        except Exception:
            flash = lite = None
        print("Modelli trovati: flash=%s  flash-lite=%s" % (flash, lite))

        def prova(label, model, payload, think_off):
            p = json.loads(json.dumps(payload))
            if think_off:
                p.setdefault("generationConfig", {})["thinkingConfig"] = {"thinkingBudget": 0}
            t0 = time.time()
            try:
                d = _gemini_call(model, p, 45)
                txt = " ".join(x.get("text", "") for x in ((d.get("candidates") or [{}])[0].get("content") or {}).get("parts", []) if isinstance(x, dict))
                print("  %s: ok in %.1f s (%d caratteri)" % (label, time.time() - t0, len(txt)))
            except urllib.error.HTTPError as e:
                print("  %s: Google risponde %d dopo %.1f s" % (label, e.code, time.time() - t0))
            except Exception as e:
                print("  %s: FALLITO dopo %.1f s (%s)" % (label, time.time() - t0, net_reason(e)))
        base = "gemini-flash-latest"
        print("Prove di testo (attesa massima 45 s ciascuna):")
        prova(base + ", frase breve, senza ragionamento", base, short, True)
        prova(base + ", richiesta vera, senza ragionamento", base, real, True)
        prova(base + ", richiesta vera, CON ragionamento", base, real, False)
        if lite:
            prova(lite + ", richiesta vera, senza ragionamento", lite, real, True)


# ---------- Voce di Gemini (sintesi vocale): restituisce un file audio WAV ----------
GEMINI_VOICE = os.environ.get("GEMINI_VOICE", "Kore")
GEMINI_TTS_MODEL = os.environ.get("GEMINI_TTS_MODEL", "")
TTS_CACHE = {}
_TTSD = {"at": 0.0, "list": []}


def _tts_candidates():
    """Modelli vocali di Gemini disponibili per la chiave, dal più recente (a parità, meglio quello stabile del preview)."""
    if re.fullmatch(r"[A-Za-z0-9.\-]{3,70}", GEMINI_TTS_MODEL or ""):
        return [GEMINI_TTS_MODEL]
    if time.time() - _TTSD["at"] > 6 * 3600 or not _TTSD["list"]:
        req = urllib.request.Request(GEMINI_BASE + "models?pageSize=200", headers={"x-goog-api-key": GEMINI_KEY})
        with urllib.request.urlopen(req, timeout=20) as r:
            ms = json.loads(r.read().decode("utf-8")).get("models", [])
        c = []
        for m in ms:
            mm = re.fullmatch(r"models/(gemini-(\d+(?:\.\d+)?)-[a-z0-9\-]*tts)", m.get("name", ""))
            if mm and "generateContent" in (m.get("supportedGenerationMethods") or []):
                n = mm.group(1)
                c.append(((float(mm.group(2)), "preview" not in n, "flash" in n and "lite" not in n), n))
        c.sort(reverse=True)
        _TTSD.update(at=time.time(), list=[n for _, n in c])
    return list(_TTSD["list"])


def wav_from_pcm(pcm, rate=24000):
    import io, wave
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)
    return b.getvalue()


def speak(body):
    if not GEMINI_KEY:
        raise ValueError("Gemini non è attivo: manca la variabile GEMINI_API_KEY.")
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str):
        raise ValueError("Testo mancante.")
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not (20 <= len(text) <= 2500):
        raise ValueError("Testo troppo corto o troppo lungo per la voce.")
    voice = GEMINI_VOICE if re.fullmatch(r"[A-Za-z]{3,20}", GEMINI_VOICE or "") else "Kore"
    key = "%s|%s|%s" % (voice, GEMINI_TTS_MODEL, text)
    with CLOCK:
        hit = TTS_CACHE.get(key)
        if hit and time.time() - hit[0] < 3600:
            return hit[1]
    payload = {"contents": [{"parts": [{"text": text}]}],
               "generationConfig": {"responseModalities": ["AUDIO"],
                                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    try:
        models = _tts_candidates()
        if not models:
            raise ValueError("Nessun modello vocale di Gemini disponibile per questa chiave.")
        doc, last = None, None
        for m in models[:3]:
            for attempt in (0, 1):
                try:
                    doc = _gemini_call(m, payload, 60); break
                except urllib.error.HTTPError as e:
                    last = e
                    if e.code in (500, 502, 503, 504) and attempt == 0:
                        time.sleep(RETRY_WAIT); continue
                    break
            if doc is not None:
                break
            if last is not None and last.code in (401, 403):
                raise last
        if doc is None:
            raise last
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ValueError("Gemini ha rifiutato la richiesta vocale (%d): controlla la chiave." % e.code)
        if e.code == 429:
            raise ValueError("Limite della voce di Gemini raggiunto (sul piano gratuito è molto basso): riprova più tardi.")
        raise ValueError("La voce di Gemini non risponde ora (errore %d)." % e.code)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ValueError("Voce di Gemini non raggiungibile: %s" % net_reason(e))
    import base64
    pcm, mime = None, ""
    for p in ((doc.get("candidates") or [{}])[0].get("content") or {}).get("parts", []):
        d = p.get("inlineData") or p.get("inline_data") if isinstance(p, dict) else None
        if d and d.get("data"):
            pcm, mime = base64.b64decode(d["data"]), (d.get("mimeType") or d.get("mime_type") or "")
            break
    if not pcm:
        raise ValueError("Gemini non ha prodotto audio. Riprova.")
    if "wav" in mime.lower():
        wav = pcm
    else:
        m = re.search(r"rate=(\d{4,6})", mime)
        wav = wav_from_pcm(pcm, int(m.group(1)) if m else 24000)
    with CLOCK:
        if len(TTS_CACHE) >= 10:
            TTS_CACHE.pop(min(TTS_CACHE, key=lambda k: TTS_CACHE[k][0]))
        TTS_CACHE[key] = (time.time(), wav)
    return wav


# ---------- Alpaca: prezzo pre-market / after-hours (chiavi nelle variabili d'ambiente di Render) ----------
ALPACA_ID = os.environ.get("ALPACA_KEY_ID", "")
ALPACA_SECRET = os.environ.get("ALPACA_SECRET_KEY", "")
ALPACA_FEED = os.environ.get("ALPACA_FEED", "sip")          # "sip" = dati consolidati ritardati di 15 min (gratuiti); "iex" = solo borsa IEX
EXT_CACHE = {}


def et_offset_hours(dt_utc):
    """Fuso di New York (-5 inverno, -4 estate) senza dipendere da tzdata."""
    y = dt_utc.year
    d = datetime.date(y, 3, 8)
    while d.weekday() != 6: d += datetime.timedelta(days=1)          # seconda domenica di marzo
    start = datetime.datetime(y, 3, d.day, 7, tzinfo=datetime.timezone.utc)    # 2:00 EST = 7:00 UTC
    e = datetime.date(y, 11, 1)
    while e.weekday() != 6: e += datetime.timedelta(days=1)          # prima domenica di novembre
    end = datetime.datetime(y, 11, e.day, 6, tzinfo=datetime.timezone.utc)     # 2:00 EDT = 6:00 UTC
    return -4 if start <= dt_utc < end else -5


def parse_alpaca(snap):
    """Da uno snapshot Alpaca ricava prezzo fuori orario, chiusura di riferimento e fase."""
    lt = (snap or {}).get("latestTrade") or {}
    if not lt.get("p") or not lt.get("t"):
        raise ValueError("Alpaca non ha trovato scambi recenti per questo titolo.")
    t = datetime.datetime.fromisoformat(lt["t"].replace("Z", "+00:00")).astimezone(datetime.timezone.utc)
    et = t + datetime.timedelta(hours=et_offset_hours(t))
    mins = et.hour * 60 + et.minute
    phase = "pre-market" if mins < 570 else ("sessione regolare" if mins < 960 else "after-hours")
    db, pdb = snap.get("dailyBar") or {}, snap.get("prevDailyBar") or {}
    ref, ref_day = None, None
    if db.get("c") and db.get("t"):
        dbt = datetime.datetime.fromisoformat(db["t"].replace("Z", "+00:00")).astimezone(datetime.timezone.utc)
        dbd = (dbt + datetime.timedelta(hours=et_offset_hours(dbt))).date()
        if dbd < et.date() or (dbd == et.date() and phase == "after-hours"):
            ref, ref_day = db["c"], dbd.isoformat()       # ultima chiusura già avvenuta
    if ref is None and pdb.get("c"):
        ref = pdb["c"]
        pt = datetime.datetime.fromisoformat(pdb["t"].replace("Z", "+00:00")).astimezone(datetime.timezone.utc) if pdb.get("t") else None
        ref_day = (pt + datetime.timedelta(hours=et_offset_hours(pt))).date().isoformat() if pt else None
    if ref is None and db.get("c"):
        ref, ref_day = db["c"], et.date().isoformat()
    return {"ok": True, "price": float(lt["p"]), "t": int(t.timestamp()), "et": et.strftime("%H:%M"), "phase": phase,
            "age_min": int(max(0, time.time() - t.timestamp()) // 60),
            "ref": float(ref) if ref else None, "ref_day": ref_day, "feed": ALPACA_FEED}


def _iso(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(datetime.timezone.utc)


def parse_alpaca_sip(minute, daily, now):
    """Barre da 1 minuto e giornaliere SIP (ritardate di 15 minuti): ultimo prezzo, anche pre-market e after-hours."""
    mb = ((minute or {}).get("bars") or [])
    if not mb:
        raise ValueError("Alpaca non ha trovato scambi recenti per questo titolo.")
    b = mb[0]
    t = _iso(b["t"]) + datetime.timedelta(minutes=1)          # la barra è etichettata all'inizio del minuto
    et = t + datetime.timedelta(hours=et_offset_hours(t))
    mins = et.hour * 60 + et.minute
    phase = "pre-market" if mins < 570 else ("sessione regolare" if mins < 960 else "after-hours")
    ref, ref_day = None, None
    for d in ((daily or {}).get("bars") or []):                  # ordinate dalla più recente
        dt = _iso(d["t"]); dd = (dt + datetime.timedelta(hours=et_offset_hours(dt))).date()
        if dd < et.date() or (dd == et.date() and phase == "after-hours"):
            ref, ref_day = d["c"], dd.isoformat(); break
    return {"ok": True, "price": float(b["c"]), "t": int(t.timestamp()), "et": et.strftime("%H:%M"), "phase": phase,
            "age_min": int(max(0, now - t.timestamp()) // 60), "ref": float(ref) if ref else None, "ref_day": ref_day, "feed": "sip ritardato 15 min"}


def _alp_get(path, params):
    url = "https://data.alpaca.markets" + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": ALPACA_ID, "APCA-API-SECRET-KEY": ALPACA_SECRET, "accept": "application/json"})
    with urllib.request.urlopen(req, timeout=12) as r:
        return json.loads(r.read().decode("utf-8"))


def ext_quote(sym):
    sym = sym.strip().upper()
    _no_crypto(sym)
    if not re.match(r"^[A-Z.\-]{1,10}$", sym):
        raise ValueError("Simbolo non valido.")
    if DEMO:
        return {"ok": True, "price": 148.67, "t": int(time.time()), "et": "06:09", "phase": "pre-market", "ref": 155.38, "ref_day": "demo", "age_min": 16, "feed": "demo"}
    if not (ALPACA_ID and ALPACA_SECRET):
        raise ValueError("Alpaca non è configurato sul server.")
    now = time.time(); c = EXT_CACHE.get(sym)
    if c and now - c[0] < 20: return c[1]
    try:
        res = None
        if ALPACA_FEED != "iex":                                  # prima scelta: dati SIP ritardati di 15 minuti (coprono pre-market e after-hours)
            now_ts = time.time()
            end = datetime.datetime.fromtimestamp(now_ts - 16 * 60, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            st = datetime.datetime.fromtimestamp(now_ts - 5 * 86400, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            try:
                mn = _alp_get("/v2/stocks/%s/bars" % urllib.parse.quote(sym), {"timeframe": "1Min", "start": st, "end": end, "limit": 1, "sort": "desc", "feed": "sip", "adjustment": "raw"})
                dy = _alp_get("/v2/stocks/%s/bars" % urllib.parse.quote(sym), {"timeframe": "1Day", "start": st, "end": end, "limit": 5, "sort": "desc", "feed": "sip", "adjustment": "raw"})
                res = parse_alpaca_sip(mn, dy, now_ts)
            except urllib.error.HTTPError as e:
                if e.code not in (401, 403, 422): raise
        if res is None:                                           # ripiego: solo borsa IEX (gratuito, niente scambi prima delle 8:00 ET)
            snap = _alp_get("/v2/stocks/%s/snapshot" % urllib.parse.quote(sym), {"feed": "iex"})
            res = parse_alpaca(snap)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403): raise ValueError("Alpaca ha rifiutato le chiavi (controlla ID e secret su Render).")
        if e.code == 429: raise ValueError("Alpaca: troppe richieste, riprova tra poco.")
        raise ValueError("Alpaca ha risposto %s." % e.code)
    except ValueError:
        raise
    except Exception:
        raise ValueError("Alpaca non raggiungibile.")
    EXT_CACHE[sym] = (now, res)
    if len(EXT_CACHE) > 500: EXT_CACHE.clear()
    return res


# ---------- Rotazione tra settori (ETF, barre giornaliere Alpaca SIP ritardate) ----------
ROT_SYMS = ["SPY", "QQQ", "IWM", "XLK", "SMH", "XLF", "XLE", "XLV", "XLP", "XLU", "XLY", "XLI", "TLT"]
ROT_NAMES = {"SPY": "S&P 500", "QQQ": "Nasdaq 100", "IWM": "Piccole capitalizzazioni", "XLK": "Tecnologia", "SMH": "Semiconduttori", "XLF": "Finanza",
             "XLE": "Energia", "XLV": "Sanità", "XLP": "Beni di prima necessità", "XLU": "Utility", "XLY": "Consumi discrezionali", "XLI": "Industria", "TLT": "Titoli di Stato lunghi"}
ROT_CACHE = {}


def _ret(c, n):
    return round((c[-1] / c[-1 - n] - 1) * 100, 2) if len(c) > n and c[-1 - n] else None


def rotation_from_bars(bars):
    """bars: {simbolo: [{t, c}, ...]} in ordine di data crescente. Restituisce rendimenti e una lettura prudente."""
    rows = []
    for sym in ROT_SYMS:
        b = bars.get(sym) or []
        c = [x["c"] for x in b]
        if len(c) < 2: continue
        rows.append({"sym": sym, "name": ROT_NAMES[sym], "last": round(c[-1], 2), "day": b[-1]["t"][:10], "r1": _ret(c, 1), "r5": _ret(c, 5), "r20": _ret(c, 20)})
    by = {r["sym"]: r for r in rows}
    spy = by.get("SPY")
    for r in rows:
        for k in ("r5", "r20"):
            r["rel" + k[1:]] = None if (spy is None or r[k] is None or spy[k] is None) else round(r[k] - spy[k], 2)
    sectors = [by[x] for x in ("XLK", "XLF", "XLE", "XLV", "XLP", "XLU", "XLY", "XLI") if x in by]
    out = {"ok": True, "rows": rows, "read": None}
    if spy and sectors and by.get("XLK"):
        def avg(keys, f):
            v = [by[k][f] for k in keys if k in by and by[k][f] is not None]
            return sum(v) / len(v) if v else None
        notes = []
        for f, lab in (("r1", "ultima seduta"), ("r5", "ultime 5 sedute"), ("r20", "ultime 20 sedute")):
            th = 2.0 if f == "r20" else 0.8
            down = sum(1 for x in sectors if x[f] is not None and x[f] < 0)
            dfn = avg(("XLV", "XLP", "XLU"), f); tech = by["XLK"][f]; sp = spy[f]
            if tech is None or sp is None or dfn is None: continue
            if down >= len(sectors) - 1 and sp < -0.5:
                t = "calo generalizzato (%d settori su %d in negativo): più simile a una fuga dal rischio che a una rotazione" % (down, len(sectors))
            elif tech < sp - th and dfn > 0 and down <= len(sectors) // 2 + 1:
                t = "la tecnologia perde terreno e i difensivi salgono: indizio di rotazione fuori dalla tecnologia"
            elif tech > sp + th and dfn < 0:
                t = "la tecnologia guida e i difensivi cedono: indizio di rotazione verso la tecnologia"
            else:
                t = "nessuno schema netto di rotazione"
            notes.append({"label": lab, "text": t, "down": down, "n": len(sectors)})
        out["read"] = notes
    return out


def rotation():
    if DEMO:
        import random as _r
        _r.seed(7); bars = {}
        for i, sym in enumerate(ROT_SYMS):
            p = 100 + i * 10; arr = []
            for d in range(30):
                p *= 1 + _r.uniform(-0.01, 0.01) - (0.012 if (sym in ("XLK", "SMH", "QQQ") and d > 24) else 0)
                arr.append({"t": (datetime.date(2026, 11, 25) - datetime.timedelta(days=29 - d)).isoformat() + "T05:00:00Z", "c": p})
            bars[sym] = arr
        return rotation_from_bars(bars)
    if not (ALPACA_ID and ALPACA_SECRET):
        raise ValueError("Alpaca non è configurato sul server.")
    now = time.time(); c = ROT_CACHE.get("r")
    if c and now - c[0] < 600: return c[1]
    end = datetime.datetime.fromtimestamp(now - 16 * 60, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    st = datetime.datetime.fromtimestamp(now - 50 * 86400, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    bars, token = {}, None
    try:
        for _ in range(6):
            p = {"symbols": ",".join(ROT_SYMS), "timeframe": "1Day", "start": st, "end": end, "limit": 10000, "feed": "sip", "adjustment": "all"}
            if token: p["page_token"] = token
            j = _alp_get("/v2/stocks/bars", p)
            for k, v in (j.get("bars") or {}).items(): bars.setdefault(k, []).extend(v)
            token = j.get("next_page_token")
            if not token: break
    except urllib.error.HTTPError as e:
        if e.code in (401, 403): raise ValueError("Alpaca ha rifiutato le chiavi o il piano non include questi dati.")
        if e.code == 429: raise ValueError("Alpaca: troppe richieste, riprova tra poco.")
        raise ValueError("Alpaca ha risposto %s." % e.code)
    except Exception:
        raise ValueError("Alpaca non raggiungibile.")
    res = rotation_from_bars(bars)
    if not res["rows"]: raise ValueError("Alpaca non ha restituito dati per i settori.")
    ROT_CACHE["r"] = (now, res)
    return res


def hist_close(sym, day):
    """Chiusura Alpaca (corretta per gli split) della prima seduta a partire da `day` (AAAA-MM-GG)."""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day or ""):
        raise ValueError("Data non valida: usa il formato AAAA-MM-GG.")
    d0 = datetime.date.fromisoformat(day)
    if d0 > datetime.date.today() or d0 < datetime.date(2016, 1, 1):
        raise ValueError("La data di acquisto deve essere tra il 2016 e oggi.")
    if DEMO:
        return round(f_demo_spot(sym) * 0.9, 2)
    if not (ALPACA_ID and ALPACA_SECRET):
        raise ValueError("Per usare la data di acquisto servono le chiavi Alpaca: inserisci invece il prezzo di carico.")
    st = datetime.datetime(d0.year, d0.month, d0.day, tzinfo=datetime.timezone.utc)
    end = min(st + datetime.timedelta(days=7), datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=16))
    p = {"timeframe": "1Day", "start": st.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
         "limit": 1, "adjustment": "split", "feed": "sip"}
    try:
        try:
            j = _alp_get("/v2/stocks/%s/bars" % urllib.parse.quote(sym), p)
        except urllib.error.HTTPError as e:
            if e.code not in (403, 422):
                raise
            p["feed"] = "iex"
            j = _alp_get("/v2/stocks/%s/bars" % urllib.parse.quote(sym), p)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ValueError("Alpaca ha rifiutato le chiavi o il piano non include lo storico.")
        if e.code == 429:
            raise ValueError("Alpaca: troppe richieste, riprova tra poco.")
        raise ValueError("Alpaca ha risposto %s." % e.code)
    except Exception:
        raise ValueError("Alpaca non raggiungibile.")
    bars = j.get("bars") or []
    if not bars:
        raise ValueError("Alpaca non ha una chiusura per %s intorno al %s: inserisci il prezzo di carico." % (sym, day))
    return float(bars[0]["c"])


def f_demo_spot(sym):
    return demo_doc(sym)["data"]["current_price"]


def stress_query(qs):
    """Parametri della query -> simulazione di crollo e ribilanciamento. Con `symbol` il server scarica da solo prezzo
    (Alpaca, altrimenti CBOE) e volatilità (CBOE); senza, servono spot e iv. Calcolo educativo: nessun ordine."""
    q = urllib.parse.parse_qs(qs)

    def num(k, d=None):
        if k not in q or q[k][0] == "":
            if d is None:
                raise ValueError("Manca il parametro %s." % k)
            return d
        try:
            return float(q[k][0])
        except ValueError:
            raise ValueError("Parametro non valido: %s." % k)

    def opt_num(k):
        return (num(k, 0.0) or None) if k in q and q[k][0] != "" else None
    sym = (q.get("symbol") or [""])[0].strip().upper()
    ctx = {}
    spot, iv, dte = opt_num("spot"), opt_num("iv"), opt_num("dte")
    if sym:
        if not SYMBOL.match(sym):
            raise ValueError("Simbolo non valido.")
        ctx["symbol"] = sym
        if spot is None or iv is None:
            an = analyse_symbol(sym)
            ex = next((e for e in an["expiries"] if e["atm_iv"] and e["dte"] >= 20), None) or next((e for e in an["expiries"] if e["atm_iv"]), None)
            if spot is None:
                spot, ctx["spot_source"] = an["spot"], "prezzo CBOE ritardato (seduta del %s)" % an.get("trade_date")
                try:
                    x = ext_quote(sym)
                    if x.get("ok") and x.get("age_min", 9999) <= 120:
                        spot, ctx["spot_source"] = x["price"], "Alpaca, ultimo scambio in %s (ritardo ~%d min)" % (x["phase"], x["age_min"])
                except ValueError:
                    pass
            if iv is None:
                if not ex:
                    raise ValueError("Volatilità implicita non disponibile per %s: inseriscila a mano nelle impostazioni avanzate." % sym)
                iv = ex["atm_iv"] / 100.0
                ctx["iv_source"] = "IV al denaro CBOE della scadenza %s" % ex["exp"]
                if dte is None:
                    dte = max(7, ex["dte"])
    else:
        spot, iv = num("spot"), num("iv")
    cost, cost_src = opt_num("cost"), "inserito da te"
    if cost is None and q.get("date") and q["date"][0]:
        if not sym:
            raise ValueError("La data di acquisto richiede il titolo.")
        cost, cost_src = hist_close(sym, q["date"][0]), "chiusura Alpaca del %s" % q["date"][0]
    shares, usd = opt_num("shares"), opt_num("usd")
    if shares is None:
        if usd is None:
            raise ValueError("Inserisci le azioni possedute oppure i dollari investiti.")
        shares = usd / (cost or spot)
    res = opt.simulate_crash_rebalance(
        spot=spot, shares=shares, iv=iv, shock=num("shock"), iv_jump=num("iv_jump", 0.15), hedge=(q.get("hedge") or ["bps"])[0],
        reinvest=num("reinvest", 0.5), dte=dte if dte else 45, crash_days=num("crash_days", 5), long_pct=opt_num("long_pct"),
        short_pct=opt_num("short_pct"), contracts=opt_num("contracts"), slip=num("slip", 0.03), skew=num("skew", 0.0),
        hedge_ratio=num("hedge_ratio", 0.5), cost_basis=cost, leverage=num("leverage", 1.0))
    if cost:
        ctx["cost_source"] = cost_src
    res["context"] = ctx
    return res


# ---------- Flussi (Wyckoff/VSA): barre giornaliere Alpaca SIP, volume consolidato ----------
WY_CACHE = {}


def _demo_wy_bars(sym):
    import random as _r
    _r.seed(sum(ord(ch) for ch in sym)); bars, p = [], 100.0
    for i in range(160):
        o = p; ch = _r.uniform(-0.012, 0.012) + (-0.004 if i < 100 else 0.006); c = o * (1 + ch)
        h, l = max(o, c) * (1 + _r.uniform(0, 0.006)), min(o, c) * (1 - _r.uniform(0, 0.006)); v = _r.randint(800_000, 1_400_000)
        if i == 100: l, c, v = l * 0.97, o * 1.004, 3_200_000            # finto minimo con volume alto (spring)
        bars.append({"t": (datetime.date(2026, 6, 1) + datetime.timedelta(days=i)).isoformat() + "T05:00:00Z", "o": o, "h": h, "l": l, "c": c, "v": v}); p = c
    return bars


def wyckoff_query(sym):
    sym = sym.strip().upper()
    _no_crypto(sym)
    if not re.match(r"^[A-Z.\-]{1,10}$", sym):
        raise ValueError("Simbolo non valido: per ora funzionano i titoli e gli ETF, non gli indici.")
    if DEMO:
        return opt.wyckoff(_demo_wy_bars(sym), _demo_wy_bars("SPY"), sym)
    if not (ALPACA_ID and ALPACA_SECRET):
        raise ValueError("Alpaca non è configurato sul server.")
    now = time.time(); c = WY_CACHE.get(sym)
    if c and now - c[0] < 600: return c[1]
    end = datetime.datetime.fromtimestamp(now - 16 * 60, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    st = datetime.datetime.fromtimestamp(now - 330 * 86400, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    syms = [sym] if sym == "SPY" else [sym, "SPY"]
    bars, token = {}, None
    try:
        for _ in range(6):
            p = {"symbols": ",".join(syms), "timeframe": "1Day", "start": st, "end": end, "limit": 10000, "feed": "sip", "adjustment": "split", "sort": "asc"}
            if token: p["page_token"] = token
            j = _alp_get("/v2/stocks/bars", p)
            for k, v in (j.get("bars") or {}).items(): bars.setdefault(k, []).extend(v)
            token = j.get("next_page_token")
            if not token: break
    except urllib.error.HTTPError as e:
        if e.code in (401, 403): raise ValueError("Alpaca ha rifiutato le chiavi o il piano non include questi dati.")
        if e.code == 429: raise ValueError("Alpaca: troppe richieste, riprova tra poco.")
        raise ValueError("Alpaca ha risposto %s." % e.code)
    except Exception:
        raise ValueError("Alpaca non raggiungibile.")
    mine = bars.get(sym) or []
    if not mine: raise ValueError("Alpaca non ha dati giornalieri per %s." % sym)
    # esclude la barra di oggi se la seduta americana non è ancora chiusa (sarebbe parziale)
    last = datetime.datetime.fromisoformat(mine[-1]["t"].replace("Z", "+00:00")).astimezone(datetime.timezone.utc)
    nowu = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    et_now = nowu + datetime.timedelta(hours=et_offset_hours(nowu))
    if (last + datetime.timedelta(hours=et_offset_hours(last))).date() == et_now.date() and et_now.hour * 60 + et_now.minute < 16 * 60 + 20:
        mine = mine[:-1]; bars[sym] = mine
        if bars.get("SPY") and sym != "SPY": bars["SPY"] = bars["SPY"][:-1]
    res = opt.wyckoff(mine, bars.get("SPY") if sym != "SPY" else None, sym)
    WY_CACHE[sym] = (now, res)
    if len(WY_CACHE) > 200: WY_CACHE.clear()
    return res


# ---------- Contesto di volatilità: volatilità realizzata e frequenza reale dei movimenti oltre ±σ ----------
VC_CACHE = {}


def volctx_query(sym, iv=None):
    sym = sym.strip().upper()
    if not re.match(r"^[A-Z.\-]{1,10}$", sym):
        raise ValueError("Simbolo non valido: per ora funzionano i titoli e gli ETF, non gli indici.")
    if iv is not None and not (3 <= iv <= 400):
        iv = None
    cs_ = crypto_sym(sym)
    if cs_:                                                     # cripto: barre giornaliere da Deribit, 365 giorni l'anno
        now = time.time(); c = VC_CACHE.get(cs_)
        if c and now - c[0] < 600:
            return opt.realized_context(c[1], iv, ppy=365)
        bars = _demo_wy_bars(cs_) if DEMO else crypto_bars(cs_)
        if not bars:
            raise ValueError("Deribit non ha dati giornalieri per %s." % cs_)
        VC_CACHE[cs_] = (now, bars)
        return opt.realized_context(bars, iv, ppy=365)
    if DEMO:
        return opt.realized_context(_demo_wy_bars(sym), iv)
    if not (ALPACA_ID and ALPACA_SECRET):
        raise ValueError("Alpaca non è configurato sul server.")
    now = time.time(); c = VC_CACHE.get(sym)
    if c and now - c[0] < 600:
        return opt.realized_context(c[1], iv)
    end = datetime.datetime.fromtimestamp(now - 16 * 60, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    st = datetime.datetime.fromtimestamp(now - 400 * 86400, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    bars, token = [], None
    try:
        for _ in range(4):
            p = {"symbols": sym, "timeframe": "1Day", "start": st, "end": end, "limit": 10000, "feed": "sip", "adjustment": "split", "sort": "asc"}
            if token: p["page_token"] = token
            j = _alp_get("/v2/stocks/bars", p)
            bars.extend((j.get("bars") or {}).get(sym) or [])
            token = j.get("next_page_token")
            if not token: break
    except urllib.error.HTTPError as e:
        if e.code in (401, 403): raise ValueError("Alpaca ha rifiutato le chiavi o il piano non include questi dati.")
        if e.code == 429: raise ValueError("Alpaca: troppe richieste, riprova tra poco.")
        raise ValueError("Alpaca ha risposto %s." % e.code)
    except Exception:
        raise ValueError("Alpaca non raggiungibile.")
    if not bars: raise ValueError("Alpaca non ha dati giornalieri per %s." % sym)
    last = datetime.datetime.fromisoformat(bars[-1]["t"].replace("Z", "+00:00")).astimezone(datetime.timezone.utc)
    nowu = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    et_now = nowu + datetime.timedelta(hours=et_offset_hours(nowu))
    if (last + datetime.timedelta(hours=et_offset_hours(last))).date() == et_now.date() and et_now.hour * 60 + et_now.minute < 16 * 60 + 20:
        bars = bars[:-1]                                   # barra di oggi parziale: esclusa
    VC_CACHE[sym] = (now, bars)
    if len(VC_CACHE) > 200: VC_CACHE.clear()
    return opt.realized_context(bars, iv)


# ---------- Giornata (intraday): barre da 5 minuti Alpaca SIP ritardate di 15 minuti ----------
ID_CACHE = {}


def _demo_id_bars(sym):
    import random as _r
    _r.seed(sum(ord(ch) for ch in sym) + 5); bars = []
    d = datetime.date(2026, 11, 27); days = []
    while len(days) < 12:
        if d.weekday() < 5: days.append(d)
        d -= datetime.timedelta(days=1)
    p = 100.0
    for day in sorted(days):
        for i in range(78):
            t = datetime.datetime(day.year, day.month, day.day, 14, 30, tzinfo=datetime.timezone.utc) + datetime.timedelta(minutes=5 * i)
            o = p; c = o + _r.uniform(-0.25, 0.25) + (0.05 if day == max(days) and i < 40 else 0)
            v = int(_r.randint(60_000, 140_000) * (1.8 if i < 6 or i > 70 else 1.0) * (4 if (day == max(days) and i == 25) else 1))
            bars.append({"t": t.isoformat().replace("+00:00", "Z"), "o": o, "h": max(o, c) + 0.08, "l": min(o, c) - 0.08, "c": c, "v": v}); p = c
    return bars


def intraday_query(sym, sd=None):
    sym = sym.strip().upper()
    _no_crypto(sym)
    if not re.match(r"^[A-Z.\-]{1,10}$", sym):
        raise ValueError("Simbolo non valido: per ora funzionano i titoli e gli ETF, non gli indici.")
    if DEMO:
        return opt.intraday_read(_demo_id_bars(sym), sd, sym)
    if not (ALPACA_ID and ALPACA_SECRET):
        raise ValueError("Alpaca non è configurato sul server.")
    now = time.time(); key = (sym, round(sd or 0, 2)); c = ID_CACHE.get(key)
    if c and now - c[0] < 120: return c[1]
    end = datetime.datetime.fromtimestamp(now - 16 * 60, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    st = datetime.datetime.fromtimestamp(now - 34 * 86400, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    bars, token = [], None
    try:
        for _ in range(8):
            p = {"timeframe": "5Min", "start": st, "end": end, "limit": 10000, "feed": "sip", "adjustment": "split", "sort": "asc"}
            if token: p["page_token"] = token
            j = _alp_get("/v2/stocks/%s/bars" % urllib.parse.quote(sym), p)
            bars += j.get("bars") or []
            token = j.get("next_page_token")
            if not token: break
    except urllib.error.HTTPError as e:
        if e.code in (401, 403): raise ValueError("Alpaca ha rifiutato le chiavi o il piano non include questi dati.")
        if e.code == 429: raise ValueError("Alpaca: troppe richieste, riprova tra poco.")
        raise ValueError("Alpaca ha risposto %s." % e.code)
    except Exception:
        raise ValueError("Alpaca non raggiungibile.")
    if not bars: raise ValueError("Alpaca non ha barre da 5 minuti per %s." % sym)
    res = opt.intraday_read(bars, sd, sym)
    ID_CACHE[key] = (now, res)
    if len(ID_CACHE) > 200: ID_CACHE.clear()
    return res


def too_many(ip):
    now = time.time()
    with HLOCK:
        h = [t for t in HITS.get(ip, []) if now - t < 60]; h.append(now); HITS[ip] = h
        if len(HITS) > 5000: HITS.clear()
        return len(h) > 90


class H(BaseHTTPRequestHandler):
    server_version = "OptionsLens"

    def log_message(self, fmt, *a): pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(data)

    def ip(self):
        return (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()

    def do_POST(self):
        """Modalità telefono: la pagina scarica la catena dalla CBOE col tuo telefono e la manda qui per l'analisi."""
        path, _, qs = self.path.partition("?")
        if path == "/api/explain":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            if too_many(self.ip()):
                return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if n > 8000:
                    raise ValueError("Richiesta troppo grande.")
                return self.send(200, json.dumps(dict(explain(json.loads(self.rfile.read(n).decode("utf-8"))), ok=True)))
            except ValueError as e:
                return self.send(200, json.dumps({"ok": False, "error": str(e)}))
            except Exception as e:
                return self.send(200, json.dumps({"ok": False, "error": "Errore interno: %s" % type(e).__name__}))
        if path == "/api/extra":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if n > 8000:
                    raise ValueError("Richiesta troppo grande.")
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                return self.send(200, json.dumps({"ok": True, "text": opt.extra_text(opt.clean_extra(body.get("facts") if isinstance(body, dict) else None))}))
            except Exception as e:
                return self.send(200, json.dumps({"ok": False, "error": str(e) if isinstance(e, ValueError) else "Errore interno"}))
        if path == "/api/speak":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            if too_many(self.ip()):
                return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if n > 6000:
                    raise ValueError("Richiesta troppo grande.")
                return self.send(200, speak(json.loads(self.rfile.read(n).decode("utf-8"))), "audio/wav")
            except ValueError as e:
                return self.send(200, json.dumps({"ok": False, "error": str(e)}))
            except Exception as e:
                return self.send(200, json.dumps({"ok": False, "error": "Errore interno: %s" % type(e).__name__}))
        if path != "/api/analyse":
            return self.send(404, json.dumps({"error": "non trovato"}))
        if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
            return self.send(401, json.dumps({"error": "Password errata."}))
        if too_many(self.ip()):
            return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > 30_000_000:
                raise ValueError("Catena troppo grande per questo server (oltre 30 MB).")
            m = re.search(r"(?:^|&)symbol=([^&]*)", qs)
            doc = json.loads(self.rfile.read(n).decode("utf-8"))
            self.send(200, json.dumps(analyse_doc(urllib.parse.unquote(m.group(1)) if m else "", doc)))
        except ValueError as e:
            self.send(400, json.dumps({"error": str(e)}))
        except Exception as e:
            self.send(500, json.dumps({"error": "Errore interno: %s" % type(e).__name__}))

    def do_GET(self):
        path, _, qs = self.path.partition("?")
        if path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        static = {"/manifest.webmanifest": ("application/manifest+json", "manifest.webmanifest"), "/sw.js": ("text/javascript", "sw.js"),
                  "/icon-192.png": ("image/png", "icon-192.png"), "/icon-512.png": ("image/png", "icon-512.png")}
        if path in static:
            with open(os.path.join(HERE, static[path][1]), "rb") as f:
                return self.send(200, f.read(), static[path][0])
        if path == "/health":
            return self.send(200, "ok", "text/plain")
        if path == "/api/meta":
            return self.send(200, json.dumps({"needs_password": bool(PASSWORD), "list": DEFAULT_LIST, "demo": DEMO, "ext": bool(DEMO or (ALPACA_ID and ALPACA_SECRET)), "ai": bool(GEMINI_KEY)}))
        if path == "/api/chain":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            if too_many(self.ip()):
                return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
            m = re.search(r"(?:^|&)symbol=([^&]*)", qs)
            try:
                return self.send(200, json.dumps(analyse_symbol(urllib.parse.unquote(m.group(1)) if m else "")))
            except ValueError as e:
                return self.send(400, json.dumps({"error": str(e)}))
            except Exception as e:
                return self.send(500, json.dumps({"error": "Errore interno: %s" % type(e).__name__}))
        if path == "/api/ext":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            if too_many(self.ip()):
                return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
            m = re.search(r"(?:^|&)symbol=([^&]*)", qs)
            try:
                return self.send(200, json.dumps(ext_quote(urllib.parse.unquote(m.group(1)) if m else "")))
            except ValueError as e:
                return self.send(200, json.dumps({"ok": False, "error": str(e)}))
            except Exception as e:
                return self.send(200, json.dumps({"ok": False, "error": "Errore interno: %s" % type(e).__name__}))
        if path == "/api/rotation":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            if too_many(self.ip()):
                return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
            try:
                return self.send(200, json.dumps(rotation()))
            except ValueError as e:
                return self.send(200, json.dumps({"ok": False, "error": str(e)}))
            except Exception as e:
                return self.send(200, json.dumps({"ok": False, "error": "Errore interno: %s" % type(e).__name__}))
        if path == "/api/wyckoff":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            if too_many(self.ip()):
                return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
            m = re.search(r"(?:^|&)symbol=([^&]*)", qs)
            try:
                return self.send(200, json.dumps(dict(wyckoff_query(urllib.parse.unquote(m.group(1)) if m else ""), ok=True)))
            except ValueError as e:
                return self.send(200, json.dumps({"ok": False, "error": str(e)}))
            except Exception as e:
                return self.send(200, json.dumps({"ok": False, "error": "Errore interno: %s" % type(e).__name__}))
        if path == "/api/volctx":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            if too_many(self.ip()):
                return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
            m = re.search(r"(?:^|&)symbol=([^&]*)", qs); m2 = re.search(r"(?:^|&)iv=([0-9.]+)", qs)
            try:
                iv = float(m2.group(1)) if m2 else None
                return self.send(200, json.dumps(dict(volctx_query(urllib.parse.unquote(m.group(1)) if m else "", iv), ok=True)))
            except ValueError as e:
                return self.send(200, json.dumps({"ok": False, "error": str(e)}))
            except Exception as e:
                return self.send(200, json.dumps({"ok": False, "error": "Errore interno: %s" % type(e).__name__}))
        if path == "/api/intraday":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            if too_many(self.ip()):
                return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
            m = re.search(r"(?:^|&)symbol=([^&]*)", qs); m2 = re.search(r"(?:^|&)sd=([0-9.]+)", qs)
            try:
                sd = float(m2.group(1)) if m2 else None
                return self.send(200, json.dumps(dict(intraday_query(urllib.parse.unquote(m.group(1)) if m else "", sd), ok=True)))
            except ValueError as e:
                return self.send(200, json.dumps({"ok": False, "error": str(e)}))
            except Exception as e:
                return self.send(200, json.dumps({"ok": False, "error": "Errore interno: %s" % type(e).__name__}))
        if path == "/api/stress":
            if PASSWORD and self.headers.get("X-Pass", "") != PASSWORD:
                return self.send(401, json.dumps({"error": "Password errata."}))
            if too_many(self.ip()):
                return self.send(429, json.dumps({"error": "Troppe richieste: aspetta un minuto."}))
            try:
                return self.send(200, json.dumps(stress_query(qs)))
            except ValueError as e:
                return self.send(400, json.dumps({"error": str(e)}))
            except Exception as e:
                return self.send(500, json.dumps({"error": "Errore interno: %s" % type(e).__name__}))
        self.send(404, json.dumps({"error": "non trovato"}))


if __name__ == "__main__":
    import sys
    if "--aitest" in sys.argv:
        aitest(); sys.exit(0)
    port = int(os.environ.get("PORT", "8000"))
    print("OptionsLens in ascolto sulla porta", port, flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
