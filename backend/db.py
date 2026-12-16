"""
ORCA Déco CI - Couche Persistance SQLite.

Modèle relationnel dérivé du diagramme de classes UML (`diagramme_classes_orca.drawio`) :
- Client (identifiant, données strictement nécessaires)
- Utilisateur (rôle, droits d'accès, actions réalisées)
- Produit (catalogue & stock)
- Vente (référence, montant, date, statut)
- Paiement (vente liée, opérateur, montant, statut, référence externe, clé d'idempotence)
- AuditLog (traçabilité complète des échanges et changements d'état)
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .config import DB_PATH


def utc_now_iso() -> str:
    """Retourne l'horodatage UTC au format ISO-8601."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_time_hms() -> str:
    """Retourne l'heure courante HH:MM:SS pour le journal de bord."""
    return datetime.now().strftime("%H:%M:%S")


SEED_UTILISATEURS = [
    ("USR-ADMIN-01", "Mr Kore", "kore@orcadeco.ci", "administrateur", '["historique","rapprochement","export","caisse"]'),
    ("USR-VEND-01", "Mr Kore (Caisse Magasin Marcory)", "caisse@orcadeco.ci", "vendeur", '["caisse","initier_paiement","consulter_statut"]'),
    ("USR-WEB-01", "Boutique Web ORCA Déco", "web@orcadeco.ci", "client", '["initier_paiement","consulter_resultat"]'),
]

SEED_PRODUITS = [
    ("ORC-SAL-01", "Canapé d’Angle Assinie en Velours Bleu Nuit", "Salons", 485000, 5, "REF-CAN-485", "280 x 175 x 85 cm", "Velours déperlant, piétement laiton"),
    ("ORC-TAB-02", "Table à Manger Bietry en Marbre & Chêne (8 pers.)", "Salle à manger", 395000, 4, "REF-TAB-395", "220 x 100 x 76 cm", "Marbre poli blanc carrare & chêne massif"),
    ("ORC-LIT-03", "Lit King Size Capitonné Marcory (180x200 cm)", "Chambres", 420000, 3, "REF-LIT-420", "195 x 215 x 135 cm", "Tissu texturé lin écru & bois renforcé"),
    ("ORC-FAU-04", "Fauteuil Lounge Pivotant Cocody en Bouclette", "Salons", 165000, 8, "REF-FAU-165", "82 x 80 x 78 cm", "Laine bouclée blanche, base acier doré"),
    ("ORC-BUF-05", "Enfilade 4 Portes Banco en Cannage & Noyer", "Salle à manger", 280000, 6, "REF-BUF-280", "180 x 45 x 78 cm", "Noyer teinté miel & cannage naturel tressé"),
    ("ORC-LUM-06", "Lampadaire Sculptural Ébène & Laiton Lagune", "Luminaires", 78000, 12, "REF-LUM-078", "H 185 cm, base Ø 35 cm", "Base marbre noir, tige dorée brossée"),
    ("ORC-DEC-07", "Tapis Géométrique Laine Tissée Grand Format", "Décoration", 115000, 10, "REF-TAP-115", "200 x 290 cm", "100% laine filée main, dos antidérapant"),
    ("ORC-DEC-08", "Miroir Mural Arche Métal Doré Almadies", "Décoration", 85000, 7, "REF-MIR-085", "180 x 80 x 4 cm", "Verre biseauté HD & cadre aluminium doré"),
]

