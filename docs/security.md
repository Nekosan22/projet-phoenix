# Sécurité, Conformité et Procédure d'Urgence — Projet Phoenix (Livrable R07)

## 1. Politique de contrôle automatisé

### Détection de secrets (Gitleaks)
* **Périmètre :** Analyse de l'intégralité de l'historique Git (`GIT_DEPTH: "0"`) à chaque exécution du job `test` avant tout build ou publication.
* **Confidentialité des preuves :** Les rapports sont générés avec l'option `--redact` (`gitleaks.json`) et archivés en artefacts pendant 3 jours afin qu'aucune valeur sensible ne soit exposée en clair dans les logs ou artefacts CI.
* **Procédure en cas de fuite détectée :**
  1. **Ne jamais désactiver ni contourner Gitleaks.**
  2. **Révoquer immédiatement** le credential ou jeton compromis auprès du fournisseur concerné (la simple suppression du fichier dans un commit ultérieur ne constitue pas une rotation).
  3. Nettoyer l'historique Git si nécessaire (avec l'accord du responsable du dépôt) et notifier le responsable sécurité / l'équipe.

### Analyse de vulnérabilités d'images (Trivy)
* **Politique bloquante (`CRITICAL`) :** Le pipeline échoue systématiquement avant le `docker push` dès qu'une vulnérabilité de sévérité `CRITICAL` est détectée sur l'OS ou les dépendances applicatives (`trivy image --exit-code 1 --severity CRITICAL`). Aucune image critique ne peut atteindre le Container Registry.
* **Traitement des alertes `HIGH` :** Les vulnérabilités `HIGH` (ainsi que les autres sévérités) sont consignées dans les rapports JSON expurgés (`reports/api.json` et `reports/web.json`), conservés en artefacts pendant 3 jours même en cas d'échec du pipeline (`when: always`). Elles font l'objet d'une revue lors des mises à jour de dépendances ou d'images de base.
* **Procédure d'exception approuvée :** Tout contournement global est interdit. Si une CVE `CRITICAL` ne dispose d'aucun correctif amont disponible, une exception ciblée (via `.trivyignore` sur l'ID de la CVE uniquement) doit être validée par l'équipe et consignée dans le tableau ci-dessous avec justification et date d'expiration :

| ID CVE | Composant (`api` / `web`) | Justification technique | Validé par | Date d'expiration |
| :--- | :--- | :--- | :--- | :--- |
| *Aucune exception active* | — | — | — | — |

---

## 2. Isolation du runner et gestion des accès

* **Protection du runner `shell` :** L'exécuteur `shell` sur `devops01` dispose d'un accès privilégié au démon Docker de l'hôte. Le runner est configuré en mode `Protected` avec le tag `phoenix` et `concurrent = 1` : il n'exécute que les pipelines déclenchés sur la branche protégée `main` (après revue de Merge Request), jamais les branches externes non relues.
* **Séparation des identifiants Container Registry :**
  * **Publication (CI) :** Le script `ci/build-scan-publish.sh` utilise les identifiants temporaires `CI_REGISTRY_USER` / `CI_REGISTRY_PASSWORD` dans un répertoire `DOCKER_CONFIG` éphémère (`mktemp -d`), automatiquement détruit via `trap` à la fin du job.
  * **Déploiement (Clusters K3s) :** Les clusters utilisent un secret Kubernetes dédié (`registry-auth` géré par P2) reposant sur un Deploy Token en lecture seule (`read_registry`), strictement distinct des droits d'écriture de la CI.
* **Moindre privilège Kubernetes :** Les variables `KUBE_STAGING` et `KUBE_PROD` contiennent des `kubeconfig` limités aux seuls namespaces `phoenix-staging` et `phoenix-prod` (droits de mise à jour des Deployments, lecture des Secrets refusée). Les accès temporaires et variables sensibles sont révoqués ou expirés en fin de projet.

---

## 3. Inventaire des variables CI/CD (Noms uniquement)

*Aucune valeur secrète, token ou certificat n'est stocké dans le dépôt Git ni affiché dans les journaux (`echo`/`cat` interdits).*

| Nom de la variable | Type GitLab | Portée / Protection | Rôle dans le pipeline |
| :--- | :--- | :--- | :--- |
| `CI_REGISTRY` | Prédéfinie | Globale | Adresse du registre d'images GitLab (`registry.gitlab.com`). |
| `CI_REGISTRY_IMAGE` | Prédéfinie | Globale | Chemin complet du registre du projet (`projet-phoenix-group/projet-phoenix`). |
| `CI_REGISTRY_USER` | Prédéfinie | Masquée / Temporaire | Utilisateur éphémère généré par le job pour l'authentification `docker login`. |
| `CI_REGISTRY_PASSWORD` | Prédéfinie | Masquée / Temporaire | Mot de passe éphémère généré par le job pour le `docker push`. |
| `KUBE_STAGING` | **File** | Protégée (`main`) | Fichier `kubeconfig` restreint au namespace de recette (`phoenix-staging`). |
| `KUBE_PROD` | **File** | Protégée (`main`) | Fichier `kubeconfig` restreint au namespace de production (`phoenix-prod`). |
| `STAGING_URL` | Variable CI | Globale (`.gitlab-ci.yml`) | URL d'accès HTTP de l'environnement de recette (`http://staging.phoenix.lab`). |
| `PROD_URL` | Variable CI | Globale (`.gitlab-ci.yml`) | URL d'accès HTTP de l'environnement de production (`http://app.phoenix.lab`). |
| `GIT_DEPTH` | Variable CI | Globale (`.gitlab-ci.yml`) | Fixée à `"0"` pour permettre à Gitleaks d'auditer l'historique complet. |
| `BOOTSTRAP_ONLY` | Variable manuelle | Exécution ponctuelle | Fixée à `"1"` lors du démarrage initial pour publier les images sans déployer. |

---

## 4. Procédure manuelle de secours (Runbook d'urgence)

Le rollback automatique de `ci/deploy.sh` restaure les images exactes relevées avant mutation en cas d'échec de rollout ou de smoke test. En revanche, **si le job GitLab est annulé manuellement en cours de déploiement, si la VM `devops01` est interrompue ou en cas d'incident hors pipeline**, exécuter la procédure manuelle suivante avec P2 :

```bash
# 1. Vérifier l'historique des révisions sur le namespace concerné (phoenix-staging ou phoenix-prod)
kubectl -n <namespace> rollout history deploy/api
kubectl -n <namespace> rollout history deploy/web

# 2. Revenir à la révision précédente fonctionnelle sur les deux composants
kubectl -n <namespace> rollout undo deploy/api
kubectl -n <namespace> rollout undo deploy/web

# 3. Attendre la stabilisation complète des pods (timeout 120s)
kubectl -n <namespace> rollout status deploy/api --timeout=120s
kubectl -n <namespace> rollout status deploy/web --timeout=120s

# 4. Vérifier les images actives et valider l'état de santé applicatif (smoke test)
kubectl -n <namespace> get deploy api web -o custom-columns=NAME:.metadata.name,IMAGE:.spec.template.spec.containers[*].image
bash ci/smoke.sh <URL_ENVIRONNEMENT>
```