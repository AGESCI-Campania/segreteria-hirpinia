(function () {
  "use strict";

  // Di un menu a tendina conta la voce scelta, non tutte quelle possibili.
  function testoDi(riga) {
    var copia = riga.cloneNode(true);
    var scelti = riga.querySelectorAll("select");
    copia.querySelectorAll("select").forEach(function (menu, i) {
      var voce = scelti[i].selectedOptions[0];
      menu.replaceWith(voce ? voce.textContent : "");
    });
    return copia.textContent.toLowerCase();
  }

  function aggiungiFiltro(tabella) {
    // Di un elenco diviso in pagine si filtrerebbe solo quella aperta.
    if (!tabella.tHead || !tabella.tBodies.length || tabella.hasAttribute("data-paginata")) {
      return;
    }
    var corpo = tabella.tBodies[0];
    if (corpo.rows.length <= 1) {
      return;
    }

    var contenitore = document.createElement("div");
    contenitore.className = "mb-3";

    var input = document.createElement("input");
    input.type = "search";
    input.className = "form-control";
    input.placeholder = "Filtra…";
    input.setAttribute("aria-label", "Filtra la tabella");

    contenitore.appendChild(input);
    tabella.parentNode.insertBefore(contenitore, tabella);

    // Dentro un modulo Invio lo spedirebbe: qui serve solo a cercare.
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
      }
    });

    input.addEventListener("input", function () {
      var termine = input.value.trim().toLowerCase();
      Array.prototype.forEach.call(corpo.rows, function (riga) {
        var testo = testoDi(riga);
        riga.style.display = termine === "" || testo.indexOf(termine) !== -1 ? "" : "none";
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("table").forEach(aggiungiFiltro);
  });
})();
