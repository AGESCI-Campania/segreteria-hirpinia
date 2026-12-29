"""Import CSV BuonaStrada (§6.1, D-22, D-29, D-34): unico punto autorizzato a
scrivere Capo/CensimentoCapo/TrasferimentoCapo/Gruppo/AllowlistGruppo a partire
dal CSV anagrafico. View e comando di gestione chiamano solo `costruisci_piano`
e `applica_piano`, mai i modelli direttamente."""

from __future__ import annotations

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Ruolo, Utente
from apps.accounts.ruoli_derivati import sincronizza_ruoli_cg
from apps.organizzazione.models import AllowlistGruppo, Gruppo
from apps.organizzazione.models import Origine as OrigineGruppo

from .derivazioni import gruppi_capogruppo, ricalcola_derivati_capo
from .disattivazione import anni_di_uscita, cosa_si_chiude, disattiva, riattiva
from .models import (
    Capo,
    CensimentoCapo,
    ImportazioneCSV,
    IncaricoUnita,
    RecapitoCapo,
    TipoRecapito,
    TrasferimentoCapo,
)
from .parser.buonacaccia import AVVISO, ERRORE, AnomaliaRiga, RigaBuonaCaccia, RisultatoParsing
from .presenza import GruppiSecondoAutorizzazioni

CAMPI_DERIVATI = frozenset({"branca", "is_capogruppo", "a_disposizione"})

RUOLI_IMPORT_ANAGRAFICA = frozenset({Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ})


@dataclass
class OperazioneGruppo:
    ordinale: str
    defaults: dict


@dataclass
class OperazioneCapo:
    codice_socio: str
    defaults: dict
    # Valori multipli separati da ";" nel CSV (§6.1): il primo è già in
    # defaults["email"]/["cellulare"], qui l'elenco completo per RecapitoCapo.
    email_valori: list[str] = field(default_factory=list)
    cellulare_valori: list[str] = field(default_factory=list)


@dataclass
class OperazioneCensimento:
    codice_socio: str
    ordinale: str
    anno_scout: int
    defaults: dict
    trasferimento_da: str | None = None


@dataclass
class OperazioneAllowlist:
    ordinale: str
    email: str


@dataclass(frozen=True)
class CapoInUscita:
    """Riga dell'anteprima: chi verrà disattivato e che cosa perde (D-75)."""

    capo: Capo
    gruppo: str
    si_chiude: list[str]


@dataclass
class PianoImportazione:
    anno_scout: int
    gruppi: list[OperazioneGruppo] = field(default_factory=list)
    capi: list[OperazioneCapo] = field(default_factory=list)
    censimenti: list[OperazioneCensimento] = field(default_factory=list)
    allowlist: list[OperazioneAllowlist] = field(default_factory=list)
    capi_da_disattivare: list[str] = field(default_factory=list)
    gruppi_nel_file: set[str] = field(default_factory=set)
    anomalie: list[AnomaliaRiga] = field(default_factory=list)

    @property
    def valido(self) -> bool:
        return self.anno_scout > 0

    @property
    def in_uscita(self) -> list[CapoInUscita]:
        censimenti = (
            CensimentoCapo.objects.filter(
                capo_id__in=self.capi_da_disattivare, anno_scout__lte=self.anno_scout
            )
            .select_related("capo__utente", "gruppo")
            .order_by("capo_id", "-anno_scout")
            .distinct("capo_id")
        )
        return sorted(
            (CapoInUscita(c.capo, c.gruppo.nome, cosa_si_chiude(c.capo)) for c in censimenti),
            key=lambda r: (r.gruppo, r.capo.cognome, r.capo.nome),
        )


def _valori_multipli(grezzo: str) -> list[str]:
    """Email/cellulare nel CSV BuonaStrada possono contenere più valori
    separati da ";" per la stessa persona (§6.1). Un valore ripetuto conta una
    volta sola, nell'ordine del file."""
    return list(dict.fromkeys(v.strip() for v in grezzo.split(";") if v.strip()))


