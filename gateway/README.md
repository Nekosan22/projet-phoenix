# PhoenixOps Nexus V6

## Architecture

- Interface centralisee : https://nexus.phoenix.lab:8443
- Hebergement : DevOps01 (192.168.100.20)
- Acces : VPN et HTTPS
- Reverse proxy : Nginx non-root
- Agent : 127.0.0.1:8765
- Stockage : SQLite persistant
- Kubernetes : phoenix-staging
- Autorisations : RBAC lecture seule
- Notifications : Discord
- Renouvellement des jetons Kubernetes : systemd timer

## Securite

- TLS 1.2 et 1.3
- Authentification Bearer pour Nexus Agent
- Aucune exposition directe du port 8765
- Operations d'ecriture bloquees par la passerelle
- Aucun droit Kubernetes en production pour Nexus Agent
- Certificats prives et identifiants exclus de Git

## Routage

/api/          -> Traefik / FastAPI
/nexus-agent/  -> Nexus Agent central

## Limites actuelles

- Deploiement pilote manuel sur DevOps01
- Authentification par jeton partage
- SSO et RBAC applicatif a integrer
- Filtrage reseau VPN a confirmer
- Deploiement automatique de la passerelle a integrer

La version V5 reste disponible sur Kubernetes :
http://staging.phoenix.lab
