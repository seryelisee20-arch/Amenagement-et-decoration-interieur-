"""
ORCA Déco CI - Service Passerelle Mobile Money & Règles Métier (RF01-RF07).

Respecte les principes du cahier des charges :
- Les clés API et secrets webhook restent strictement côté serveur.
- Aucun code PIN ou secret client n'est accepté ni enregistré.
- Idempotence : une même clé d'idempotence ou vente déjà payée n'est jamais débitée deux fois.
- RF04 : la vente passe à `payee` uniquement après confirmation fiable du prestataire.
- RF07 : rapprochement des paiements `en_attente` et gestion des références inconnues.
"""

import hashlib
import hmac
import json
import random
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs

from .config import (
    CANAUX_VALIDES,
    CINETPAY_API_KEY,
    CINETPAY_BASE_URL,
    CINETPAY_NOTIFY_URL,
    CINETPAY_RETURN_URL,
    CINETPAY_SECRET_KEY,
    CINETPAY_SITE_ID,
    FINEOPAY_API_KEY,
    FINEOPAY_BASE_URL,
    FINEOPAY_BUSINESS_CODE,
    FINEOPAY_CALLBACK_URL,
    FINEOPAY_CHECKOUT_PATH,
    FINEOPAY_CHECKOUT_URL,
    FINEOPAY_RETURN_URL,
    FORBIDDEN_SECRET_FIELDS,
    INTERNAL_WEBHOOK_SECRET,
    MOBILE_MONEY_COUNTRIES,
    OPERATEURS_VALIDES,
    PAYSTACK_BASE_URL,
    PAYSTACK_CALLBACK_URL,
    PAYSTACK_DEFAULT_EMAIL,
    PAYSTACK_SECRET_KEY,
    PROVIDER_CREDENTIALS,
    WAVE_BENEFICIARY_PHONE,
    WAVE_ERROR_URL,
    WAVE_PAYMENT_URL,
    WAVE_SUCCESS_URL,
)
from .db import (
    get_connection,
    get_simulator_scenario,
    get_transaction,
    local_time_hms,
    utc_now_iso,
)

SCENARIOS_VALIDES = {
    "succes",
    "solde_insuffisant",
    "timeout_attente",
    "annulation_client",
    "doublon_idempotence",
    "interruption_reseau",
}