def ultima_importazione_completata(anno_scout: int) -> ImportazioneCSV | None:
    """Sola informazione per l'anteprima (§6.1): nessun blocco, il CSV non ha
    un campo data su cui basare un controllo come quello dei PDF (D-9)."""
    return ImportazioneCSV.objects.filter(anno_scout=anno_scout).order_by("-eseguita_il").first()


def costruisci_piano(risultato: RisultatoParsing) -> PianoImportazione:
    """Sola lettura: nessuna scrittura sul database."""
    if risultato.anno_scout is None:
        return PianoImportazione(anno_scout=0, anomalie=list(risultato.anomalie))

    anno = risultato.anno_scout
    anomalie = list(risultato.anomalie)

    ordinali_nel_file = {r.ordinale for r in risultato.righe}
    codici_presenti = {r.codice_socio for r in risultato.righe} | {
        a.codice_socio for a in risultato.anomalie if a.codice_socio
    }

    gruppi_esistenti = {g.codice: g for g in Gruppo.objects.filter(codice__in=ordinali_nel_file)}

    # Un trasferimento si rileva solo fra due ricerche soci (D-34): il gruppo di un
    # censimento provvisorio è quello dell'autorizzazione, non un gruppo lasciato.
    ultimo_confermato: dict[str, CensimentoCapo] = {}
    censimento_piu_recente: dict[str, CensimentoCapo] = {}
    for c in (
        CensimentoCapo.objects.filter(anno_scout__lte=anno)
        .select_related("capo", "gruppo")
        .order_by("capo_id", "-anno_scout")
    ):
        censimento_piu_recente.setdefault(c.capo_id, c)
        if not c.provvisorio:
            ultimo_confermato.setdefault(c.capo_id, c)
    usciti_dopo = {
        codice for codice, uscita in anni_di_uscita(codici_presenti).items() if uscita > anno
    }

    gruppi: dict[str, OperazioneGruppo] = {}
    capi: dict[str, OperazioneCapo] = {}
    censimenti: list[OperazioneCensimento] = []

    secondo_autorizzazioni = GruppiSecondoAutorizzazioni(anno)
    corretti: list[tuple[RigaBuonaCaccia, str]] = []

    for r in risultato.righe:
        gruppi[r.ordinale] = OperazioneGruppo(
            ordinale=r.ordinale,
            defaults={
                "nome": r.gruppo_nome,
                "email_istituzionale": r.email_gruppo,
                "indirizzo": r.indirizzo_gruppo,
                "civico": r.civico_gruppo,
                "cap": r.cap_gruppo,
                "comune": r.comune_gruppo,
                "provincia": r.provincia_gruppo,
                "telefono": r.telefono_gruppo,
                "codice_fiscale": r.codice_fiscale_gruppo,
                "parrocchia": r.parrocchia_gruppo,
                "diocesi": r.diocesi_gruppo,
                "denominazione_sociale": r.denominazione_sociale_gruppo,
            },
        )
        email_valori = _valori_multipli(r.email)
        cellulare_valori = _valori_multipli(r.cellulare)
        # Chi è uscito con la ricerca soci di un anno successivo non rientra con
        # il file di un anno precedente (D-75).
        stato: dict = (
            {} if r.codice_socio in usciti_dopo else {"attivo": True, "data_disattivazione": None}
        )
        capi[r.codice_socio] = OperazioneCapo(
            codice_socio=r.codice_socio,
            email_valori=email_valori,
            cellulare_valori=cellulare_valori,
            defaults={
                "nome": r.nome,
                "cognome": r.cognome,
                "sesso": r.sesso,
                "data_nascita": r.data_nascita,
                "comune_nascita": r.comune_nascita,
                "codice_fiscale": r.codice_fiscale,
                "nazionalita": r.nazionalita,
                "indirizzo": r.indirizzo,
                "civico": r.civico,
                "comune_residenza": r.comune_residenza,
                "provincia_residenza": r.provincia_residenza,
                "cap": r.cap,
                "email": email_valori[0] if email_valori else "",
                "cellulare": cellulare_valori[0] if cellulare_valori else "",
                "professione": r.professione,
                **stato,
            },
        )

        # A parità di anno il gruppo dell'autorizzazione vale più di quello del
        # file (D-34).
        altri = secondo_autorizzazioni.altri_gruppi(r.codice_socio, r.ordinale)
        ordinale = altri[0] if len(altri) == 1 else r.ordinale
        if ordinale != r.ordinale:
            corretti.append((r, ordinale))

        precedente = ultimo_confermato.get(r.codice_socio)
        trasferimento_da = (
            precedente.gruppo_id
            if precedente is not None and precedente.gruppo_id != ordinale
            else None
        )
        censimenti.append(
            OperazioneCensimento(
                codice_socio=r.codice_socio,
                ordinale=ordinale,
                anno_scout=anno,
                defaults={
                    "provvisorio": False,
                    "livello_foca": r.livello_foca,
                    # Vince sempre su un livello indicato a mano (D-76).
                    "livello_foca_manuale": False,
                    "comunita_socio": r.comunita_socio,
                    "status_socio": r.status_socio,
                    "ingresso_coca": r.ingresso_coca,
                    "a_disposizione": True,
                    "branca": "",
                    "is_capogruppo": False,
                },
                trasferimento_da=trasferimento_da,
            )
        )

    allowlist: list[OperazioneAllowlist] = []
    for ordinale, op in gruppi.items():
        esistente = gruppi_esistenti.get(ordinale)
        if esistente is not None and esistente.is_comitato_zona:
            continue
        email = op.defaults["email_istituzionale"].strip()
        if not email:
            anomalie.append(
                AnomaliaRiga(
                    0,
                    AVVISO,
                    "EMAIL GRUPPO",
                    f"Nessuna email istituzionale per {op.defaults['nome']}: "
                    "l'elenco degli indirizzi ammessi non è stato aggiornato.",
                    "",
                )
            )
            continue
        allowlist.append(OperazioneAllowlist(ordinale=ordinale, email=email))

    nomi_gruppi = dict(Gruppo.objects.values_list("codice", "nome")) | {
        codice: op.defaults["nome"] for codice, op in gruppi.items()
    }
    anomalie.extend(
        AnomaliaRiga(
            0,
            AVVISO,
            "Gruppo",
            f"{r.cognome} {r.nome}: il file lo indica in {nomi_gruppi[r.ordinale]}, "
            f"l'autorizzazione {anno} in {nomi_gruppi[ordinale]}. Vale l'autorizzazione.",
            r.codice_socio,
        )
        for r, ordinale in corretti
    )
    anomalie.extend(_avvisi_incarichi_da_cessare(censimenti, nomi_gruppi))

    # Non esce chi è nell'autorizzazione dello stesso anno e la ricerca soci non
    # contiene ancora, né chi risulta già presente in un anno successivo (D-75).
    in_autorizzazione = set(
        IncaricoUnita.objects.filter(anno_scout=anno, cessato_il__isnull=True).values_list(
            "capo_id", flat=True
        )
    )
    presenti_dopo = set(
        CensimentoCapo.objects.filter(anno_scout__gt=anno).values_list("capo_id", flat=True)
    )
    capi_da_disattivare = []
    for capo_id, c in censimento_piu_recente.items():
        if (
            c.gruppo_id not in ordinali_nel_file
            or capo_id in codici_presenti
            or not c.capo.attivo
            or capo_id in presenti_dopo
        ):
            continue
        if c.provvisorio and c.anno_scout == anno and capo_id in in_autorizzazione:
            anomalie.append(
                AnomaliaRiga(
                    0,
                    AVVISO,
                    "In attesa",
                    f"{c.capo}: è nell'autorizzazione di {c.gruppo.nome} ma non in questa "
                    "ricerca soci. Resta in attesa.",
                    capo_id,
                )
            )
            continue
        capi_da_disattivare.append(capo_id)

    return PianoImportazione(
        anno_scout=anno,
        gruppi=list(gruppi.values()),
        capi=list(capi.values()),
        censimenti=censimenti,
        allowlist=allowlist,
        capi_da_disattivare=capi_da_disattivare,
        gruppi_nel_file=ordinali_nel_file,
        anomalie=anomalie,
    )


