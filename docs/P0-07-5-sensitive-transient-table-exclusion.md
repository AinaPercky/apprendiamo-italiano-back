# P0-07.5 — Exclusion de l'état OAuth temporaire de la réplication

## Décision

La table `oauth_authorization_codes` est explicitement locale à la base qui traite le flux OAuth PKCE. Elle stocke un état d'authentification temporaire et à usage unique, et non une ressource pédagogique ou une donnée métier partagée entre applications.

Elle est donc exclue de la réplication Neon ↔ Supabase dans les deux directions. Les deux endpoints PKCE utilisent exclusivement la session Neon primaire : si Neon est indisponible, ils répondent HTTP 503 au lieu de basculer vers Supabase et de séparer les étapes authorize/token sur deux bases.

## Comportement du backend

- Les insertions, mises à jour et suppressions SQL Core sur cette table sont exécutées normalement sur la base active, sans événement `sync_outbox`.
- Les ajouts, modifications et suppressions ORM sur cette table ne sont pas journalisés.
- Le rejeu d'un événement portant ce nom de table est refusé explicitement.
- Les événements `pending` déjà présents dans une ancienne outbox sont conservés et déplacés en quarantaine par le worker. Leur payload n'est ni supprimé ni copié vers l'autre base.
- Les autres tables continuent d'utiliser le contrat outbox, les reçus idempotents, les leases et la détection de conflits existants.

La quarantaine est volontairement distincte d'un statut `applied` : elle indique que l'événement n'a pas été répliqué et qu'une décision opérationnelle serait nécessaire pour toute évolution future.

## Base de données et déploiement

- Aucune migration Alembic n'est requise.
- Cette PR ne modifie aucune base et n'appelle aucun endpoint de production.
- Après fusion et déploiement seulement, le prochain cycle de réconciliation placera les anciens événements OAuth encore `pending` en quarantaine.
- Les lignes de la table OAuth restent gérées par le flux PKCE normal et leur expiration/nettoyage existant.
- Pendant une indisponibilité de Neon, le flux OAuth est temporairement indisponible (HTTP 503) ; les autres endpoints conservent leur stratégie de sélection/fallback actuelle.

## Sécurité

Ne pas réactiver cette table dans la réplication sans revoir le modèle de confiance, la durée de vie des codes, le traitement de leur consommation unique et la nécessité réelle d'un partage inter-base. Les codes sont stockés sous forme de hash dans le backend, mais restent des éléments sensibles d'état d'authentification.

## Validation

La suite `tests/test_sync_outbox_contract.py` couvre :
- l'absence d'événement pour le DML Core OAuth ;
- l'absence de journalisation pour les mutations ORM ;
- le refus de rejeu d'un événement OAuth ;
- la mise en quarantaine non destructive des événements historiques ;
- l'absence de commit lorsqu'aucun événement exclu n'est trouvé.

Le test d'intégration PostgreSQL existant continue de vérifier la réplication métier dans les deux directions et la mise en quarantaine des conflits.
