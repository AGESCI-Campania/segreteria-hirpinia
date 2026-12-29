(function () {
  "use strict";

  // Un collegamento come /impostazioni/#email apre la sua sezione e la porta in vista.
  // Senza JavaScript le sezioni si aprono con un clic.
  function apriDallIndirizzo() {
    var nome = window.location.hash.slice(1);
    var elemento = nome ? document.getElementById(nome) : null;
    var sezione = elemento ? elemento.closest("details.accordion-item") : null;
    if (sezione) {
      sezione.open = true;
      sezione.scrollIntoView();
    }
  }

  window.addEventListener("hashchange", apriDallIndirizzo);
  apriDallIndirizzo();

  // Certe caselle chiedono conferma solo se si salvano in un certo stato:
  // `data-conferma-se` vale "acceso" o "spento", e il template lo mette solo quando
  // sarebbe un cambiamento. La finestra è quella comune di conferma.js, che la mostra
  // se il pulsante «Salva» ha `data-conferma`.
  document.querySelectorAll("[data-conferma-se]").forEach(function (campo) {
    var casella = campo.querySelector("input[type=checkbox]");
    var salva = casella.form.querySelector("button[type=submit]");
    var daConfermare = campo.dataset.confermaSe === "acceso";

    function aggiorna() {
      if (casella.checked === daConfermare) {
        salva.dataset.conferma = campo.dataset.confermaTesto;
      } else {
        delete salva.dataset.conferma;
      }
    }

    casella.addEventListener("change", aggiorna);
    // Tornando indietro il browser rimette le scelte senza un evento `change`.
    window.addEventListener("pageshow", aggiorna);
    aggiorna();
  });

  // La tendina dei giorni scrive quanti sono scelti solo quando cambiano: senza questo,
  // con i giorni già salvati, direbbe «Nessun giorno».
  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".ag-multiselect").forEach(function (tendina) {
      var scelto = tendina.querySelector("input:checked");
      if (scelto) {
        scelto.dispatchEvent(new Event("change", { bubbles: true }));
      }
    });
  });
})();