SEED_TRANSACTIONS = [
    {
        "id": "PAY-CI-2026-9042",
        "ref_vente": "VNT-2026-1042",
        "canal": "en_ligne",
        "date": "2026-11-19T08:45:10Z",
        "montant": 485000,
        "client": {"id": "CLI-1042", "nom": "Kouamé Jean-Marc", "telephone": "+225 07 48 92 11 22", "adresse": "Cocody Danga, Villa 14, Abidjan"},
        "operateur": "wave",
        "ref_externe": "WAV-CI-99482103",
        "statut_paiement": "reussi",
        "statut_vente": "payee",
        "code_reponse": "200_SUCCESS",
        "idempotency_key": "IDEM-VNT-2026-1042-485000",
        "articles": [{"id": "ORC-SAL-01", "nom": "Canapé d’Angle Assinie en Velours Bleu Nuit", "qte": 1, "prix": 485000}],
        "vendeur": "Boutique Web ORCA Déco",
        "logs": [
            {"heure": "08:45:10", "message": "Vente VNT-2026-1042 créée (485 000 FCFA)"},
            {"heure": "08:45:12", "message": "Session QR Wave Checkout émise"},
            {"heure": "08:45:21", "message": "Webhook Wave: Paiement confirmé par l’utilisateur"},
            {"heure": "08:45:22", "message": "Vente marquée PAYÉE dans le système ORCA Déco"},
        ],
    },
    {
        "id": "PAY-CI-2026-9041",
        "ref_vente": "VNT-2026-1041",
        "canal": "magasin",
        "date": "2026-11-19T08:12:44Z",
        "montant": 165000,
        "client": {"id": "CLI-1041", "nom": "Mme Bamba Fatou", "telephone": "+225 07 09 33 22 10", "adresse": "Marcory Zone 4, Résidence Marina"},
        "operateur": "orange",
        "ref_externe": "OM-CI-20261119-7419",
        "statut_paiement": "reussi",
        "statut_vente": "payee",
        "code_reponse": "200_SUCCESS",
        "idempotency_key": "IDEM-VNT-2026-1041-165000",
        "articles": [{"id": "ORC-FAU-04", "nom": "Fauteuil Lounge Pivotant Cocody en Bouclette", "qte": 1, "prix": 165000}],
        "vendeur": "Mr Kore (Caisse Magasin Marcory)",
        "logs": [
            {"heure": "08:12:44", "message": "Vente au comptoir initiée par le caissier"},
            {"heure": "08:12:50", "message": "Notification Push Orange Money soumise au +225 07 09 33 22"},
            {"heure": "08:13:03", "message": "Statut vérifié auprès de l’API Orange: SUCCÈS"},
            {"heure": "08:13:04", "message": "Ticket de caisse #TC-1041 émis et stock décrémenté"},
        ],
    },
    {
        "id": "PAY-CI-2026-9040",
        "ref_vente": "VNT-2026-1040",
        "canal": "magasin",
        "date": "2026-11-19T07:55:00Z",
        "montant": 85000,
        "client": {"id": "CLI-1040", "nom": "Soro Bakary", "telephone": "+225 05 55 12 89 01", "adresse": "Treichville Arras"},
        "operateur": "mtn",
        "ref_externe": "MTN-TX-8827101",
        "statut_paiement": "echoue",
        "statut_vente": "non_payee",
        "code_reponse": "402_INSUFFICIENT_FUNDS",
        "idempotency_key": "IDEM-VNT-2026-1040-85000",
        "articles": [{"id": "ORC-DEC-08", "nom": "Miroir Mural Arche Métal Doré Almadies", "qte": 1, "prix": 85000}],
        "vendeur": "Mr Kore (Caisse Magasin Marcory)",
        "logs": [
            {"heure": "07:55:00", "message": "Vente au comptoir créée"},
            {"heure": "07:55:05", "message": "Demande de débit direct MTN MoMo envoyée"},
            {"heure": "07:55:18", "message": "Erreur retournée par MTN: Solde insuffisant"},
            {"heure": "07:55:19", "message": "La vente reste NON PAYÉE conformément à la règle de gestion"},
        ],
    },
    {
        "id": "PAY-CI-2026-9039",
        "ref_vente": "VNT-2026-1039",
        "canal": "en_ligne",
        "date": "2026-11-19T07:30:15Z",
        "montant": 280000,
        "client": {"id": "CLI-1039", "nom": "Diallo Aïcha", "telephone": "+225 07 22 88 44 00", "adresse": "Plateau Dokui, Rue des Jardins"},
        "operateur": "orange",
        "ref_externe": "ORA-TX-3382910",
        "statut_paiement": "en_attente",
        "statut_vente": "en_attente",
        "code_reponse": "202_PENDING_CLIENT_ACTION",
        "idempotency_key": "IDEM-VNT-2026-1039-280000",
        "articles": [{"id": "ORC-BUF-05", "nom": "Enfilade 4 Portes Banco en Cannage & Noyer", "qte": 1, "prix": 280000}],
        "vendeur": "Boutique Web ORCA Déco",
        "logs": [
            {"heure": "07:30:15", "message": "Commande en ligne passée"},
            {"heure": "07:30:20", "message": "Demande Orange Money émise vers le numéro client"},
            {"heure": "07:30:22", "message": "Statut conservé EN ATTENTE - Rapprochement ultérieur requis"},
        ],
    },
    {
        "id": "PAY-CI-2026-9038",
        "ref_vente": "VNT-2026-1038",
        "canal": "magasin",
        "date": "2026-11-18T17:20:00Z",
        "montant": 395000,
        "client": {"id": "CLI-1038", "nom": "Dr Konan Yao", "telephone": "+225 07 11 44 99 55", "adresse": "Marcory Résidentiel"},
        "operateur": "wave",
        "ref_externe": "WAV-CI-88190241",
        "statut_paiement": "reussi",
        "statut_vente": "payee",
        "code_reponse": "200_SUCCESS",
        "idempotency_key": "IDEM-VNT-2026-1038-395000",
        "articles": [{"id": "ORC-TAB-02", "nom": "Table à Manger Bietry en Marbre & Chêne", "qte": 1, "prix": 395000}],
        "vendeur": "Mr Kore (Caisse Magasin Marcory)",
        "logs": [
            {"heure": "17:20:00", "message": "Création vente magasin"},
            {"heure": "17:20:08", "message": "Client a scanné le QR Code Wave au comptoir"},
            {"heure": "17:20:15", "message": "Vérification du statut dans le système ORCA: Succès certifié"},
            {"heure": "17:20:16", "message": "Bon de décharge et livraison programmée"},
        ],
    },
]

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS utilisateurs (
    id TEXT PRIMARY KEY,
    nom TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('client', 'vendeur', 'administrateur')),
    droits_acces TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clients (
    id TEXT PRIMARY KEY,
    nom TEXT NOT NULL,
    telephone TEXT NOT NULL,
    adresse TEXT
);

