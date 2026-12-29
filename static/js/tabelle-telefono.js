(function () {
  "use strict";

  // Sotto questa larghezza «sm:table-stacked» trasforma le righe in schede.
  var telefono = window.matchMedia("(max-width: 575.98px)");

  // Le tabelle con la classe «sm:table-stacked» di Bootstrap 6 sul telefono diventano una scheda
  // per riga. Il nome di ogni dato sta in data-cell: lo si copia dall'intestazione, così nei
  // template non si ripete. Un data-cell scritto nel template vince.
  function etichette(tabella) {
    var riga = tabella.tHead && tabella.tHead.rows[tabella.tHead.rows.length - 1];
    if (!riga) {
      return [];
    }
    var nomi = [];
    Array.prototype.forEach.call(riga.cells, function (cella) {
      var copia = cella.cloneNode(true);
      copia.querySelectorAll(".table-sort-indicator, input, button").forEach(function (e) {
        e.remove();
      });
      var nome = copia.textContent.replace(/\s+/g, " ").trim();
      for (var i = 0; i < cella.colSpan; i += 1) {
        nomi.push(nome);
      }
    });
    return nomi;
  }

  // Sul telefono i dati brevi stanno affiancati e quelli mancanti non si vedono: altrimenti una riga
  // con molte colonne occupa mezzo schermo. Una cella con una classe d-* nel template decide da sé.
  function compatta(cella, prima) {
    if (!telefono.matches) {
      return;
    }
    if (cella.dataset.compatta === undefined) {
      if (prima || cella.colSpan > 1 || /(^|\s)(\S+:)?d-/.test(cella.className)) {
        return;
      }
      cella.dataset.compatta = "";
      cella.classList.add("sm:d-table-cell");
    }
    var testo = cella.textContent.trim();
    var comandi = cella.querySelector("a, button, input, select, textarea, img, svg, i");
    var vuota = !comandi && (testo === "" || testo === "—");
    cella.classList.toggle("d-none", vuota);
    cella.classList.toggle("d-inline-block", !vuota && !cella.querySelector("form") && testo.length <= 28);
  }

  function completa(tabella) {
    var nomi = etichette(tabella);
    Array.prototype.forEach.call(tabella.tBodies, function (corpo) {
      Array.prototype.forEach.call(corpo.rows, function (riga) {
        var colonna = 0;
        Array.prototype.forEach.call(riga.cells, function (cella) {
          if (cella.colSpan === 1 && nomi[colonna] && !cella.hasAttribute("data-cell")) {
            cella.setAttribute("data-cell", nomi[colonna]);
          }
          compatta(cella, colonna === 0);
          colonna += cella.colSpan;
        });
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll('table[class*="table-stacked"]').forEach(function (tabella) {
      completa(tabella);
      // Le pagine che si aggiornano da sole sostituiscono le righe.
      new MutationObserver(function () {
        completa(tabella);
      }).observe(tabella, { childList: true, subtree: true });
    });
  });
})();
