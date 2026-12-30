/* Typer49 – ekran 18+: jeśli na tym urządzeniu już potwierdzono wiek, nie pokazuj ekranu nawet na chwilę.
   Decyzję i tak podejmuje app.js (TyperDostep.adultConfirmed). Osobny plik, bo Content-Security-Policy w index.html
   nie pozwala na skrypty wpisane w stronę; ładowany w <head> zwykłym <script src>, czyli przed narysowaniem strony. */
try { var a = JSON.parse(localStorage.getItem('typer.adult')); if (a && a.v === 1) document.documentElement.classList.add('adult-ok'); } catch (e) { /* bez zapisu = pokaż ekran */ }
