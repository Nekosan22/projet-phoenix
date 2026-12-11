# Infrastructure — Projet Phoenix (P2)

## Machines

| VM | IP | Rôle |
|---|---|---|
| master01 | 192.168.100.10 | K3s server (plan de contrôle, taint `dedicated=control:NoSchedule`) |
| worker01 | 192.168.100.11 | K3s agent, Traefik (point d'entrée `ingress.phoenix.lab`), PostgreSQL |
| worker02 | 192.168.100.12 | K3s agent |
| devops01 | 192.168.100.20 | Contrôleur Ansible, DNS dnsmasq, runner CI, monitoring (Docker) |

Debian 13, compte `root` uniquement (pas de `become`). Ansible est lancé depuis `devops01`, dans le dossier `infra/`.

## Ordre des playbooks

```
cd infra
ansible-playbook -i inventory.ini playbooks/prepare.yml      # paquets, hostname, NTP (systemd-timesyncd)
ansible-playbook -i inventory.ini playbooks/k3s.yml          # K3s server + agents, kubeconfig admin sur devops01
ansible-playbook -i inventory.ini playbooks/dns.yml          # zone phoenix.lab (dnsmasq) + resolv.conf des VM
ansible-playbook -i inventory.ini playbooks/bootstrap.yml    # namespaces, RBAC, taint master, routage monitoring
ansible-playbook -i inventory.ini playbooks/secrets.yml      # secret phoenix-db (staging + prod)
ansible-playbook -i inventory.ini playbooks/postgres.yml     # PostgreSQL (staging ; -e pg_ns=phoenix-prod)
ansible-playbook -i inventory.ini playbooks/kubeconfigs.yml  # kubeconfigs limités CI / Chaos / ops-local
ansible-playbook -i inventory.ini playbooks/registry-auth.yml   # pull secret GitLab (token déposé au préalable)
ansible-playbook -i inventory.ini playbooks/deploy-app.yml \
  -e api_image=<registry>/api:<SHA> -e web_image=<registry>/web:<SHA>   # 1er déploiement api/web/Ingress
```

Tous ces playbooks sont rejouables : un second passage donne `changed=0`.

`deploy-app.yml` :
* sans `-e api_image/web_image`, il conserve les images en cours, pour ne jamais réintroduire `bootstrap` ;
* la prod exige `-e app_ns=phoenix-prod -e confirm_prod=true` ;
* `-e dry_run=true` valide côté serveur sans rien appliquer.

`registry-auth.yml` lit `/root/phoenix-secrets/registry-auth.env` sur devops01. Ce fichier est en `0600`, et son modèle est `infra/registry-auth.env.example`.

## Sauvegarde PostgreSQL

```
ansible-playbook -i inventory.ini playbooks/backup.yml                       # staging
ansible-playbook -i inventory.ini playbooks/backup.yml -e pg_ns=phoenix-prod
```

* `pg_dump -Fc` vers `/root/phoenix-backups/<namespace>/phoenix-<date>.dump` sur devops01 (`0600`, hors Git).
* Test de restauration automatique dans un pod postgres **jetable** (volume éphémère). On compare le nombre de lignes de chaque table avec la source, puis le pod est supprimé.
* Aucun ancien dump n'est supprimé.
* À lancer avant le Game Day et avant tout test d'arrêt de la base.

## Réseau et DNS

Zone privée `phoenix.lab` servie par dnsmasq sur devops01 (`infra/vars/dns.yml`). Le reste est relayé au DNS amont. Les 4 VM utilisent devops01 en premier, puis l'amont en secours. Les postes doivent utiliser `192.168.100.20` comme DNS.

* `ingress.phoenix.lab` → 192.168.100.11 (worker01, pas le master à cause du taint) ; tous les noms applicatifs et d'observabilité sont des CNAME vers lui.
* `k8s.phoenix.lab` → 192.168.100.10 (API Kubernetes, port 6443).
* `gitlab` / `registry` → devops01.

## Kubernetes

| Namespace | Contenu |
|---|---|
| `phoenix-staging` | postgres, api, web, Ingress `staging.phoenix.lab` + `api-staging.phoenix.lab` ; SA `ci-deploy` et `chaos` |
| `phoenix-prod` | idem, Ingress `app.phoenix.lab` + `api.phoenix.lab` ; SA `ci-deploy` (pas de Chaos) |
| `monitoring` | Services + EndpointSlices vers les conteneurs de devops01 : `grafana`, `prometheus`, `blackbox` `.phoenix.lab` |

Manifestes : `k8s/base` (postgres, api, web) et `k8s/overlays/{staging,prod}` (namespace + Ingress). Rendu et déploiement des images : `kubectl kustomize k8s/overlays/staging | sed …` (voir doc 02, chap. 07).

### Routage Ingress (Traefik)

| Chemin | Service |
|---|---|
| `/api` (préfixe), `/metrics`, `/healthz`, `/readyz` | `api:8000` |
| `/` | `web:80` → conteneur nginx 8080 |
| hôte `api(-staging).phoenix.lab`, `/` | `api:8000` |

### RBAC

| Compte | Droits | Où |
|---|---|---|
| `ci-deploy` | deployments : get, list, watch, patch | staging, prod |
| `chaos` | pods : get, list, watch, delete ; deployments : get, list, watch | staging uniquement |
| `phoenix-nexus` | pods, events, services : get, list ; pods/log : get ; deployment `api` : get | staging uniquement (RBAC `ops-local/rbac-staging.yaml`, l'option restart n'est pas appliquée) |

Vérifié par `bootstrap.yml` (`kubectl auth can-i`) : CI sans accès aux secrets, Chaos refusé en prod, aucun accès aux nœuds.

## Secrets (hors Git)

Stockés sur devops01 dans `/root/phoenix-secrets/` (0700, root) :

* `phoenix-db-<ns>.env` / `.password` : mot de passe PostgreSQL et `DATABASE_URL` par namespace (générés une fois par `secrets.yml`).
* `kubeconfigs/<ns>-<sa>.kubeconfig` : kubeconfigs limités (`KUBE_STAGING`, `KUBE_PROD` pour la CI ; Chaos pour P4 ; `phoenix-staging-phoenix-nexus.kubeconfig`, contexte `phoenix-nexus`, pour le connecteur ops-local).

Le kubeconfig admin est dans `/root/.kube/config` sur devops01 ; il ne doit jamais être fourni à la CI ni au Chaos Center.

## Écarts au document 02 et raisons

| Sujet | Doc 02 | Retenu | Raison |
|---|---|---|---|
| Compte d'administration | compte nominatif + sudo | root | consigne de l'équipe |
| Port web | 8080 | conteneur 8080, Service 80 | contrat commun « web:80 » + code nginx |
| `/metrics` | via Ingress | via Ingress, sans restriction | choix de l'équipe |
| Durée des tokens CI/Chaos | 8 h | 7 jours | éviter les renouvellements pendant la semaine de TP |
| Point d'entrée Ingress | — | worker01 | le master porte un taint |
| DNS | `/etc/hosts` | dnsmasq sur devops01 | vraie zone, valable aussi pour Docker et les pods |

## Limites connues

* Un seul plan de contrôle et PostgreSQL sur stockage `local-path` (worker01) : pas de haute disponibilité.
* devops01 porte le DNS : s'il tombe, les noms `phoenix.lab` ne se résolvent plus (Internet reste accessible).
* Le schéma SQL (`infra/sql/001_init.sql`) n'est exécuté par l'image postgres qu'au premier démarrage ; `postgres.yml` le réapplique si la table `tickets` manque.
