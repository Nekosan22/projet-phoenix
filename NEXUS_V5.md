# PHOENIXOPS NEXUS V5 — Signal & Reliability

Extension complète de Nexus V4. 15 vues, collecteur indépendant, notifications Discord/SMTP et historique SQLite. Ne remplace ni FastAPI, PostgreSQL, Compose, Kubernetes ni le pipeline existant. Pas de dépendance Python externe ni de VM supplémentaire. Le navigateur n'exécute aucune commande arbitraire. Les fonctions de V4 (connecteur Kubernetes, War Room, audit, import Trivy/Gitleaks/CI) restent disponibles.

## 1. Installation (P1, PC personnel Ubuntu WSL)

Déplacer le ZIP dans `~/projets/projet-phoenix` (depuis WSL : `explorer.exe .`). Arrêter l'ancien agent dans son terminal (Ctrl+C). Ne pas arrêter les VM. Vérifier la branche et sauvegarder :

```bash
cd ~/projets/projet-phoenix
git branch --show-current
git status --short
backup="$HOME/phoenix-backup-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup"
for d in frontend ops-local; do [ ! -d "$d" ] || cp -a "$d" "$backup/"; done
python3 -m zipfile -e PhoenixOps_Nexus_V5.zip .
docker compose config --quiet
docker compose up -d --build web
docker compose ps
docker compose exec web nginx -t
bash ci/smoke.sh http://localhost:8080 dev
```

Utiliser le SHA réel si `/api/version` n'affiche pas `dev`. Une fois vérifié, déplacer le ZIP hors du dépôt ou le supprimer. Ouvrir http://localhost:8080 et Ctrl+F5. Ne pas utiliser `docker compose down -v`. Le volume PostgreSQL reste intact. Le service `web` doit déjà être présent dans le Compose.

## 2. Alerting sans identifiants externes

Second terminal WSL, à la racine du dépôt :

```bash
python3 ops-local/agent.py --local-only
```

Dans le site, Live Command → jeton affiché par ce processus → connecter. Le jeton est valable jusqu'à l'arrêt du processus (ni GitHub, ni Kubernetes). Puis ouvrir Alerting Center et Status & SLO. Le collecteur mesure toutes les 15 secondes par défaut même si l'onglet est fermé ; arrêter WSL, l'agent ou le PC interrompt la collecte. La pause de l'interface ne stoppe pas la surveillance. L'agent écoute exclusivement sur 127.0.0.1:8765, accès navigateur local uniquement. Ne pas publier ce port. Si Windows/WSL ou une politique navigateur bloque l'accès, ne pas désactiver les protections : vérifier le forwarding localhost ou utiliser un poste autorisé.

Les alertes sont générées sans canaux configurés, mais aucun message n'est envoyé. Configurer les canaux avant la démonstration de panne.

## 3. Configurer Discord et/ou SMTP (P1)

Sur Discord, créer un salon privé `phoenix-alerts`. Paramètres serveur → Intégrations → Webhooks → Nouveau webhook → choisir le salon → copier l'URL. Documentation officielle : https://support.discord.com/hc/fr/articles/228383668-Intro-aux-Webhooks . L'URL est un secret, à ne pas partager, ne pas coller dans le frontend, ne pas committer.

Dans WSL :

```bash
cd ~/projets/projet-phoenix
mkdir -p ~/.config/phoenix-nexus
chmod 700 ~/.config/phoenix-nexus
install -m 600 ops-local/notifications.env.example ~/.config/phoenix-nexus/notifications.env
nano ~/.config/phoenix-nexus/notifications.env
```

**Attention :** `install` remplace le fichier cible ; ne l'exécuter qu'à la première configuration. Pour les suivantes, utiliser uniquement `nano`.

Format KEY=valeur sans guillemets, sans `export`. Renseigner `PHOENIX_DISCORD_WEBHOOK` avec l'URL HTTPS `https://discord.com/api/webhooks/...` générée par Discord. Pour Discord seul, laisser SMTP_HOST vide. Pour SMTP seul, laisser le webhook vide. Pour les deux, renseigner les deux groupes.

Exemple de configuration SMTP (valeurs illustratives à remplacer, ne pas utiliser de mot de passe principal) :

```ini
PHOENIX_SMTP_HOST=smtp.example.org
PHOENIX_SMTP_PORT=587
PHOENIX_SMTP_MODE=starttls
PHOENIX_SMTP_FROM=phoenix@example.org
PHOENIX_SMTP_TO=astreinte@example.org,equipe@example.org
PHOENIX_SMTP_USER=phoenix@example.org
PHOENIX_SMTP_PASSWORD=
```

