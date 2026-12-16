"""
ORCA Déco CI - Serveur Back-End REST API & Fichiers Statiques.

Fournit :
- API REST JSON `/api/v1/*` adossée à SQLite (`db.py`) et à la passerelle (`gateway.py`)
- Service des fichiers statiques du front-end (`frontend/`) sur la même origine
"""

import csv
import io
import json
import mimetypes
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlparse

# Permettre l'exécution directe via `python backend/app.py` ou `python -m backend.app`
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import (
    CINETPAY_API_KEY,
    CINETPAY_SITE_ID,
    DB_PATH,
    FINEOPAY_API_KEY,
    FINEOPAY_BUSINESS_CODE,
    FINEOPAY_CHECKOUT_URL,
    FRONTEND_DIR,
    OPERATEURS_META,
    PAYSTACK_SECRET_KEY,
    SERVER_HOST,
    SERVER_PORT,
)
from backend.db import (
    compute_kpis,
    get_simulator_scenario,
    get_transaction,
    init_db,
    list_api_logs,
    list_products,
    list_transactions,
    set_simulator_scenario,
)
from backend.gateway import (
    SCENARIOS_VALIDES,
    PaymentValidationError,
    handle_cinetpay_callback,
    handle_fineopay_callback,
    handle_paystack_webhook,
    handle_webhook,
    initiate_payment,
    reconcile_payment,
)


class OrcaHttpServer(ThreadingHTTPServer):
    """Serveur HTTP multi-thread portant le chemin de la base SQLite active."""

    allow_reuse_address = True

    def __init__(self, server_address, RequestHandlerClass, db_path: Path = DB_PATH, frontend_dir: Path = FRONTEND_DIR):
        self.db_path = Path(db_path)
        self.frontend_dir = Path(frontend_dir)
        init_db(self.db_path)
        super().__init__(server_address, RequestHandlerClass)


