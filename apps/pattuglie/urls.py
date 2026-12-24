from django.urls import path, re_path

from .views import organi, organigramma, riunioni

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
    path("calendario/", riunioni.CalendarioView.as_view(), name="calendario"),
    re_path(
        r"^elenco/(?P<pk>\d+)/(?P<tipo>riunione|evento)/nuovo/$",
        riunioni.AppuntamentoCreaView.as_view(),
        name="appuntamento_crea",
    ),
    path("calendario/<int:pk>/", riunioni.AppuntamentoView.as_view(), name="appuntamento"),
    path(
        "calendario/<int:pk>/modifica/",
        riunioni.AppuntamentoModificaView.as_view(),
        name="appuntamento_modifica",
    ),
    path(
        "calendario/<int:pk>/presenze/",
        riunioni.PresenzeSegnaView.as_view(),
        name="presenze_segna",
    ),
    path(
        "calendario/<int:pk>/annulla/",
        riunioni.AppuntamentoAnnullaView.as_view(),
        name="appuntamento_annulla",
    ),
    path(
        "calendario/<int:pk>/ripristina/",
        riunioni.AppuntamentoRipristinaView.as_view(),
        name="appuntamento_ripristina",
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
