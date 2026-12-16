# Back-end ORCA Déco CI

API REST et persistance SQLite en Python 3 (bibliothèque standard uniquement) pour le suivi des paiements Mobile Money (Wave, Orange Money, MTN MoMo, Moov Money).

## Organisation du dossier

- `config.py` : configuration du serveur, clés API conservées côté serveur et règles de validation pays/opérateurs
- `db.py` : initialisation du schéma SQLite (`utilisateurs`, `clients`, `produits`, `ventes`, `paiements`, `audit_logs`) et requêtes
- `gateway.py` : validation des numéros, contrôle d'idempotence, traitement des webhooks signés HMAC-SHA256 et rapprochement
- `app.py` : serveur HTTP servant l'API `/api/v1/*` et les fichiers statiques du dossier `frontend/`
- `tests/test_api.py` : tests d'intégration couvrant les cas nominaux, erreurs, doublons, timeouts et sécurité

## Démarrage

Depuis la racine du dépôt :

```powershell
python backend/app.py
```

Le serveur écoute par défaut sur `http://127.0.0.1:5173`.

## Endpoints principaux

| Méthode | Route | Description |
|---|---|---|
| `GET` | `/api/v1/health` | État du service |
| `GET` | `/api/v1/operators` | Liste des opérateurs configurés |
| `GET` | `/api/v1/products` | Catalogue produits et stocks |
| `GET` | `/api/v1/kpis` | Indicateurs calculés pour le tableau de bord |
| `GET` | `/api/v1/transactions` | Liste filtrable des transactions |
| `GET` | `/api/v1/transactions/export` | Export CSV des transactions |
| `GET` | `/api/v1/transactions/{id}` | Détail d'une transaction |
| `POST` | `/api/v1/payments/initiate` | Création de vente et initialisation du paiement |
| `POST` | `/api/v1/payments/{id}/reconcile` | Vérification de statut et rapprochement |
| `POST` | `/api/v1/reconciliation/run` | Rapprochement des paiements en attente |
| `POST` | `/api/v1/webhooks/momo` | Réception des notifications signées (`X-Orca-Signature`) |
| `POST` | `/api/v1/demo/reset` | Réinitialisation des données de démonstration |

## Tests

```powershell
python -m unittest discover -s backend/tests -v
```
