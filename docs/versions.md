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

## Infrastructure K3s (P2)
Date de relevé : 08/12/2026

* **K3s :** `v1.37.3+k3s1` (canal `stable` au 08/12/2026), figé dans `infra/group_vars/all.yml` (`k3s_version`)
* **Composants intégrés conservés :** Traefik (IngressClass par défaut), local-path-provisioner, metrics-server, CoreDNS
* **Runtime conteneurs :** containerd 2.3.7-k3s1
* **ansible-core (devops01) :** 2.19.11 (paquet Debian 13)
* **DNS phoenix.lab :** dnsmasq 2.91 (Debian 13) sur `devops01`
* **PostgreSQL :** image `postgres:17-alpine` (17.12 au déploiement)

Mise à niveau K3s : non gérée par `infra/playbooks/k3s.yml` (installation initiale seulement ; il signale un écart de version). Procédure manuelle, une version mineure à la fois : sauvegarde DB, `k3s_version` mis à jour, master puis chaque worker (`drain` / install / `uncordon`), puis `kubectl` de devops01 aligné. Réf. https://docs.k3s.io/upgrades/manual

## Cibles de déploiement (K3s — gérées par P2)
* **Recette (`staging`) :** namespace `phoenix-staging` — URL `http://staging.phoenix.lab`
* **Production (`production`) :** namespace `phoenix-prod` — URL `http://app.phoenix.lab`