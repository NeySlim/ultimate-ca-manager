export default {
  helpContent: {
    title: 'Demandes de signature de certificat',
    subtitle: 'Gérer le flux de travail des CSR',
    overview: 'Téléversez, examinez et signez les demandes de signature de certificat. Les CSR permettent aux systèmes externes de demander des certificats à vos AC sans exposer les clés privées.',
    sections: [
      {
        title: 'Flux de travail',
        items: [
          { label: 'Générer une CSR', text: 'Créer une nouvelle CSR avec paire de clés directement dans UCM : RSA, EC, Brainpool ou ML-DSA-44/65/87' },
          { label: 'Téléverser une CSR', text: 'Accepter des fichiers CSR encodés en PEM ou coller du texte PEM. Importer ouvre l’Import intelligent et n’apparaît qu’avec read:certificates et write:certificates sur toutes les AC ; un compte limité à certaines AC téléverse une CSR par l’API, POST /api/v2/csrs/upload ou /api/v2/csrs/import' },
          { label: 'Examiner', text: 'Inspecter le sujet, les SAN, le type de clé et la signature avant de signer' },
          { label: 'Signer', text: 'Sélectionner une AC, le type de certificat, définir la période de validité et émettre le certificat' },
          { label: 'Contrôles de la demande', text: 'Le sujet et les noms de la demande sont soumis aux règles du formulaire d’émission : CN de 64 caractères au plus, C sur deux lettres, noms DNS en syntaxe RFC 5280 (ni espace, ni tiret bas, ni point final, ni adresse IP, ni dernier label entièrement numérique, ni joker au-delà du premier label). Un CN en syntaxe de nom DNS donne un nom DNS (un seul label pour un certificat de serveur ou d’appareil, aucun pour S/MIME) ; un autre n’en donne aucun, avec un avis quand un CN de serveur ressemble à un hôte. Une sous-AC n’en reçoit aucun, et une emailAddress valide dans le sujet est ajoutée au SAN. Chaque refus indique sa raison' },
          { label: 'Ajouter des noms', text: 'À la signature, ajouter des noms e-mail, DNS, IP ou URI à ceux de la demande, par exemple l’adresse e-mail d’un certificat S/MIME demandé depuis une carte à puce. Ils passent les contraintes de noms de l’AC, les politiques d’émission et l’approbation comme les autres' },
          { label: 'Signer à nouveau', text: 'Dans Historique, remettre une demande signée en attente pour la signer une nouvelle fois avec d’autres EKU, noms ou une autre validité, sans générer de nouvelle clé' },
          { label: 'Télécharger', text: 'Télécharger la CSR originale au format PEM' },
          { label: 'Télécharger la clé', text: 'Télécharger la clé privée d’une CSR générée dans UCM, pour la déployer à côté d’un certificat émis par une AC externe (nécessite la permission read:private_keys)' },
        ]
      },
      {
        title: 'États',
        items: [
          { label: 'En attente', text: 'CSR en attente d’examen et de signature' },
          { label: 'Signée', text: 'Demandes signées avec leur certificat : téléchargez l’un ou l’autre, ou signez la demande à nouveau. Les deux listes paginent, recherchent et trient sur toutes les demandes ; celle des demandes signées recherche aussi par AC signataire' },
          { label: 'Détail', text: 'Le nom d’une demande ouvre son détail sous la liste : Aperçu (sujet, demandeur, clé, état), Détails (champs du sujet, noms) et PEM. Signer et Télécharger sont ses boutons ; la clé, Vérifier le statut, Signer à nouveau, Dupliquer (une nouvelle CSR ou un nouveau certificat avec le même sujet et les mêmes SAN, et une nouvelle clé) et Supprimer sont dans son menu ⋯' },
        ]
      },
    ],
    tips: [
      'Les CSR préservent la clé privée du demandeur : elle ne quitte jamais son système',
      'Téléverser la clé attache une clé privée à une CSR en attente, pour que le certificat signé puisse être exporté en PKCS#12',
      'Un certificat importé pour une CSR générée dans UCM complète cette CSR : l’enregistrement conserve sa clé privée, le certificat s’exporte donc avec elle',
      'Utilisez le mode AC Microsoft pour signer les CSR via AD CS lorsque vous êtes connecté à une PKI Windows',
      'Un certificat pour une clé ML-DSA ne garde que les bits de signature : keyEncipherment, dataEncipherment et keyAgreement demandés par le template sont retirés, et le résultat l’indique',
      'Une CSR générée avec related_to (API, exige read:private_keys) désigne un certificat existant A : la signer émet un certificat lié à A (RFC 9763), refusé s’il affirme un key usage ou un EKU absent de A',
      'À la signature, utilisez « EKU supplémentaires » pour ajouter Microsoft RDP, smartcard logon, IPsec ou tout OID : l’EKU existante du CSR est reconstruite avec le jeu fusionné',
      'Quand une politique ou l’expiration de l’AC émettrice raccourcit la validité demandée, le résultat l’indique : "Issued for N day(s) instead of the M requested", avec la raison',
    ],
  },
  helpGuides: {
    title: 'Demandes de signature de certificat',
    content: `
## Vue d’ensemble

Les demandes de signature de certificat (CSR) permettent aux systèmes externes de demander des certificats sans exposer leurs clés privées. La CSR contient la clé publique et les informations du sujet ; la clé privée reste chez le demandeur.

## États

Les puces au-dessus de la liste passent d’une liste à l’autre, chacune comptée.

### En attente
CSR en attente d’examen et de signature. Les nouvelles CSR apparaissent ici après le téléversement.

### Signée
Demandes signées, chacune avec le certificat qu’elle a produit. **Télécharger le certificat** et, dans le menu **⋯**, **Télécharger la CSR** récupèrent l’un ou l’autre, et **Signer à nouveau** remet la demande en attente.

## Générer une CSR

UCM peut générer une CSR et une paire de clés directement :

1. Cliquez sur **Générer une CSR**
2. Remplissez les champs du sujet (CN obligatoire)
3. Ajoutez des noms alternatifs du sujet si nécessaire
4. Sélectionnez le type et la taille de la clé (RSA 2048/4096, ECDSA P-256/P-384/P-521, Brainpool, ML-DSA-44/65/87)
5. Cliquez sur **Générer**

La CSR et la clé privée sont créées et stockées dans UCM. La CSR apparaît dans l’onglet En attente prête à être signée.

> 💡 C’est pratique lorsque vous souhaitez qu’UCM gère l’ensemble du cycle de vie. CSR, signature et stockage des clés.

Un certificat signé pour une clé **ML-DSA** ne garde que les bits de signature : keyEncipherment, dataEncipherment et keyAgreement demandés par le template sont retirés, et le résultat nomme ce qui a été retiré.

### Demandes de certificat lié (RFC 9763)

Via l’API, \`related_to\` désigne un certificat existant **A** dont UCM détient la clé privée ; elle exige la permission \`read:private_keys\`, et chaque usage de la clé de A est audité. La CSR générée porte alors une **relatedCertRequest** signée par la clé de A. La signer émet un certificat lié à A, second membre d’une paire hybride, qui se révoque et se renouvelle avec A. La signature est refusée si A est révoqué, expiré ou n’est pas un certificat d’entité finale, ou si le nouveau certificat affirme un key usage ou un EKU absent de A.

## Téléverser une CSR

1. Cliquez sur **Téléverser une CSR**
2. Collez du texte PEM ou téléversez un fichier PEM
3. UCM valide la signature de la CSR et affiche les détails
4. La CSR apparaît dans l’onglet En attente

**Importer** ouvre l’Import intelligent : il n’apparaît qu’avec \`read:certificates\` et \`write:certificates\` sur toutes les AC. Un compte dont les droits ne valent que sur certaines AC téléverse une CSR par l’API, \`POST /api/v2/csrs/upload\` (PEM en JSON) ou \`POST /api/v2/csrs/import\` (fichier ou PEM collé), que son \`write:csrs\` sur certaines AC permet ; la demande attend parmi ses propres demandes en attente.

## Examiner une CSR

Cliquez sur le nom d’une demande : son détail s’ouvre sous la liste, avec :
- **Sujet** : CN, O, OU, C, etc.
- **SAN** : Noms DNS, adresses IP, e-mails
- **Info clé** : Algorithme, taille, empreinte de la clé publique
- **Signature** : Algorithme et validité

## Signer une CSR

### Signature par AC locale

1. Sélectionnez une CSR en attente
2. Cliquez sur **Signer**
3. Choisissez la **AC de signature** (doit posséder une clé privée)
4. Sélectionnez le **type de certificat** (serveur, client, signature de code, e-mail)
5. Définissez la **période de validité** : une quantité et une unité, des secondes aux années, en jours par défaut, 60 secondes au moins (une AC intermédiaire en jours entiers)
6. **Ajoutez des noms** (e-mail, DNS, IP, URI) à ceux de la demande si nécessaire
7. Cliquez sur **Signer**

En mode AC Microsoft, le modèle AD CS est choisi à la place du type de certificat.

Le certificat résultant apparaît sur la page des certificats.

> 💡 Une demande générée sur une carte à puce ne porte souvent qu’un CN. Pour un certificat S/MIME, choisissez le type « E-mail (S/MIME) » et ajoutez l’adresse : elle devient le nom alternatif du sujet du certificat. Les noms ajoutés passent les contraintes de noms de l’AC, les politiques d’émission et l’approbation comme les autres, et l’approbateur les voit.

Ce qu’une demande peut porter est contrôlé comme sur le formulaire d’émission, et chaque refus indique sa raison :
- **Sujet** : CN, O et OU de 64 caractères au plus, L et ST de 128, C un code pays à deux lettres en PrintableString (RFC 5280 annexe A)
- **Noms DNS** : lettres, chiffres et tirets dans des labels séparés par des points (pas de tiret bas), un joker seulement comme premier label entier, pas de point final, un dernier label non entièrement numérique, jamais une adresse IP. Un nom internationalisé saisi dans le formulaire est émis sous sa forme A-label (\`xn--\`)
- **Noms issus du CN** : une demande sans SAN reçoit un nom DNS de son CN seulement quand le CN est en syntaxe de nom DNS (jamais \`John Doe\`) ; un label unique comme \`intranet\` ne compte que pour un certificat de serveur ou d’appareil, pas pour client, e-mail ou signature de code, et un certificat e-mail (S/MIME) n’en reçoit aucun, même d’un CN à points comme \`john.doe\` ; un CN de serveur qui ressemble à un hôte et n’en donne aucun est signalé dans un avis, et une sous-AC n’en reçoit aucun. Le formulaire d’émission suit la même règle pour un certificat de serveur
- **E-mail dans le sujet** : une emailAddress valide est aussi ajoutée au SAN comme nom e-mail, pour tout type de certificat
- **Key Usage** : une demande sans Key Usage reçoit celui de son type, comme sur le formulaire d’émission (client, signature de code et e-mail inclus)
- Une AC parente avec pathLen 0, ou un nom hors des contraintes de noms de l’AC, est refusé avec cette raison ; le CN à points d’un certificat e-mail n’est contrôlé comme nom DNS que si le certificat porte aussi Server Auth

### Signature par AC Microsoft

Si des connexions AC Microsoft sont configurées, un onglet **AC Microsoft** apparaît dans le modal de signature :

1. Sélectionnez une CSR en attente et cliquez sur **Signer**
2. Passez à l’onglet **AC Microsoft**
3. Sélectionnez la **connexion AC Microsoft**
4. Sélectionnez le **modèle de certificat** (chargé automatiquement depuis l’AC)
5. Cliquez sur **Signer**

Si le modèle nécessite l’approbation d’un gestionnaire, la demande reste En attente dans UCM. Ouvrez-la dans **En attente** et cliquez sur **Vérifier le statut** dans son menu **⋯** pour récupérer le certificat une fois émis par l’AC (il faut aussi le droit de signer des CSR), ou approuvez-la depuis le panneau de contrôle AC de la connexion.

### Inscription pour le compte d’autrui (EOBO)

Lors de la signature via AC Microsoft, vous pouvez inscrire pour le compte d’un autre utilisateur :

1. Sélectionnez la connexion AC Microsoft et le modèle
2. Cochez **Inscription pour le compte d’autrui (EOBO)**
3. Les champs **DN du bénéficiaire** et **UPN du bénéficiaire** se remplissent automatiquement à partir du sujet et du SAN e-mail de la CSR
4. Ajustez les valeurs si nécessaire et cliquez sur **Signer**

> ⚠️ EOBO nécessite un certificat d’agent d’inscription configuré sur le serveur AD CS, et le modèle doit autoriser l’inscription pour le compte d’autres utilisateurs.

### Signature par AC externe

Pour un certificat délivré par une AC publique ou tierce, conservez la clé dans UCM et n’envoyez que la demande :

1. **Générer une CSR** dans UCM, puis **Télécharger la CSR** et soumettez-la à l’AC externe
2. Au retour du certificat, importez-le depuis la page Certificats (**Importer**, fichier ou PEM collé) ou via **Import et export → Import intelligent**
3. UCM reconnaît le certificat par sa clé publique, complète la CSR en attente et conserve sa clé privée : le certificat s’exporte alors avec la clé (PEM, PKCS#12, JKS) comme n’importe quel autre

La CSR passe de **En attente** à **Historique**. Si le certificat doit être installé ailleurs, **Télécharger la clé privée** sur la CSR en attente fournit la clé (nécessite la permission read:private_keys, comme toute exportation directe de clé).

> 💡 La correspondance se fait sur la paire de clés, elle fonctionne donc même lorsque l’AC réécrit le sujet (beaucoup d’AC publiques ne conservent que le CN).

## Signer une demande à nouveau

Un appareil qui garde sa clé, comme une carte à puce, ne peut souvent pas produire deux fois la même demande. Dans **Historique**, **Signer à nouveau** remet la demande conservée en **En attente**, avec la même clé publique, pour la signer une nouvelle fois avec d’autres EKU, noms ou une autre validité. Le certificat déjà émis reste inchangé : révoquez-le s’il ne doit plus servir.

> 💡 Le renouvellement reste refusé pour un certificat dont UCM ne détient pas la clé privée, car il révoquerait le numéro de série que l’appareil présente encore.

## Ajouter une clé privée

Avant la signature, **Téléverser la clé** (dans le menu **⋯** de la demande) attache la clé privée à une CSR en attente, pour que le certificat signé puisse être exporté en PKCS#12. Une demande signée ne propose plus cette action.

> 💡 C’est utile lorsque le demandeur envoie à la fois la CSR et la clé de manière sécurisée.

## Supprimer des CSR

La suppression retire une CSR en attente de UCM. Une demande signée est son certificat : il se supprime depuis la page Certificats, pas ici.
`
  }
}
