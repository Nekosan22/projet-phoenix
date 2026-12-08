> **Nexus V5 :** pour l’installation, l’alerting et la configuration des canaux, suivre `NEXUS_V5.md` à la racine. Les informations V4 ci-dessous restent utiles pour les fonctions historiques et le RBAC.

# PhoenixOps — Operations Intelligence

Frontend statique HTML/CSS/JavaScript, sans dépendance de build. Image Nginx non-root sur le port 8080, compatible avec le pipeline `docker build frontend/` existant.

## Intégration

Depuis la racine du dépôt, sur `feat/dev`, extraire l'archive (les fichiers de `frontend/` remplacent la première version). Le service Docker Compose `web` doit utiliser `build.context: ./frontend`, dépendre de `api`, publier `127.0.0.1:8080:8080`. Le nom réseau de l'API doit rester `api`, port 8000. Puis :

```sh
docker compose config --quiet
docker compose up -d --build web
docker compose exec web nginx -t
bash ci/smoke.sh http://localhost:8080 dev
```

Ouvrir http://localhost:8080. Si l'API est recréée localement et Nginx conserve son ancienne IP, `docker compose restart web`.

## Contrat API

- GET `/healthz`, `/readyz`, `/api/version`, `/api/stats`, `/api/tickets?limit=500`, `/api/tickets/{id}`
- POST `/api/tickets`: `{"title":"…","status":"open"}`
- PATCH `/api/tickets/{id}`: `{"status":"open"}` ou `{"status":"closed"}`
- GET `/docs` et `/openapi.json` (Swagger)

Les statistiques globales viennent du backend ; le registre, la recherche, la pagination, les graphiques de création et les exports de tickets sont limités aux 500 derniers tickets. Les sondes du navigateur sont des temps de réponse HTTP (20 derniers échantillons de la session), pas des SLI/SLO historiques. Les dates de résolution, priorités et auteurs ne sont pas dans le modèle actuel. Les préférences sont locales au navigateur. Les titres sont rendus en texte, et les cellules CSV à risque de formule sont préfixées.

## Validation

Syntaxe JavaScript vérifiée avec `node --check`. Tests Chromium avec API simulée : navigation, recherche, filtrage, création, détails, fermeture/réouverture, CSV, sondes, rapports, raccourci clavier, thèmes, indisponibilité/reprise, menu mobile. Aucun déploiement sur les VM ni test du vrai proxy Docker n'a été exécuté dans le contexte de génération ; la recette sur WSL reste nécessaire.

## Limites avant un usage en entreprise

Interface de laboratoire. Nécessite authentification/SSO, RBAC côté serveur, audit, TLS, pagination et recherche serveur, gestion des SLA, criticités et affectations, politique de sauvegarde et de rétention, tests de charge et revue de sécurité. N'exposez pas cette version sans contrôle d'accès. Le scanner CI doit valider les images de conteneurs.

## Nexus 3.0

Ajout de Live Command : traces de requêtes (200 dernières, mémoire onglet), export JSON sans corps/jeton, sondes et runbook conditionnel, création d'incident préremplie, animations CSS avec reduced-motion, topologie et connecteur Kubernetes local facultatif (voir `../ops-local/README.md`). Les sondes de disponibilité ne sont pas un SLA historique. La topologie représente les services attendus et les sondes, pas une découverte réseau. Aucun accès cluster n'est nécessaire pour les fonctions de base. Le connecteur est exclusivement destiné à la recette et doit être validé par P2/P4.

## Nexus V4

Voir `../NEXUS_V4.md` pour l'installation, les nouveaux modules, les tests et la séparation Compose local / Kubernetes de recette. Le fichier `nexus4.js` étend les fonctionnalités V3 sans modifier les contrats REST. Le mode supervision masque la barre latérale ; Échap rétablit la navigation. Les rapports importés restent des instantanés locaux.
