(function () {
  "use strict";

  // Propone la fine dell'incarico quando si sceglie la persona o l'inizio. Una
  // fine scritta a mano non si tocca più. La regola è in apps/pattuglie/durata.py.
  document.addEventListener("DOMContentLoaded", function () {
    var script = document.querySelector("script[data-url-durata]");
    var inizio = document.getElementById("id_data_inizio");
    var fine = document.getElementById("id_data_fine");
    var capo = document.getElementById("id_codice_socio");
    var nota = document.getElementById("nota-durata");
    if (!script || !inizio || !fine || !capo) {
      return;
    }
    var scelta = script.dataset.scelta === "1";
    var ultima = 0;

    function proponi() {
      if (!inizio.value) {
        return;
      }
      var richiesta = ++ultima;
      var parametri = new URLSearchParams({ dal: inizio.value, capo: capo.value });
      fetch(script.dataset.urlDurata + "?" + parametri)
        .then(function (risposta) {
          return risposta.json();
        })
        .then(function (dati) {
          if (richiesta !== ultima) {
            return;
          }
          if (nota) {
            nota.textContent = dati.nota;
          }
          if (!scelta) {
            fine.value = dati.fine || "";
          }
        })
        .catch(function () {
          // Rete non disponibile: la fine si scrive a mano.
        });
    }

    fine.addEventListener("input", function () {
      scelta = true;
    });
    inizio.addEventListener("change", proponi);
    capo.addEventListener("change", proponi);
    if (capo.value) {
      proponi();
    }
  });
})();
