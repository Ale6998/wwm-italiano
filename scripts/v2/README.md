# Script formato v2 (gioco 2.5 e successivi)

Dal gioco 2.5 i testi stanno in `Package\HD\oversea\v2\locale` e `LocalData\Patch\HD\oversea\v2\locale`,
in file container v2 (`mode 6`) con dizionario zstd cifrato a flusso. I comandi `python -m wwmit extract`
e `build` gestiscono solo il vecchio formato v1 (2.4); per il formato v2 si usano questi script.

Serve il file privato `work\re25_keys\keystream_v2.bin` (non è nel repository) e un backup degli
originali fatto **prima** di modificare il gioco.

## Procedura per un aggiornamento del gioco

```powershell
# 1. Backup degli originali nuovi (cartella nuova, es. work\backup27) con hash e buildid
.venv\Scripts\python.exe scripts\v2\backup_originals.py --out work\backup27

# 2. Confronto col backup precedente e fonti nuove da tradurre
.venv\Scripts\python.exe scripts\v2\analyze_update.py --old-backup work\backup26 --out work\27\new_sources.json

# 3. Traduzione dei testi nuovi e unione nel DB principale work\wwmit.db
#    (come nel giro 2.6 con i blocchi, oppure inserendoli in lines e usando python -m wwmit translate)

# 4. Pack v1 con le impronte delle traduzioni (esclude wwmit\escluse_hud.txt)
.venv\Scripts\python.exe -m wwmit pack --out work\27\traduzione-it.wwmit

# 5. File tradotti pronti
.venv\Scripts\python.exe scripts\v2\build_patch.py --originals work\backup27 --entries work\27\traduzione-it.wwmit --out work\full27

# 6. Pack v2 per il launcher (file pronti + hash originali + buildid)
.venv\Scripts\python.exe scripts\v2\build_file_pack.py --originals work\backup27 --built work\full27 --out work\traduzione-it.wwmit

# 7. Verifica completa (contenuti, decodifica, prova installa/disinstalla su gioco finto)
.venv\Scripts\python.exe scripts\v2\verify_pack.py --pack work\traduzione-it.wwmit --entries work\27\traduzione-it.wwmit --originals work\backup27 --built work\full27 --fake-install
```

Poi `scripts\build_exe.ps1` (o si copia il pack in `dist\traduzione-it.wwmit`) e si crea lo zip di
release con `WWM-Italiano.exe`, `traduzione-it.wwmit` e `LEGGIMI.txt`, aggiornando `SHA256.txt`.

## Note

- Il pack v2 installa solo se gli hash degli originali nel gioco corrispondono a quelli registrati nel pack:
  dopo un aggiornamento di Steam va ricreato con il nuovo backup.
- Il file `LocalData\Patch\HD\oversea\v2\locale\translate_words_map_en_diff` viene riportato all'originale
  dal gioco all'avvio; il launcher lo riapplica per 120 s dopo "Avvia gioco" (`keep_reset_target_patched`).
- I nomi dei backup seguono `rel.replace('/', '_') + '.orig'` (es. `Package_HD_oversea_v2_locale_translate_words_map_en.orig`).
- Gli script leggono il keystream da `work\re25_keys\keystream_v2.bin` salvo `--keystream` diverso.