CREATE TABLE IF NOT EXISTS produits (
    id TEXT PRIMARY KEY,
    nom TEXT NOT NULL,
    categorie TEXT NOT NULL,
    prix INTEGER NOT NULL CHECK(prix >= 0),
    stock INTEGER NOT NULL CHECK(stock >= 0),
    reference_interne TEXT NOT NULL,
    dimensions TEXT,
    matiere TEXT
);

CREATE TABLE IF NOT EXISTS ventes (
    id TEXT PRIMARY KEY,
    ref_vente TEXT UNIQUE NOT NULL,
    client_id TEXT NOT NULL,
    vendeur TEXT NOT NULL,
    canal TEXT NOT NULL CHECK(canal IN ('en_ligne', 'magasin')),
    montant INTEGER NOT NULL CHECK(montant > 0),
    date_creation TEXT NOT NULL,
    statut TEXT NOT NULL CHECK(statut IN ('non_payee', 'en_attente', 'payee', 'annulee')),
    articles_json TEXT NOT NULL,
    FOREIGN KEY (client_id) REFERENCES clients(id)
);

CREATE TABLE IF NOT EXISTS paiements (
    id TEXT PRIMARY KEY,
    vente_id TEXT NOT NULL,
    operateur TEXT NOT NULL CHECK(operateur IN ('wave', 'orange', 'mtn', 'moov')),
    montant INTEGER NOT NULL CHECK(montant > 0),
    statut TEXT NOT NULL CHECK(statut IN ('en_attente', 'reussi', 'echoue', 'annule')),
    ref_externe TEXT UNIQUE NOT NULL,
    code_reponse TEXT,
    idempotency_key TEXT UNIQUE NOT NULL,
    date_creation TEXT NOT NULL,
    date_maj TEXT NOT NULL,
    FOREIGN KEY (vente_id) REFERENCES ventes(id)
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paiement_id TEXT,
    ref_vente TEXT,
    type_evenement TEXT NOT NULL,
    method TEXT,
    endpoint TEXT,
    payload_json TEXT,
    response_json TEXT,
    code_http INTEGER,
    heure TEXT NOT NULL,
    message TEXT NOT NULL,
    date_creation TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_state (
    cle TEXT PRIMARY KEY,
    valeur TEXT NOT NULL
);
"""


@contextmanager
def get_connection(db_path: Optional[Path] = None):
    """Fournit une connexion SQLite avec gestion transactionnelle."""
    target = Path(db_path) if db_path else DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[Path] = None, force_reset: bool = False) -> None:
    """Initialise le schéma SQLite et insère les données initiales si vide."""
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)

        if force_reset:
            for tbl in ("audit_logs", "paiements", "ventes", "clients", "produits", "utilisateurs", "app_state"):
                conn.execute(f"DELETE FROM {tbl}")

        existing_count = conn.execute("SELECT COUNT(*) FROM produits").fetchone()[0]
        if existing_count > 0:
            return

        conn.executemany(
            "INSERT INTO utilisateurs (id, nom, email, role, droits_acces) VALUES (?, ?, ?, ?, ?)",
            SEED_UTILISATEURS,
        )
        conn.executemany(
            "INSERT INTO produits (id, nom, categorie, prix, stock, reference_interne, dimensions, matiere) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            SEED_PRODUITS,
        )
        conn.execute(
            "INSERT OR REPLACE INTO app_state (cle, valeur) VALUES ('simulator_scenario', 'succes')"
        )

        for tx in SEED_TRANSACTIONS:
            client = tx["client"]
            conn.execute(
                "INSERT INTO clients (id, nom, telephone, adresse) VALUES (?, ?, ?, ?)",
                (client["id"], client["nom"], client["telephone"], client["adresse"]),
            )
            vente_id = f"VNT-{tx['ref_vente'].split('-')[-1]}"
            conn.execute(
                """INSERT INTO ventes (id, ref_vente, client_id, vendeur, canal, montant, date_creation, statut, articles_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    vente_id,
                    tx["ref_vente"],
                    client["id"],
                    tx["vendeur"],
                    tx["canal"],
                    tx["montant"],
                    tx["date"],
                    tx["statut_vente"],
                    json.dumps(tx["articles"], ensure_ascii=False),
                ),
            )
            conn.execute(
                """INSERT INTO paiements (id, vente_id, operateur, montant, statut, ref_externe, code_reponse, idempotency_key, date_creation, date_maj)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    tx["id"],
                    vente_id,
                    tx["operateur"],
                    tx["montant"],
                    tx["statut_paiement"],
                    tx["ref_externe"],
                    tx["code_reponse"],
                    tx["idempotency_key"],
                    tx["date"],
                    tx["date"],
                ),
            )
            for log in tx["logs"]:
                conn.execute(
                    """INSERT INTO audit_logs (paiement_id, ref_vente, type_evenement, method, endpoint, code_http, heure, message, date_creation)
                       VALUES (?, ?, 'TX_STEP', 'SYSTEM', '/internal/tx', 200, ?, ?, ?)""",
                    (tx["id"], tx["ref_vente"], log["heure"], log["message"], tx["date"]),
                )

        conn.execute(
            """INSERT INTO audit_logs (type_evenement, method, endpoint, payload_json, response_json, code_http, heure, message, date_creation)
               VALUES ('API_LOG', 'INIT', 'https://api.orcadeco.ci/v1/gateway', ?, ?, 200, ?, ?, ?)""",
            (
                json.dumps({"boutique": "ORCA Déco Marcory", "actif": True}),
                json.dumps({"operateurs": ["Wave", "Orange", "MTN", "Moov"], "bdd": "SQLite prête"}),
                local_time_hms(),
                "Passerelle back-end initialisée avec succès",
                utc_now_iso(),
            ),
        )


def _format_transaction_row(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    """Assemble une transaction complète pour la réponse API."""
    logs_rows = conn.execute(
        """SELECT heure, message FROM audit_logs
           WHERE paiement_id = ? AND type_evenement = 'TX_STEP'
           ORDER BY id ASC""",
        (row["paiement_id"],),
    ).fetchall()

    return {
        "id": row["paiement_id"],
        "refVente": row["ref_vente"],
        "canal": row["canal"],
        "date": row["date_creation"],
        "montant": row["montant"],
        "client": {
            "id": row["client_id"],
            "nom": row["client_nom"],
            "telephone": row["client_telephone"],
            "adresse": row["client_adresse"],
        },
        "operateur": row["operateur"],
        "refExterne": row["ref_externe"],
        "statut": row["statut_paiement"],
        "statutVente": row["statut_vente"],
        "codeReponse": row["code_reponse"],
        "idempotencyKey": row["idempotency_key"],
        "articles": json.loads(row["articles_json"]),
        "vendeur": row["vendeur"],
        "logs": [{"heure": l["heure"], "message": l["message"]} for l in logs_rows],
    }


def list_products(db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM produits ORDER BY id").fetchall()
        return [
            {
                "id": r["id"],
                "nom": r["nom"],
                "categorie": r["categorie"],
                "prix": r["prix"],
                "stock": r["stock"],
                "referenceInterne": r["reference_interne"],
                "dimensions": r["dimensions"],
                "matiere": r["matiere"],
            }
            for r in rows
        ]


def list_transactions(
    status: Optional[str] = None,
    operator: Optional[str] = None,
    canal: Optional[str] = None,
    query: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    sql = """
        SELECT
            p.id AS paiement_id,
            p.operateur,
            p.montant,
            p.statut AS statut_paiement,
            p.ref_externe,
            p.code_reponse,
            p.idempotency_key,
            p.date_creation,
            v.ref_vente,
            v.canal,
            v.vendeur,
            v.statut AS statut_vente,
            v.articles_json,
            c.id AS client_id,
            c.nom AS client_nom,
            c.telephone AS client_telephone,
            c.adresse AS client_adresse
        FROM paiements p
        JOIN ventes v ON v.id = p.vente_id
        JOIN clients c ON c.id = v.client_id
        WHERE 1=1
    """
    params: list[Any] = []
    if status and status != "tous":
        sql += " AND p.statut = ?"
        params.append(status)
    if operator and operator != "tous":
        sql += " AND p.operateur = ?"
        params.append(operator)
    if canal and canal != "tous":
        sql += " AND v.canal = ?"
        params.append(canal)
    if query:
        like = f"%{query.strip().lower()}%"
        sql += " AND (LOWER(p.id) LIKE ? OR LOWER(v.ref_vente) LIKE ? OR LOWER(p.ref_externe) LIKE ? OR LOWER(c.nom) LIKE ? OR LOWER(c.telephone) LIKE ?)"
        params.extend([like, like, like, like, like])

    sql += " ORDER BY p.date_creation DESC, p.rowid DESC"

    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_format_transaction_row(conn, r) for r in rows]


def get_transaction(paiement_id: str, db_path: Optional[Path] = None) -> Optional[dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                p.id AS paiement_id,
                p.operateur,
                p.montant,
                p.statut AS statut_paiement,
                p.ref_externe,
                p.code_reponse,
                p.idempotency_key,
                p.date_creation,
                v.ref_vente,
                v.canal,
                v.vendeur,
                v.statut AS statut_vente,
                v.articles_json,
                c.id AS client_id,
                c.nom AS client_nom,
                c.telephone AS client_telephone,
                c.adresse AS client_adresse
            FROM paiements p
            JOIN ventes v ON v.id = p.vente_id
            JOIN clients c ON c.id = v.client_id
            WHERE p.id = ? OR v.ref_vente = ? OR p.ref_externe = ?
            """,
            (paiement_id, paiement_id, paiement_id),
        ).fetchone()
        if not row:
            return None
        return _format_transaction_row(conn, row)


