
# Documentation CI/CD — Projet Phoenix

## 1. Architecture du pipeline
Le pipeline s'exécute sur `main` après relecture de Merge Request via un runner dédié (tag `phoenix`, exécuteur `shell`, `concurrent = 1` sur `devops01`).

```text
main (MR relue) --> test --> build + scan --> publish --> staging --> smoke --> prod (manuel)