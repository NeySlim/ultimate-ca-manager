export default {
  helpContent: {
    title: 'Contrôle d’accès basé sur les rôles',
    subtitle: 'Gestion granulaire des permissions',
    overview: 'Définissez des rôles personnalisés avec des permissions granulaires. Les rôles système (Admin, Opérateur, Auditeur, Lecteur, Aucun accès) sont intégrés. Les rôles personnalisés vous permettent de contrôler exactement quelles opérations chaque utilisateur peut effectuer, et sur quelles AC.',
    sections: [
      {
        title: 'Rôles système',
        definitions: [
          { term: 'Admin', description: 'Accès complet à toutes les fonctionnalités et paramètres' },
          { term: 'Opérateur', description: 'Peut gérer les certificats, AC, CSR, ACME, SSH et les paramètres qu’un admin ne réserve pas ; modèles et groupes en lecture seule, aucun accès aux utilisateurs ni au RBAC' },
          { term: 'Auditeur', description: 'Accès en lecture seule à toutes les données opérationnelles pour la conformité et l’audit' },
          { term: 'Lecteur', description: 'Accès de base en lecture seule aux certificats, AC et modèles' },
          { term: 'Aucun accès', description: 'Aucune permission propre : le compte détient ce que lui donnent son rôle personnalisé et ses groupes. Rôle intégré d’un compte dont la lecture est limitée à certaines AC, puisque tous les autres lisent toutes les AC' },
        ]
      },
      {
        title: 'Rôles personnalisés',
        items: [
          { label: 'Créer un rôle', text: 'Définir un nouveau rôle avec un nom et une description' },
          { label: 'Hérite de', text: 'Le rôle choisi à la création donne aussi ses permissions : un rôle personnalisé, ou l’un des rôles intégrés Opérateur, Auditeur ou Lecteur. Celles d’un rôle intégré suivent les versions d’UCM ; la grille montre les permissions héritées cochées et en lecture seule' },
          { label: 'Matrice de permissions', text: 'L’onglet Permissions d’un rôle personnalisé montre chaque ressource avec des cases sous Lire, Écrire et Supprimer ; la case de la colonne Tous les accorde ou les retire toutes, et Enregistrer les modifications enregistre le rôle' },
          { label: 'Couverture', text: 'L’onglet Aperçu donne le décompte n/N des permissions accordées au rôle' },
          { label: 'Nombre d’utilisateurs', text: 'La colonne Utilisateurs donne les comptes qui portent chaque rôle ; les pastilles Système et Personnalisé au-dessus de la liste la restreignent' },
          { label: 'Permissions des rôles système', text: 'Un rôle système affiche les permissions que UCM lui applique ; Admin affiche toutes les permissions de la matrice' },
          { label: "Permissions des AC SSH (v2.248)", text: "read:ssh_cas, write:ssh_cas et delete:ssh_cas régissent les AC SSH : write:ssh ne les crée ni ne les modifie plus. Les rôles, groupes et clés d’API qui détenaient une permission SSH ont reçu la permission correspondante à la mise à jour" },
        ]
      },
      {
        title: 'Portée : AC',
        content: 'Un rôle personnalisé peut limiter à des AC choisies les permissions sur les certificats, les CSR, les clés privées, les AC, les approbations et la récupération de clés. Toutes les autres permissions s’appliquent à toutes les AC.',
        items: [
          { label: 'Limiter une permission', text: 'Dans la section Permissions, cochez la permission, puis appuyez sur le bouton AC à côté : son titre passe de Toutes les AC à AC choisies. Enregistrer les modifications enregistre le rôle' },
          { label: 'Choisir les AC', text: 'La section Portée : AC liste les AC par hiérarchie, chaque racine suivie des AC situées sous elle. Une AC ne couvre pas ses AC filles, et une AC créée plus tard n’entre dans aucune portée : Ajouter ses AC filles coche celles qui existent sous l’une d’elles. Sans AC cochée, les permissions limitées ne donnent rien' },
          { label: 'Union', text: 'Un compte détient ce que lui donnent ensemble son rôle intégré, son rôle personnalisé (avec les rôles dont il hérite, chacun sur ses propres AC) et ses groupes. Une permission accordée sur toutes les AC par l’une de ces sources est détenue sur toutes les AC ; sinon, sur les AC de toutes les sources qui la limitent' },
          { label: 'Lecture limitée', text: 'Donnez au compte le rôle intégré Aucun accès : tous les autres lisent les certificats et les AC de toutes les AC. Accordez read:cas sur les mêmes AC que les permissions sur les certificats, puisque les sélecteurs d’AC ne listent que les AC que le compte lit. Un compte qui détient write:cas lit toutes les AC, quelles que soient les AC de son read:cas. Dans les éditeurs de rôle et de groupe, read:cas est alors cochée et grisée, incluse dans write:cas, et une limite de read:cas enregistrée à côté est stockée sur toutes les AC' },
          { label: 'Ce que voit le compte', text: 'Les listes, recherches, décomptes, la vue d’ensemble, les rapports et les exports ne contiennent que ses AC ; un certificat, une CSR, une AC ou une demande d’une autre AC n’existe pas pour lui. Les clés API portent la portée de leur propriétaire, relue à chaque requête' },
          { label: 'Non limité', text: 'L’administration des AC, les modèles, les politiques, le journal d’audit (read:audit lit toutes les AC), les protocoles (ACME, SCEP, EST, inscription Windows, OCSP, CRL, TSA) et les paramètres restent globaux. Les certificats dont l’émetteur n’est pas une AC d’UCM, la découverte, les connexions aux AC Microsoft et l’import intelligent sont réservés aux comptes qui détiennent la permission sur toutes les AC' },
        ]
      },
    ],
    tips: [
      'Suivez le principe du moindre privilège : n’accordez que les permissions nécessaires',
      'Les rôles système ne peuvent pas être modifiés ou supprimés',
      'Basculez des catégories entières on/off pour une configuration rapide des rôles',
    ],
  },
  helpGuides: {
    title: 'Contrôle d’accès basé sur les rôles',
    content: `
## Vue d’ensemble

RBAC fournit une gestion granulaire des permissions. Définissez des rôles personnalisés avec des permissions spécifiques et attribuez-les aux utilisateurs ; un groupe accorde son propre ensemble de permissions à ses membres.

## Rôles système

Cinq rôles intégrés qui ne peuvent pas être modifiés ou supprimés. La page RBAC affiche chacun avec les permissions qu’UCM lui applique :

- **Admin** : Accès complet à tout
- **Opérateur** : Gérer les certificats, AC, CSR, ACME, SSH et les paramètres système ; modèles et groupes en lecture seule. Pas d’accès aux utilisateurs ni au RBAC
- **Auditeur** : Accès en lecture seule à toutes les données opérationnelles (certificats, AC, ACME, SCEP, HSM, journaux d’audit, politiques, groupes) mais pas aux paramètres ou à la gestion des utilisateurs
- **Lecteur** : Accès de base en lecture seule aux certificats, AC, CSR, modèles et magasin de confiance
- **Aucun accès** : Aucune permission : le compte détient ce que lui donnent son rôle personnalisé et ses groupes. Un compte dont la lecture est limitée à certaines AC prend ce rôle, puisque tous les autres lisent toutes les AC

## Rôles personnalisés

### Créer un rôle personnalisé
1. Cliquez sur **Créer un rôle**
2. Entrez un **nom** et une description optionnelle
3. Configurez les permissions à l’aide de la **matrice de permissions**
4. Cliquez sur **Créer**

### Matrice de permissions
Les permissions sont organisées par catégorie :
- **AC** : Créer, lire, mettre à jour, supprimer, importer, exporter (certificat seul : voir Clés privées)
- **Certificats** : Émettre, lire, révoquer, renouveler, supprimer, exporter (certificat seul : voir Clés privées)
- **Clés privées** : Export direct de la clé privée d’un certificat ou d’une AC (\`read:private_keys\`). Aucun rôle intégré hormis Admin ne la détient ; un rôle personnalisé peut l’accorder. Les rôles sans cette permission passent par la récupération de clés
- **CSR** : Créer, lire, signer, supprimer
- **Modèles** : Créer, lire, mettre à jour, supprimer
- **Utilisateurs** : Lire (la gestion des comptes est réservée aux administrateurs)
- **Groupes** : Lire (créer, modifier et supprimer des groupes est réservé aux administrateurs)
- **Paramètres** : Lire, mettre à jour
- **Audit** : Lire, exporter (le nettoyage est réservé aux administrateurs)
- **ACME** : Configurer, gérer les comptes
- **SCEP** : Configurer, approuver les requêtes
- **Magasin de confiance** : Gérer les certificats de confiance
- **HSM** : Consulter, supprimer (ajouter ou modifier un fournisseur est réservé aux administrateurs)
- **SSH** : Gérer les AC et certificats SSH
- **Politiques** : Consulter les politiques de certificat
- **Approbations** : Consulter et décider des demandes d’approbation
- **Récupération de clés** : Demander des récupérations et consulter les demandes (l’approbation est réservée aux administrateurs)

Un rôle personnalisé peut accorder toute permission vérifiée par UCM, sauf celles réservées aux administrateurs : l’accès complet et les jokers, toute action d’administration (approbation des récupérations de clés, administration du système et des utilisateurs), la gestion des comptes, le SSO, les déploiements, la modification du connecteur AD et des fournisseurs HSM, les événements système et la suppression du journal d’audit. Une permission enregistrée que le rôle ne peut pas accorder est affichée comme ignorée et conservée telle quelle.

### Hériter d’un rôle
**Hérite de**, défini à la création du rôle, ajoute ce que donne un autre rôle : un rôle personnalisé, ou l’un des rôles intégrés **Opérateur**, **Auditeur** ou **Lecteur**. Les permissions d’un rôle intégré sont lues au moment où elles servent et suivent donc les versions d’UCM : une permission qu’une mise à jour ajoute à Opérateur parvient aux rôles qui en héritent. Admin et Aucun accès ne peuvent pas être parents.

### Bascules de catégorie
Cliquez sur un en-tête de catégorie pour activer/désactiver toutes les permissions de cette catégorie d’un coup.

### Indicateur de couverture
Une barre et un décompte n/N montrent quelle part de l’ensemble total des permissions le rôle couvre.

## Attribuer des rôles

Les rôles sont attribués :
- **Directement** : Sur la page Utilisateurs, modifiez un utilisateur et sélectionnez un rôle intégré et, si besoin, un rôle personnalisé qui s’y ajoute. Les changements s’appliquent dès la requête suivante de l’utilisateur
- **Via les groupes** : Un groupe accorde un ensemble de permissions ; chaque membre les reçoit en plus de son propre rôle

## Permissions effectives

Les permissions effectives d’un utilisateur sont calculées comme l’union de :
1. Les permissions de son rôle intégré
2. Les permissions de son rôle personnalisé, y compris celles des rôles dont il hérite
3. Les permissions accordées par les groupes auxquels il appartient

La règle la plus permissive l’emporte (modèle additif, pas de règles de refus). Une permission accordée sur toutes les AC par une source est détenue sur toutes les AC ; une permission limitée par chaque source qui l’accorde est détenue sur l’union de leurs AC.

## Limiter des permissions à certaines AC

Un rôle personnalisé, et un groupe, peuvent accorder ces permissions sur des AC choisies seulement : certificats (\`read\`, \`write\`, \`delete\`), clés privées, CSR, AC (\`read:cas\`), approbations et récupération de clés. Toutes les autres permissions s’appliquent à toutes les AC, même sur un rôle qui en limite certaines.

### Définir la portée
1. Ouvrez le rôle personnalisé, section **Permissions**, et cochez la permission
2. Appuyez sur le bouton **AC** à côté : son titre passe de **Toutes les AC** à **AC choisies**
3. Ouvrez la section **Portée : AC** et cochez les AC, listées par hiérarchie, chaque racine suivie des AC situées sous elle
4. Cliquez sur **Enregistrer les modifications**

Un rôle dont on hérite garde ses propres AC : hériter d’un rôle limité à certaines AC donne ses permissions sur ces AC, pas sur davantage. Sans AC cochée, les permissions limitées ne donnent rien, et la section le dit. Dans la grille d’un rôle enfant, une permission que le parent donne sur toutes les AC est cochée et en lecture seule ; une permission que le parent limite garde l’état propre de l’enfant, modifiable, avec **Héritée :** et les AC des rôles au-dessus de lui à côté, puisque l’enfant peut encore la donner sur toutes les AC ou sur ses propres AC.

### AC filles
Une AC ne couvre pas ses AC filles, et une AC créée plus tard n’entre dans aucune portée tant qu’elle n’est pas ajoutée. **Ajouter ses AC filles** coche toutes les AC qui existent sous l’une d’elles au moment de l’appui.

### Un compte limité à certaines AC
Donnez-lui le rôle intégré **Aucun accès** et le rôle personnalisé (ou des groupes) : tous les autres rôles intégrés lisent les certificats et les AC de toutes les AC. Accordez \`read:cas\` sur les mêmes AC que les permissions sur les certificats, puisque les sélecteurs d’AC de la console ne listent que les AC que le compte lit. Un compte qui détient \`write:cas\` lit toutes les AC, quelles que soient les AC de son \`read:cas\`. Dans les éditeurs de rôle et de groupe, \`read:cas\` est alors cochée et grisée, incluse dans \`write:cas\`, et une limite de \`read:cas\` enregistrée à côté est stockée sur toutes les AC.

Le compte ne voit alors que ses AC : les listes, recherches, décomptes, la vue d’ensemble, les rapports et les exports ne contiennent qu’elles, et un certificat, une CSR, une AC, une approbation ou une demande de récupération de clé d’une autre AC répond comme s’il n’existait pas. Une action que ses permissions ne donnent pas sur l’AC d’un certificat est refusée avec \`Insufficient permissions for this CA\`. Ses CSR en attente, qui n’ont pas encore d’AC, sont celles qu’il a créées. Ses clés API portent sa portée, relue à chaque requête.

### Ce qui n’est pas limité
- L’administration des AC (création, modification ou suppression d’une AC, CRL, OCSP), les modèles, les politiques et les paramètres
- Le journal d’audit : \`read:audit\` lit les entrées de toutes les AC
- Les protocoles (ACME, SCEP, EST, inscription Windows, OCSP, CRL, TSA), qui n’ouvrent pas de session de compte UCM
- Les certificats dont l’émetteur n’est pas une AC d’UCM, la découverte, les connexions aux AC Microsoft, l’import OPNsense et l’import intelligent : réservés aux comptes qui détiennent la permission sur toutes les AC

> ⚠ Les rôles système ne peuvent pas être modifiés ou supprimés. Créez des rôles personnalisés pour des besoins spécifiques.
`
  }
}
