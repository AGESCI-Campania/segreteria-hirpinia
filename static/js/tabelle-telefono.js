(function () {
  "use strict";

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

  function completa(tabella) {
    var nomi = etichette(tabella);
    Array.prototype.forEach.call(tabella.tBodies, function (corpo) {
      Array.prototype.forEach.call(corpo.rows, function (riga) {
        var colonna = 0;
        Array.prototype.forEach.call(riga.cells, function (cella) {
          if (cella.colSpan === 1 && nomi[colonna] && !cella.hasAttribute("data-cell")) {
            cella.setAttribute("data-cell", nomi[colonna]);
          }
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
