(function () {
  "use strict";

  // Propone la fine dell'incarico quando si sceglie la persona o l'inizio. Una
  // fine scritta a mano non si tocca più. Se le date possibili sono due, un
  // pulsante per ciascuna riempie il campo. La regola è in apps/pattuglie/durata.py.
  document.addEventListener("DOMContentLoaded", function () {
    var script = document.querySelector("script[data-url-durata]");
    var inizio = document.getElementById("id_data_inizio");
    var fine = document.getElementById("id_data_fine");
    var capo = document.getElementById("id_codice_socio");
    var nota = document.getElementById("nota-durata");
    var pulsanti = document.getElementById("scelte-durata");
    if (!script || !inizio || !fine || !capo) {
      return;
    }
    var scelta = script.dataset.scelta === "1";
    var ultima = 0;
    var preferita = 0; // quale delle date proposte, se sono più di una

    function mostraScelte(scelte) {
      if (!pulsanti) {
        return;
      }
      pulsanti.replaceChildren();
      pulsanti.hidden = !scelte.length;
      scelte.forEach(function (voce, indice) {
        var pulsante = document.createElement("button");
        pulsante.type = "button";
        pulsante.className = "btn-outline theme-primary btn-sm";
        pulsante.textContent = voce.etichetta;
        pulsante.addEventListener("click", function () {
          preferita = indice;
          scelta = false;
          fine.value = voce.fine;
        });
        pulsanti.appendChild(pulsante);
      });
    }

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
          mostraScelte(dati.scelte);
          if (!scelta) {
            var voce = dati.scelte[preferita];
            fine.value = (voce ? voce.fine : dati.fine) || "";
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
