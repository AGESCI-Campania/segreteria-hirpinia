(function () {
  "use strict";

  // Mostra solo i campi che servono all'area scelta. È un aiuto: le regole
  // restano nel modello. I campi nascosti sono disattivati, quindi non partono.
  document.addEventListener("DOMContentLoaded", function () {
    var form = document.getElementById("form-incarico");
    var area = document.getElementById("id_area");
    var pattuglia = document.getElementById("id_pattuglia");
    if (!form) {
      return;
    }
    var ruolo = document.getElementById("id_ruolo_tipo");
    // Il modulo di una delega non ha area né ruoli: solo la pattuglia.
    var datiRuoli = document.getElementById("ruoli-per-area");
    var ruoli = datiRuoli ? JSON.parse(datiRuoli.textContent) : {};

    function mostra(blocco, visibile) {
      blocco.hidden = !visibile;
      blocco.querySelectorAll("input, select, textarea").forEach(function (campo) {
        campo.disabled = !visibile;
      });
    }

    function limita(select, ammessa) {
      Array.prototype.forEach.call(select.options, function (opzione) {
        var si = ammessa(opzione.value);
        opzione.hidden = opzione.disabled = !si;
        if (!si && opzione.selected) {
          select.selectedIndex = 0;
        }
      });
    }

    function aggiorna() {
      if (area) {
        form.querySelectorAll("[data-aree]").forEach(function (blocco) {
          mostra(blocco, blocco.dataset.aree.split(" ").indexOf(area.value) !== -1);
        });
        form.querySelectorAll(".alert.theme-info").forEach(function (avviso) {
          avviso.hidden = !area.value;
        });
        if (ruolo) {
          limita(ruolo, function (valore) {
            return !valore || (ruoli[area.value] || []).indexOf(valore) !== -1;
          });
        }
        if (pattuglia) {
          limita(pattuglia, function (valore) {
            return valore !== "AUTORIZZAZIONI" || area.value === "BRANCHE";
          });
        }
        form.querySelectorAll('[role="group"]').forEach(function (gruppo) {
          gruppo.hidden = !gruppo.querySelector(".form-field:not([hidden])");
        });
      }
      var nome = document.getElementById("id_nome_pattuglia");
      if (pattuglia && nome) {
        mostra(nome.closest(".form-field"), pattuglia.value === "MANUALE");
      }
    }

    form.addEventListener("change", aggiorna);
    aggiorna();
  });
})();
