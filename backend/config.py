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


def _load_local_dotenv() -> None:
    """Charge `.env` en local hors tests unitaires (Vercel utilise ses propres env vars)."""
    if os.environ.get("VERCEL") or os.environ.get("ORCA_TESTING"):
        return
    env_path = PROJECT_ROOT / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        key, val = raw.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, val)


_load_local_dotenv()

FRONTEND_DIR = PROJECT_ROOT / "frontend"
DATA_DIR = BASE_DIR / "data"
IS_SERVERLESS = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
_DEFAULT_DB = "/tmp/orca_deco.db" if IS_SERVERLESS else str(DATA_DIR / "orca_deco.db")
DB_PATH = Path(os.environ.get("ORCA_DB_PATH", _DEFAULT_DB))

SERVER_HOST = os.environ.get("ORCA_HOST", "127.0.0.1")
SERVER_PORT = int(os.environ.get("ORCA_PORT", "5173"))

# Passerelle Paystack Côte d'Ivoire (strictement côté serveur)
PAYSTACK_BASE_URL = os.environ.get("PAYSTACK_BASE_URL", "https://api.paystack.co").strip().rstrip("/")
PAYSTACK_SECRET_KEY = os.environ.get("PAYSTACK_SECRET_KEY", "").strip()
PAYSTACK_DEFAULT_EMAIL = os.environ.get("PAYSTACK_DEFAULT_EMAIL", "client@orca-deco.ci").strip()
PAYSTACK_CALLBACK_URL = os.environ.get(
    "PAYSTACK_CALLBACK_URL",
    "https://amenagement-et-decoration-interieur.vercel.app/?paystack_return=1",
).strip()

# Passerelle CinetPay API v2 (strictement côté serveur)
CINETPAY_BASE_URL = os.environ.get("CINETPAY_BASE_URL", "https://api-checkout.cinetpay.com/v2").strip().rstrip("/")
CINETPAY_API_KEY = os.environ.get("CINETPAY_API_KEY", "").strip()
CINETPAY_SITE_ID = os.environ.get("CINETPAY_SITE_ID", "").strip()
CINETPAY_SECRET_KEY = os.environ.get("CINETPAY_SECRET_KEY", "").strip()
CINETPAY_NOTIFY_URL = os.environ.get(
    "CINETPAY_NOTIFY_URL",
    "https://amenagement-et-decoration-interieur.vercel.app/api/v1/webhooks/cinetpay",
).strip()
CINETPAY_RETURN_URL = os.environ.get(
    "CINETPAY_RETURN_URL",
    "https://amenagement-et-decoration-interieur.vercel.app/?cinetpay_return=1",
).strip()

# Passerelle agrégatrice FineoPay (strictement côté serveur)
FINEOPAY_BASE_URL = os.environ.get("FINEOPAY_BASE_URL", "https://api.fineopay.com").strip().rstrip("/")
FINEOPAY_CHECKOUT_PATH = os.environ.get("FINEOPAY_CHECKOUT_PATH", "/api/v1/business/dev/checkout-link").strip()
FINEOPAY_BUSINESS_CODE = os.environ.get("FINEOPAY_BUSINESS_CODE", "").strip()
FINEOPAY_API_KEY = os.environ.get("FINEOPAY_API_KEY", "").strip()
FINEOPAY_CHECKOUT_URL = os.environ.get("FINEOPAY_CHECKOUT_URL", "").strip()
FINEOPAY_CALLBACK_URL = os.environ.get(
    "FINEOPAY_CALLBACK_URL",
    "https://amenagement-et-decoration-interieur.vercel.app/api/v1/webhooks/fineopay",
).strip()
FINEOPAY_RETURN_URL = os.environ.get(
    "FINEOPAY_RETURN_URL",
    "https://amenagement-et-decoration-interieur.vercel.app/?fineopay_return=1",
).strip()

# Compte Wave marchand / lien de paiement (strictement côté serveur)
WAVE_BENEFICIARY_PHONE = os.environ.get("WAVE_BENEFICIARY_PHONE", "+225 05 74 13 88 72")
WAVE_PAYMENT_URL = os.environ.get("WAVE_PAYMENT_URL", "").strip()
WAVE_SUCCESS_URL = os.environ.get(
    "WAVE_SUCCESS_URL", "https://amenagement-et-decoration-interieur.vercel.app/?wave=success"
)
WAVE_ERROR_URL = os.environ.get(
    "WAVE_ERROR_URL", "https://amenagement-et-decoration-interieur.vercel.app/?wave=error"
)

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

# Pays couverts par au moins un des opérateurs Mobile Money (Wave, Orange Money, MTN MoMo, Moov Money)
MOBILE_MONEY_COUNTRIES = {
    "+225": {
        "iso": "CI",
        "nom": "Côte d'Ivoire",
        "digits": [10],
        "mobile_prefixes": ("01", "05", "07"),
        "operateurs": {"wave", "orange", "mtn", "moov"},
        "operator_prefixes": {
            "orange": ("07",),
            "mtn": ("05",),
            "moov": ("01",),
            "wave": ("01", "05", "07"),
        },
        "exemple": "07 48 92 11 22",
    },
    "+221": {
        "iso": "SN",
        "nom": "Sénégal",
        "digits": [9],
        "mobile_prefixes": ("70", "75", "76", "77", "78"),
        "operateurs": {"wave", "orange"},
        "exemple": "77 123 45 67",
    },
    "+223": {
        "iso": "ML",
        "nom": "Mali",
        "digits": [8],
        "mobile_prefixes": ("5", "6", "7", "8", "9"),
        "operateurs": {"orange", "moov", "wave"},
        "exemple": "70 12 34 56",
    },
    "+226": {
        "iso": "BF",
        "nom": "Burkina Faso",
        "digits": [8],
        "mobile_prefixes": ("0", "5", "6", "7"),
        "operateurs": {"orange", "moov", "wave"},
        "exemple": "70 12 34 56",
    },
    "+229": {
        "iso": "BJ",
        "nom": "Bénin",
        "digits": [10],
        "mobile_prefixes": ("01",),
        "operateurs": {"mtn", "moov"},
        "exemple": "01 97 12 34 56",
    },
    "+228": {
        "iso": "TG",
        "nom": "Togo",
        "digits": [8],
        "mobile_prefixes": ("7", "9"),
        "operateurs": {"moov"},
        "exemple": "90 12 34 56",
    },
    "+224": {
        "iso": "GN",
        "nom": "Guinée",
        "digits": [9],
        "mobile_prefixes": ("6",),
        "operateurs": {"orange", "mtn"},
        "exemple": "62 12 34 56 7",
    },
    "+237": {
        "iso": "CM",
        "nom": "Cameroun",
        "digits": [9],
        "mobile_prefixes": ("6",),
        "operateurs": {"orange", "mtn"},
        "exemple": "67 12 34 56 7",
    },
    "+227": {
        "iso": "NE",
        "nom": "Niger",
        "digits": [8],
        "mobile_prefixes": ("8", "9"),
        "operateurs": {"moov"},
        "exemple": "90 12 34 56",
    },
    "+242": {
        "iso": "CG",
        "nom": "Congo",
        "digits": [9],
        "mobile_prefixes": ("04", "05", "06"),
        "operateurs": {"mtn"},
        "exemple": "06 12 34 56 7",
    },
}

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
