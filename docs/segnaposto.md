# Segnaposto e codici da preservare

Contati sui 508.609 testi estratti il 2026-11-29. Ogni forma deve comparire nella traduzione
lo stesso numero di volte che nell'originale (l'ordine può cambiare).

| Forma | Esempi veri | Cosa si preserva |
|---|---|---|
| Tag grafici (solo `TEXT`, `IMAGE`, `LINK` come nome) | `<TEXT font_size='64' color='#fdc79f'>`, `</TEXT>`, `<IMAGE ...></IMAGE>`, `<LINK id='link2' ...>` | tutto il tag, identico; un'etichetta che inizia con maiuscole (es. `<Max HP\|780\|#C\|13>`) non è un tag |
| Collegamento con codici | `<Physical Defense\|780\|#C\|17>`, `<Bamboocut DMG Bonus 780\|#C\|163>` | da `\|` (o dal numero prima di `\|`) fino a `>`; il nome si traduce |
| Etichetta tra angolari | `<Fleet Master>`, `<%s - Boat Owner>` | le parentesi `<` `>`; il testo si traduce |
| Graffe | `{}`, `{0}`, `{0:.1%}`, `{diff_second:d}`, `{-1}`, `{Node Name}`, `{区域1}` | identiche |
| printf | `%s`, `%d`, `%.2f`, `%02d`, `%%` | identiche (`5% damage` non è un segnaposto) |
| Colori | `#Y`, `#E`, `#G`, `#R`, `#8c5823` | identici, anche attaccati a parole (`#YMartial`) |
| Dollaro | `$S` `$E` `$D` `$N`, `$T(7005)`, `$F0.04`, `$G20503006`, `$STEADY_CRI:.0f$`, `$link{0^50224^$` | identici |
| Chiocciola | `@t[2026-12-31T05:00:00,type_noLocal]`, `@T[...]`, `@[CON_EXCEEDS_STR>9]` | identici |
| Quadre maiuscole | `[H]`, `[1]`, `[TAG]` | identiche (`[Weekly]`, `[New]` si traducono) |
| Sequenze scritte | `\n`, `\t`, `\v`, `\"`, `\'` (barra e lettera) | identiche |
| Collegamenti dinamici | `$link#Y%s#E^50224^$` | `$link` e la coda `^50224^$` identici, più i codici interni |
| Altre barre e graffe | `-1\|…`, `{{0}}`, `\T`, `\D` | stesso numero di `\|`, `{{`, `}}`; barra più lettera identica |
| Caratteri veri | a capo, `\r`, tabulazione | stesso numero |
