from django.http import Http404, QueryDict


def _con_nul(dati: QueryDict) -> bool:
    return any("\x00" in testo for nome, valori in dati.lists() for testo in (nome, *valori))


class CaratteriNulliMiddleware:
    """Nessuna pagina ha bisogno di un carattere NUL e PostgreSQL non lo
    accetta: in un percorso o in una ricerca sarebbe un errore 500 in ogni
    pagina che lo usa in una query. Nelle pagine dell'account e per chi non ha
    fatto l'accesso vale anche per i dati inviati: il controllo dei tentativi li
    registra prima che il form li veda. Altrove risponde il form, con un messaggio.

    Va dopo sessione, utente e messaggi, che servono alla pagina 404."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        controlla_dati = not request.user.is_authenticated or request.path_info.startswith(
            "/accounts/"
        )
        if (
            "\x00" in request.path_info
            or _con_nul(request.GET)
            or (controlla_dati and _con_nul(request.POST))
        ):
            raise Http404("Indirizzo non valido.")
        return self.get_response(request)