def _incarichi_lasciati(op: OperazioneCensimento):
    """Incarichi dell'anno nel gruppo da cui il capo si è trasferito (D-32): sono
    di quella Comunità Capi, non della persona. Quelli in altri gruppi restano
    (D-34), e anche quelli degli anni precedenti, che sono storia."""
    return IncaricoUnita.objects.filter(
        capo_id=op.codice_socio,
        anno_scout=op.anno_scout,
        gruppo_servizio_id=op.trasferimento_da,
        cessato_il__isnull=True,
    )


def _avvisi_incarichi_da_cessare(
    censimenti: list[OperazioneCensimento], nomi_gruppi: dict[str, str]
) -> list[AnomaliaRiga]:
    return [
        AnomaliaRiga(
            0,
            AVVISO,
            "Trasferimento",
            f"Passa da {nomi_gruppi[op.trasferimento_da]} a {nomi_gruppi[op.ordinale]}: l'incarico di "
            f"{incarico.get_funzione_display()} in {incarico.codice_unita} "
            f"{incarico.nome_unita} ({nomi_gruppi[op.trasferimento_da]}) verrà chiuso.",
            op.codice_socio,
        )
        for op in censimenti
        if op.trasferimento_da
        for incarico in _incarichi_lasciati(op)
    ]


