"""Interruttore del modulo in Impostazioni (D-72)."""

import pytest
from allauth.mfa.models import Authenticator
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.urls import get_resolver, reverse
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.anagrafica.models import IncaricoUnita
from apps.core.menu import sezioni_menu
from apps.core.models import ImpostazioniPiattaforma, TemplateEmail
from apps.organizzazione.models import Gruppo, StatoGruppoAnno
from apps.pattuglie import calendario, modulo
from apps.pattuglie.composizione import ricalcola_tutto
from apps.pattuglie.models import ComponenteOrgano, TipoCalendario

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, persona, richiesta

IMPOSTAZIONI = reverse("core:impostazioni")


def salva(client, utente, *, acceso):
    client.force_login(utente)
    dati = {"sezione": "organi-di-zona"}
    if acceso:
        dati["modulo_pattuglie_attivo"] = "on"
    return client.post(IMPOSTAZIONI, dati)


def etichette(utente):
    return {s.etichetta for s in sezioni_menu(utente)}


def test_in_una_nuova_installazione_e_spento():
    ImpostazioniPiattaforma.objects.all().delete()
    assert not modulo.attivo()
    assert not ImpostazioniPiattaforma.corrente().modulo_pattuglie_attivo


def test_da_spento_nessuna_pagina_risponde(client, segreteria):
    ada = persona("ada@example.org", codice_socio="1")
    capo = crea_capo("1", "Ada")
    capo.utente = ada
    capo.save()
    ical = reverse("pattuglie:ical", args=[calendario.crea_token(ada, TipoCalendario.ZONA)])
    assert client.get(ical).status_code == 200

    modulo.imposta(richiesta(segreteria), acceso=False)
    assert client.get(ical).status_code == 404
    assert client.get(reverse("accounts:registrazione_capo")).status_code == 404
    assert "codice socio" not in client.get(reverse("account_login")).text
    client.force_login(segreteria)
    esempi = {"pk": 1, "tipo": "riunione", "formato": "pdf", "azione": "word", "posto": "M"}
    esempi |= {"token": "x", "allegato_pk": 1}
    provate = 0
    for url in get_resolver("apps.pattuglie.urls").url_patterns:
        argomenti = {k: esempi[k] for k in url.pattern.converters}
        argomenti |= {k: esempi[k] for k in url.pattern.regex.groupindex if k in esempi}
        if url.name == "modello":
            argomenti["tipo"] = "VERBALE"
        indirizzo = reverse(f"pattuglie:{url.name}", kwargs=argomenti)
        assert client.get(indirizzo).status_code == 404, url.name
        provate += 1
    assert provate > 30


def test_menu_e_template_email(client, segreteria):
    totale = TemplateEmail.objects.count()

    def testi_delle_email():
        return client.get(IMPOSTAZIONI).text.count("/impostazioni/template-email/") - 1

    client.force_login(segreteria)
    assert "Organi di Zona" in etichette(segreteria)
    assert testi_delle_email() == totale
    assert "Registrati con il codice socio" in type(client)().get(reverse("account_login")).text

    modulo.imposta(richiesta(segreteria), acceso=False)
    assert "Organi di Zona" not in etichette(segreteria)
    assert testi_delle_email() == totale - 4
    email = TemplateEmail.objects.get(codice="pattuglie_verbale")
    pagina = reverse("core:template_email_modifica", args=[email.pk])
    assert client.get(pagina).status_code == 404


def test_i_ruoli_da_nomina_si_chiudono_e_tornano(client, segreteria, nomina):
    luca = persona("luca@example.it")
    a_mano = Ruolo.objects.create(utente=luca, tipo=Ruolo.Tipo.ISZ, settore="PC")
    capo = crea_capo("1", "Luca")
    capo.utente = luca
    capo.save()
    nomina(crea_incarico(), capo)
    aperti = Ruolo.objects.filter(utente=luca, attivo=True)
    assert set(aperti.values_list("tipo", flat=True)) == {"ISZ", "IABZ"}
    client.force_login(segreteria)
    assert "(ora 1)" in client.get(IMPOSTAZIONI).text

    assert salva(client, segreteria, acceso=False).status_code == 302
    assert list(aperti) == [a_mano]
    assert capo.nomine_zona.get().cessata_il is None

    assert salva(client, segreteria, acceso=True).status_code == 302
    assert set(aperti.values_list("tipo", flat=True)) == {"ISZ", "IABZ"}


def test_chi_ha_solo_un_ruolo_da_nomina_non_si_chiude_fuori(client, segreteria, nomina):
    rita = persona("rita@example.org", codice_socio="1")
    Authenticator.objects.create(user=rita, type=Authenticator.Type.TOTP, data={})
    capo = crea_capo("1", "Rita", sesso="F")
    capo.utente = rita
    capo.save()
    nomina(crea_comitato("Responsabile di Zona", ruolo_tipo="RDZ"), capo, "F")

    risposta = salva(client, rita, acceso=False)
    assert risposta.status_code == 200 and "Chiedi alla Segreteria" in risposta.text
    assert modulo.attivo()
    assert Ruolo.objects.filter(utente=rita, tipo="RDZ", attivo=True).exists()


def test_vietato_in_impersonificazione(segreteria):
    with pytest.raises(PermissionDenied):
        modulo.imposta(richiesta(segreteria, impersonata=True), acceso=False)
    assert modulo.attivo()


def test_le_composizioni_ripartono_quando_si_accende(segreteria, capsys):
    modulo.imposta(richiesta(segreteria), acceso=False)
    capo = crea_capo("1", "Ada")
    gruppo = Gruppo.objects.get(codice="E0133")
    StatoGruppoAnno.objects.update_or_create(
        gruppo=gruppo, anno_scout=ANNO, defaults={"attivo": True}
    )
    IncaricoUnita.objects.create(
        capo=capo,
        gruppo_servizio=gruppo,
        anno_scout=ANNO,
        branca="EG",
        funzione="CAPO_UNITA",
        nome_unita="Reparto",
        codice_unita="E1",
        origine="IMPORT",
    )
    assert ricalcola_tutto() == 0
    call_command("pattuglie_periodico")
    assert "spento" in capsys.readouterr().out
    assert not ComponenteOrgano.objects.exists()

    modulo.imposta(richiesta(segreteria), acceso=True)
    assert ComponenteOrgano.objects.get().capo == capo
    assert timezone.localdate() >= ComponenteOrgano.objects.get().dal


def test_gli_altri_ruoli_non_cambiano_l_interruttore(client):
    mcz = persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ)
    assert salva(client, mcz, acceso=False).status_code == 403
    assert modulo.attivo()


def test_i_vecchi_indirizzi_rimandano_ai_nuovi(client):
    risposta = client.get("/pattuglie/ical/abc.ics?x=1")
    assert risposta.status_code == 302 and risposta.url == "/organi-di-zona/ical/abc.ics?x=1"
    assert client.get("/pattuglie/").url == reverse("pattuglie:panoramica")
