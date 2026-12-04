# Liens QR publics sécurisés

Les QR de consultation de flashcards utilisent une capacité opaque : le jeton aléatoire n’est jamais stocké en clair et sa signature HMAC-SHA-256 est vérifiée avant toute lecture de la carte.

La variable sensible `QR_LINK_SECRET` doit être définie dans les environnements Production et Preview. Toute rotation de cette clé invalide les URL QR précédemment émises ; les nouveaux PDF génèrent alors de nouveaux liens valides.


## Propriété et révocation

La création de liens est réservée aux administrateurs et professeurs. Un professeur ne peut créer un lien que pour une carte associée à au moins un deck dont il est le créateur. Le contrôle prend en compte l'association many-to-many `deck_cards` et le champ historique `cards.deck_pk`.

Chaque nouveau lien enregistre son créateur dans `card_public_qr_links.created_by`. La route authentifiée `POST /cards/public-qr-links/{qr_link_pk}/revoke` permet à un professeur de révoquer ses propres liens et à un administrateur de révoquer tout lien. Les anciens liens, dont le créateur n'est pas connu, ne peuvent être révoqués que par un administrateur.

La dépublication d'un deck ne révoque pas les QR déjà imprimés : ils restent publics jusqu'à leur révocation explicite ou à la suppression de la carte. Les réponses de la fiche QR et de son audio utilisent `Cache-Control: no-store`. Cela empêche leur mise en cache HTTP normale, mais ne peut pas effacer une copie déjà téléchargée par un visiteur.

La migration ajoutant `created_by` est nullable afin de préserver tous les liens existants. Le format des URL, le jeton opaque et la clé HMAC ne changent pas.
