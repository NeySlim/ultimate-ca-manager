export default {
  helpContent: {
    title: 'Modules de sécurité matériels',
    subtitle: 'Stockage de clés externe',
    overview: 'Intégrez des modules de sécurité matériels pour le stockage sécurisé des clés privées. Prend en charge PKCS#11, AWS CloudHSM, Azure Key Vault, Google Cloud KMS et OpenBao/Vault Transit.',
    sections: [
      {
        title: 'Fournisseurs pris en charge',
        definitions: [
          { term: 'PKCS#11', description: 'Interface HSM standard de l’industrie (Thales, Entrust, SoftHSM)' },
          { term: 'AWS CloudHSM', description: 'HSM basé sur le cloud Amazon Web Services' },
          { term: 'Azure Key Vault', description: 'Stockage de clés géré Microsoft Azure' },
          { term: 'Google KMS', description: 'Service de gestion des clés Google Cloud' },
          { term: 'OpenBao / Vault Transit', description: 'Moteur de secrets Transit OpenBao ou HashiCorp Vault pour la gestion de clés en chiffrement-as-a-service' },
        ]
      },
      {
        title: 'Actions',
        items: [
          { label: 'Nouveau fournisseur', text: 'Configurer la connexion à un HSM (chemin de bibliothèque, identifiants, slot)' },
          { label: 'Tester la connexion', text: 'Vérifier que le HSM est joignable et que les identifiants sont valides ; pour un module PKCS#11, enregistre aussi ce qu’il déclare (bibliothèque, fabricant, versions de la bibliothèque et du firmware), affiché sur la page du fournisseur' },
          { label: 'Générer', text: 'Créer une nouvelle paire de clés directement sur le HSM' },
          { label: 'Synchroniser les clés', text: 'Relit les clés du fournisseur depuis le jeton : les nouvelles sont ajoutées, celles qui ont disparu du jeton sont retirées, sauf celles qu’une AC utilise, qui sont conservées. Si la lecture du jeton échoue, rien n’est retiré. Le message donne les décomptes, les clés conservées et les clés illisibles ; le bouton reste désactivé pendant la synchronisation' },
          { label: 'Statut', text: 'La liste donne le type, les clés, le dernier contrôle (son dernier test de connexion) et l’état de chaque fournisseur : Connecté, Suspendu, En erreur, Déconnecté ou Non testé ; avant une première connexion ses clés sont dites Pas encore lues, pas zéro. Le détail d’un fournisseur a son aperçu, ses clés et sa configuration' },
          { label: 'Suspendu', text: 'Le module a refusé le PIN ou les identifiants. UCM cesse de l’utiliser au premier refus, car beaucoup de modules verrouillent le PIN ou effacent leurs clés après quelques-uns. Modifiez le fournisseur pour donner le nouveau PIN, ou choisissez Réessayer, qui fait une seule tentative après confirmation' },
          { label: 'Délai maximal par appel', text: 'Combien de temps UCM attend le module, 15 secondes par défaut et 120 au plus. Passé ce délai, UCM abandonne l’appel, réessaie après une pause, et le reste d’UCM continue pendant ce temps. La création ou le listage de clés peut prendre quatre fois plus de temps' },
          { label: 'Certification', text: 'Déclarer la certification du HSM : Common Criteria EAL 4+, EUCC élevé, FIPS 140-3 niveau 3, FIPS 140-2 niveau 3 ou autre. Laissée vide, elle n’est pas déclarée. Le profil de conformité eu-acm n’accepte que Common Criteria EAL 4+, EUCC élevé et FIPS 140-3 niveau 3 (jusqu’au 31 décembre 2030) pour une AC adossée à un HSM' },
          { label: "Nom déjà utilisé (v2.249)", text: "Générer une clé sous un nom qu’OpenBao ou Azure Key Vault détient déjà est refusé (409) : importez une clé existante par une synchronisation de clés (POST /api/v2/hsm/providers/<id>/sync)" },
          { label: "Une génération à la fois (v2.249)", text: "Les générations de clé passent à tour de rôle sur chaque fournisseur, et celle qui attend encore après 60 secondes reçoit un 409. Une clé dont l’enregistrement n’a pas pu être stocké est supprimée du HSM" },
          { label: "PIN dans les sauvegardes (v2.249)", text: "Une sauvegarde contient en clair, dans l’archive protégée par son mot de passe, le PIN ou le jeton du fournisseur, afin de se restaurer sur une autre installation. Une valeur que seule la clé d’une autre installation ouvre est abandonnée à la restauration, avec une entrée de journal demandant de la saisir de nouveau" },
          { label: 'Clés et sauvegardes', text: 'Une sauvegarde ne contient jamais les clés conservées dans le module. Sauvegardez le module avec ses propres outils : une restauration sur un autre serveur demande le même module, ou ses clés restaurées dans un autre' },
          { label: "SoftHSM en mode FIPS (v2.247)", text: "Le mode FIPS refuse un nouveau fournisseur SoftHSM, SoftHSM n’étant pas un module validé ; UCM_FIPS_ALLOW_SOFTHSM=1 en autorise un pour les tests" },
        ]
      },
      {
        title: 'AC adossées à HSM (v2.130+)',
        content: 'Une fois un fournisseur HSM configuré, vous pouvez épingler la clé privée d’une AC à ce HSM dès sa création :',
        items: [
          { label: 'Bascule Stockage de clé', text: 'Sur le formulaire de création d’AC, choisir Local (chiffré en DB) ou HSM. Sélectionner le fournisseur + label de clé' },
          { label: 'Chemin de signature', text: 'Chaque émission, signature de CRL et signature OCSP de cette AC passe par le HSM, la clé ne sort jamais' },
          { label: 'Restrictions d’export', text: 'L’export PKCS#12, JKS et clé seule est désactivé pour les AC HSM (seul le certificat public / la chaîne peut être exporté)' },
          { label: 'CRL & OCSP', text: 'Les deux fonctionnent de manière transparente avec les AC HSM (signés via HSM)' },
          { label: 'Migration', text: 'Les AC locales existantes ne peuvent pas être déplacées vers un HSM après création, choisir à la création' },
          { label: 'Une autorité par clé', text: 'Une clé HSM sert une seule autorité, X.509 ou SSH. Les listes de clés existantes ne proposent que des clés inutilisées, une seconde AC sur une clé est refusée (409) avec le nom de l’AC qui la tient, et une clé ou son fournisseur ne peut pas être supprimé tant qu’une AC le tient' },
          { label: 'Une autre clé dans le module', text: 'UCM vérifie chaque signature avec la clé publique de l’AC avant d’émettre quoi que ce soit. Quand le module détient une autre clé sous le même identifiant, rien n’est émis et la dernière CRL reste publiée' },
          { label: 'Droits', text: 'Créer une AC sur une clé HSM, X.509 ou SSH, exige read:hsm en plus de write:cas ou write:ssh_cas ; sans lui, le choix HSM est indisponible' },
          { label: 'AC SSH', text: 'Une AC SSH, utilisateur ou hôte, peut utiliser une clé de signature RSA ou ECDSA P-256/P-384/P-521 (voir AC SSH). En mode HA, une clé sur SoftHSM ou sur un lecteur de carte à puce local est refusée, car elle n’existe que sur un nœud' },
        ]
      },
      {
        title: 'Clés ML-DSA',
        content: 'Les clés ML-DSA-44, ML-DSA-65 et ML-DSA-87 (FIPS 204) ne sont proposées que sur les fournisseurs qui signent avec elles. Elles signent les données elles-mêmes : aucun digest n’est choisi.',
        items: [
          { label: 'PKCS#11', text: 'Un jeton qui implémente PKCS#11 3.2 avec les mécanismes ML-DSA' },
          { label: 'OpenBao / Vault Transit', text: 'Types de clé Transit mldsa-44, mldsa-65 et mldsa-87' },
          { label: 'Google Cloud KMS', text: 'Versions de clé PQ_SIGN_ML_DSA, reprises de l’API KMS mais pas encore testées sur le service. KMS signe au plus 64 Kio de données : une CRL plus grande ne peut pas être signée' },
          { label: 'Non disponible', text: 'Les fournisseurs Azure Key Vault et AWS CloudHSM ne détiennent aucune clé ML-DSA, et le mode FIPS refuse ML-DSA sur tous les fournisseurs' },
        ]
      },
    ],
    tips: [
      'Utilisez SoftHSM pour les tests avant de déployer avec un HSM physique',
      'Les clés générées sur un HSM ne quittent jamais le matériel : elles ne peuvent pas être exportées',
      'Testez la connexion avant d’utiliser un fournisseur HSM pour la signature d’AC',
      'Pour les AC racines à longue durée de vie en production, préférez le stockage de clé adossé à HSM',
    ],
    warnings: [
      'La certification déclarée est l’affirmation de l’opérateur sur le HSM : UCM ne vérifie pas le matériel. Les profils alignés sur eIDAS la lisent pour contrôler la protection de la clé de l’AC',
      'Une mauvaise configuration du fournisseur HSM peut empêcher la signature de certificats',
      'Perdre l’accès au HSM signifie perdre l’accès aux clés qui y sont stockées',
    ],
  },
  helpGuides: {
    title: 'Modules de sécurité matériels',
    content: `
## Vue d’ensemble

Les modules de sécurité matériels (HSM) fournissent un stockage inviolable pour les clés cryptographiques. Les clés privées stockées sur un HSM ne quittent jamais le matériel, offrant le plus haut niveau de protection des clés.

## Fournisseurs pris en charge

### PKCS#11
L’interface HSM standard de l’industrie. Appareils pris en charge :
- **Thales Luna** / **SafeNet**
- **Entrust nShield**
- **SoftHSM** (logiciel, pour les tests)
- Tout appareil compatible PKCS#11

> 💡 **Docker** : SoftHSM est pré-installé dans l’image Docker. Au premier démarrage, un jeton par défaut est auto-initialisé et enregistré comme fournisseur \`SoftHSM-Default\` : prêt à l’emploi immédiatement. En mode FIPS, SoftHSM n’est pas un module validé : le fournisseur par défaut n’est pas créé et un fournisseur SoftHSM est refusé, sauf si \`UCM_FIPS_ALLOW_SOFTHSM=1\` en autorise un pour des tests.

Configuration :
- **Chemin de la bibliothèque** : Chemin vers la bibliothèque partagée PKCS#11 (.so/.dll)
- **Libellé du jeton** : Libellé du jeton à utiliser (obligatoire)
- **Slot** : Numéro de slot HSM (facultatif)
- **PIN** : PIN utilisateur pour l’authentification

### AWS CloudHSM
HSM basé sur le cloud Amazon Web Services :
- **ID du cluster** : Identifiant du cluster CloudHSM
- **Étiquette de token** : étiquette du token PKCS#11 CloudHSM
- **Utilisateur crypto / Mot de passe crypto** : l’utilisateur crypto (CU) avec lequel UCM se connecte ; aucune clé d’accès AWS n’est nécessaire

### Azure Key Vault
Stockage de clés géré Microsoft Azure :
- **URL du coffre** : Point de terminaison Azure Key Vault
- **ID du locataire** : Locataire Azure AD
- **ID client/Secret** : Identifiants du principal de service

### Google Cloud KMS
Service de gestion des clés Google Cloud :
- **Projet** : ID du projet GCP
- **Emplacement** : Emplacement de l’anneau de clés KMS
- **Anneau de clés** : Nom de l’anneau de clés
- **Identifiants** : Clé JSON du compte de service

Chaque version activée d’une clé est listée comme une clé à part. Après une rotation chez Google, une AC garde sa version. Supprimer une clé dans UCM planifie la destruction de sa seule version, ou de toutes les versions d’une clé symétrique. Quand une nouvelle clé n’est pas prête à temps, synchronisez les clés, puis choisissez-la comme clé existante.

### OpenBao / Vault Transit
Moteur de secrets Transit OpenBao ou HashiCorp Vault. Les clés sont gérées à distance via l’API Transit : aucune bibliothèque PKCS#11 requise.

Configuration :
- **URL** : Adresse du serveur (ex. \`https://openbao.example.com:8200\`)
- **Token** : Jeton d’authentification
- **Chemin de montage** : Point de montage du moteur Transit (par défaut : \`transit\`)
- **Espace de noms** : Espace de noms optionnel pour les configurations multi-locataires
- **Ignorer la vérification TLS** : Ignorer la vérification du certificat TLS (pour les certificats auto-signés)

Types de clés pris en charge :
- RSA 2048, 3072, 4096
- ECDSA P-256, P-384, P-521
- ML-DSA-44, ML-DSA-65, ML-DSA-87 (clés Transit \`mldsa-*\`, sur une version d’OpenBao qui les gère)
- AES-256-GCM (symétrique)

> 💡 OpenBao est un fork communautaire de HashiCorp Vault. UCM fonctionne avec les deux.

> 💡 Pour le développement, lancez OpenBao en mode dev : \`docker run -d -p 8200:8200 -e BAO_DEV_ROOT_TOKEN_ID=test-token quay.io/openbao/openbao:latest server -dev\`

## Gérer les fournisseurs

### Ajouter un fournisseur
1. Cliquez sur **Nouveau fournisseur**
2. Sélectionnez le **type de fournisseur**
3. Entrez les détails de connexion
4. Cliquez sur **Créer**
5. Cliquez sur **Tester** sur le nouveau fournisseur pour vérifier la connexion

### Tester la connexion
Testez toujours la connexion après avoir créé ou modifié un fournisseur. UCM vérifie qu’il peut communiquer avec le HSM et s’authentifier. Tant qu’il n’est pas connecté, le fournisseur est listé avec son état dans les formulaires de création d’AC et d’AC SSH, et aucune AC ne peut être créée dessus ; le formulaire propose le test à qui a \`write:hsm\`. Pour un module PKCS#11, le test enregistre aussi ce que le module déclare (bibliothèque, fabricant, versions de la bibliothèque et du firmware), affiché sur la page du fournisseur.

### Statut du fournisseur
Chaque fournisseur affiche un indicateur de statut de connexion :
- **Connecté** : Le HSM est accessible et authentifié
- **Déconnecté** : Impossible de joindre le HSM
- **Erreur** : Problème d’authentification ou de configuration
- **Suspendu** : Le module a refusé le PIN ou les identifiants. UCM cesse de l’utiliser au premier refus, car beaucoup de modules verrouillent le PIN ou effacent leurs clés après quelques-uns. Modifiez le fournisseur pour donner le nouveau PIN, ou choisissez **Réessayer**, qui fait une seule tentative après confirmation

**Délai maximal par appel** fixe combien de temps UCM attend le module, 15 secondes par défaut et 120 au plus. Passé ce délai, UCM abandonne l’appel, réessaie après une pause, et le reste d’UCM continue pendant ce temps.

## Gestion des clés

### Générer des clés
1. Sélectionnez un fournisseur connecté
2. Cliquez sur **Générer**
3. Choisissez l’algorithme (RSA 2048/4096, ECDSA P-256/P-384)
4. Entrez un label/alias pour la clé
5. Cliquez sur **Générer**

La clé est créée directement sur le HSM. UCM ne stocke qu’une référence.

### Clés ML-DSA
Les clés ML-DSA-44, ML-DSA-65 et ML-DSA-87 (FIPS 204) ne sont proposées que sur les fournisseurs qui signent avec elles :
- **PKCS#11** : un jeton qui implémente PKCS#11 3.2 avec les mécanismes ML-DSA
- **OpenBao / Vault Transit** : types de clé \`mldsa-44\`, \`mldsa-65\` et \`mldsa-87\`
- **Google Cloud KMS** : versions de clé \`PQ_SIGN_ML_DSA_*\`, reprises de l’API KMS mais pas encore testées sur le service. KMS signe au plus 64 Kio de données : une CRL plus grande ne peut pas être signée

Les fournisseurs Azure Key Vault et AWS CloudHSM ne détiennent aucune clé ML-DSA, et le mode FIPS refuse ML-DSA sur tous les fournisseurs. Une clé ML-DSA signe les données elles-mêmes : aucun digest n’est choisi.

### Synchroniser les clés
Cliquez sur **Synchroniser les clés** dans les détails du fournisseur pour relire les clés du jeton.
- Les nouvelles clés sont ajoutées.
- Les clés qui ont disparu du jeton sont retirées, sauf celles qu’une AC utilise : elles sont conservées.
- Si la lecture du jeton échoue, rien n’est retiré.

Le message donne les décomptes, le nombre de clés conservées parce qu’une AC les utilise, le nombre de clés illisibles et le nombre de clés utilisées par une AC dont le matériel a changé sur le jeton. Le bouton est désactivé pendant la synchronisation.
### Utiliser les clés HSM
Lors de la création d’une AC, sélectionnez un fournisseur HSM et une clé au lieu de générer une clé logicielle. Les opérations de signature de l’AC sont effectuées sur le HSM.

Une clé HSM sert une seule autorité, X.509 ou SSH. Créer une AC sur une clé HSM exige la permission \`read:hsm\` en plus de \`write:cas\` (\`write:ssh_cas\` pour une AC SSH), et une clé qu’une AC tient ne peut pas être supprimée. Supprimer l’AC laisse sa clé dans le module : supprimez la clé ici pour la détruire.

\`POST /api/v2/hsm/keys/{id}/sign\` répond \`409\` pour une clé que détient une AC X.509 ou SSH, ou une autre ligne de la même clé du jeton : cette clé ne signe que par son AC, où une AC dans le mode CA/Browser Forum contrôle d’abord. Le refus est journalisé.

Quand deux fournisseurs ouvrent le même jeton, UCM affiche deux fois la même clé, et la clé d’une AC ne peut être supprimée par aucun des deux. Pour retirer le doublon, supprimez son fournisseur : les clés restent dans le module. Après une rotation, les autres versions de la clé d’une AC ne peuvent pas non plus être supprimées dans UCM, car le module supprime toutes les versions d’un nom à la fois. Une clé qu’UCM ne peut pas distinguer de celle d’une AC, parce que le module n’en donne pas la clé publique, ne signe pas par l’API et ne se supprime pas : rétablissez sa clé publique dans le module, puis synchronisez les clés.

> ⚠ Les clés générées sur un HSM ne peuvent pas être exportées. Si vous perdez l’accès au HSM, vous perdez les clés : une sauvegarde d’UCM ne les contient pas, sauvegardez donc le module avec ses propres outils.

> 💡 Utilisez SoftHSM pour le développement et les tests avant le déploiement avec des HSM physiques.
`
  }
}
