from django.http import Http404

from . import modulo


class ModuloPattuglieMiddleware:
    """A modulo spento ogni suo URL risponde 404, link iCal compreso: un solo
    controllo, valido anche per le pagine che si aggiungeranno."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.resolver_match.app_name == "pattuglie" and not modulo.attivo():
            raise Http404("Modulo non attivo.")
        return None
