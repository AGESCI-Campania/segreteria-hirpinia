from django.urls import path, re_path

from .views import mailing_list, organi, organigramma, persone, riunioni, statistiche, verbali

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
    path("calendario/link/", riunioni.LinkCalendarioView.as_view(), name="calendario_link"),
    path("ical/<str:token>.ics", riunioni.IcalView.as_view(), name="ical"),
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
        "calendario/<int:pk>/convoca/",
        riunioni.ConvocazioneInviaView.as_view(),
        name="convocazione_invia",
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
    path("calendario/<int:pk>/verbale/", verbali.VerbaleScriviView.as_view(), name="verbale"),
    path(
        "calendario/<int:pk>/verbale/pubblica/",
        verbali.VerbalePubblicaView.as_view(),
        name="verbale_pubblica",
    ),
    path(
        "calendario/<int:pk>/verbale/bozza/",
        verbali.VerbaleInBozzaView.as_view(),
        name="verbale_in_bozza",
    ),
    re_path(
        r"^calendario/(?P<pk>\d+)/verbale/(?P<formato>word|pdf)/$",
        verbali.VerbaleScaricaView.as_view(),
        name="verbale_scarica",
    ),
    re_path(
        r"^calendario/(?P<pk>\d+)/convocazione/(?P<formato>word|pdf)/$",
        verbali.ConvocazioneScaricaView.as_view(),
        name="convocazione_scarica",
    ),
    path(
        "calendario/<int:pk>/allegati/",
        verbali.AllegatoAggiungiView.as_view(),
        name="allegato_aggiungi",
    ),
    path(
        "calendario/<int:pk>/allegati/<int:allegato_pk>/",
        verbali.AllegatoView.as_view(),
        name="allegato",
    ),
    path("cruscotto/", statistiche.CruscottoView.as_view(), name="cruscotto"),
    path("le-mie-presenze/", statistiche.MiePresenzeView.as_view(), name="mie_presenze"),
    path(
        "elenco/<int:pk>/statistiche/",
        statistiche.StatisticheOrganoView.as_view(),
        name="statistiche_organo",
    ),
    path("mailing-list/", mailing_list.MailingListView.as_view(), name="mailing_list"),
    path(
        "mailing-list/collegamento/",
        mailing_list.CollegamentoView.as_view(),
        name="mailing_list_collegamento",
    ),
    path("mailing-list/<int:pk>/", mailing_list.ListaView.as_view(), name="mailing_list_lista"),
    path(
        "mailing-list/<int:pk>/indirizzo/",
        mailing_list.IndirizzoView.as_view(),
        name="mailing_list_indirizzo",
    ),
    path(
        "mailing-list/<int:pk>/conferma/",
        mailing_list.ConfermaView.as_view(),
        name="mailing_list_conferma",
    ),
    path(
        "mailing-list/<int:pk>/spegni/",
        mailing_list.SpegniView.as_view(),
        name="mailing_list_spegni",
    ),
    path(
        "mailing-list/<int:pk>/aggiorna/",
        mailing_list.AggiornaView.as_view(),
        name="mailing_list_aggiorna",
    ),
    path(
        "mailing-list/<int:pk>/assistenti/",
        mailing_list.AssistentiView.as_view(),
        name="mailing_list_assistenti",
    ),
    path(
        "mailing-list/<int:pk>/esclusi/",
        mailing_list.EsclusiView.as_view(),
        name="mailing_list_esclusi",
    ),
    path("modelli/", verbali.ModelliView.as_view(), name="modelli"),
    re_path(
        r"^modelli/(?P<tipo>[A-Z_]+)/(?P<azione>word|fornito|anteprima)/$",
        verbali.ModelloView.as_view(),
        name="modello",
    ),
    path("consiglio/", organi.ConsiglioView.as_view(), name="consiglio"),
    path("comitato/", organi.ComitatoView.as_view(), name="comitato"),
    path("comitato-allargato/", organi.AllargatoView.as_view(), name="allargato"),
    path("organigramma/", organigramma.OrganigrammaView.as_view(), name="organigramma"),
    path("organigramma/copia/", organigramma.AnnoDuplicaView.as_view(), name="anno_duplica"),
    path("organigramma/revisione/", persone.RevisioneView.as_view(), name="revisione"),
    path("organigramma/persone/<str:pk>/", persone.PersonaView.as_view(), name="persona"),
    path("organigramma/nuovo/", organigramma.IncaricoCreaView.as_view(), name="incarico_crea"),
    path("organigramma/nuova-delega/", organigramma.DelegaCreaView.as_view(), name="delega_crea"),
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
        "organigramma/<int:pk>/durata/",
        organigramma.DurataView.as_view(),
        name="durata",
    ),
    path(
        "organigramma/<int:pk>/capi/",
        organigramma.CapiAutocompleteView.as_view(),
        name="cerca_capi",
    ),
    path("nomine/<int:pk>/scadenza/", organigramma.ScadenzaView.as_view(), name="nomina_scadenza"),
    path("nomine/<int:pk>/cessa/", organigramma.NominaCessaView.as_view(), name="nomina_cessa"),
    path(
        "nomine/<int:pk>/accesso/", organigramma.NominaAccessoView.as_view(), name="nomina_accesso"
    ),
]
