> **Nexus V5 :** pour l’installation, l’alerting et la configuration des canaux, suivre `NEXUS_V5.md` à la racine. Les informations V4 ci-dessous restent utiles pour les fonctions historiques et le RBAC.

# PhoenixOps Nexus — connecteur local de recette (option)

Le frontend seul fonctionne avec l'API existante, sans aucun changement de VM, de schéma SQL ou de pipeline. Ce connecteur séparé est destiné aux démonstrations du TP : il **ne doit pas être publié sur Internet**, ni lancé sur une VM partagée. Il écoute sur 127.0.0.1:8765 sur le poste de P1 et accepte uniquement les pages http://localhost:8080 et http://127.0.0.1:8080. Le jeton est aléatoire, en mémoire, et renouvelé au redémarrage. L'authentification locale ne remplace pas un SSO d'entreprise.

## P2 — préparation sur une machine disposant des droits d'administration du cluster

Après accord de P2/P4, vérifier que le namespace `phoenix-staging` existe. Appliquer le rôle de lecture uniquement :

```bash
kubectl get namespace phoenix-staging
kubectl apply -f ops-local/rbac-staging.yaml
kubectl auth can-i get pods --as=system:serviceaccount:phoenix-staging:phoenix-nexus -n phoenix-staging
kubectl auth can-i get pods/log --as=system:serviceaccount:phoenix-staging:phoenix-nexus -n phoenix-staging
kubectl auth can-i patch deployment/api --as=system:serviceaccount:phoenix-staging:phoenix-nexus -n phoenix-staging
kubectl auth can-i get secrets --as=system:serviceaccount:phoenix-staging:phoenix-nexus -n phoenix-staging
kubectl auth can-i get pods --as=system:serviceaccount:phoenix-staging:phoenix-nexus -n phoenix-prod
```

Attendu : yes, yes, no, no, no (si le compte ne bénéficie d'aucune autre attribution de droits). Vérifier que le compte n'a pas d'autres bindings. Pour autoriser exceptionnellement le redémarrage de l'API :

```bash
kubectl apply -f ops-local/rbac-restart-OPTION.yaml
kubectl auth can-i patch deployment/api --as=system:serviceaccount:phoenix-staging:phoenix-nexus -n phoenix-staging
kubectl auth can-i patch deployment/web --as=system:serviceaccount:phoenix-staging:phoenix-nexus -n phoenix-staging
```

Attendu : yes puis no. **Attention : RBAC Kubernetes ne limite pas les champs d'un patch.** Le rôle optionnel permet tout patch du deployment api ; l'agent limite lui-même le patch à une annotation de redémarrage. Ne pas délivrer ce droit sans approbation. Pour une entreprise, préférer un contrôleur dédié/admission policy, RBAC par utilisateur, TLS et journalisation serveur.

P2 fournit à P1 un kubeconfig **dédié et de courte durée**, avec URL API joignable depuis WSL, CA du cluster (TLS vérifié, jamais insecure-skip-tls-verify), contexte `phoenix-nexus`, namespace `phoenix-staging` et un jeton de ce compte de service créé via `kubectl -n phoenix-staging create token phoenix-nexus --duration=1h`. Ne pas envoyer de kubeconfig administrateur. Transférer via un canal sécurisé, hors Git ; ne jamais coller le jeton dans un chat. Le kubeconfig doit utiliser uniquement la CA et le jeton du compte dédié, et ne pas contenir de plugin exec. Le serveur peut imposer une durée de vie différente. Renouveler si nécessaire.

## P1 — PC personnel / Ubuntu WSL

Après avoir reçu le kubeconfig dédié, le sauvegarder sous `~/.kube/phoenix-nexus.yaml` (hors dépôt), puis :

```bash
chmod 600 ~/.kube/phoenix-nexus.yaml
kubectl --kubeconfig ~/.kube/phoenix-nexus.yaml --context phoenix-nexus -n phoenix-staging get pods
cd ~/projets/projet-phoenix
python3 ops-local/agent.py --kubeconfig ~/.kube/phoenix-nexus.yaml --context phoenix-nexus
```

Il faut un client kubectl compatible avec le cluster (demander à P2 la version adaptée). Si l'accès est refusé ou impossible, ne pas utiliser de kubeconfig admin : demander à P2 de corriger les permissions ou le réseau. Garder ce terminal ouvert. Depuis Windows, ouvrir http://localhost:8080, Live Command, puis copier le **jeton local affiché par l'agent** dans le champ prévu. Ce n'est pas le jeton Kubernetes. En lecture seule, le bouton de restart est désactivé et le serveur refuse l'action.

Pour le redémarrage facultatif, seulement si P2 a activé le rôle correspondant, arrêter l'agent (Ctrl+C) puis :

```bash
python3 ops-local/agent.py --kubeconfig ~/.kube/phoenix-nexus.yaml --context phoenix-nexus --allow-restart
```

Reconnexion avec le nouveau jeton. L'action demande confirmation et ne touche que `deployment/api` dans `phoenix-staging`. Elle modifie l'annotation du pod template : Kubernetes déclenche le rollout ; la réponse n'indique PAS que le service est déjà rétabli. Vérifier « État du rollout », les pods et les sondes HTTP de la recette. Les sondes du frontend local contrôlent uniquement votre Compose local, pas le cluster ! Pour vérifier la recette, consulter séparément `http://staging.phoenix.lab`. Aucun redémarrage automatique. Ne pas intervenir pendant un déploiement CI ou une expérience P4.

## Sécurité et limites

- Aucune commande libre, shell, suppression, accès Secret, exec dans les pods ou accès production.
- Contrôle origine/Host, jeton constant-time, confirmation serveur, une action à la fois, délai minimum 60 s entre tentatives restart, timeout et logs d'action locaux (sans jeton).
- Logs limités aux 80 dernières lignes et 20 000 octets d'un pod sélectionné par kubectl pour le deployment API. Filtrage de secrets au mieux, non exhaustif. Ne pas diffuser les sorties brutes.
- Dépend de la connectivité WSL → API Kubernetes et des permissions P2. Le navigateur Windows doit pouvoir joindre le port localhost WSL 8765. Si le navigateur refuse l'accès local, ne désactiver aucune protection : garder le mode HTTP et utiliser kubectl manuellement.
- Arrêter l'agent à la fin de la démonstration ; P2 peut retirer les deux bindings et rôles, puis supprimer le service account pour retirer l'accès associé. Les permissions fournies doivent rester limitées au labo.
- Pour un usage réel : agent serveur audité derrière SSO/RBAC, HTTPS, approbation, audit persistant, politique d'admission, procédures de changement et supervision externe.

## Extension V4 — stockage et découverte

Voir `../NEXUS_V4.md` pour le mode `--local-only`, le journal SQLite et les imports de rapports. Appliquer le rôle de lecture V4 pour obtenir aussi la liste des Services. Le journal d'audit enregistre les actions autorisées exécutées et leurs codes de retour, sans sorties brutes ; les demandes de redémarrage sont journalisées avant exécution. Il ne remplace pas un audit de sécurité centralisé. Les notes sont locales et séparées des tickets PostgreSQL. Les tests supplémentaires `test_v4.py` couvrent stockage, accès et contrat des commandes.
