"""
ORCA Déco CI - Configuration centralisée côté serveur.

Les clés techniques d'accès aux API prestataires et le secret de signature
des webhooks restent strictement côté serveur et ne sont jamais exposés
au navigateur.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.environ.get("ORCA_DB_PATH", str(DATA_DIR / "orca_deco.db")))

SERVER_HOST = os.environ.get("ORCA_HOST", "127.0.0.1")
SERVER_PORT = int(os.environ.get("ORCA_PORT", "5173"))

# Clés API et secrets techniques (côté serveur uniquement, environnement sandbox par défaut)
PROVIDER_CREDENTIALS = {
    "wave": {
        "api_key": os.environ.get("WAVE_API_KEY", "wave_ci_sandbox_key_server_only"),
        "webhook_secret": os.environ.get("WAVE_WEBHOOK_SECRET", "whsec_wave_orca_ci_2026"),
        "base_url": "https://api.wave.com/v1",
    },
    "orange": {
        "client_id": os.environ.get("ORANGE_CLIENT_ID", "orange_ci_merchant_orca"),
        "client_secret": os.environ.get("ORANGE_CLIENT_SECRET", "orange_secret_server_only"),
        "webhook_secret": os.environ.get("ORANGE_WEBHOOK_SECRET", "whsec_orange_orca_ci_2026"),
        "base_url": "https://api.orange.com/orange-money-webpay/ci/v1",
    },
    "mtn": {
        "subscription_key": os.environ.get("MTN_SUB_KEY", "mtn_momo_ci_sub_key_server_only"),
        "api_user": os.environ.get("MTN_API_USER", "orca_deco_marcory"),
        "webhook_secret": os.environ.get("MTN_WEBHOOK_SECRET", "whsec_mtn_orca_ci_2026"),
        "base_url": "https://sandbox.momodeveloper.mtn.com/collection/v1_0",
    },
    "moov": {
        "merchant_id": os.environ.get("MOOV_MERCHANT_ID", "ORCA_DECO_CI_MOV"),
        "api_token": os.environ.get("MOOV_API_TOKEN", "moov_token_server_only"),
        "webhook_secret": os.environ.get("MOOV_WEBHOOK_SECRET", "whsec_moov_orca_ci_2026"),
        "base_url": "https://api.moov-africa.ci/momo/v1",
    },
}

# Secret interne utilisé pour signer les webhooks simulés en démonstration
INTERNAL_WEBHOOK_SECRET = os.environ.get(
    "ORCA_WEBHOOK_SECRET", "orca_deco_ci_hmac_secret_2026"
)

# Champs secrets formellement interdits dans les requêtes et en base (Slide 10 & 11)
FORBIDDEN_SECRET_FIELDS = {
    "pin",
    "code_pin",
    "code_secret",
    "secret_code",
    "password",
    "mot_de_passe",
}

STATUTS_PAIEMENT_VALIDES = {"en_attente", "reussi", "echoue", "annule"}
STATUTS_VENTE_VALIDES = {"non_payee", "en_attente", "payee", "annulee"}
OPERATEURS_VALIDES = {"wave", "orange", "mtn", "moov"}
CANAUX_VALIDES = {"en_ligne", "magasin"}

OPERATEURS_META = [
    {
        "id": "wave",
        "nom": "Wave CI",
        "badge": "Wave",
        "couleur": "#1dc3e8",
        "modes": ["qr_code", "push_notification"],
        "codeUssd": "N/A (App ou QR)",
        "delaiEstime": "3 à 6 secondes",
        "frais": "1%",
        "actif": True,
    },
    {
        "id": "orange",
        "nom": "Orange Money CI",
        "badge": "Orange Money",
        "couleur": "#ff7900",
        "modes": ["push_notification", "ussd"],
        "codeUssd": "#144#37#",
        "delaiEstime": "5 à 12 secondes",
        "frais": "1%",
        "actif": True,
    },
    {
        "id": "mtn",
        "nom": "MTN Mobile Money",
        "badge": "MTN MoMo",
        "couleur": "#ffcc00",
        "modes": ["push_notification", "qr_code"],
        "codeUssd": "*133#",
        "delaiEstime": "5 à 10 secondes",
        "frais": "1%",
        "actif": True,
    },
    {
        "id": "moov",
        "nom": "Moov Money CI",
        "badge": "Moov Money",
        "couleur": "#005ca9",
        "modes": ["push_notification", "ussd"],
        "codeUssd": "*155#",
        "delaiEstime": "6 à 14 secondes",
        "frais": "1%",
        "actif": True,
    },
]