class PaymentValidationError(Exception):
    """Erreur métier / validation de requête."""

    def __init__(self, message: str, status_code: int = 400, code_erreur: str = "VALIDATION_ERROR"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code_erreur = code_erreur


def sign_webhook_payload(raw_body: bytes, secret: str = INTERNAL_WEBHOOK_SECRET) -> str:
    """Calcule la signature HMAC-SHA256 d'un payload webhook."""
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_webhook_signature(raw_body: bytes, signature: str, secret: str = INTERNAL_WEBHOOK_SECRET) -> bool:
    """Vérifie en temps constant la signature HMAC-SHA256 d'un webhook."""
    if not signature:
        return False
    expected = sign_webhook_payload(raw_body, secret)
    return hmac.compare_digest(expected, signature.strip())


def _contains_forbidden_secret(data: Any) -> Optional[str]:
    """Détecte récursivement la présence d'un champ secret client (PIN, mot de passe)."""
    if isinstance(data, dict):
        for key, val in data.items():
            if str(key).strip().lower() in FORBIDDEN_SECRET_FIELDS:
                return str(key)
            nested = _contains_forbidden_secret(val)
            if nested:
                return nested
    elif isinstance(data, list):
        for item in data:
            nested = _contains_forbidden_secret(item)
            if nested:
                return nested
    return None


def validate_mobile_money_phone(telephone: str, operateur: str) -> str:
    """
    Valide strictement le numéro Mobile Money :
    - Aucune lettre tolérée.
    - Doit correspondre à un pays disposant d'Orange Money, Wave, MTN MoMo ou Moov Money.
    - Doit respecter la longueur, les préfixes mobiles du pays et la compatibilité opérateur.
    """
    raw = str(telephone or "").strip()
    if not raw:
        raise PaymentValidationError(
            "Le numéro de téléphone Mobile Money est obligatoire.",
            status_code=400,
            code_erreur="MISSING_PHONE_NUMBER",
        )

    if re.search(r"[a-zA-ZÀ-ÿ]", raw):
        raise PaymentValidationError(
            "Le numéro de téléphone ne doit contenir aucune lettre.",
            status_code=400,
            code_erreur="INVALID_PHONE_CHARS",
        )

    # Autoriser uniquement +, chiffres, espaces, tirets et points
    if not re.fullmatch(r"\+?[\d\s.\-]+", raw):
        raise PaymentValidationError(
            "Le numéro de téléphone contient des caractères non autorisés.",
            status_code=400,
            code_erreur="INVALID_PHONE_CHARS",
        )

    compact = re.sub(r"[\s.\-]+", "", raw)
    if compact.startswith("00"):
        compact = "+" + compact[2:]

    if not compact.startswith("+"):
        raise PaymentValidationError(
            "Veuillez préciser l'indicatif du pays (ex: +225 pour la Côte d'Ivoire).",
            status_code=400,
            code_erreur="UNSUPPORTED_COUNTRY",
        )

    matched_dial = None
    for dial_code in sorted(MOBILE_MONEY_COUNTRIES.keys(), key=len, reverse=True):
        if compact.startswith(dial_code):
            matched_dial = dial_code
            break

    if not matched_dial:
        supported_list = ", ".join(
            f"{info['nom']} ({code})" for code, info in MOBILE_MONEY_COUNTRIES.items()
        )
        raise PaymentValidationError(
            f"Pays non pris en charge pour le paiement Mobile Money. Pays compatibles : {supported_list}.",
            status_code=400,
            code_erreur="UNSUPPORTED_COUNTRY",
        )

    country = MOBILE_MONEY_COUNTRIES[matched_dial]
    local_digits = compact[len(matched_dial):]

    if not local_digits.isdigit():
        raise PaymentValidationError(
            "Le numéro local ne doit contenir que des chiffres.",
            status_code=400,
            code_erreur="INVALID_PHONE_CHARS",
        )

    if len(local_digits) not in country["digits"]:
        expected = "/".join(str(d) for d in country["digits"])
        raise PaymentValidationError(
            f"Numéro invalide pour {country['nom']} ({matched_dial}) : {expected} chiffres requis (ex: {country['exemple']}).",
            status_code=400,
            code_erreur="INVALID_PHONE_LENGTH",
        )

    if not local_digits.startswith(country["mobile_prefixes"]):
        prefixes = ", ".join(country["mobile_prefixes"])
        raise PaymentValidationError(
            f"Préfixe mobile invalide pour {country['nom']} ({matched_dial}). Préfixes acceptés : {prefixes}.",
            status_code=400,
            code_erreur="INVALID_PHONE_PREFIX",
        )

    if operateur not in country["operateurs"]:
        avail = ", ".join(sorted(country["operateurs"]))
        raise PaymentValidationError(
            f"L'opérateur {operateur.upper()} n'est pas disponible pour {country['nom']} ({matched_dial}). Opérateurs disponibles : {avail}.",
            status_code=400,
            code_erreur="UNSUPPORTED_OPERATOR_COUNTRY",
        )

    op_prefixes = country.get("operator_prefixes", {}).get(operateur)
    if op_prefixes and not local_digits.startswith(op_prefixes):
        expected_p = " ou ".join(op_prefixes)
        raise PaymentValidationError(
            f"En {country['nom']}, un numéro {operateur.upper()} doit commencer par {expected_p}.",
            status_code=400,
            code_erreur="OPERATOR_PREFIX_MISMATCH",
        )

    grouped = " ".join(local_digits[i : i + 2] for i in range(0, len(local_digits), 2))
    return f"{matched_dial} {grouped}"


def _generate_refs(operateur: str) -> tuple[str, str, str, str]:
    """Génère les identifiants uniques de vente, paiement et référence externe."""
    rand4 = random.randint(1000, 9999)
    ts_suffix = str(int(time.time() * 1000))[-4:]
    vente_id = f"VNT-{ts_suffix}{rand4}"
    ref_vente = f"VNT-2026-{rand4}"
    paiement_id = f"PAY-CI-2026-{rand4}"
    prefixe = {
        "wave": "WAV-CI",
        "orange": "OM-CI",
        "mtn": "MTN-TX",
        "moov": "MOV-TX",
    }.get(operateur, "MOMO-CI")
    ref_externe = f"{prefixe}-{random.randint(10000000, 99999999)}"
    return vente_id, ref_vente, paiement_id, ref_externe


def _record_api_log(
    conn,
    method: str,
    endpoint: str,
    payload: dict[str, Any],
    response: dict[str, Any],
    code_http: int,
    paiement_id: Optional[str] = None,
    ref_vente: Optional[str] = None,
    message: str = "",
) -> None:
    conn.execute(
        """INSERT INTO audit_logs (paiement_id, ref_vente, type_evenement, method, endpoint, payload_json, response_json, code_http, heure, message, date_creation)
           VALUES (?, ?, 'API_LOG', ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            paiement_id,
            ref_vente,
            method,
            endpoint,
            json.dumps(payload, ensure_ascii=False),
            json.dumps(response, ensure_ascii=False),
            code_http,
            local_time_hms(),
            message or f"{method} {endpoint} -> {code_http}",
            utc_now_iso(),
        ),
    )


def _record_tx_step(conn, paiement_id: str, ref_vente: str, message: str) -> None:
    conn.execute(
        """INSERT INTO audit_logs (paiement_id, ref_vente, type_evenement, method, endpoint, code_http, heure, message, date_creation)
           VALUES (?, ?, 'TX_STEP', 'SYSTEM', '/internal/tx', 200, ?, ?, ?)""",
        (paiement_id, ref_vente, local_time_hms(), message, utc_now_iso()),
    )


def _decrement_stock_once(conn, articles: list[dict[str, Any]]) -> None:
    """Décrémente le stock des articles vendus sans jamais descendre sous 0."""
    for art in articles:
        prod_id = art.get("id")
        qte = int(art.get("qte") or 1)
        if prod_id and qte > 0:
            conn.execute(
                "UPDATE produits SET stock = MAX(0, stock - ?) WHERE id = ?",
                (qte, prod_id),
            )


def apply_payment_transition(
    paiement_id: str,
    nouveau_statut: str,
    code_reponse: str,
    message_log: str,
    db_path: Optional[Path] = None,
) -> tuple[dict[str, Any], bool]:
    """
    Applique une transition d'état de paiement de manière atomique et idempotente.
    Retourne `(transaction_dict, was_duplicate)`.
    """
    with get_connection(db_path) as conn:
        row = conn.execute(
            """SELECT p.id, p.vente_id, p.statut, v.ref_vente, v.statut AS statut_vente, v.articles_json
               FROM paiements p
               JOIN ventes v ON v.id = p.vente_id
               WHERE p.id = ?""",
            (paiement_id,),
        ).fetchone()

        if not row:
            raise PaymentValidationError(
                f"Transaction '{paiement_id}' introuvable. Aucune vente modifiée.",
                status_code=404,
                code_erreur="UNKNOWN_REFERENCE",
            )

        # Idempotence : si le paiement est déjà confirmé 'reussi', on ne recomptabilise pas !
        if row["statut"] == "reussi":
            _record_tx_step(
                conn,
                paiement_id,
                row["ref_vente"],
                "Réponse dupliquée ignorée (idempotence) : vente déjà marquée PAYÉE.",
            )
            tx = get_transaction(paiement_id, db_path=db_path)
            return tx, True

        now_iso = utc_now_iso()
        statut_vente = {
            "reussi": "payee",
            "en_attente": "en_attente",
            "echoue": "non_payee",
            "annule": "non_payee",
        }.get(nouveau_statut, "non_payee")

        conn.execute(
            "UPDATE paiements SET statut = ?, code_reponse = ?, date_maj = ? WHERE id = ?",
            (nouveau_statut, code_reponse, now_iso, paiement_id),
        )
        conn.execute(
            "UPDATE ventes SET statut = ? WHERE id = ?",
            (statut_vente, row["vente_id"]),
        )
        _record_tx_step(conn, paiement_id, row["ref_vente"], message_log)

        # Décrémenter le stock uniquement lors de la confirmation réussie (RF04)
        if nouveau_statut == "reussi" and row["statut_vente"] != "payee":
            articles = json.loads(row["articles_json"])
            _decrement_stock_once(conn, articles)

    tx = get_transaction(paiement_id, db_path=db_path)
    return tx, False


def initiate_payment(body: dict[str, Any], db_path: Optional[Path] = None) -> dict[str, Any]:
    """
    RF01 + RF02 + RF04 :
    Initialise une vente et sa demande de paiement Mobile Money côté serveur,
    vérifie l'idempotence et exécute l'appel au prestataire (ou simulateur).
    """
    forbidden = _contains_forbidden_secret(body)
    if forbidden:
        raise PaymentValidationError(
            f"Champ sensible interdit ('{forbidden}') : le code secret Mobile Money ne doit jamais être transmis ni enregistré.",
            status_code=400,
            code_erreur="FORBIDDEN_PIN_DATA",
        )

    operateur = str(body.get("operateur") or "").strip().lower()
    if operateur not in OPERATEURS_VALIDES:
        raise PaymentValidationError(
            f"Opérateur invalide '{operateur}'. Opérateurs acceptés : {', '.join(sorted(OPERATEURS_VALIDES))}.",
            status_code=400,
            code_erreur="INVALID_OPERATOR",
        )

    canal = str(body.get("canal") or "en_ligne").strip().lower()
    if canal not in CANAUX_VALIDES:
        raise PaymentValidationError(
            f"Canal invalide '{canal}'. Canaux acceptés : en_ligne, magasin.",
            status_code=400,
            code_erreur="INVALID_CHANNEL",
        )

    try:
        montant = int(body.get("montant", 0))
    except (TypeError, ValueError) as exc:
        raise PaymentValidationError("Le montant doit être un entier positif en FCFA.", 400, "INVALID_AMOUNT") from exc

    if montant <= 0:
        raise PaymentValidationError("Le montant doit être strictement supérieur à 0 FCFA.", 400, "INVALID_AMOUNT")

    client_in = body.get("client") or {}
    client_nom = str(client_in.get("nom") or "Client Anonyme ORCA").strip()
    raw_tel = str(client_in.get("telephone") or "").strip()
    if bool(body.get("useHostedCheckout")) and not raw_tel:
        client_tel = "Saisi sur FineoPay"
    else:
        client_tel = validate_mobile_money_phone(raw_tel, operateur)
    client_adresse = str(client_in.get("adresse") or "Marcory, Abidjan").strip()
    articles = body.get("articles") or []
    vendeur = str(
        body.get("vendeur")
        or ("Mr Kore (Caisse Magasin Marcory)" if canal == "magasin" else "Boutique Web ORCA Déco")
    )

    scenario = str(body.get("scenario") or get_simulator_scenario(db_path=db_path)).strip().lower()
    if scenario not in SCENARIOS_VALIDES:
        scenario = "succes"

    # Vérifier les credentials serveur (sans jamais les renvoyer au client)
    _provider_creds = PROVIDER_CREDENTIALS[operateur]
    provider_url = f"{_provider_creds['base_url']}/payments/initiate"

    requested_ref_vente = body.get("refVente")
    idempotency_key = body.get("idempotencyKey")

    # 1) Contrôle d'idempotence sur clé ou référence de vente déjà réglée
    with get_connection(db_path) as conn:
        if idempotency_key:
            dup_key_row = conn.execute(
                "SELECT id FROM paiements WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if dup_key_row:
                existing_tx = get_transaction(dup_key_row["id"], db_path=db_path)
                resp_dup = {
                    "succes": False,
                    "duplicate": True,
                    "code": 409,
                    "erreur": "Requête dupliquée interceptée : cette clé d'idempotence a déjà été traitée.",
                    "transaction": existing_tx,
                }
                _record_api_log(
                    conn,
                    "POST",
                    provider_url,
                    {"idempotency_key": idempotency_key, "amount": montant},
                    {"status": "REJECTED_DUPLICATE", "payment_id": dup_key_row["id"]},
                    409,
                    paiement_id=dup_key_row["id"],
                    ref_vente=existing_tx["refVente"] if existing_tx else None,
                    message="Doublon intercepté via clé d'idempotence",
                )
                return resp_dup

        if requested_ref_vente:
            paid_row = conn.execute(
                """SELECT p.id FROM paiements p
                   JOIN ventes v ON v.id = p.vente_id
                   WHERE v.ref_vente = ? AND p.statut = 'reussi'""",
                (requested_ref_vente,),
            ).fetchone()
            if paid_row:
                existing_tx = get_transaction(paid_row["id"], db_path=db_path)
                resp_dup = {
                    "succes": False,
                    "duplicate": True,
                    "code": 409,
                    "erreur": f"La vente {requested_ref_vente} est déjà payée. Double débit bloqué.",
                    "transaction": existing_tx,
                }
                _record_api_log(
                    conn,
                    "POST",
                    provider_url,
                    {"internal_reference": requested_ref_vente, "amount": montant},
                    {"status": "ALREADY_PAID", "payment_id": paid_row["id"]},
                    409,
                    paiement_id=paid_row["id"],
                    ref_vente=requested_ref_vente,
                    message="Double paiement bloqué sur vente déjà payée",
                )
                return resp_dup

        # 2) Créer Client + Vente + Paiement initial (en_attente)
        vente_id, gen_ref_vente, paiement_id, ref_externe = _generate_refs(operateur)
        ref_vente = requested_ref_vente or gen_ref_vente
        while conn.execute("SELECT 1 FROM ventes WHERE ref_vente = ?", (ref_vente,)).fetchone():
            vente_id, ref_vente, paiement_id, ref_externe = _generate_refs(operateur)

        idem_key = idempotency_key or f"IDEM-{ref_vente}-{montant}"
        client_id = f"CLI-{random.randint(10000, 99999)}"
        now_iso = utc_now_iso()

        conn.execute(
            "INSERT INTO clients (id, nom, telephone, adresse) VALUES (?, ?, ?, ?)",
            (client_id, client_nom, client_tel, client_adresse),
        )
        conn.execute(
            """INSERT INTO ventes (id, ref_vente, client_id, vendeur, canal, montant, date_creation, statut, articles_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'en_attente', ?)""",
            (
                vente_id,
                ref_vente,
                client_id,
                vendeur,
                canal,
                montant,
                now_iso,
                json.dumps(articles, ensure_ascii=False),
            ),
        )
        conn.execute(
            """INSERT INTO paiements (id, vente_id, operateur, montant, statut, ref_externe, code_reponse, idempotency_key, date_creation, date_maj)
               VALUES (?, ?, ?, ?, 'en_attente', ?, '202_PENDING', ?, ?, ?)""",
            (paiement_id, vente_id, operateur, montant, ref_externe, idem_key, now_iso, now_iso),
        )
        beneficiaire = WAVE_BENEFICIARY_PHONE if operateur == "wave" else None
        step_msg = f"Demande de paiement émise ({montant:,} FCFA via {operateur.upper()})".replace(",", " ")
        if beneficiaire:
            step_msg += f" vers {beneficiaire}"
        _record_tx_step(
            conn,
            paiement_id,
            ref_vente,
            step_msg,
        )
        req_payload = {
            "internal_reference": ref_vente,
            "payment_id": paiement_id,
            "amount": montant,
            "currency": "XOF",
            "client_msisdn": client_tel,
            "idempotency_key": idem_key,
        }
        if beneficiaire:
            req_payload["beneficiary_msisdn"] = beneficiaire
        _record_api_log(
            conn,
            "POST",
            provider_url,
            req_payload,
            {"status": "PENDING_USER_AUTH", "operator_ref": ref_externe, **({"beneficiary_msisdn": beneficiaire} if beneficiaire else {})},
            202,
            paiement_id=paiement_id,
            ref_vente=ref_vente,
        )

    # 3) Si Paystack, CinetPay v2, FineoPay ou Wave Business API est configuré, préparer l'URL de redirection hébergée
    paystack_launch_url = None
    cinetpay_launch_url = None
    fineopay_launch_url = None
    wave_launch_url = None
    fineopay_link_url = None
    if scenario in ("succes", "timeout_attente"):
        paystack_launch_url = _try_create_paystack_checkout(
            paiement_id=paiement_id,
            ref_vente=ref_vente,
            montant=montant,
            operateur=operateur,
            client_nom=client_nom,
            client_tel=client_tel,
            db_path=db_path,
        )
        if not paystack_launch_url:
            cinetpay_launch_url = _try_create_cinetpay_checkout(
                paiement_id=paiement_id,
                ref_vente=ref_vente,
                montant=montant,
                operateur=operateur,
                client_nom=client_nom,
                client_tel=client_tel,
                db_path=db_path,
            )
        if not paystack_launch_url and not cinetpay_launch_url:
            fineopay_launch_url = _try_create_fineopay_checkout(
                paiement_id=paiement_id,
                ref_vente=ref_vente,
                montant=montant,
                operateur=operateur,
                db_path=db_path,
            )
        if not paystack_launch_url and not cinetpay_launch_url and not fineopay_launch_url and operateur == "wave":
            wave_launch_url = _try_create_wave_checkout_session(
                paiement_id=paiement_id,
                ref_vente=ref_vente,
                montant=montant,
                db_path=db_path,
            )
        if (
            not paystack_launch_url
            and not cinetpay_launch_url
            and not fineopay_launch_url
            and not wave_launch_url
            and FINEOPAY_CHECKOUT_URL
            and (scenario == "timeout_attente" or bool(body.get("useHostedCheckout")))
        ):
            fineopay_link_url = FINEOPAY_CHECKOUT_URL

    launch_url = paystack_launch_url or cinetpay_launch_url or fineopay_launch_url or wave_launch_url or fineopay_link_url
    # Dès qu'une passerelle externe hébergée prend le relais, la transaction reste EN ATTENTE
    # jusqu'au callback serveur certifié (jamais marquée payée avant confirmation réelle).
    effective_scenario = "timeout_attente" if launch_url else scenario

    res = _resolve_gateway_scenario(paiement_id, ref_vente, ref_externe, operateur, montant, effective_scenario, provider_url, db_path)
    if paystack_launch_url:
        res["launchUrl"] = paystack_launch_url
        res["providerGateway"] = "paystack"
    elif cinetpay_launch_url:
        res["launchUrl"] = cinetpay_launch_url
        res["providerGateway"] = "cinetpay"
    elif fineopay_launch_url:
        res["launchUrl"] = fineopay_launch_url
        res["providerGateway"] = "fineopay"
    elif wave_launch_url:
        res["launchUrl"] = wave_launch_url
        res["providerGateway"] = "wave_direct"
    elif fineopay_link_url:
        res["launchUrl"] = fineopay_link_url
        res["providerGateway"] = "fineopay_link"
    else:
        res["providerGateway"] = "sandbox"
    if operateur == "wave":
        res["waveLaunchUrl"] = launch_url
    return res


def _try_create_paystack_checkout(
    paiement_id: str,
    ref_vente: str,
    montant: int,
    operateur: str,
    client_nom: str = "Client ORCA",
    client_tel: str = "",
    db_path: Optional[Path] = None,
) -> Optional[str]:
    """
    Initialise une session Paystack Checkout (POST /transaction/initialize) pour la Côte d'Ivoire (XOF).
    Note : Paystack attend les montants XOF multipliés par 100 (sous-unité).
    """
    if not PAYSTACK_SECRET_KEY:
        return None

    url = f"{PAYSTACK_BASE_URL}/transaction/initialize"
    sep = "&" if "?" in PAYSTACK_CALLBACK_URL else "?"
    payload = {
        "email": PAYSTACK_DEFAULT_EMAIL,
        "amount": int(montant) * 100,
        "currency": "XOF",
        "reference": paiement_id,
        "callback_url": f"{PAYSTACK_CALLBACK_URL}{sep}tx={paiement_id}",
        "channels": ["mobile_money"],
        "metadata": {
            "paiement_id": paiement_id,
            "ref_vente": ref_vente,
            "operateur": operateur,
            "client_nom": client_nom,
            "client_tel": client_tel,
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {PAYSTACK_SECRET_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "ORCA-Deco-CI/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        nested = data.get("data") if isinstance(data.get("data"), dict) else {}
        launch_url = nested.get("authorization_url") or data.get("authorization_url")
        with get_connection(db_path) as conn:
            if launch_url:
                conn.execute(
                    "UPDATE paiements SET ref_externe = ? WHERE id = ?",
                    (paiement_id, paiement_id),
                )
            _record_api_log(
                conn,
                "POST",
                url,
                {"reference": paiement_id, "amount_subunits": payload["amount"], "currency": "XOF"},
                {"status": data.get("status"), "authorization_url": launch_url},
                200 if launch_url else 400,
                paiement_id=paiement_id,
                ref_vente=ref_vente,
            )
        return launch_url
    except Exception as exc:
        with get_connection(db_path) as conn:
            _record_api_log(
                conn,
                "POST",
                url,
                {"reference": paiement_id, "amount_subunits": payload["amount"]},
                {"error": str(exc)},
                502,
                paiement_id=paiement_id,
                ref_vente=ref_vente,
            )
        return None


def _try_create_cinetpay_checkout(
    paiement_id: str,
    ref_vente: str,
    montant: int,
    operateur: str,
    client_nom: str = "Client ORCA",
    client_tel: str = "",
    db_path: Optional[Path] = None,
) -> Optional[str]:
    """
    Initialise une session de paiement officielle CinetPay API v2 (POST /v2/payment)
    si CINETPAY_API_KEY et CINETPAY_SITE_ID sont configurés côté serveur.
    """
    if not CINETPAY_API_KEY or not CINETPAY_SITE_ID:
        return None

    url = f"{CINETPAY_BASE_URL}/payment"
    cinetpay_tx_id = re.sub(r"[^A-Za-z0-9]", "", paiement_id)
    sep = "&" if "?" in CINETPAY_RETURN_URL else "?"
    payload: dict[str, Any] = {
        "apikey": CINETPAY_API_KEY,
        "site_id": CINETPAY_SITE_ID,
        "transaction_id": cinetpay_tx_id,
        "amount": int(montant),
        "currency": "XOF",
        "description": f"Commande {ref_vente} - ORCA Deco CI",
        "notify_url": CINETPAY_NOTIFY_URL,
        "return_url": f"{CINETPAY_RETURN_URL}{sep}tx={paiement_id}",
        "channels": "MOBILE_MONEY",
        "lang": "fr",
        "metadata": paiement_id,
        "customer_name": client_nom or "Client",
        "customer_surname": "ORCA Deco",
    }
    clean_phone = re.sub(r"[^+\d]", "", client_tel or "")
    if clean_phone:
        payload["customer_phone_number"] = clean_phone

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        nested = data.get("data") if isinstance(data.get("data"), dict) else {}
        launch_url = nested.get("payment_url") or data.get("payment_url")
        with get_connection(db_path) as conn:
            if launch_url:
                conn.execute(
                    "UPDATE paiements SET ref_externe = ? WHERE id = ?",
                    (cinetpay_tx_id, paiement_id),
                )
            _record_api_log(
                conn,
                "POST",
                url,
                {"transaction_id": cinetpay_tx_id, "amount": int(montant), "channels": "MOBILE_MONEY"},
                {"code": data.get("code"), "payment_url": launch_url},
                200 if launch_url else 400,
                paiement_id=paiement_id,
                ref_vente=ref_vente,
            )
        return launch_url
    except Exception as exc:
        with get_connection(db_path) as conn:
            _record_api_log(
                conn,
                "POST",
                url,
                {"transaction_id": cinetpay_tx_id, "amount": int(montant)},
                {"error": str(exc)},
                502,
                paiement_id=paiement_id,
                ref_vente=ref_vente,
            )
        return None


def _try_create_fineopay_checkout(
    paiement_id: str,
    ref_vente: str,
    montant: int,
    operateur: str,
    db_path: Optional[Path] = None,
) -> Optional[str]:
    """
    Crée un lien de paiement officiel FineoPay (POST /api/v1/business/dev/checkout-link)
    si FINEOPAY_BUSINESS_CODE et FINEOPAY_API_KEY sont configurés côté serveur.
    """
    if not FINEOPAY_BUSINESS_CODE or not FINEOPAY_API_KEY:
        return None

    path = FINEOPAY_CHECKOUT_PATH if FINEOPAY_CHECKOUT_PATH.startswith("/") else f"/{FINEOPAY_CHECKOUT_PATH}"
    url = f"{FINEOPAY_BASE_URL}{path}"
    sep = "&" if "?" in FINEOPAY_RETURN_URL else "?"
    payload = {
        "title": f"ORCA Déco CI - {ref_vente}",
        "amount": int(montant),
        "currency": "XOF",
        "description": f"Commande {ref_vente} ({operateur.upper()}) - ORCA Déco CI",
        "syncRef": paiement_id,
        "callbackUrl": FINEOPAY_CALLBACK_URL,
        "returnUrl": f"{FINEOPAY_RETURN_URL}{sep}tx={paiement_id}",
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "businessCode": FINEOPAY_BUSINESS_CODE,
            "apiKey": FINEOPAY_API_KEY,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        nested = data.get("data") if isinstance(data.get("data"), dict) else {}
        launch_url = (
            data.get("checkoutLink")
            or nested.get("checkoutLink")
            or data.get("checkout_url")
            or nested.get("checkout_url")
            or data.get("url")
            or nested.get("url")
        )
        ext_ref = nested.get("reference") or data.get("reference") or nested.get("id") or data.get("id")
        if ext_ref:
            with get_connection(db_path) as conn:
                conn.execute(
                    "UPDATE paiements SET ref_externe = ? WHERE id = ?",
                    (str(ext_ref), paiement_id),
                )
        with get_connection(db_path) as conn:
            _record_api_log(
                conn,
                "POST",
                url,
                {"title": payload["title"], "amount": montant, "syncRef": paiement_id},
                {"checkoutLink": launch_url, "reference": ext_ref},
                200,
                paiement_id=paiement_id,
                ref_vente=ref_vente,
            )
        return launch_url
    except Exception as exc:
        with get_connection(db_path) as conn:
            _record_api_log(
                conn,
                "POST",
                url,
                {"title": payload["title"], "amount": montant, "syncRef": paiement_id},
                {"error": str(exc)},
                502,
                paiement_id=paiement_id,
                ref_vente=ref_vente,
            )
        return None


def _try_create_wave_checkout_session(
    paiement_id: str,
    ref_vente: str,
    montant: int,
    db_path: Optional[Path] = None,
) -> Optional[str]:
    """
    Crée une session officielle Wave Checkout (POST /v1/checkout/sessions) si une vraie clé
    Wave Business est configurée, ou retourne WAVE_PAYMENT_URL s'il est défini.
    """
    if WAVE_PAYMENT_URL:
        sep = "&" if "?" in WAVE_PAYMENT_URL else "?"
        return f"{WAVE_PAYMENT_URL}{sep}amount={montant}&reference={ref_vente}"

    api_key = PROVIDER_CREDENTIALS["wave"]["api_key"]
    if not api_key or api_key == "wave_ci_sandbox_key_server_only":
        return None

    url = "https://api.wave.com/v1/checkout/sessions"
    payload = {
        "amount": str(montant),
        "currency": "XOF",
        "error_url": WAVE_ERROR_URL,
        "success_url": WAVE_SUCCESS_URL,
        "client_reference": ref_vente,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        launch_url = data.get("wave_launch_url") or data.get("checkout_url")
        wave_session_id = data.get("id")
        if wave_session_id:
            with get_connection(db_path) as conn:
                conn.execute(
                    "UPDATE paiements SET ref_externe = ? WHERE id = ?",
                    (wave_session_id, paiement_id),
                )
                _record_api_log(
                    conn,
                    "POST",
                    url,
                    {"client_reference": ref_vente, "amount": str(montant)},
                    {"id": wave_session_id, "wave_launch_url": launch_url},
                    resp.status,
                    paiement_id=paiement_id,
                    ref_vente=ref_vente,
                )
        return launch_url
    except Exception as exc:
        with get_connection(db_path) as conn:
            _record_api_log(
                conn,
                "POST",
                url,
                {"client_reference": ref_vente, "amount": str(montant)},
                {"error": str(exc)},
                502,
                paiement_id=paiement_id,
                ref_vente=ref_vente,
            )
        return None


def _resolve_gateway_scenario(
    paiement_id: str,
    ref_vente: str,
    ref_externe: str,
    operateur: str,
    montant: int,
    scenario: str,
    provider_url: str,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Simule la réponse de l'API prestataire ou du webhook signé."""
    if scenario == "doublon_idempotence":
        reponse = {
            "status": "REJECTED_DUPLICATE",
            "message": "Cette vente a déjà fait l’objet d’un règlement confirmé. Double débit bloqué.",
            "transaction_id": paiement_id,
            "ref_externe": ref_externe,
        }
        with get_connection(db_path) as conn:
            _record_api_log(conn, "POST", provider_url, {"payment_id": paiement_id}, reponse, 409, paiement_id, ref_vente)
        tx, _ = apply_payment_transition(
            paiement_id,
            "annule",
            "409_DUPLICATE_REQUEST",
            "Tentative de doublon interceptée : le paiement n’est pas comptabilisé deux fois.",
            db_path=db_path,
        )
        return {"succes": False, "duplicate": True, "code": 409, "erreur": reponse["message"], "transaction": tx}

    if scenario == "succes":
        webhook_payload = {
            "event": "payment.succeeded",
            "status": "SUCCESS",
            "payment_id": paiement_id,
            "operator_transaction_id": ref_externe,
            "amount_settled": montant,
            "currency": "XOF",
            "timestamp": utc_now_iso(),
        }
        if operateur == "wave":
            webhook_payload["beneficiary_msisdn"] = WAVE_BENEFICIARY_PHONE
        signature = sign_webhook_payload(json.dumps(webhook_payload, sort_keys=True).encode("utf-8"))
        with get_connection(db_path) as conn:
            _record_api_log(
                conn,
                "WEBHOOK",
                "/api/v1/webhooks/momo",
                {"signature_hmac": signature[:16] + "...", "payment_id": paiement_id},
                webhook_payload,
                200,
                paiement_id,
                ref_vente,
            )
        tx, _ = apply_payment_transition(
            paiement_id,
            "reussi",
            "200_SUCCESS",
            f"Paiement validé par {operateur.upper()}. Vente confirmée et marquée PAYÉE.",
            db_path=db_path,
        )
        return {"succes": True, "code": 200, "reponse": webhook_payload, "transaction": tx}

    if scenario == "solde_insuffisant":
        reponse = {
            "status": "FAILED",
            "error_code": "ERR_INSUFFICIENT_FUNDS",
            "message": "Solde du compte Mobile Money insuffisant pour finaliser l’achat.",
            "operator_transaction_id": ref_externe,
        }
        with get_connection(db_path) as conn:
            _record_api_log(conn, "WEBHOOK", "/api/v1/webhooks/momo", {"payment_id": paiement_id}, reponse, 402, paiement_id, ref_vente)
        tx, _ = apply_payment_transition(
            paiement_id,
            "echoue",
            "402_INSUFFICIENT_FUNDS",
            "Échec du débit : Solde insuffisant. La vente reste NON PAYÉE.",
            db_path=db_path,
        )
        return {"succes": False, "code": 402, "erreur": reponse["message"], "transaction": tx}

    if scenario == "annulation_client":
        reponse = {
            "status": "CANCELLED",
            "error_code": "USER_REJECTED",
            "message": "L’utilisateur a refusé la transaction sur son téléphone mobile.",
            "operator_transaction_id": ref_externe,
        }
        with get_connection(db_path) as conn:
            _record_api_log(conn, "WEBHOOK", "/api/v1/webhooks/momo", {"payment_id": paiement_id}, reponse, 403, paiement_id, ref_vente)
        tx, _ = apply_payment_transition(
            paiement_id,
            "annule",
            "403_USER_REJECTED",
            "Transaction annulée par l’acheteur sur son smartphone. La vente reste NON PAYÉE.",
            db_path=db_path,
        )
        return {"succes": False, "code": 403, "erreur": reponse["message"], "transaction": tx}

    if scenario == "interruption_reseau":
        reponse = {
            "status": "TIMEOUT",
            "error_code": "NETWORK_DROPPED",
            "message": "Connexion interrompue : délai d’attente dépassé sans confirmation de l’opérateur.",
        }
        with get_connection(db_path) as conn:
            _record_api_log(conn, "GET", f"{provider_url}/{ref_externe}/status", {"payment_id": paiement_id}, reponse, 504, paiement_id, ref_vente)
        tx, _ = apply_payment_transition(
            paiement_id,
            "en_attente",
            "504_TIMEOUT",
            "Connexion interrompue : Statut non supposé réussi. Conservé EN ATTENTE pour vérification ultérieure.",
            db_path=db_path,
        )
        return {"succes": False, "attente": True, "code": 504, "erreur": reponse["message"], "transaction": tx}

    # timeout_attente
    reponse = {
        "status": "PENDING",
        "message": "Le client n’a pas encore validé son code secret. Statut conservé EN ATTENTE.",
        "operator_transaction_id": ref_externe,
    }
    with get_connection(db_path) as conn:
        _record_api_log(conn, "GET", f"{provider_url}/{ref_externe}/status", {"payment_id": paiement_id}, reponse, 202, paiement_id, ref_vente)
    tx, _ = apply_payment_transition(
        paiement_id,
        "en_attente",
        "202_PENDING_CLIENT",
        "Le client n’a pas encore validé son code secret. Statut conservé EN ATTENTE.",
        db_path=db_path,
    )
    return {"succes": False, "attente": True, "code": 202, "erreur": reponse["message"], "reponse": reponse, "transaction": tx}


def handle_webhook(raw_body: bytes, signature: str, db_path: Optional[Path] = None) -> dict[str, Any]:
    """
    Reçoit un callback webhook signé d'un prestataire Mobile Money.
    Vérifie la signature HMAC-SHA256, rejette les références inconnues (404),
    et garantit l'idempotence si le webhook est reçu plusieurs fois.
    """
    if not verify_webhook_signature(raw_body, signature):
        raise PaymentValidationError(
            "Signature HMAC webhook invalide ou manquante.",
            status_code=401,
            code_erreur="INVALID_WEBHOOK_SIGNATURE",
        )

    try:
        data = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PaymentValidationError("Payload webhook JSON invalide.", 400, "INVALID_JSON") from exc

    forbidden = _contains_forbidden_secret(data)
    if forbidden:
        raise PaymentValidationError(
            f"Donnée sensible interdite ('{forbidden}') dans le webhook.",
            status_code=400,
            code_erreur="FORBIDDEN_PIN_DATA",
        )

    ref = data.get("payment_id") or data.get("operator_transaction_id")
    if not ref:
        raise PaymentValidationError("Référence de paiement absente du webhook.", 400, "MISSING_REFERENCE")

    tx = get_transaction(str(ref), db_path=db_path)
    if not tx:
        with get_connection(db_path) as conn:
            _record_api_log(
                conn,
                "WEBHOOK",
                "/api/v1/webhooks/momo",
                {"ref": ref},
                {"error": "UNKNOWN_REFERENCE", "message": "Aucune vente modifiée"},
                404,
                message=f"Webhook reçu pour référence inconnue {ref}",
            )
        raise PaymentValidationError(
            f"Référence inconnue '{ref}'. Aucune vente non correspondante n’a été modifiée.",
            status_code=404,
            code_erreur="UNKNOWN_REFERENCE",
        )

    status_raw = str(data.get("status") or "").upper()
    mapping = {
        "SUCCESS": ("reussi", "200_WEBHOOK_SUCCESS", f"Webhook certifié : paiement {tx['operateur'].upper()} confirmé."),
        "FAILED": ("echoue", "402_WEBHOOK_FAILED", "Webhook certifié : paiement refusé par le prestataire."),
        "CANCELLED": ("annule", "403_WEBHOOK_CANCELLED", "Webhook certifié : paiement annulé."),
        "PENDING": ("en_attente", "202_WEBHOOK_PENDING", "Webhook : transaction toujours en attente."),
    }
    if status_raw not in mapping:
        raise PaymentValidationError(f"Statut webhook non supporté : {status_raw}", 400, "INVALID_STATUS")

    nouveau_statut, code_rep, msg = mapping[status_raw]
    updated_tx, was_duplicate = apply_payment_transition(tx["id"], nouveau_statut, code_rep, msg, db_path=db_path)

    with get_connection(db_path) as conn:
        _record_api_log(
            conn,
            "WEBHOOK",
            "/api/v1/webhooks/momo",
            {"payment_id": tx["id"], "status": status_raw},
            {"acknowledged": True, "already_processed": was_duplicate, "statut_final": updated_tx["statut"]},
            200,
            paiement_id=tx["id"],
            ref_vente=tx["refVente"],
        )

    return {
        "acknowledged": True,
        "already_processed": was_duplicate,
        "transaction": updated_tx,
    }


def handle_fineopay_callback(
    raw_body: bytes,
    headers: dict[str, str],
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Reçoit le callback serveur-à-serveur de FineoPay (POST /api/v1/webhooks/fineopay).
    Ne fait jamais confiance à la redirection navigateur du client.
    """
    try:
        data = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PaymentValidationError("Payload callback FineoPay invalide.", 400, "INVALID_JSON") from exc

    if not isinstance(data, dict):
        raise PaymentValidationError("Le payload FineoPay doit être un objet JSON.", 400, "INVALID_JSON_OBJECT")

    forbidden = _contains_forbidden_secret(data)
    if forbidden:
        raise PaymentValidationError(
            f"Donnée sensible interdite ('{forbidden}') dans le callback FineoPay.",
            status_code=400,
            code_erreur="FORBIDDEN_PIN_DATA",
        )

    headers_lower = {str(k).lower(): str(v).strip() for k, v in headers.items()}
    if FINEOPAY_BUSINESS_CODE:
        req_bcode = (
            headers_lower.get("businesscode")
            or headers_lower.get("x-business-code")
            or str(data.get("businessCode") or "").strip()
        )
        if req_bcode != FINEOPAY_BUSINESS_CODE:
            raise PaymentValidationError(
                "Identifiant businessCode FineoPay invalide ou absent.",
                status_code=401,
                code_erreur="INVALID_FINEOPAY_BUSINESS_CODE",
            )

    nested = data.get("data") if isinstance(data.get("data"), dict) else {}
    ref = (
        data.get("syncRef")
        or nested.get("syncRef")
        or data.get("payment_id")
        or data.get("reference")
        or nested.get("reference")
    )
    if not ref:
        raise PaymentValidationError("Référence (syncRef/reference) absente du callback FineoPay.", 400, "MISSING_REFERENCE")

    tx = get_transaction(str(ref), db_path=db_path)
    if not tx:
        raise PaymentValidationError(
            f"Référence FineoPay inconnue '{ref}'. Aucune vente modifiée.",
            status_code=404,
            code_erreur="UNKNOWN_REFERENCE",
        )

    status_raw = str(data.get("status") or nested.get("status") or data.get("event") or "").strip().upper()
    mapping = {
        "PAID": ("reussi", "200_FINEOPAY_PAID", "Callback FineoPay certifié : paiement confirmé."),
        "SUCCESS": ("reussi", "200_FINEOPAY_SUCCESS", "Callback FineoPay certifié : paiement confirmé."),
        "SUCCESSFUL": ("reussi", "200_FINEOPAY_SUCCESSFUL", "Callback FineoPay certifié : paiement confirmé."),
        "COMPLETED": ("reussi", "200_FINEOPAY_COMPLETED", "Callback FineoPay certifié : paiement confirmé."),
        "PAYMENT.SUCCESS": ("reussi", "200_FINEOPAY_SUCCESS", "Callback FineoPay certifié : paiement confirmé."),
        "FAILED": ("echoue", "402_FINEOPAY_FAILED", "Callback FineoPay : paiement refusé."),
        "FAIL": ("echoue", "402_FINEOPAY_FAILED", "Callback FineoPay : paiement refusé."),
        "REJECTED": ("echoue", "402_FINEOPAY_REJECTED", "Callback FineoPay : paiement rejeté."),
        "CANCELLED": ("annule", "403_FINEOPAY_CANCELLED", "Callback FineoPay : paiement annulé."),
        "CANCELED": ("annule", "403_FINEOPAY_CANCELLED", "Callback FineoPay : paiement annulé."),
        "EXPIRED": ("annule", "403_FINEOPAY_EXPIRED", "Callback FineoPay : session expirée."),
        "PENDING": ("en_attente", "202_FINEOPAY_PENDING", "Callback FineoPay : transaction en attente."),
    }
    if status_raw not in mapping:
        raise PaymentValidationError(f"Statut FineoPay non supporté : {status_raw}", 400, "INVALID_STATUS")

    nouveau_statut, code_rep, msg = mapping[status_raw]
    updated_tx, was_duplicate = apply_payment_transition(tx["id"], nouveau_statut, code_rep, msg, db_path=db_path)

    with get_connection(db_path) as conn:
        _record_api_log(
            conn,
            "WEBHOOK",
            "/api/v1/webhooks/fineopay",
            {"syncRef": tx["id"], "status": status_raw},
            {"acknowledged": True, "already_processed": was_duplicate, "statut_final": updated_tx["statut"]},
            200,
            paiement_id=tx["id"],
            ref_vente=tx["refVente"],
        )

    return {
        "acknowledged": True,
        "provider": "fineopay",
        "already_processed": was_duplicate,
        "transaction": updated_tx,
    }


def _verify_cinetpay_transaction(
    cinetpay_tx_id: str,
    paiement_id: str,
    ref_vente: str,
    db_path: Optional[Path] = None,
) -> tuple[str, dict[str, Any]]:
    """
    Interroge directement POST /v2/payment/check sur CinetPay pour connaître le statut réel
    sans jamais faire confiance aux paramètres non vérifiés du navigateur ou du webhook brut.
    """
    url = f"{CINETPAY_BASE_URL}/payment/check"
    payload = {
        "apikey": CINETPAY_API_KEY,
        "site_id": CINETPAY_SITE_ID,
        "transaction_id": cinetpay_tx_id,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    nested = data.get("data") if isinstance(data.get("data"), dict) else {}
    raw_status = str(nested.get("status") or data.get("status") or "").strip().upper()
    mapping = {
        "ACCEPTED": "reussi",
        "SUCCESS": "reussi",
        "REFUSED": "echoue",
        "FAILED": "echoue",
        "CANCELLED": "annule",
        "CANCELED": "annule",
    }
    mapped_status = mapping.get(raw_status, "en_attente")

    with get_connection(db_path) as conn:
        _record_api_log(
            conn,
            "POST",
            url,
            {"transaction_id": cinetpay_tx_id},
            {"code": data.get("code"), "status": raw_status, "mapped": mapped_status},
            200,
            paiement_id=paiement_id,
            ref_vente=ref_vente,
        )
    return mapped_status, data


def handle_cinetpay_callback(
    raw_body: bytes,
    headers: dict[str, str],
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Reçoit la notification IPN CinetPay (JSON ou form-urlencoded) et vérifie systématiquement
    le statut officiel auprès de POST /v2/payment/check avant de marquer la vente PAYÉE.
    """
    raw_text = raw_body.decode("utf-8", errors="replace").strip()
    data: dict[str, Any] = {}
    if raw_text.startswith("{"):
        try:
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict):
                data = parsed
        except json.JSONDecodeError as exc:
            raise PaymentValidationError("Payload notification CinetPay JSON invalide.", 400, "INVALID_JSON") from exc
    elif raw_text:
        qs = parse_qs(raw_text)
        data = {k: (v[0] if len(v) == 1 else v) for k, v in qs.items()}

    if not data:
        raise PaymentValidationError("Payload notification CinetPay vide.", 400, "EMPTY_PAYLOAD")

    forbidden = _contains_forbidden_secret(data)
    if forbidden:
        raise PaymentValidationError(
            f"Donnée sensible interdite ('{forbidden}') dans le webhook CinetPay.",
            status_code=400,
            code_erreur="FORBIDDEN_PIN_DATA",
        )

    site_id_in = str(data.get("cpm_site_id") or data.get("site_id") or "").strip()
    if CINETPAY_SITE_ID and site_id_in and site_id_in != CINETPAY_SITE_ID:
        raise PaymentValidationError("site_id CinetPay invalide.", 401, "INVALID_CINETPAY_SITE_ID")

    ref = str(
        data.get("cpm_trans_id")
        or data.get("transaction_id")
        or data.get("cpm_custom")
        or data.get("metadata")
        or ""
    ).strip()
    if not ref:
        raise PaymentValidationError("Référence transaction CinetPay absente.", 400, "MISSING_REFERENCE")

    tx = get_transaction(ref, db_path=db_path)
    if not tx:
        raise PaymentValidationError(
            f"Référence CinetPay inconnue '{ref}'. Aucune vente modifiée.",
            status_code=404,
            code_erreur="UNKNOWN_REFERENCE",
        )

    if not CINETPAY_API_KEY or not CINETPAY_SITE_ID:
        raise PaymentValidationError(
            "Clés CinetPay (CINETPAY_API_KEY / CINETPAY_SITE_ID) non configurées côté serveur.",
            status_code=503,
            code_erreur="CINETPAY_NOT_CONFIGURED",
        )

    cinetpay_tx_id = tx["refExterne"] or re.sub(r"[^A-Za-z0-9]", "", tx["id"])
    verified_status, check_data = _verify_cinetpay_transaction(
        cinetpay_tx_id=cinetpay_tx_id,
        paiement_id=tx["id"],
        ref_vente=tx["refVente"],
        db_path=db_path,
    )

    msg_map = {
        "reussi": ("200_CINETPAY_ACCEPTED", "Paiement vérifié auprès de CinetPay (/v2/payment/check). Vente confirmée PAYÉE."),
        "echoue": ("402_CINETPAY_REFUSED", "Vérification CinetPay : paiement refusé."),
        "annule": ("403_CINETPAY_CANCELLED", "Vérification CinetPay : paiement annulé."),
        "en_attente": ("202_CINETPAY_PENDING", "Vérification CinetPay : transaction encore en attente."),
    }
    code_rep, msg = msg_map[verified_status]
    updated_tx, was_duplicate = apply_payment_transition(tx["id"], verified_status, code_rep, msg, db_path=db_path)

    return {
        "acknowledged": True,
        "provider": "cinetpay",
        "already_processed": was_duplicate,
        "cinetpay_check": check_data.get("data") or {},
        "transaction": updated_tx,
    }


def _verify_paystack_transaction(
    reference: str,
    paiement_id: str,
    ref_vente: str,
    expected_amount: int,
    db_path: Optional[Path] = None,
) -> tuple[str, dict[str, Any]]:
    """Interroge GET /transaction/verify/{reference} côté serveur sur Paystack."""
    url = f"{PAYSTACK_BASE_URL}/transaction/verify/{reference}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {PAYSTACK_SECRET_KEY}",
            "User-Agent": "ORCA-Deco-CI/1.0",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    nested = data.get("data") if isinstance(data.get("data"), dict) else {}
    raw_status = str(nested.get("status") or "").strip().lower()
    paid_subunits = int(nested.get("amount") or 0)
    expected_subunits = int(expected_amount) * 100

    if raw_status == "success" and paid_subunits >= expected_subunits:
        mapped_status = "reussi"
    elif raw_status == "failed":
        mapped_status = "echoue"
    elif raw_status == "abandoned":
        mapped_status = "annule"
    else:
        mapped_status = "en_attente"

    with get_connection(db_path) as conn:
        _record_api_log(
            conn,
            "GET",
            url,
            {"reference": reference},
            {"status": raw_status, "amount_subunits": paid_subunits, "mapped": mapped_status},
            200,
            paiement_id=paiement_id,
            ref_vente=ref_vente,
        )
    return mapped_status, data


def handle_paystack_webhook(
    raw_body: bytes,
    headers: dict[str, str],
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Reçoit les webhooks Paystack (charge.success), contrôle la signature HMAC-SHA512
    `x-paystack-signature` avec PAYSTACK_SECRET_KEY, puis vérifie la transaction via API.
    """
    if not PAYSTACK_SECRET_KEY:
        raise PaymentValidationError(
            "Clé secrète Paystack (PAYSTACK_SECRET_KEY) non configurée côté serveur.",
            status_code=503,
            code_erreur="PAYSTACK_NOT_CONFIGURED",
        )

    headers_lower = {str(k).lower(): str(v).strip() for k, v in headers.items()}
    sig = headers_lower.get("x-paystack-signature", "")
    expected_sig = hmac.new(PAYSTACK_SECRET_KEY.encode("utf-8"), raw_body, hashlib.sha512).hexdigest()
    if not sig or not hmac.compare_digest(sig.lower(), expected_sig.lower()):
        raise PaymentValidationError(
            "Signature HMAC-SHA512 Paystack invalide ou absente.",
            status_code=401,
            code_erreur="INVALID_PAYSTACK_SIGNATURE",
        )

    try:
        data = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PaymentValidationError("Payload webhook Paystack invalide.", 400, "INVALID_JSON") from exc

    nested = data.get("data") if isinstance(data.get("data"), dict) else {}
    ref = str(nested.get("reference") or data.get("reference") or "").strip()
    if not ref:
        raise PaymentValidationError("Référence transaction Paystack absente.", 400, "MISSING_REFERENCE")

    tx = get_transaction(ref, db_path=db_path)
    if not tx:
        raise PaymentValidationError(
            f"Référence Paystack inconnue '{ref}'. Aucune vente modifiée.",
            status_code=404,
            code_erreur="UNKNOWN_REFERENCE",
        )

    verified_status, verify_data = _verify_paystack_transaction(
        reference=ref,
        paiement_id=tx["id"],
        ref_vente=tx["refVente"],
        expected_amount=tx["montant"],
        db_path=db_path,
    )
    msg_map = {
        "reussi": ("200_PAYSTACK_SUCCESS", "Paiement vérifié auprès de Paystack. Vente confirmée PAYÉE."),
        "echoue": ("402_PAYSTACK_FAILED", "Vérification Paystack : paiement refusé."),
        "annule": ("403_PAYSTACK_ABANDONED", "Vérification Paystack : paiement abandonné."),
        "en_attente": ("202_PAYSTACK_PENDING", "Vérification Paystack : transaction encore en attente."),
    }
    code_rep, msg = msg_map[verified_status]
    updated_tx, was_duplicate = apply_payment_transition(tx["id"], verified_status, code_rep, msg, db_path=db_path)

    return {
        "acknowledged": True,
        "provider": "paystack",
        "already_processed": was_duplicate,
        "paystack_verify": verify_data.get("data") or {},
        "transaction": updated_tx,
    }


def reconcile_payment(paiement_id: str, db_path: Optional[Path] = None) -> dict[str, Any]:
    """
    RF07 : Interroge l'API du prestataire pour rapprocher une transaction.
    Si Paystack ou CinetPay v2 est configuré, interroge réellement leur endpoint de vérification.
    """
    tx = get_transaction(paiement_id, db_path=db_path)
    if not tx:
        if PAYSTACK_SECRET_KEY:
            try:
                verified_status, verify_data = _verify_paystack_transaction(
                    reference=paiement_id,
                    paiement_id=paiement_id,
                    ref_vente=paiement_id,
                    expected_amount=0,
                    db_path=db_path,
                )
                if verified_status == "reussi":
                    nested = verify_data.get("data") if isinstance(verify_data.get("data"), dict) else {}
                    meta = nested.get("metadata") if isinstance(nested.get("metadata"), dict) else {}
                    amount_fcfa = int(nested.get("amount") or 0) // 100
                    reconstructed_tx = {
                        "id": meta.get("paiement_id") or paiement_id,
                        "refVente": meta.get("ref_vente") or paiement_id,
                        "canal": "en_ligne",
                        "date": utc_now_iso(),
                        "montant": amount_fcfa,
                        "client": {
                            "id": "CLI-PAYSTACK",
                            "nom": meta.get("client_nom") or "Client ORCA",
                            "telephone": meta.get("client_tel") or "Paystack Mobile Money",
                            "adresse": "Abidjan",
                        },
                        "operateur": meta.get("operateur") or "wave",
                        "refExterne": nested.get("reference") or paiement_id,
                        "statut": "reussi",
                        "statutVente": "payee",
                        "codeReponse": "200_PAYSTACK_SUCCESS",
                        "idempotencyKey": f"IDEM-{paiement_id}",
                        "articles": [],
                        "vendeur": "Espace Client ORCA Déco",
                        "logs": [{"heure": local_time_hms(), "message": "Paiement vérifié auprès de Paystack."}],
                    }
                    return {
                        "reponse": {
                            "operator_ref": reconstructed_tx["refExterne"],
                            "verified_status": "reussi",
                            "statut_vente": "payee",
                            "amount": amount_fcfa,
                            "matched": True,
                        },
                        "transaction": reconstructed_tx,
                    }
            except Exception:
                pass
        raise PaymentValidationError(
            f"Référence inconnue '{paiement_id}'. Aucune vente modifiée.",
            status_code=404,
            code_erreur="UNKNOWN_REFERENCE",
        )

    if PAYSTACK_SECRET_KEY and tx["statut"] == "en_attente":
        ref = tx["refExterne"] or tx["id"]
        verified_status, _ = _verify_paystack_transaction(
            reference=ref,
            paiement_id=tx["id"],
            ref_vente=tx["refVente"],
            expected_amount=tx["montant"],
            db_path=db_path,
        )
        msg_map = {
            "reussi": ("200_PAYSTACK_SUCCESS", "Rapprochement Paystack réussi : paiement confirmé PAYÉ."),
            "echoue": ("402_PAYSTACK_FAILED", "Rapprochement Paystack : paiement refusé."),
            "annule": ("403_PAYSTACK_ABANDONED", "Rapprochement Paystack : paiement abandonné."),
            "en_attente": ("202_PAYSTACK_PENDING", "Rapprochement Paystack : transaction toujours en attente."),
        }
        code_rep, msg = msg_map[verified_status]
        updated_tx, _ = apply_payment_transition(tx["id"], verified_status, code_rep, msg, db_path=db_path)
        return {
            "reponse": {
                "operator_ref": updated_tx["refExterne"],
                "verified_status": updated_tx["statut"],
                "statut_vente": updated_tx["statutVente"],
                "amount": updated_tx["montant"],
                "matched": updated_tx["statut"] == "reussi",
            },
            "transaction": updated_tx,
        }

    if CINETPAY_API_KEY and CINETPAY_SITE_ID and tx["statut"] == "en_attente":
        cinetpay_tx_id = tx["refExterne"] or re.sub(r"[^A-Za-z0-9]", "", tx["id"])
        verified_status, _ = _verify_cinetpay_transaction(
            cinetpay_tx_id=cinetpay_tx_id,
            paiement_id=tx["id"],
            ref_vente=tx["refVente"],
            db_path=db_path,
        )
        msg_map = {
            "reussi": ("200_CINETPAY_ACCEPTED", "Rapprochement CinetPay réussi : paiement confirmé PAYÉ."),
            "echoue": ("402_CINETPAY_REFUSED", "Rapprochement CinetPay : paiement refusé."),
            "annule": ("403_CINETPAY_CANCELLED", "Rapprochement CinetPay : paiement annulé."),
            "en_attente": ("202_CINETPAY_PENDING", "Rapprochement CinetPay : transaction toujours en attente."),
        }
        code_rep, msg = msg_map[verified_status]
        updated_tx, _ = apply_payment_transition(tx["id"], verified_status, code_rep, msg, db_path=db_path)
        return {
            "reponse": {
                "operator_ref": updated_tx["refExterne"],
                "verified_status": updated_tx["statut"],
                "statut_vente": updated_tx["statutVente"],
                "amount": updated_tx["montant"],
                "matched": updated_tx["statut"] == "reussi",
            },
            "transaction": updated_tx,
        }

    provider_url = f"{PROVIDER_CREDENTIALS[tx['operateur']]['base_url']}/payments/status/{tx['refExterne']}"

    if tx["statut"] == "en_attente":
        updated_tx, _ = apply_payment_transition(
            tx["id"],
            "reussi",
            "200_RESOLVED_RECONCILIATION",
            f"Rapprochement réussi auprès de l'API {tx['operateur'].upper()}. Vente confirmée payée.",
            db_path=db_path,
        )
    else:
        updated_tx = tx

    reponse = {
        "operator_ref": updated_tx["refExterne"],
        "verified_status": updated_tx["statut"],
        "statut_vente": updated_tx["statutVente"],
        "amount": updated_tx["montant"],
        "matched": True,
    }

    with get_connection(db_path) as conn:
        _record_api_log(
            conn,
            "GET",
            provider_url,
            {"transaction_id": updated_tx["id"]},
            reponse,
            200,
            paiement_id=updated_tx["id"],
            ref_vente=updated_tx["refVente"],
        )

    return {"reponse": reponse, "transaction": updated_tx}