class OrcaRequestHandler(BaseHTTPRequestHandler):
    """Gestionnaire HTTP pour les endpoints `/api/v1/*` et les assets statiques."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Format concis lisible en console
        sys.stdout.write(f"[ORCA-API] {self.address_string()} - {format % args}\n")

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Orca-Signature")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")

    def _send_json(self, status_code: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status_code: int, content_type: str, data: bytes, extra_headers: Optional[dict[str, str]] = None) -> None:
        self.send_response(status_code)
        self._send_cors_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _read_raw_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    def _read_json_body(self) -> dict[str, Any]:
        raw = self._read_raw_body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PaymentValidationError("Corps JSON invalide.", 400, "INVALID_JSON") from exc
        if not isinstance(data, dict):
            raise PaymentValidationError("Le corps JSON doit être un objet.", 400, "INVALID_JSON_OBJECT")
        return data

    def _get_db_path(self) -> Path:
        db_path = getattr(self.server, "db_path", None)
        if db_path is not None:
            return Path(db_path)
        init_db(DB_PATH)
        return DB_PATH

    def _get_frontend_dir(self) -> Path:
        fdir = getattr(self.server, "frontend_dir", None)
        return Path(fdir) if fdir is not None else FRONTEND_DIR

    def _parse_request_target(self) -> tuple[str, dict[str, list[str]]]:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path == "/api/index" and "__path" in qs:
            path = qs["__path"][0]
            qs = {k: v for k, v in qs.items() if k != "__path"}
        return path, qs

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        path, qs = self._parse_request_target()
        db_path = self._get_db_path()

        try:
            if path == "/api/v1/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "service": "orca-deco-ci-backend",
                        "database": "sqlite",
                        "paystackConfigured": bool(PAYSTACK_SECRET_KEY),
                        "cinetpayConfigured": bool(CINETPAY_API_KEY and CINETPAY_SITE_ID),
                        "fineopayConfigured": bool(FINEOPAY_BUSINESS_CODE and FINEOPAY_API_KEY),
                        "fineopayLinkConfigured": bool(FINEOPAY_CHECKOUT_URL),
                        "operateurs": [op["id"] for op in OPERATEURS_META],
                    },
                )
                return

            if path == "/api/v1/operators":
                self._send_json(200, {"operators": OPERATEURS_META})
                return

            if path == "/api/v1/products":
                self._send_json(200, {"products": list_products(db_path=db_path)})
                return

            if path == "/api/v1/kpis":
                self._send_json(200, compute_kpis(db_path=db_path))
                return

            if path == "/api/v1/transactions/export":
                self._handle_export_csv(db_path)
                return

            if path == "/api/v1/transactions":
                items = list_transactions(
                    status=qs.get("status", [None])[0],
                    operator=qs.get("operator", [None])[0],
                    canal=qs.get("canal", [None])[0],
                    query=qs.get("q", [None])[0],
                    db_path=db_path,
                )
                self._send_json(200, {"transactions": items, "count": len(items)})
                return

            if path.startswith("/api/v1/transactions/"):
                tx_id = unquote(path[len("/api/v1/transactions/"):]).strip("/")
                tx = get_transaction(tx_id, db_path=db_path)
                if not tx:
                    self._send_json(404, {"error": "UNKNOWN_REFERENCE", "message": "Transaction introuvable."})
                    return
                self._send_json(200, {"transaction": tx})
                return

            if path == "/api/v1/simulator/scenario":
                self._send_json(200, {"scenario": get_simulator_scenario(db_path=db_path)})
                return

            if path == "/api/v1/logs":
                limit = int(qs.get("limit", ["40"])[0])
                self._send_json(200, {"logs": list_api_logs(limit=limit, db_path=db_path)})
                return

            if path.startswith("/api/"):
                self._send_json(404, {"error": "NOT_FOUND", "message": f"Endpoint inconnu : {path}"})
                return

            # Sinon, servir le front-end statique
            self._serve_static(path)

        except PaymentValidationError as err:
            self._send_json(err.status_code, {"error": err.code_erreur, "message": err.message})
        except Exception as exc:
            self._send_json(500, {"error": "INTERNAL_SERVER_ERROR", "message": str(exc)})

    def do_POST(self) -> None:
        path, _ = self._parse_request_target()
        db_path = self._get_db_path()

        try:
            if path == "/api/v1/payments/initiate":
                body = self._read_json_body()
                result = initiate_payment(body, db_path=db_path)
                status_code = int(result.get("code") or (200 if result.get("succes") else 202))
                self._send_json(status_code, result)
                return

            if path.startswith("/api/v1/payments/") and path.endswith("/reconcile"):
                inner = path[len("/api/v1/payments/") : -len("/reconcile")].strip("/")
                tx_id = unquote(inner)
                result = reconcile_payment(tx_id, db_path=db_path)
                self._send_json(200, result)
                return

            if path == "/api/v1/reconciliation/run":
                pending = list_transactions(status="en_attente", db_path=db_path)
                resolved = [reconcile_payment(tx["id"], db_path=db_path)["transaction"] for tx in pending]
                self._send_json(200, {"resolvedCount": len(resolved), "transactions": resolved})
                return

            if path == "/api/v1/webhooks/momo":
                raw = self._read_raw_body()
                signature = self.headers.get("X-Orca-Signature", "")
                result = handle_webhook(raw, signature, db_path=db_path)
                self._send_json(200, result)
                return

            if path == "/api/v1/webhooks/fineopay":
                raw = self._read_raw_body()
                headers_dict = {k: v for k, v in self.headers.items()}
                result = handle_fineopay_callback(raw, headers_dict, db_path=db_path)
                self._send_json(200, result)
                return

            if path == "/api/v1/webhooks/cinetpay":
                raw = self._read_raw_body()
                headers_dict = {k: v for k, v in self.headers.items()}
                result = handle_cinetpay_callback(raw, headers_dict, db_path=db_path)
                self._send_json(200, result)
                return

            if path == "/api/v1/webhooks/paystack":
                raw = self._read_raw_body()
                headers_dict = {k: v for k, v in self.headers.items()}
                result = handle_paystack_webhook(raw, headers_dict, db_path=db_path)
                self._send_json(200, result)
                return

            if path == "/api/v1/simulator/scenario":
                body = self._read_json_body()
                scenario = str(body.get("scenario") or "").strip().lower()
                if scenario not in SCENARIOS_VALIDES:
                    raise PaymentValidationError(
                        f"Scénario invalide '{scenario}'. Valides : {', '.join(sorted(SCENARIOS_VALIDES))}",
                        400,
                        "INVALID_SCENARIO",
                    )
                set_simulator_scenario(scenario, db_path=db_path)
                self._send_json(200, {"scenario": scenario})
                return

            if path == "/api/v1/demo/reset":
                init_db(db_path=db_path, force_reset=True)
                self._send_json(200, {"reset": True, "message": "Base de données réinitialisée aux données initiales."})
                return

            self._send_json(404, {"error": "NOT_FOUND", "message": f"Endpoint POST inconnu : {path}"})

        except PaymentValidationError as err:
            self._send_json(err.status_code, {"error": err.code_erreur, "message": err.message})
        except Exception as exc:
            self._send_json(500, {"error": "INTERNAL_SERVER_ERROR", "message": str(exc)})

    def _handle_export_csv(self, db_path: Path) -> None:
        transactions = list_transactions(db_path=db_path)
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow(["Ref_Vente", "ID_Paiement", "Date", "Canal", "Client", "Telephone", "Operateur", "Montant_FCFA", "Statut", "Statut_Vente", "Ref_Externe"])
        for t in transactions:
            writer.writerow([
                t["refVente"],
                t["id"],
                t["date"],
                t["canal"],
                t["client"]["nom"],
                t["client"]["telephone"],
                t["operateur"],
                t["montant"],
                t["statut"],
                t["statutVente"],
                t["refExterne"],
            ])
        csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
        self._send_bytes(
            200,
            "text/csv; charset=utf-8",
            csv_bytes,
            {"Content-Disposition": 'attachment; filename="ORCA_Deco_Transactions.csv"'},
        )

    def _serve_static(self, req_path: str) -> None:
        rel = unquote(req_path.lstrip("/")) or "index.html"
        frontend_root = self._get_frontend_dir().resolve()
        target = (frontend_root / rel).resolve()

        # Empêcher toute traversée de répertoire
        if not str(target).startswith(str(frontend_root)):
            self._send_json(403, {"error": "FORBIDDEN", "message": "Accès refusé."})
            return

        if target.is_dir():
            target = target / "index.html"

        if not target.exists() or not target.is_file():
            self._send_json(404, {"error": "NOT_FOUND", "message": "Fichier introuvable."})
            return

        mime, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            mime = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            mime = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            mime = "text/html; charset=utf-8"
        content_type = mime or "application/octet-stream"

        self._send_bytes(200, content_type, target.read_bytes())


def create_server(host: str = SERVER_HOST, port: int = SERVER_PORT, db_path: Path = DB_PATH) -> OrcaHttpServer:
    """Crée une instance du serveur HTTP ORCA Déco CI."""
    return OrcaHttpServer((host, port), OrcaRequestHandler, db_path=db_path, frontend_dir=FRONTEND_DIR)


def main() -> None:
    server = None
    chosen_port = SERVER_PORT
    for p in range(SERVER_PORT, SERVER_PORT + 20):
        try:
            server = create_server(SERVER_HOST, p, DB_PATH)
            chosen_port = p
            break
        except OSError:
            continue

    if server is None:
        print("Impossible de démarrer le serveur back-end ORCA Déco CI.")
        sys.exit(1)

    print("\nORCA Déco CI - Serveur API & Front-End")
    print(f"Base SQLite : {DB_PATH}")
    print(f"Serveur actif sur : http://{SERVER_HOST}:{chosen_port}")
    print(f"Healthcheck      : http://{SERVER_HOST}:{chosen_port}/api/v1/health")
    print("Ctrl+C pour arrêter.\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt du serveur ORCA Déco CI.")
        server.server_close()


if __name__ == "__main__":
    main()