def _cessa_incarichi_lasciati(op: OperazioneCensimento, utente: Utente | None) -> int:
    cessati = _incarichi_lasciati(op).update(cessato_il=timezone.now())
    if cessati:
        ricalcola_derivati_capo(op.codice_socio, op.anno_scout)
        capo = Capo.objects.select_related("utente").get(pk=op.codice_socio)
        sincronizza_ruoli_cg(
            utente=capo.utente,
            gruppi_capogruppo=gruppi_capogruppo(op.codice_socio, op.anno_scout),
            assegnato_da=utente,
        )
    return cessati


def _anomalia(anomalie: list[AnomaliaRiga], campo: str, dettaglio: str, codice_socio: str) -> None:
    anomalie.append(AnomaliaRiga(0, ERRORE, campo, dettaglio, codice_socio))


def _salva_validato(istanza) -> None:
    istanza.full_clean()
    istanza.save()


def applica_piano(
    piano: PianoImportazione, *, file_originale, utente: Utente | None
) -> ImportazioneCSV:
    """Scrive tutto dentro un'unica transazione. Ogni scrittura è convalidata
    con `full_clean()`: un valore che non supera la validazione finisce
    nel report anomalie invece di essere scritto (anti-confabulazione), e la
    riga collegata viene esclusa senza interrompere le altre."""
    if not piano.valido:
        raise ValueError("Piano non applicabile: anno_scout non determinabile dal file.")

    with transaction.atomic():
        anomalie = list(piano.anomalie)
        conteggi = {
            "capi_nel_file": len(piano.capi),
            "gruppi_creati": 0,
            "gruppi_aggiornati": 0,
            "capi_creati": 0,
            "capi_aggiornati": 0,
            "capi_riattivati": 0,
            "censimenti_creati": 0,
            "censimenti_aggiornati": 0,
            "trasferimenti_rilevati": 0,
            "incarichi_cessati": 0,
            "allowlist_aggiornate": 0,
            "capi_disattivati": 0,
        }

        gruppi_per_codice: dict[str, Gruppo] = {}
        gruppi_falliti: set[str] = set()
        for op_gruppo in piano.gruppi:
            creato, gruppo = _upsert_gruppo(op_gruppo, anomalie)
            if gruppo is None:
                gruppi_falliti.add(op_gruppo.ordinale)
                continue
            gruppi_per_codice[op_gruppo.ordinale] = gruppo
            conteggi["gruppi_creati" if creato else "gruppi_aggiornati"] += 1

        capi_erano_attivi = {
            c.codice_socio: c.attivo
            for c in Capo.objects.filter(
                codice_socio__in=[op_capo.codice_socio for op_capo in piano.capi]
            )
        }

        capi_falliti: set[str] = set()
        capi_riattivati_ids: list[str] = []
        for op_capo in piano.capi:
            capo_prima_attivo = capi_erano_attivi.get(op_capo.codice_socio)
            _, capo = _upsert_capo(op_capo, anomalie)
            if capo is None:
                capi_falliti.add(op_capo.codice_socio)
                continue
            _sincronizza_recapiti(capo, op_capo, anomalie)
            if capo_prima_attivo is None:
                conteggi["capi_creati"] += 1
            else:
                conteggi["capi_aggiornati"] += 1
                if capo_prima_attivo is False and capo.attivo:
                    riattiva(capo, eseguita_da=utente)
                    capi_riattivati_ids.append(op_capo.codice_socio)
                    conteggi["capi_riattivati"] += 1

        importazione = ImportazioneCSV(
            file=file_originale, anno_scout=piano.anno_scout, utente=utente
        )
        importazione.save()

        for op_censimento in piano.censimenti:
            if (
                op_censimento.codice_socio in capi_falliti
                or op_censimento.ordinale in gruppi_falliti
            ):
                continue
            # Il gruppo dell'autorizzazione può non essere nel file.
            gruppo = gruppi_per_codice.get(op_censimento.ordinale) or Gruppo.objects.get(
                codice=op_censimento.ordinale
            )
            creato, censimento = _upsert_censimento(op_censimento, gruppo, anomalie)
            if censimento is None:
                continue
            conteggi["censimenti_creati" if creato else "censimenti_aggiornati"] += 1

            if (
                op_censimento.trasferimento_da
                and op_censimento.trasferimento_da not in gruppi_falliti
            ):
                TrasferimentoCapo.objects.create(
                    capo_id=op_censimento.codice_socio,
                    anno_scout=op_censimento.anno_scout,
                    gruppo_origine_id=op_censimento.trasferimento_da,
                    gruppo_destino=gruppo,
                    importazione=importazione,
                )
                conteggi["trasferimenti_rilevati"] += 1
                conteggi["incarichi_cessati"] += _cessa_incarichi_lasciati(op_censimento, utente)

        # D-31: a ogni import i derivati si ricalcolano dagli incarichi attivi.
        for capo_id in (
            IncaricoUnita.objects.filter(
                capo_id__in=[op.codice_socio for op in piano.censimenti],
                anno_scout=piano.anno_scout,
                cessato_il__isnull=True,
            )
            .order_by()
            .values_list("capo_id", flat=True)
            .distinct()
        ):
            ricalcola_derivati_capo(capo_id, piano.anno_scout)

        for op_allow in piano.allowlist:
            if op_allow.ordinale in gruppi_falliti:
                continue
            AllowlistGruppo.objects.update_or_create(
                email=op_allow.email,
                defaults={"codice_gruppo": op_allow.ordinale, "origine": OrigineGruppo.IMPORT},
            )
            conteggi["allowlist_aggiornate"] += 1

        capi_disattivati_ids = piano.capi_da_disattivare
        if capi_disattivati_ids:
            for capo in Capo.objects.filter(codice_socio__in=capi_disattivati_ids).select_related(
                "utente"
            ):
                if not disattiva(capo, eseguita_da=utente):
                    anomalie.append(
                        AnomaliaRiga(
                            0,
                            AVVISO,
                            "Account",
                            f"{capo}: è l'account con cui stai importando. Il capo è "
                            "disattivato, ma account e ruoli restano aperti.",
                            capo.codice_socio,
                        )
                    )
            conteggi["capi_disattivati"] = len(capi_disattivati_ids)

        # Trasferimenti e disattivazioni cambiano anche pattuglie e Consiglio.
        # Import locale: `pattuglie` dipende da `anagrafica`, non il contrario.
        from apps.pattuglie.composizione import ricalcola_tutto

        ricalcola_tutto()

        conteggi["anomalie_bloccanti"] = sum(1 for a in anomalie if a.livello == ERRORE)
        conteggi["avvisi"] = sum(1 for a in anomalie if a.livello == AVVISO)

        importazione.conteggi = conteggi
        importazione.anomalie = [_anomalia_a_dict(a) for a in anomalie]
        importazione.save(update_fields=["conteggi", "anomalie"])
        if capi_disattivati_ids:
            importazione.capi_disattivati.set(
                Capo.objects.filter(codice_socio__in=capi_disattivati_ids)
            )
        if capi_riattivati_ids:
            importazione.capi_riattivati.set(
                Capo.objects.filter(codice_socio__in=capi_riattivati_ids)
            )

    return importazione


