# Inventaire des versions et outils — Projet Phoenix (CI/CD)

Date de relevé : 07/12/2026
Hôte d'exécution : `devops01` (exécuteur `shell`, concurrence fixée à `1`)

## Environnement système et exécution
* **Système d'exploitation :** Debian GNU/Linux 13 (trixie)
* **GitLab Runner :** 19.6.2 (tag : `phoenix`, exécuteur : `shell`)
* **Conteneurisation :** Docker Engine 26.1.5+dfsg1 (build `a72d7cd`)
* **Client Kubernetes :** `kubectl` v1.37.3
* **Runtime Python (tests smoke) :** Python 3.13.5

## Sécurité et contrôle qualité
* **Détection de secrets :** Gitleaks 8.21.2
* **Analyse de vulnérabilités d'images :** Trivy 0.77.0 (base pré-chargée sur `devops01`, seuil bloquant `CRITICAL` et `HIGH` sur OS et dépendances applicatives)
* **Registre d'images :** GitLab Container Registry (`registry.gitlab.com/projet-phoenix-group/projet-phoenix`)

## Cibles de déploiement (K3s — gérées par P2)
* **Recette (`staging`) :** namespace `phoenix-staging` — URL `http://staging.phoenix.lab`
* **Production (`production`) :** namespace `phoenix-prod` — URL `http://app.phoenix.lab`