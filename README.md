# Where Winds Meet in italiano

Traduzione italiana di Where Winds Meet. Si installa e si toglie con un programma: `WWM-Italiano.exe`.

## Per chi gioca

### Cosa serve
Una cartella con due file uno accanto all'altro:
- `WWM-Italiano.exe` (il programma);
- `traduzione-it.wwmit` (il file di traduzione: non si modifica, si sostituisce quando esce una versione nuova).

Servono circa 1,2 GB di memoria libera durante l'installazione.

### Dove trova il gioco
Il programma cerca il gioco da solo in tutte le librerie di Steam. Se non lo trova, premere **Cerca nel PC** per
cercarlo nelle unità locali, oppure **Cambia** e scegliere la cartella del gioco, o la cartella della libreria
Steam che lo contiene. Le installazioni fuori da Steam non sono state provate.

### Uso
- **Avvia gioco**: apre Where Winds Meet da Steam. Se la patch non è applicata chiede se applicarla prima.
- **Applica patch**: mette la traduzione nel gioco. La prima volta chiede di accettare l'avviso sul rischio ban.
- Le righe **Patch** e **Versione** dicono se la traduzione è applicata e se corrisponde alla versione installata
  del gioco. Dopo un aggiornamento del gioco serve il file `traduzione-it.wwmit` aggiornato: quello vecchio viene
  rifiutato. Il gioco riporta da solo all'originale un file di `LocalData` a ogni avvio: il launcher lo rimette a
  posto quando avvia il gioco, e questo non fa risultare la patch da reinstallare.
- **Disinstalla**: riporta i file originali del gioco.
- **Controlla**: rilegge lo stato del gioco.
- **Cerca nel PC**: cerca Where Winds Meet nelle unità locali, se il programma non lo trova da solo.
- **Cambia**: sceglie a mano la cartella del gioco, se il programma non la trova da solo.

Il gioco deve essere chiuso: con il gioco aperto Installa e Disinstalla si rifiutano.

### Dopo un aggiornamento del gioco
Dopo un aggiornamento il programma mostra "gioco aggiornato: reinstalla", oppure "non installata" se
l'aggiornamento ha rimesso tutti i file originali, e la riga Versione segnala che il gioco ha una versione diversa
dalla traduzione. Scaricare dalla pagina Releases il `traduzione-it.wwmit` aggiornato e sostituirlo accanto
all'exe, poi premere **Applica patch**: le frasi invariate tornano in italiano, quelle nuove o modificate restano
in inglese.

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
