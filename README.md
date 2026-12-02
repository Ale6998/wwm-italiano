# Where Winds Meet in italiano

Traduzione italiana di Where Winds Meet. Si installa e si toglie con un programma: `WWM-Italiano.exe`.

## Per chi gioca

### Cosa serve
Una cartella con due file uno accanto all'altro:
- `WWM-Italiano.exe` (il programma);
- `traduzione-it.wwmit` (il file di traduzione: non si modifica, si sostituisce quando esce una versione nuova).

Servono circa 1,2 GB di memoria libera durante l'installazione.

### Dove trova il gioco
Il programma cerca il gioco da solo in tutte le librerie di Steam. Se non lo trova, premere **Cambia** e
scegliere la cartella del gioco, oppure la cartella della libreria Steam che lo contiene. Le installazioni
fuori da Steam non sono state provate.

### Uso
- **Avvia gioco**: apre Where Winds Meet da Steam. Se la patch non è applicata chiede se applicarla prima.
- **Applica patch**: mette la traduzione nel gioco. La prima volta chiede di accettare l'avviso sul rischio ban.
- Le righe **Patch** e **Versione** dicono se la traduzione è applicata e se corrisponde alla versione installata
  del gioco; con una versione diversa si può applicare comunque. Il gioco riporta da solo all'originale un file
  di `LocalData` a ogni avvio: questo non fa risultare la patch da reinstallare.
- **Disinstalla**: riporta i file originali del gioco.
- **Controlla**: rilegge lo stato del gioco.
- **Cambia**: sceglie a mano la cartella del gioco, se il programma non la trova da solo.

Il gioco deve essere chiuso: con il gioco aperto Installa e Disinstalla si rifiutano.

### Dopo un aggiornamento del gioco
Dopo un aggiornamento il programma mostra "gioco aggiornato: reinstalla", oppure "non installata" se
l'aggiornamento ha rimesso tutti i file originali. In entrambi i casi premere **Applica patch**:
le frasi invariate tornano in italiano, quelle nuove o modificate restano in inglese.

### Da dove scaricarlo
- Scaricare il programma solo dalla pagina **Releases** di questo progetto su GitHub. Non usare un file `.wwmit`
  o un `.exe` arrivato da altre fonti.
- Estrarre lo zip in una cartella nuova e dedicata, e tenere insieme `WWM-Italiano.exe` e `traduzione-it.wwmit`.
- Prima di avviare, confrontare l'impronta SHA-256 del programma con quella pubblicata nella pagina della release.
  In PowerShell, dentro la cartella del programma: `Get-FileHash .\WWM-Italiano.exe`. Va fatto soprattutto prima di
  scegliere "Esegui comunque" su SmartScreen.
- Il progetto è non ufficiale: non è affiliato né agli sviluppatori né all'editore di Where Winds Meet.

### Avvisi di Windows
- Un `.exe` non firmato può far comparire l'avviso di SmartScreen: scegliere "Ulteriori informazioni" e poi
  "Esegui comunque".
- L'antivirus può segnalare il programma per errore: i programmi creati con PyInstaller a volte vengono segnalati.
  Se succede, controllare di aver scaricato il programma dalla pagina ufficiale e in caso di dubbio non usarlo.

### Rischio ban
Modificare i file di un gioco online può violare le sue regole e portare al ban dell'account.
Il programma lo fa. Usalo a tuo rischio, preferibilmente su un gioco offline o con un account che puoi perdere.

### Dati e problemi
- Le copie di sicurezza e lo stato stanno in `%LOCALAPPDATA%\WWM-Italiano`. Non cancellare questa cartella con
  la traduzione installata: senza di lei il programma non sa più quali file sono originali.
- Se la cartella è stata cancellata, o se un file del gioco non si legge, il programma si rifiuta di installare.
  Usare la verifica dei file di Steam (Proprietà → File installati → Verifica integrità) e poi Installa.

## Per chi mantiene la traduzione

### Prima di tutto
- Il progetto usa il `.venv` nella cartella del progetto, con le dipendenze di `requirements.txt`.
- Lo strumento per l'exe, `requirements-build.txt` (PyInstaller), va installato a mano e solo quando serve:
  `.venv\Scripts\python.exe -m pip install -r requirements-build.txt`.
- Se sul proprio PC c'è un'installazione fatta da terminale (con `build` e `install`), prima di usare il
  launcher lanciare `.venv\Scripts\python.exe -m wwmit restore`: il launcher non sa ancora gestire quei file.

### Ordine dei comandi
1. `python -m wwmit extract`: legge gli originali del gioco nel database `work\wwmit.db`. Dice quanti testi sono nuovi.
2. `python -m wwmit translate`: traduce i testi che mancano (`--parallel`, `--max-usage`, `--limit`: vedere `--help`).
3. `python -m wwmit status`: traduzioni ok, fallite e in attesa.
4. `python -m wwmit pack`: crea `work\traduzione-it.wwmit`, il file da distribuire con il programma. I testi elencati in `wwmit\escluse_hud.txt` restano in inglese e non entrano nel file.
5. `scripts\build_exe.ps1`: crea `dist\WWM-Italiano.exe` e ci copia accanto `dist\traduzione-it.wwmit`.

Dopo un aggiornamento del gioco si ripete da `extract`: si traducono solo i testi nuovi, poi si rifanno
`pack` e `build_exe.ps1`. Agli utenti basta sostituire il file `traduzione-it.wwmit` accanto all'exe.

### Comandi da terminale utili
- `python -m wwmit build` e `python -m wwmit install [--dry-run]`: installazione da terminale, per le prove.
- `python -m wwmit restore`: riporta i file originali nel gioco.
- `python -m wwmit find "<testo>"` e `probe "<testo>" "<nuovo>"`: verifiche su singoli testi.

I comandi di terminale tengono copie di sicurezza e stato in `work\`, il launcher in `%LOCALAPPDATA%\WWM-Italiano`:
non usarli entrambi sullo stesso gioco senza prima un `restore` (o Disinstalla).
