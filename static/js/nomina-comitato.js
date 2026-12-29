(function () {
  "use strict";

  // Delega che va di preferenza al Comitato: un clic sul nome sceglie la persona,
  // come la ricerca fra tutti i capi. Le due scelte si escludono.
  document.addEventListener("DOMContentLoaded", function () {
    var capo = document.getElementById("id_codice_socio");
    var ricerca = document.getElementById("ricerca-socio");
    var selezionato = document.getElementById("ricerca-socio-selezionato");
    var pulsanti = document.querySelectorAll("#membri-comitato button[data-codice]");
    if (!capo || !ricerca) {
      return;
    }

    function aggiorna() {
      pulsanti.forEach(function (pulsante) {
        var scelto = pulsante.dataset.codice === capo.value;
        pulsante.setAttribute("aria-pressed", scelto ? "true" : "false");
        pulsante.classList.toggle("btn-solid", scelto);
        pulsante.classList.toggle("btn-outline", !scelto);
      });
    }

    pulsanti.forEach(function (pulsante) {
      pulsante.addEventListener("click", function () {
        capo.value = pulsante.dataset.codice;
        ricerca.value = "";
        if (selezionato) {
          selezionato.textContent = "";
        }
        // Un valore scritto da uno script non avvisa nessuno da solo.
        capo.dispatchEvent(new Event("change", { bubbles: true }));
      });
    });
    capo.addEventListener("change", aggiorna);
    ricerca.addEventListener("input", aggiorna);
    aggiorna();
  });
})();
