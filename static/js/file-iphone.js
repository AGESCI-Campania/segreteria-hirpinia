(function () {
  "use strict";

  // Nell'app installata su iPhone e iPad un file si apre a tutto schermo, senza modo di tornare
  // indietro né di salvarlo. Lì il file si scarica qui e si offre con «Condividi», che permette
  // anche di salvarlo. Altrove (browser, Android, Mac) i link funzionano come sempre.
  // Il file resta in memoria finché la finestra è aperta: nulla rimane sul dispositivo.
  if (navigator.standalone !== true || !(navigator.maxTouchPoints > 0)) {
    return;
  }

  var FILE = /(\.(pdf|xlsx|csv|ics)|\/(pdf|word|scarica|tracciato-app|foglio-presenze)\/?|\/allegati?\/\d+\/?|\/allegato\/?)$/;
  var finestra = null;
  var pronto = null;

  function portaUnFile(indirizzo) {
    var url = new URL(indirizzo, location.href);
    return (
      url.origin === location.origin &&
      (FILE.test(url.pathname) || /^(pdf|excel|word|csv|xlsx)$/.test(url.searchParams.get("formato") || ""))
    );
  }

  function nome(risposta, indirizzo) {
    var testo = risposta.headers.get("Content-Disposition") || "";
    var codificato = /filename\*=UTF-8''([^;]+)/i.exec(testo);
    var semplice = /filename="?([^";]+)"?/i.exec(testo);
    try {
      if (codificato) {
        return decodeURIComponent(codificato[1]);
      }
    } catch (e) {
      // Nome malformato: vale quello semplice o l'indirizzo.
    }
    return semplice ? semplice[1].trim() : new URL(indirizzo).pathname.split("/").filter(Boolean).pop();
  }

  function mostra(titolo, testo, conFile) {
    if (!finestra) {
      finestra = document.createElement("dialog");
      finestra.className = "dialog";
      finestra.setAttribute("aria-labelledby", "file-iphone-titolo");
      finestra.innerHTML =
        '<div class="dialog-header"><h2 class="dialog-title h5" id="file-iphone-titolo"></h2></div>' +
        '<div class="dialog-body"><p class="mb-0 text-break" role="status"></p></div>' +
        '<div class="dialog-footer"><button type="button" class="btn-outline theme-secondary">Chiudi</button>' +
        '<button type="button" class="btn-solid theme-primary">Condividi o salva</button></div>';
      document.body.appendChild(finestra);
      var pulsanti = finestra.querySelectorAll("button");
      pulsanti[0].addEventListener("click", function () {
        finestra.close();
      });
      pulsanti[1].addEventListener("click", condividi);
      finestra.addEventListener("close", function () {
        pronto = null;
      });
    }
    finestra.querySelector("h2").textContent = titolo;
    finestra.querySelector("p").textContent = testo;
    finestra.querySelectorAll("button")[1].classList.toggle("d-none", !conFile);
    if (!finestra.open) {
      finestra.showModal();
    }
  }

  // La condivisione vuole un tocco suo: Safari la rifiuta se arriva dopo un'attesa.
  function condividi() {
    var dati = { files: [pronto] };
    if (!navigator.canShare || !navigator.canShare(dati)) {
      mostra("Il file", "Questo dispositivo non può condividere questo tipo di file dall'app: apri la pagina dal browser.", false);
      return;
    }
    navigator.share(dati).then(
      function () {
        finestra.close();
      },
      function (errore) {
        if (errore.name !== "AbortError") {
          mostra("Il file", "Non sono riuscito a condividere il file: riprova.", true);
        }
      }
    );
  }

  // Se al posto del file arriva una pagina (accesso scaduto, un errore da leggere) si va lì.
  function scarica(indirizzo, opzioni, altrimenti) {
    var richiesta = {};
    pronto = richiesta;
    mostra("Sto scaricando il file…", "Un momento.", false);
    fetch(indirizzo, Object.assign({ credentials: "same-origin" }, opzioni))
      .then(function (risposta) {
        if ((risposta.headers.get("Content-Type") || "").indexOf("text/html") === 0) {
          finestra.close();
          altrimenti();
          return null;
        }
        if (!risposta.ok) {
          throw new Error("risposta");
        }
        return risposta.blob().then(function (contenuto) {
          if (pronto !== richiesta) {
            return; // finestra chiusa durante l'attesa
          }
          pronto = new File([contenuto], nome(risposta, risposta.url), { type: contenuto.type });
          mostra("Il file è pronto", pronto.name, true);
        });
      })
      .catch(function () {
        if (pronto === richiesta) {
          mostra("Il file", "Non sono riuscito a scaricare il file: controlla la connessione e riprova.", false);
        }
      });
  }

  document.addEventListener("click", function (event) {
    var link = event.target.closest("a[href]");
    if (event.defaultPrevented || !link || !portaUnFile(link.href)) {
      return;
    }
    event.preventDefault();
    scarica(link.href, {}, function () {
      location.href = link.href;
    });
  });

  // I moduli che producono un file hanno data-file sul pulsante o sul modulo.
  document.addEventListener("submit", function (event) {
    var modulo = event.target;
    var pulsante = event.submitter;
    if (event.defaultPrevented || !(modulo.matches("[data-file]") || (pulsante && pulsante.matches("[data-file]")))) {
      return;
    }
    event.preventDefault();
    var metodo = ((pulsante && pulsante.getAttribute("formmethod")) || modulo.method || "get").toLowerCase();
    var indirizzo = new URL((pulsante && pulsante.getAttribute("formaction")) || modulo.getAttribute("action") || location.href, location.href);
    var dati = new FormData(modulo, pulsante);
    var opzioni = {};
    if (metodo === "post") {
      opzioni = { method: "POST", body: dati };
    } else {
      indirizzo.search = new URLSearchParams(dati).toString();
    }
    scarica(indirizzo.href, opzioni, function () {
      // Un modulo con errori non ha prodotto nulla: lo si invia come sempre, per leggerli.
      if (pulsante && pulsante.name) {
        var campo = document.createElement("input");
        campo.type = "hidden";
        campo.name = pulsante.name;
        campo.value = pulsante.value;
        modulo.appendChild(campo);
      }
      modulo.method = metodo;
      modulo.submit();
    });
  });
})();
