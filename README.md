# ORCA Déco CI - Intégration du paiement Mobile Money

Projet réalisé dans le cadre du module **Atelier du logiciel** (Licence 3 Génie logiciel, IIT 2026-2027).

- **Étudiant** : Christ-elisee Sery
- **Enseignant** : Sedrick Kouagni
- **Entreprise** : ORCA Déco CI (Marcory, Abidjan)
- **Responsable entreprise** : M. Kore

## Contexte et objectif

ORCA Déco CI commercialise du mobilier et des articles de décoration d'intérieur à Marcory (Abidjan), en magasin et à distance. L'entreprise dispose déjà d'outils pour suivre son stock et ses ventes, mais le règlement par Mobile Money n'y est pas encore intégré.

L'objectif du projet est d'ajouter un module de paiement Mobile Money compatible avec **Wave**, **Orange Money**, **MTN MoMo** et **Moov Money**, sans bouleverser l'organisation existante. Chaque paiement doit être relié à une vente précise et suivi jusqu'à confirmation réelle de l'opérateur.

## Fonctionnalités développées

- **Vue d'ensemble** : suivi du total encaissé, du nombre de transactions validées, en attente ou échouées, et activité hebdomadaire.
- **Espace client** : choix de l'opérateur Mobile Money, saisie contrôlée du numéro de téléphone (blocage des lettres, vérification de l'indicatif pays et des préfixes compatibles) et génération du reçu.
- **Transactions** : historique filtrable par statut, opérateur ou référence, vérification manuelle du statut auprès de l'API (rapprochement) et export CSV.
- **Rapports** : répartition des encaissements par opérateur.
- **Back-end Python / SQLite** : API REST (`/api/v1/*`), persistance relationnelle, clé d'idempotence anti-doublon, signature HMAC des webhooks et rejet de tout champ de type code PIN.

## Profils utilisateurs

| Profil | Rôle |
|---|---|
| Client | Choisit son opérateur et règle sa commande par Mobile Money |
| Vendeur / Caissier | Enregistre la vente et contrôle la confirmation du paiement dans le système |
| Responsable | Consulte l'historique, suit les paiements en attente et lance le rapprochement |

## Technologies retenues

- **Front-end** : HTML5, CSS3, JavaScript (modules ES)
- **Back-end** : Python 3 (serveur HTTP standard, logique passerelle et webhooks)
- **Base de données** : SQLite (`backend/data/orca_deco.db`)
- **Tests** : `unittest` (`backend/tests/test_api.py`)

## Structure du dépôt

```text
Amenagement-et-decoration-interieur-/
├── cadrage/        # Présentation et cahier des charges du projet
├── modelisation/   # Diagrammes UML (cas d'utilisation, activité, classes, séquence) et maquette Figma
├── frontend/       # Interface web (HTML, CSS, JS)
├── backend/        # API REST Python, passerelle Mobile Money, base SQLite et tests
└── README.md
```

## Accès en local

Lancez le serveur depuis la racine du dépôt :

```powershell
python backend/app.py
```

Ouvrir le projet dans le navigateur : [http://127.0.0.1:5173](http://127.0.0.1:5173)

Pour exécuter la suite de tests :

```powershell
python -m unittest discover -s backend/tests -v
```
