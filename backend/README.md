# ORCA Déco CI – Back-End d'Intégration Mobile Money

Serveur API REST et moteur de persistance **Python + SQLite** conçu pour l'intégration du paiement Mobile Money (Wave, Orange Money, MTN MoMo, Moov Money) dans le système de gestion d'**ORCA Déco CI (Marcory, Abidjan)**.

---

## 🏗️ Architecture

```
backend/
├── __init__.py
├── config.py          # Configuration serveur, opérateurs, clés API côté serveur uniquement
├── db.py              # Schéma SQLite (clients, utilisateurs, produits, ventes, paiements, audit_logs)
├── gateway.py         # Logique métier RF01-RF07, idempotence, signature HMAC webhook, rapprochement
├── app.py             # Serveur HTTP REST `/api/v1/*` + service des fichiers statiques `frontend/`
├── data/              # Base SQLite générée automatiquement (`orca_deco.db`)
└── tests/
    └── test_api.py    # Suite de tests automatisés couvrant les critères Slide 12
```

---

## 🚀 Démarrage Rapide

Depuis la racine du dépôt :

```powershell
python backend/app.py
```

Le serveur démarre par défaut sur **`http://127.0.0.1:5173`** et sert simultanément :
- Le **front-end complet** (`http://127.0.0.1:5173/`)
- L'**API REST** (`http://127.0.0.1:5173/api/v1/health`)

Aucune dépendance externe (`pip install`) n'est requise : le back-end repose exclusivement sur la bibliothèque standard Python 3 et SQLite.

---

## 🔌 Endpoints API (`/api/v1`)

| Méthode | Endpoint | Rôle |
|---|---|---|
| `GET` | `/api/v1/health` | État du serveur et de la base SQLite |
| `GET` | `/api/v1/operators` | Liste des opérateurs Mobile Money actifs (Wave, Orange, MTN, Moov) |
| `GET` | `/api/v1/products` | Catalogue produits et état des stocks |
| `GET` | `/api/v1/kpis` | Indicateurs temps réel (encaissé, taux de succès, en attente) |
| `GET` | `/api/v1/transactions` | Historique filtrable (`?status=...&operator=...&canal=...&q=...`) |
| `GET` | `/api/v1/transactions/export` | Export CSV UTF-8 de l'historique |
| `GET` | `/api/v1/transactions/{id}` | Détails d'une transaction (par ID paiement, réf vente ou réf externe) |
| `POST` | `/api/v1/payments/initiate` | Crée la vente + demande de paiement (contrôle idempotence & rejet PIN) |
| `POST` | `/api/v1/payments/{id}/reconcile` | Rapprochement manuel auprès de l'API opérateur (RF07) |
| `POST` | `/api/v1/reconciliation/run` | Rapprochement groupé des paiements `en_attente` |
| `POST` | `/api/v1/webhooks/momo` | Réception des notifications signées HMAC-SHA256 (`X-Orca-Signature`) |
| `GET/POST` | `/api/v1/simulator/scenario` | Lecture / configuration du scénario de démonstration L3 |
| `GET` | `/api/v1/logs` | Journal technique des appels passerelle et webhooks |
| `POST` | `/api/v1/demo/reset` | Réinitialisation propre de la base SQLite |

---

## 🧪 Lancer les Tests Automatisés

```powershell
python -m unittest discover -s backend/tests -v
```
