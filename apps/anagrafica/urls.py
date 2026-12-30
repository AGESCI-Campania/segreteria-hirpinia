from django.urls import path

from . import views, views_tirocinio

app_name = "anagrafica"

urlpatterns = [
    path(
        "importazioni/cruscotto/",
        views.ImportazioneCruscottoView.as_view(),
        name="importazione_cruscotto",
    ),
    path(
        "importazioni/",
        views.ImportazioneListaView.as_view(),
        name="importazione_lista",
    ),
    path(
        "importazioni/nuova/",
        views.ImportazioneAnteprimaView.as_view(),
        name="importazione_anteprima",
    ),
    path(
        "importazioni/conferma/",
        views.ImportazioneConfermaView.as_view(),
        name="importazione_conferma",
    ),
    path(
        "importazioni/<int:pk>/",
        views.ImportazioneDettaglioView.as_view(),
        name="importazione_dettaglio",
    ),
    path(
        "importazioni/<int:pk>/report/",
        views.ImportazioneReportCSVView.as_view(),
        name="importazione_report",
    ),
    path(
        "importazioni-autorizzazioni/",
        views.ImportazioneAutorizzazioniListaView.as_view(),
        name="importazione_autorizzazioni_lista",
    ),
    path(
        "importazioni-autorizzazioni/nuova/",
        views.ImportazioneAutorizzazioniAnteprimaView.as_view(),
        name="importazione_autorizzazioni_anteprima",
    ),
    path(
        "importazioni-autorizzazioni/conferma/",
        views.ImportazioneAutorizzazioniConfermaView.as_view(),
        name="importazione_autorizzazioni_conferma",
    ),
    path(
        "importazioni-autorizzazioni/<int:pk>/",
        views.ImportazioneAutorizzazioniDettaglioView.as_view(),
        name="importazione_autorizzazioni_dettaglio",
    ),
    path(
        "importazioni-autorizzazioni/<int:pk>/report/",
        views.ImportazioneAutorizzazioniReportCSVView.as_view(),
        name="importazione_autorizzazioni_report",
    ),
    path("incarichi/ricerca-capo/", views.RicercaCapoView.as_view(), name="ricerca_capo"),
    path(
        "incarichi/ricerca-soci-autocomplete/",
        views.RicercaSociAutocompleteView.as_view(),
        name="ricerca_soci_autocomplete",
    ),
    path("incarichi/assegna/", views.AssegnaIncaricoView.as_view(), name="assegna_incarico"),
    path("incarichi/<int:pk>/cessa/", views.CessaIncaricoView.as_view(), name="cessa_incarico"),
    path(
        "capi/<str:codice_socio>/incarichi/",
        views.CapoIncarichiView.as_view(),
        name="capo_incarichi",
    ),
    path(
        "gruppi/<str:codice>/incarichi/",
        views.GruppoIncarichiView.as_view(),
        name="gruppo_incarichi",
    ),
    path("senza-incarichi/", views.SenzaIncarichiView.as_view(), name="senza_incarichi"),
    path(
        "capi/<str:codice_socio>/incarico-esterno/",
        views.IncaricoEsternoView.as_view(),
        name="incarico_esterno",
    ),
    path(
        "capi/<str:codice_socio>/incarico-esterno/conferma/",
        views.IncaricoEsternoConfermaView.as_view(),
        name="incarico_esterno_conferma",
    ),
    path(
        "incarichi-esterni/<int:pk>/chiudi/",
        views.IncaricoEsternoChiudiView.as_view(),
        name="incarico_esterno_chiudi",
    ),
    path("archivio/", views.ArchivioCapiView.as_view(), name="archivio"),
    path("tirocinanti/", views_tirocinio.TirocinantiView.as_view(), name="tirocinanti"),
    path(
        "tirocinanti/esporta/",
        views_tirocinio.TirocinantiEsportaView.as_view(),
        name="tirocinanti_esporta",
    ),
    path(
        "tirocinanti/<str:codice_socio>/completato/",
        views_tirocinio.TirocinioCompletatoView.as_view(),
        name="tirocinio_completato",
    ),
    path(
        "tirocinanti/<str:codice_socio>/in-corso/",
        views_tirocinio.TirocinioInCorsoView.as_view(),
        name="tirocinio_in_corso",
    ),
    path(
        "tirocinanti/<str:codice_socio>/annulla/",
        views_tirocinio.TirocinioAnnullaView.as_view(),
        name="tirocinio_annulla",
    ),
    path(
        "tirocinanti/<str:codice_socio>/conferma/",
        views_tirocinio.TirocinioConfermaView.as_view(),
        name="tirocinio_conferma",
    ),
    path(
        "tirocinanti/<str:codice_socio>/livello/",
        views_tirocinio.TirocinioLivelloView.as_view(),
        name="tirocinio_livello",
    ),
    path("export/", views.EsportazioneAnagraficaView.as_view(), name="esportazione"),
    path(
        "export/registro/",
        views.EsportazioneAnagraficaListaView.as_view(),
        name="esportazione_lista",
    ),
]
