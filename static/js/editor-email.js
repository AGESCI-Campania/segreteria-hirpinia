(function () {
  "use strict";

  // L'editor dei testi in HTML delle email: la firma in Impostazioni e il corpo di
  // ogni email. Il campo si dichiara con templates/core/_editor_email.html.

  // Il cookie CSRF si può leggere (CSRF_COOKIE_HTTPONLY è False): serve per caricare
  // le immagini, che non passano da un modulo con il suo token.
  function leggiCookie(nome) {
    var riga = document.cookie.split("; ").find(function (r) {
      return r.startsWith(nome + "=");
    });
    return riga ? decodeURIComponent(riga.slice(nome.length + 1)) : "";
  }

  function caricaImmagine(indirizzo) {
    return function (blobInfo) {
      return new Promise(function (resolve, reject) {
        var dati = new FormData();
        dati.append("file", blobInfo.blob(), blobInfo.filename());
        fetch(indirizzo, {
          method: "POST",
          headers: { "X-CSRFToken": leggiCookie("csrftoken") },
          body: dati,
        })
          .then(function (risposta) {
            return risposta.json();
          })
          .then(function (esito) {
            if (esito.location) {
              resolve(esito.location);
            } else {
              reject(esito.error || "Errore di caricamento.");
            }
          })
          .catch(function () {
            reject("Errore di rete durante il caricamento.");
          });
      });
    };
  }

  function opzioni(contenitore, campo) {
    var conTabelle = "tabelle" in contenitore.dataset;
    var scelte = {
      target: campo,
      license_key: "gpl",
      base_url: contenitore.dataset.base,
      suffix: ".min",
      plugins: "lists link autolink image code" + (conTabelle ? " table" : ""),
      toolbar:
        "undo redo | bold italic underline | bullist numlist | link" +
        (conTabelle ? " table" : "") +
        " image | code",
      menubar: false,
      branding: false,
      height: Number(contenitore.dataset.altezza),
      // TinyMCE di solito riscrive gli indirizzi assoluti come relativi alla pagina
      // (relative_urls e convert_urls): un programma di posta non saprebbe da dove
      // risolverli. L'indirizzo restituito dal caricamento deve restare com'è.
      relative_urls: false,
      convert_urls: false,
      images_upload_handler: caricaImmagine(contenitore.dataset.caricaImmagine),
    };
    if (conTabelle) {
      // Tabelle adatte alle email: attributi HTML invece del CSS dove si può.
      // apps/core/invio_email.py::_ATTRIBUTI_AMMESSI deve ammettere proprio ciò che
      // TinyMCE produce con queste scelte.
      scelte.table_default_attributes = { border: "1" };
      scelte.table_style_by_css = false;
      scelte.table_use_colgroups = true;
      scelte.table_sizing_mode = "fixed";
    }
    return scelte;
  }

  if (window.tinymce) {
    document.querySelectorAll("[data-editor-email]").forEach(function (contenitore) {
      var campo = contenitore.querySelector("textarea");
      var sezione = contenitore.closest("details");

      function prepara() {
        if ((!sezione || sezione.open) && !window.tinymce.get(campo.id)) {
          window.tinymce.init(opzioni(contenitore, campo));
        }
      }

      // In una sezione chiusa l'editor non può misurarsi: nasce alla prima apertura.
      // Fino ad allora il modulo invia il campo di testo così com'è.
      if (sezione && !sezione.open) {
        sezione.addEventListener("toggle", prepara, { once: true });
      } else {
        prepara();
      }
    });
  }

  document.querySelectorAll("[data-testo-da]").forEach(function (pulsante) {
    pulsante.addEventListener("click", function () {
      var editor = window.tinymce && window.tinymce.get(pulsante.dataset.testoDa);
      if (editor) {
        document.getElementById(pulsante.dataset.testoIn).value =
          editor.getContent({ format: "text" });
      }
    });
  });
})();