def _upsert_gruppo(
    op: OperazioneGruppo, anomalie: list[AnomaliaRiga]
) -> tuple[bool, Gruppo | None]:
    try:
        with transaction.atomic():
            try:
                gruppo = Gruppo.objects.get(codice=op.ordinale)
                creato = False
                for campo, valore in op.defaults.items():
                    setattr(gruppo, campo, valore)
            except Gruppo.DoesNotExist:
                gruppo = Gruppo(codice=op.ordinale, origine=OrigineGruppo.IMPORT, **op.defaults)
                creato = True
            # full_clean() prima di save(): un valore troppo lungo o non valido deve
            # finire nel report anomalie, mai arrivare come DataError dal database
            # (get_or_create() salterebbe full_clean() sul ramo di creazione).
            _salva_validato(gruppo)
            return creato, gruppo
    except ValidationError as exc:
        _anomalia(anomalie, "Gruppo", f"{op.ordinale}: {exc}", "")
        return False, None


def _upsert_capo(op: OperazioneCapo, anomalie: list[AnomaliaRiga]) -> tuple[bool, Capo | None]:
    try:
        with transaction.atomic():
            try:
                capo = Capo.objects.get(codice_socio=op.codice_socio)
                creato = False
                for campo, valore in op.defaults.items():
                    setattr(capo, campo, valore)
            except Capo.DoesNotExist:
                capo = Capo(codice_socio=op.codice_socio, **op.defaults)
                creato = True
            _salva_validato(capo)
            return creato, capo
    except ValidationError as exc:
        _anomalia(anomalie, "Capo", str(exc), op.codice_socio)
        return False, None