def compute_kpis(db_path: Optional[Path] = None) -> dict[str, Any]:
    transactions = list_transactions(db_path=db_path)
    reussies = [t for t in transactions if t["statut"] == "reussi"]
    total_encaisse = sum(t["montant"] for t in reussies)
    en_attente = sum(1 for t in transactions if t["statut"] == "en_attente")
    echouees = sum(1 for t in transactions if t["statut"] in ("echoue", "annule"))
    total_tx = len(transactions)
    taux_reussite = round((len(reussies) / total_tx) * 100) if total_tx > 0 else 0

    stats_operateurs = {}
    for op in ("wave", "orange", "mtn", "moov"):
        op_reussies = [t for t in reussies if t["operateur"] == op]
        stats_operateurs[op] = {
            "count": len(op_reussies),
            "totalOp": sum(t["montant"] for t in op_reussies),
        }

    return {
        "totalEncaisse": total_encaisse,
        "totalTransactions": total_tx,
        "nbReussies": len(reussies),
        "enAttente": en_attente,
        "echouees": echouees,
        "tauxReussite": taux_reussite,
        "statsOperateurs": stats_operateurs,
    }


def get_simulator_scenario(db_path: Optional[Path] = None) -> str:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT valeur FROM app_state WHERE cle = 'simulator_scenario'"
        ).fetchone()
        return row["valeur"] if row else "succes"


