
---

### 2. Fichier `docs/security.md`

```markdown
# Sécurité et Procédure d'Urgence — Projet Phoenix

## 1. Politique de contrôle
* **Gitleaks :** Scanne tout l'historique Git (`--redact`). En cas de fuite détectée, révoquer immédiatement le secret compromis, nettoyer l'historique et ne jamais désactiver le scan.
* **Trivy :** Bloque le pipeline sur toute vulnérabilité `CRITICAL` (`--exit-code 1`). Les alertes `HIGH` sont conservées dans les artefacts (`reports/api.json`, `reports/web.json`). Toute exception doit être approuvée, justifiée et datée.
* **Isolation :** Le runner `shell` n'exécute que la branche protégée `main`. Les identifiants Registry sont isolés dans un `DOCKER_CONFIG` éphémère supprimé à la fin du job.

## 2. Variables CI/CD (Noms uniquement)
* `CI_REGISTRY` / `CI_REGISTRY_IMAGE` : Adresse et chemin du Container Registry GitLab.
* `CI_REGISTRY_USER` / `CI_REGISTRY_PASSWORD` : Identifiants temporaires de push (masqués).
* `KUBE_STAGING` / `KUBE_PROD` : Variables de type **File** protégées contenant les kubeconfigs restreints des namespaces `phoenix-staging` et `phoenix-prod`.
* `STAGING_URL` / `PROD_URL` : URLs cibles (`http://staging.phoenix.lab` et `http://app.phoenix.lab`).
* `BOOTSTRAP_ONLY` : Variable manuelle (`1`) pour la publication initiale sans déploiement.

## 3. Procédure manuelle de secours (Runbook)
En cas d'échec du rollback automatique ou d'interruption de la VM `devops01` pendant un déploiement, intervenir avec P2 :
```bash
kubectl -n <namespace> rollout history deploy/api
kubectl -n <namespace> rollout undo deploy/api
kubectl -n <namespace> rollout undo deploy/web
kubectl -n <namespace> rollout status deploy/api --timeout=120s
kubectl -n <namespace> rollout status deploy/web --timeout=120s
bash ci/smoke.sh <URL_ENVIRONNEMENT>