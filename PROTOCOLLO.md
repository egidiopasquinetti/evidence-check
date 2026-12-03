# Protocollo della verifica

Le regole che valgono per lo script, per gli agenti e per chi ricontrolla. Il metodo è uno: prima lo script, poi gli agenti solo sul residuo; un modello forte sui registri, uno economico per spezzare il testo in affermazioni.

## 1. Cosa si verifica

Ogni affermazione di fatto scritta nei file di un progetto: numeri, date, nomi, importi, stati («fatto», «in corso»), attribuzioni («l'ha detto il titolare»), citazioni di norme e contratti, affermazioni in negativo («non c'è», «manca»). Le etichette ALTA, MEDIA, STIMA, DA VERIFICARE non sono affermazioni a sé: restano attaccate a quella che qualificano. Il tema di una riga di tabella (la prima colonna) è contesto, non affermazione: `unita` lo mette nel campo `contesto` e l'estrattore lo scrive fra [] in testa alle affermazioni della riga.

## 2. Le nove classi

| Classe | Quando | Serve |
|---|---|---|
| CORRETTO | la fonte primaria dice la stessa cosa | fonte e citazione |
| ERRATO | la fonte primaria dice altro | fonte, citazione e cosa è giusto nella nota |
| CALCOLO CORRETTO | il numero viene da un conto rifatto e torna | ingressi con fonte, conto con `verifica.py calcola`, risultato |
| CALCOLO ERRATO | il conto rifatto non torna | come sopra, con il valore giusto |
| SUPERATO | era vero quando è stato scritto, un fatto successivo l'ha cambiato | fonte del fatto nuovo con data |
| DATATO | dato che invecchia (prezzi, quote) letto a una data: va detto con la data | fonte con data |
| DETTO DAL TITOLARE | la fonte è una frase della persona per cui si verifica | chat o mail con data e la frase fra «» |
| NON VERIFICABILE | la fonte non è raggiungibile o non esiste | tentativi: strumento, ricerca, cartella, periodo |
| VALUTAZIONE | giudizio, proposta, stima dichiarata come tale | niente fonte; nota se la stima ha basi |

Tasso d'errore = (ERRATO + CALCOLO ERRATO) / (CORRETTO + DETTO DAL TITOLARE + CALCOLO CORRETTO + CALCOLO ERRATO + SUPERATO + ERRATO).

## 3. Fonti

- Fonti primarie: il documento originale (contratto, mail, fattura, pagina web letta con la data, parole del titolare). Un altro file del progetto, un report o un riepilogo non è fonte primaria della stessa affermazione; lo è solo per dire «il report scrive…».
- Prima si lavora sul **corpus**: la cartella `corpus/` del lotto, costruita all'inizio con `verifica.py corpus`, con INDICE.tsv e impronte. Gli agenti leggono solo il corpus. Una pagina web che serve si salva nel corpus con `verifica.py scarica URL`, che scrive URL, data e ora italiana.
- Fuori dal corpus, la fonte si scrive con un prefisso: `gmail:` (thread, data e ora italiana, mittente), `drive:` (nome e id), `calendar:`, `chat:` (titolo e data), `titolare:` (sue parole, canale e data), `web:` (URL e data di lettura), `calcolo:`.
- Gli orari si scrivono in ora italiana (Gmail e Calendar li danno in UTC). Gli articoli si citano dal testo che si ha davanti. Di una bozza di posta si conosce solo l'ultima modifica.

## 4. Il registro

Un file JSONL per lotto, una riga per affermazione, scritta subito con `verifica.py aggiungi` (che controlla la riga e rifiuta quella fuori regola). Una riga già scritta si cambia solo con `verifica.py correggi`, che la ricontrolla e tiene la versione di prima nello storico. Campi:

| Campo | Contenuto |
|---|---|
| id | `<lotto>-<numero>`, lo stesso dell'elenco |
| lotto, file, sezione, riga | da dove viene l'affermazione |
| affermazione | il testo, fedele al file |
| classe | una delle nove |
| fonte | descrizione leggibile: file e righe, oppure prefisso e riferimento |
| fonte_file | percorso nel corpus (come in INDICE.tsv), vuoto se la fonte è fuori dal corpus |
| citazione | il pezzo esatto della fonte, copiato; più pezzi separati da « ⏎ » |
| tentativi | cosa si è provato, obbligatorio per NON VERIFICABILE e per le affermazioni in negativo |
| nota | cosa è giusto, se è ERRATO; dubbi; letture ambigue |
| metodo | `agente`, `script` o `coordinatore` |
| classe_agente | la classe data dall'agente, che il coordinatore non tocca |
| nota_coordinatore | solo il coordinatore |

## 5. Il giro di un lotto

1. **Unità** (script): `verifica.py unita` spezza le righe del lotto in celle e voci, con i dati e gli avvisi delle quattro regole. IBAN, numeri lunghi e telefoni diventano segnaposto prima di arrivare agli agenti.
2. **Elenco** (agente estrattore, Haiku, sforzo basso): le affermazioni atomiche, poi `verifica.py elenco` controlla che ogni unità abbia almeno un'affermazione e che nessun dato si perda. Se il controllo non passa, l'estrattore rifà l'elenco una volta.
3. **Indizi** (script): `verifica.py controlla` cerca nel corpus i dati di ogni affermazione e scrive per l'agente dove stanno («TROVATO» con file e righe, «PARZIALE», «SPARSO», «ASSENTE», «SENZA DATI FORTI»). Le righe «TROVATO» non diventano CORRETTO da sole: lo script trova i numeri, non il contesto. Nell'esempio in `examples/` la franchigia sbagliata risulta TROVATO nel preventivo del fornitore sbagliato.
4. **Prove fisse** (agente verificatore): affermazioni con la risposta nota, chiave in impronte; si passa solo a punteggio pieno. Senza web.
5. **Prova sul lotto vero**: il verificatore fa le prime righe; il ricontrollore le rilegge tutte sulla fonte. Se cambia più di una classe, il lotto si ferma.
6. **Resto del lotto**: al massimo 3-4 agenti alla volta, parti di 60-80 affermazioni.
7. **Controllo e ricontrollo**: `verifica.py registro` (forma, citazioni sul corpus), `verifica.py campione` (prime 10, tutti gli ERRATO, CALCOLO ERRATO e SUPERATO, i NON VERIFICABILE fino a 30, il 10% dei CORRETTO con almeno 3, seme `<data>-<lotto>`), ricontrollo sulle fonti primarie, `verifica.py conta`.

## 6. Regole per il coordinatore

- Non stampa mai registri interi: lavora con gli script e i conteggi.
- Ogni fase lascia un file di punto (PUNTO.md nel lotto) da cui si riparte.
- I file del progetto verificato non si toccano: le correzioni si propongono, le applica chi tiene il progetto.
- Gli orari dei file di lavoro vengono dal comando `date` del momento.
- Le cartelle di `lotti/` le crea lo script: non serve `mkdir`.
