# Front-end ORCA Déco CI

Interface web réalisée pour la gestion et le suivi des paiements Mobile Money d'ORCA Déco CI (module Atelier du logiciel, L3 Génie logiciel).

## Écrans disponibles

1. **Vue d'ensemble** : indicateurs clés (transactions totales, en attente, échouées, montant encaissé), dernières transactions et graphique d'activité.
2. **Espace client** : sélection de l'opérateur (Wave, Orange Money, MTN MoMo, Moov Money), sélection du pays et contrôle strict du numéro de téléphone (aucune lettre autorisée, vérification des préfixes et opérateurs disponibles par pays).
3. **Transactions** : recherche par référence ou client, filtres par statut et opérateur, rapprochement API des paiements en attente et export CSV.
4. **Rapports** : synthèse et répartition des montants encaissés par opérateur.

## Structure

- `index.html` : structure de l'interface
- `css/style.css` : mise en page et styles
- `js/data.js` : référentiel des opérateurs, pays Mobile Money et données de départ
- `js/store.js` : gestion d'état et synchronisation avec l'API REST (avec repli local hors-ligne)
- `js/api-mock.js` : appels vers `/api/v1/*`
- `js/app.js` : logique d'interface, validation de saisie et rendu des vues

## Accès en local

Lancez le serveur depuis la racine du projet :

```powershell
python backend/app.py
```

Ouvrir l'application dans le navigateur : [http://127.0.0.1:5173](http://127.0.0.1:5173)