Demander les paramètres SMTP au fournisseur ou à l'école. Utiliser un relais dédié avec TLS et authentification si requise ; `PHOENIX_SMTP_MODE=tls` et port 465 pour TLS implicite, si le fournisseur le prévoit. Gmail avec mot de passe d'application (si autorisé par le compte, validation en deux étapes) : https://support.google.com/accounts/answer/185833 . Certains fournisseurs exigent OAuth ou bloquent le SMTP classique ; ce connecteur ne gère pas OAuth SMTP. Un secret ou un destinataire invalide provoquera un échec visible dans le journal. Ne pas envoyer de données internes vers des canaux non approuvés.

Relancer l'agent (arrêter le précédent avec Ctrl+C) :

```bash
python3 ops-local/agent.py --local-only \
  --notification-config ~/.config/phoenix-nexus/notifications.env
```

Reconnecter Live Command avec le nouveau jeton. Dans Alerting Center, les canaux configurés sont indiqués. Choisir Discord, Email ou tous, cliquer Envoyer un test, confirmer. Le journal passe PENDING → SENT ou FAILED (UNKNOWN si processus interrompu pendant l'envoi). SENT indique l'acceptation par le transport, pas la lecture du mail. Vérifier réellement la réception. Les exceptions ne sont pas stockées en texte brut. Un test par minute, mentions Discord désactivées. Retry limité aux réponses HTTP 429 explicites, sans renvoi aveugle en cas de timeout ambigu.

## 4. Règles et cycle de vie

- API : échecs consécutifs de `/healthz`, critique. Une panne de proxy peut aussi rendre cette sonde indisponible : ce n'est pas une preuve de cause racine.
- Readiness : `/healthz` fonctionne et `/readyz` échoue, critique. Lorsque l'API est indisponible, la disponibilité BDD n'est pas déduite.
- Latence : dépassement du seuil (400 ms par défaut) de l'une des deux sondes réussies, après N cycles consécutifs.
- Incidents ouverts : seuil de 10 par défaut, alerte warning.
- Métier : `/api/tickets?limit=1` en échec alors que les sondes répondent, warning.
- Version : changement de `/api/version` observé, information ponctuelle.
- Kubernetes (option recette) : pods non prêts, rollout API non disponible, collecte Kubernetes inaccessible ; contrôles en lecture seule et après N cycles.
- Une alerte active par cible/règle. Retour à la normale observé → résolution automatique. ACK signifie prise en charge locale, pas résolution. Silence 15 minutes et maintenance suspendent les notifications automatiques, pas la collecte ni les changements d'état. Les messages supprimés pendant cette fenêtre ne sont pas rejoués. Une escalade critique non acquittée peut partir après expiration du silence/maintenance si elle n'a pas déjà été envoyée. La détection peut être désactivée sans supprimer l'historique ; les alertes actives sont réévaluées à la reprise.
- Escalade critique : une notification additionnelle sur les mêmes canaux après 5 minutes sans ACK (modifiable). Pas de rotation d'astreinte ni annuaire d'utilisateurs.
- Ticket : ouvre le formulaire existant prérempli avec la référence d'alerte ; l'opérateur confirme la création PostgreSQL. Pas d'incident automatiquement dupliqué. Runbooks : commandes à copier, à exécuter manuellement sur la machine indiquée. Les interventions V4 restent limitées à la recette et aux droits RBAC explicitement accordés.

## 5. Démo de panne contrôlée (PC WSL uniquement)

Vérifier que vous ciblez le Compose local et non la recette partagée. Prévenir les autres étudiants. Garder l'agent lancé ; dans un autre terminal :

```bash
cd ~/projets/projet-phoenix
docker compose ps
curl -fsS http://localhost:8080/healthz
docker compose stop api
```

Attendre deux cycles (environ 30 secondes, plus délais de sonde) et vérifier l'alerte critique dans Alerting Center ainsi que les messages Discord/SMTP. Cliquer ACK pour enregistrer la prise en charge. Restaurer aussitôt :

```bash
docker compose start api
curl -i http://localhost:8080/healthz
curl -i http://localhost:8080/readyz
```

Si Nginx conserve l'ancienne résolution du service après recréation de conteneur, contrôler les logs ; `docker compose restart web` est possible en local si nécessaire. Vérifier le retour à la normale, le journal et les notifications de rétablissement. Les données PostgreSQL restent en place. Ne pas déclencher cette expérience pendant une démonstration collective non coordonnée. Alternative : tester `/readyz` avec `docker compose stop postgres`, puis `docker compose start postgres`, et vérifier la reprise. Ne jamais utiliser `down -v`.

## 6. Status & SLO

Historique local conservé 7 jours pour les sondes ; alertes, règles, événements, envois et notes restent en SQLite. Périodes 15 min, 1 h, 24 h, 7 jours. Quatre séries historiques : santé API, readiness, stats, tickets ; les échecs HTTP sont des interruptions et non des valeurs 0 ms. Le graphique de session est également corrigé (hauteur responsive, zones de tracé bornées, labels espacés, tooltip). Historique sous-échantillonné à environ 480 points, en privilégiant une défaillance API/readiness ou une latence élevée par groupe. L'export CSV porte sur ces points représentés, non sur la totalité des échantillons. Les KPI utilisent toutes les mesures disponibles sur la période.

Disponibilité observée = cycles où API et readiness réussissent / cycles observés. Couverture estimée = cycles × intervalle / durée de période, plafonnée à 100 % ; elle ne remplace pas un suivi de disponibilité continu. Objectif SLO configurable (99,9 % par défaut), budget d'erreur indicatif en nombre de cycles observés. MTTA = moyenne ouverture → ACK ; MTTR = moyenne ouverture → résolution observée, pour les alertes ouvertes dans la période et ayant atteint cet état. MTTD réel non calculable : début exact de panne inconnu. Ne pas interpréter ces valeurs comme un SLA entreprise ou comme des mesures CPU/RAM. Prometheus/Grafana de P4 restent la référence pour les métriques du cluster et les SLI de production.

## 7. Recette réelle avec P2/P4 (facultative)

Coordonner avec P2/P4 : compte RBAC dédié de `ops-local/rbac-staging.yaml` comme en V4, kubeconfig de courte durée avec CA vérifiée, contexte `phoenix-nexus`. Aucun accès prod. Tester d'abord `curl -fsS http://staging.phoenix.lab/healthz` depuis le poste collecteur. Le DNS de recette doit résoudre vers l'ingress réel ; ne pas inventer d'IP. Lancer l'agent :

```bash
python3 ops-local/agent.py \
  --kubeconfig ~/.kube/phoenix-nexus.yaml \
  --context phoenix-nexus \
  --monitor-url http://staging.phoenix.lab \
  --monitor-interval 30 \
  --notification-config ~/.config/phoenix-nexus/notifications.env
```

Si aucun canal n'est configuré, retirer le dernier argument et sa valeur. Les contrôles Kubernetes sont activés automatiquement dans ce mode (recette uniquement). Les sondes du frontend localhost restent celles de Compose ; les vues Alerting/Status indiquent explicitement la cible du collecteur. Le collecteur ne déclenche jamais une action Kubernetes. `--allow-restart` reste une option V4 pour l'opérateur uniquement, après accord P2/P4.

Surveillance continue : P4 doit garder Prometheus et Alertmanager comme socle de supervision partagé. Pour laisser le moteur Nexus tourner même quand le PC est éteint, il faudrait l'installer sur DevOps01 sous un compte dédié et superviser le processus, avec stockage et secrets protégés ; ne pas exposer l'agent à distance. Cette installation permanente n'est pas réalisée par le ZIP. Éviter les notifications en double si Alertmanager et Nexus supervisent les mêmes règles/canaux.

## 8. Tests et rollback

```bash
cd ~/projets/projet-phoenix
(cd ops-local && python3 -m unittest -v)
docker compose exec web nginx -t
bash ci/smoke.sh http://localhost:8080 dev
docker compose exec api python -m pytest -q -p no:cacheprovider
git status --short
git check-ignore .env
```

19 tests Python validés dans l'environnement de développement, dont les tests hérités V3/V4 ; transports Discord et SMTP simulés, pas de message externe envoyé. Tests Chromium avec contrat simulé : 15 vues, configuration, ACK, maintenance, test notification, pause, géométrie des graphes 1920/1440/1024/390 px. Intégration Docker, connectivité Windows/WSL et cluster réel à vérifier chez vous.

Rollback : arrêter agent V5, restaurer frontend/ et ops-local/ depuis la sauvegarde, reconstruire `docker compose up -d --build web`. Les tables supplémentaires `nx5_*` sont séparées des tables V4 dans SQLite. Le stockage privé est `~/.local/state/phoenix-nexus/nexus.sqlite3` (par défaut). Ne jamais le committer, ni les secrets ni les exports sensibles.

## 9. Limites entreprise

Prototype de laboratoire. Le jeton local ne remplace pas SSO/Keycloak, identité individuelle, RBAC métier, TLS, approbation des interventions, audit centralisé inaltérable ni haute disponibilité du collecteur. Pas d'API GitLab live ni d'IA externe. Pas de remédiation automatique risquée. Les notifications ne contiennent ni logs bruts ni secrets. Les données War Room et alerting sont locales à l'agent, pas collaboratives entre postes. L'audit SQLite est modifiable par le propriétaire. L'accès réel à Discord/SMTP dépend de votre réseau et du fournisseur. Les captures fournies utilisent des scénarios simulés, non votre cluster réel.