def set_simulator_scenario(scenario: str, db_path: Optional[Path] = None) -> str:
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO app_state (cle, valeur) VALUES ('simulator_scenario', ?)",
            (scenario,),
        )
        conn.execute(
            """INSERT INTO audit_logs (type_evenement, method, endpoint, payload_json, response_json, code_http, heure, message, date_creation)
               VALUES ('API_LOG', 'CONFIG', '/api/v1/simulator/scenario', ?, ?, 200, ?, ?, ?)""",
            (
                json.dumps({"scenario_choisi": scenario}),
                json.dumps({"status": f"Scénario '{scenario}' activé côté serveur"}),
                local_time_hms(),
                f"Scénario simulateur mis à jour : {scenario}",
                utc_now_iso(),
            ),
        )
    return scenario


def list_api_logs(limit: int = 40, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """SELECT id, method, endpoint, payload_json, response_json, code_http, heure, message, date_creation
               FROM audit_logs
               WHERE type_evenement = 'API_LOG'
               ORDER BY id DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
        results = []
        for r in rows:
            results.append(
                {
                    "id": r["id"],
                    "timestamp": r["heure"],
                    "type": r["method"] or "INFO",
                    "url": r["endpoint"] or "",
                    "payload": json.loads(r["payload_json"]) if r["payload_json"] else {},
                    "reponse": json.loads(r["response_json"]) if r["response_json"] else {"message": r["message"]},
                    "codeHttp": r["code_http"] or 200,
                }
            )
        return results
