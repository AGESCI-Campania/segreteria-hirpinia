from django.urls import path

from . import views

app_name = "pattuglie"

urlpatterns = [
    path("organigramma/", views.OrganigrammaView.as_view(), name="organigramma"),
    path("organigramma/copia/", views.AnnoDuplicaView.as_view(), name="anno_duplica"),
    path("organigramma/nuovo/", views.IncaricoCreaView.as_view(), name="incarico_crea"),
    path("organigramma/<int:pk>/", views.IncaricoDettaglioView.as_view(), name="incarico"),
    path(
        "organigramma/<int:pk>/modifica/",
        views.IncaricoModificaView.as_view(),
        name="incarico_modifica",
    ),
    path(
        "organigramma/<int:pk>/elimina/",
        views.IncaricoEliminaView.as_view(),
        name="incarico_elimina",
    ),
    path("organigramma/<int:pk>/nomina/<str:posto>/", views.NominaView.as_view(), name="nomina"),
    path("organigramma/<int:pk>/capi/", views.CapiAutocompleteView.as_view(), name="cerca_capi"),
    path("nomine/<int:pk>/cessa/", views.NominaCessaView.as_view(), name="nomina_cessa"),
    path("nomine/<int:pk>/accesso/", views.NominaAccessoView.as_view(), name="nomina_accesso"),
]
