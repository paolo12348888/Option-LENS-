# OptionsLens

Analisi delle opzioni USA da dati **CBOE ritardati** (cdn.cboe.com), con prezzi fuori orario e storico da **Alpaca**. Solo libreria standard Python, nessuna dipendenza.
Strumento educativo, non consulenza finanziaria.

## Schede
- **Giornata (intraday)**: nella modalità Intraday, VWAP, opening range, volume profile (POC/value area), RVOL, tipo di giornata e confronto con i livelli delle opzioni, da barre Alpaca a 5 minuti (ritardo ~15 min). È contesto, non segnale. Test: `python3 test_id.py`.
- **Contesto di volatilità** (in Analisi, sotto le deviazioni standard): IV al denaro, skew a 25 delta, ali a 10 delta, struttura a termine, volatilità realizzata (Alpaca, barre giornaliere), premio IV − realizzata e frequenza reale delle chiusure oltre ±1σ/±2σ. I percentili di IV e skew si costruiscono dagli snapshot salvati nel browser (servono 10 giorni). È contesto statistico, non un segnale. Test: `python3 test_vc.py`.
- **Normalità dei rendimenti (χ²)** (in Analisi, sotto il contesto di volatilità): istogramma degli ultimi 250 rendimenti giornalieri contro la campana normale, asimmetria, curtosi, giorni oltre ±2σ/±3σ, χ² di forma (gdl k−3) e di calibrazione della IV (gdl k−1) con p-value, avvisi sulle code/asimmetria/IV. Il χ² da solo vede poco le code moderate, per questo gli avvisi incrociano più misure. Contesto statistico, non un segnale. Test: `python3 test_nr.py`.
- **Cripto (BTC, ETH)**: se scrivi BTC, ETH, bitcoin o ethereum l'app usa automaticamente Deribit (API pubblica, nessuna chiave); tutti gli altri simboli restano sulla CBOE. Funzionano muri, GEX, max pain, zero gamma, skew, fasce ±σ (365 giorni l'anno), contesto di volatilità e normalità dei rendimenti (barre giornaliere del perpetual). Non ci sono Pre-apertura, Giornata e Flussi: il mercato è aperto 24 ore su 24. Un contratto vale 1 moneta, delta e gamma sono ricalcolati con Black-Scholes, l'open interest di Deribit arriva con circa 8 ore di ritardo. Test: `python3 test_crypto.py`.
- **Analisi**: lettura put/call, livelli per scadenza (put wall, call wall, max pain, zero gamma, ±1σ/±2σ), modalità *Intraday* (strike vicini, riga "Insieme" sulle scadenze entro 7 giorni) o *Catena completa*, variazione dell'open interest rispetto alla seduta precedente, attività insolita, tabella strike.
- **Pre-apertura** (dentro l'Analisi): prezzo pre-market/after-hours da Alpaca (SIP ritardato di 15 minuti), gap in % e in σ rispetto ai livelli; i dati più vecchi di 2 ore vengono scartati. I prezzi del broker inseriti a mano hanno la precedenza.
- **Scanner**: lista di titoli con lettura e filtri.
- **Rotazione**: ETF di settore a 1, 5 e 20 sedute rispetto a SPY, con lettura prudente (rotazione o fuga dal rischio).
- **Flussi**: lettura in stile Wyckoff/VSA su barre giornaliere Alpaca (volume consolidato): climax, assorbimento, spring/upthrust, segni di forza e debolezza, flusso A/D, forza relativa su SPY, fase e confidenza. Compare anche come riquadro nell'Analisi. È una stima dal comportamento di prezzo e volume, non vede i fondi.
- **Ascolta o fatti spiegare** (nell'Analisi, sotto la Lettura): per la scadenza scelta, **Leggimi** legge ad alta voce un riassunto costruito dall'app con i suoi numeri (prezzo, movimento atteso, prima e seconda deviazione standard, put wall, call wall, max pain, zero gamma, gamma netta, lettura dei flussi); funziona anche offline e non usa nessuna intelligenza artificiale. **Spiegami** (solo se c'è `GEMINI_API_KEY`) manda a Gemini gli stessi numeri e mostra un'ipotesi scritta (inclinazione rialzista, ribassista o neutra con fiducia, zona obiettivo, livello che la invalida, segnali del tipo se il prezzo fa X lo scenario cambia), che poi legge a voce. La **voce** può essere quella di Gemini (più naturale, serve internet; menu "Voce" nella scheda) o quella del telefono (gratis, anche offline): se la voce di Gemini non è disponibile o ha raggiunto il limite, l'app ripiega da sola su quella del telefono e te lo dice. Gemini riceve solo valori numerici controllati dal server, mai testo libero, e deve basarsi solo su quelli: non vede notizie né utili. È un'ipotesi, non una certezza: può sbagliare e la decisione resta tua.
- **Stress**: simula un crollo e il ribilanciamento con coperture (bear put spread, put ratio backspread, delta hedge), con leva e prezzo di carico. Prezzi teorici Black-Scholes, nessun ordine reale.

## Render
Web Service, Build Command `echo ok`, Start Command `python server.py`. Variabili d'ambiente:
- `ALPACA_KEY_ID`, `ALPACA_SECRET_KEY` (facoltative: senza, pre-apertura, rotazione e data di acquisto dello Stress non sono disponibili). Non scriverle mai nei file.
- `GEMINI_API_KEY` (facoltativa: attiva il pulsante Spiegami; chiave gratuita da Google AI Studio, con limiti di richieste decisi da Google). `GEMINI_MODEL` (facoltativa: di norma l'app usa l'alias `gemini-flash-latest`; se un giorno non esistesse più, sceglie da sola il Flash stabile più recente).
- `GEMINI_VOICE` (facoltativa, predefinita `Kore`: nome di una voce di Gemini) e `GEMINI_TTS_MODEL` (facoltativa: di norma l'app sceglie da sola il modello vocale più recente disponibile per la chiave). Il piano gratuito della voce ha limiti bassi: lo stesso testo non viene richiesto due volte.
- `APP_PASSWORD` (facoltativa), `ALPACA_FEED` (predefinito `sip`; `iex` = solo borsa IEX).

## Se Gemini non risponde
`python server.py --aitest` (con le variabili d'ambiente caricate) mostra se il telefono raggiunge Google, con tempi e famiglia di indirizzi (IPv4/IPv6), senza stampare la chiave. Il commento viene chiesto in gara a due modelli (prima il Flash-Lite, più veloce; se non risponde entro 8 secondi parte anche il Flash) e vince la prima risposta, perché a volte i modelli più grandi impiegano 20 secondi anche per una frase. L'app prova prima gli indirizzi IPv4 di Google, perché su molte reti mobili l'IPv6 non risponde.

## Prova offline e test
`DEMO_DATA=1 python server.py`
`python test_opt.py && python test_server.py && python test_ext.py && python test_wy.py && python test_ai.py`

## Limiti
Il CBOE non dà il mercato notturno e non dice chi compra o vende: la "lettura" è un indizio sui volumi, non sulle intenzioni dei grandi operatori. L'open interest si aggiorna una volta al giorno.

### Disamina completa (volatilità, χ², Wyckoff)
Leggimi e Spiegami usano, oltre ai livelli delle opzioni, anche il contesto di volatilità (IV contro realizzata, skew, percentili), la normalità dei rendimenti (χ², code, asimmetria, calibrazione della IV) e il flusso di Wyckoff.
Pesi: livelli delle opzioni, poi volatilità/χ² (dicono quanto fidarsi di bande σ e muri), per ultimo Wyckoff (la lettura più soggettiva). Se si contraddicono, Gemini lo dice e abbassa la fiducia.
Questi dati compaiono solo dopo che le relative schede si sono caricate. Per le crypto Wyckoff non c'è. Endpoint: `POST /api/extra`.