def _sincronizza_recapiti(capo: Capo, op: OperazioneCapo, anomalie: list[AnomaliaRiga]) -> None:
    """Allinea RecapitoCapo ai valori del CSV corrente (§6.1): aggiunge i
    valori nuovi, rimuove quelli non più presenti. Un valore che non supera
    full_clean() finisce nel report anomalie, non nella tabella."""
    for tipo, valori in (
        (TipoRecapito.EMAIL, op.email_valori),
        (TipoRecapito.CELLULARE, op.cellulare_valori),
    ):
        capo.recapiti.filter(tipo=tipo).exclude(valore__in=valori).delete()
        esistenti = set(capo.recapiti.filter(tipo=tipo).values_list("valore", flat=True))
        for valore in valori:
            if valore in esistenti:
                continue
            recapito = RecapitoCapo(capo=capo, tipo=tipo, valore=valore)
            try:
                recapito.full_clean()
                recapito.save()
            except ValidationError as exc:
                _anomalia(anomalie, "RecapitoCapo", str(exc), capo.codice_socio)


def _upsert_censimento(
    op: OperazioneCensimento, gruppo: Gruppo, anomalie: list[AnomaliaRiga]
) -> tuple[bool, CensimentoCapo | None]:
    try:
        with transaction.atomic():
            try:
                censimento = CensimentoCapo.objects.get(
                    capo_id=op.codice_socio, anno_scout=op.anno_scout
                )
                creato = False
                for campo, valore in op.defaults.items():
                    # Sono derivati dagli incarichi, il CSV non li conosce: si
                    # azzerano solo se il capo ha cambiato gruppo (D-29).
                    if campo in CAMPI_DERIVATI and not op.trasferimento_da:
                        continue
                    setattr(censimento, campo, valore)
                censimento.gruppo = gruppo
            except CensimentoCapo.DoesNotExist:
                censimento = CensimentoCapo(
                    capo_id=op.codice_socio,
                    anno_scout=op.anno_scout,
                    gruppo=gruppo,
                    **op.defaults,
                )
                creato = True
            _salva_validato(censimento)
            return creato, censimento
    except ValidationError as exc:
        _anomalia(anomalie, "CensimentoCapo", str(exc), op.codice_socio)
        return False, None


def _anomalia_a_dict(a: AnomaliaRiga) -> dict:
    return {
        "numero_riga": a.numero_riga,
        "livello": a.livello,
        "campo": a.campo,
        "dettaglio": a.dettaglio,
        "codice_socio": a.codice_socio,
    }
