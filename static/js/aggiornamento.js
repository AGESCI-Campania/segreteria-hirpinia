(function () {
  "use strict";

  // «Da sapere»: si chiude solo con «Ho capito» o con il pulsante di una novità.
  var daSapere = document.getElementById("da-sapere");
  if (daSapere) {
    // Il browser può chiuderla comunque con Esc: in quel caso si riapre.
    daSapere.addEventListener("close", function () {
      daSapere.showModal();
    });
    daSapere.showModal();
  }

  // Una pagina rimasta aperta mentre la piattaforma veniva aggiornata: quando ci si torna si
  // ricarica da sola, ma solo se non c'è nulla da perdere; altrimenti lo dice. Le pagine nate
  // da un invio non hanno la versione (context_processors.aggiornamento) e restano come sono.
  var meta = document.querySelector('meta[name="versione-app"]');
  var avviso = document.getElementById("avviso-versione");
  if (!meta || !avviso) {
    return;
  }
  var CHIAVE = "catello-pagina-aggiornata";
  var PAUSA = 60000;
  var ultimoControllo = Date.now();
  var scritto = false;
  var rimandato = false;

  function segnaScritto() {
    scritto = true;
  }
  document.addEventListener("input", segnaScritto, true);
  document.addEventListener("change", segnaScritto, true);

  function inUso() {
    // L'editor dei testi sta in un riquadro a parte: le sue modifiche non arrivano qui.
    var editor = window.tinymce ? window.tinymce.get() : [];
    return (
      scritto ||
      document.querySelector("dialog[open]") !== null ||
      editor.some(function (e) {
        return e.isDirty();
      })
    );
  }

  // Una volta sola per versione: se la pagina tornasse vecchia non si ricaricherebbe all'infinito.
  function primaVolta(versione) {
    try {
      if (sessionStorage.getItem(CHIAVE) === versione) {
        return false;
      }
      sessionStorage.setItem(CHIAVE, versione);
      return true;
    } catch (errore) {
      return false;
    }
  }

  function controlla() {
    if (document.visibilityState !== "visible" || rimandato || Date.now() - ultimoControllo < PAUSA) {
      return;
    }
    ultimoControllo = Date.now();
    // Senza cookie: il controllo non deve contare come attività di chi è collegato.
    fetch(meta.dataset.indirizzo, { credentials: "omit", cache: "no-store" })
      .then(function (risposta) {
        return risposta.ok ? risposta.json() : {};
      })
      .then(function (dati) {
        if (rimandato || !dati.versione || dati.versione === meta.content) {
          return;
        }
        if (!inUso() && primaVolta(dati.versione)) {
          location.reload();
        } else {
          avviso.classList.remove("d-none");
        }
      })
      .catch(function () {
        // Senza rete, o mentre il server si riavvia: si riprova al prossimo ritorno.
      });
  }

  document.addEventListener("visibilitychange", controlla);
  window.addEventListener("focus", controlla);
  window.addEventListener("pageshow", controlla);

  document.getElementById("avviso-versione-aggiorna").addEventListener("click", function () {
    location.reload();
  });
  document.getElementById("avviso-versione-dopo").addEventListener("click", function () {
    rimandato = true;
    avviso.classList.add("d-none");
  });
})();
