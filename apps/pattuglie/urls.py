from django.urls import path

from .views import organi, organigramma

app_name = "pattuglie"

urlpatterns = [
    path("", organi.PanoramicaView.as_view(), name="panoramica"),
    path("elenco/", organi.PattuglieView.as_view(), name="pattuglie"),
    path("elenco/<int:pk>/", organi.OrganoView.as_view(), name="organo"),
    path("elenco/<int:pk>/componenti/", organi.ComponentiView.as_view(), name="componenti"),
    path(
        "elenco/<int:pk>/componenti/esce/",
        organi.ComponenteEsceView.as_view(),
        name="componente_esce",
    ),
    path(
        "elenco/<int:pk>/componenti/cerca/",
        organi.ComponentiCercaView.as_view(),
        name="componenti_cerca",
    ),
    path(
        "elenco/<int:pk>/segretari/",
        organi.SegretarioNominaView.as_view(),
        name="segretario_nomina",
    ),
    path(
        "segretari/<int:pk>/revoca/",
        organi.SegretarioRevocaView.as_view(),
        name="segretario_revoca",
    ),
    path("consiglio/", organi.ConsiglioView.as_view(), name="consiglio"),
    path("comitato/", organi.ComitatoView.as_view(), name="comitato"),
    path("organigramma/", organigramma.OrganigrammaView.as_view(), name="organigramma"),
    path("organigramma/copia/", organigramma.AnnoDuplicaView.as_view(), name="anno_duplica"),
    path("organigramma/nuovo/", organigramma.IncaricoCreaView.as_view(), name="incarico_crea"),
    path("organigramma/<int:pk>/", organigramma.IncaricoDettaglioView.as_view(), name="incarico"),
    path(
        "organigramma/<int:pk>/modifica/",
        organigramma.IncaricoModificaView.as_view(),
        name="incarico_modifica",
    ),
    path(
        "organigramma/<int:pk>/elimina/",
        organigramma.IncaricoEliminaView.as_view(),
        name="incarico_elimina",
    ),
    path(
        "organigramma/<int:pk>/nomina/<str:posto>/",
        organigramma.NominaView.as_view(),
        name="nomina",
    ),
    path(
        "organigramma/<int:pk>/capi/",
        organigramma.CapiAutocompleteView.as_view(),
        name="cerca_capi",
    ),
    path("nomine/<int:pk>/cessa/", organigramma.NominaCessaView.as_view(), name="nomina_cessa"),
    path(
        "nomine/<int:pk>/accesso/", organigramma.NominaAccessoView.as_view(), name="nomina_accesso"
    ),
]
