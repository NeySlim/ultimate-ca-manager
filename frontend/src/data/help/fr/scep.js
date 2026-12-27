export default {
  helpContent: {
    title: 'SCEP',
    subtitle: 'Protocole d’inscription de certificat simplifié',
    overview: 'SCEP permet aux appareils réseau (routeurs, commutateurs, pare-feu) et aux solutions MDM de demander et d’obtenir automatiquement des certificats. Les appareils s’authentifient à l’aide d’un mot de passe de défi.',
    sections: [
      {
        title: 'Onglets',
        items: [
          { label: 'Profils', text: 'La page s’ouvre sur les profils, sous une ligne qui dit si SCEP répond, l’AC et l’adresse du profil par défaut et la dernière opération. Un nom ouvre son détail avec Activer ou Désactiver, Régénérer le mot de passe… (la nouvelle valeur est affichée une seule fois, à copier avant de fermer), Modifier et Supprimer. Tant que rien n’est configuré, la page propose l’assistant SCEP à la place d’une liste vide' },
          { label: 'Profil par défaut', text: 'L’adresse sans nom de profil, /scep/pkiclient.exe, servie par l’AC choisie dans les paramètres. Son détail contient le mot de passe de défi de cette AC : Afficher, Copier, Régénérer, et l’exemple Cisco IOS' },
          { label: 'Requêtes', text: 'Requêtes d’inscription SCEP en attente, approuvées et rejetées, filtrées par les puces d’état, recherchées et paginées par le serveur ; une requête ouvre son détail avec Approuver et Rejeter' },
          { label: 'Inscriptions d’application Intune', text: 'Inscriptions d’application Entra (ID de locataire, ID client, secret client) partagées par les profils qui valident les challenges Intune ; un secret vide à l’édition conserve l’actuel, Tester la connexion demande un jeton et découvre le service sans consommer de challenge, et une app encore utilisée par un profil ne peut pas être supprimée' },
          { label: 'Paramètres', text: 'Paramètres du serveur SCEP dans un formulaire avec sa barre d’enregistrement : sélection d’AC, approbation automatique, validité du mot de passe de défi (une valeur hors des bornes du serveur est refusée avant l’enregistrement)' },
        ]
      },
      {
        title: 'Configuration',
        items: [
          { label: 'AC de signature', text: 'Sélectionner quelle AC signe les certificats inscrits via SCEP. Les appareils chiffrent leur requête pour cette AC, elle doit donc détenir une clé RSA logicielle : les AC EC, adossées à un HSM, sans clé, hors ligne ou révoquées ne sont pas listées (v2.248)' },
          { label: 'Approbation automatique', text: 'Approuver automatiquement les requêtes avec des mots de passe de défi valides, ou les renouvellements signés par un certificat émis par le même endpoint. L’approbation automatique demande un mot de passe de défi, ou la validation Intune sur un profil : sans lui tout nouvel enrôlement est refusé, elle n’est donc pas enregistrée ; un profil ou un réglage enregistré ainsi auparavant affiche Enrôlement refusé' },
          { label: 'Servir en HTTP simple', text: 'Désactivé par défaut. Répond aussi au SCEP sur le port du protocole HTTP (8080 par défaut), à http://votre-serveur:8080/scep/pkiclient.exe et aux URL de profil, pour les clients comme sscep qui ne peuvent pas utiliser HTTPS. RFC 8894 §7.10 : les messages SCEP sont déjà protégés, l’enveloppe CMS garde le mot de passe de défi privé' },
          { label: 'Mot de passe de défi', text: 'Secret partagé que les appareils utilisent pour authentifier l’inscription. Un renouvellement (RenewalReq) signé par un certificat émis par le même endpoint (profil ou global) est authentifié par ce certificat : son défi n’est pas vérifié et changer le secret n’empêche pas les appareils enrôlés de renouveler (RFC 8894 §2.4). Tout autre certificat a toujours besoin du défi de l’endpoint' },
          { label: 'Clés des appareils (v2.248)', text: 'Un appareil signe sa requête avec une clé RSA, ECDSA, Ed25519 ou ML-DSA ; une signature ML-DSA suit la RFC 9882 (condensat SHA-512). Ed448 est refusé, ML-DSA aussi en mode FIPS quand le module FIPS ne l’approuve pas' },
          { label: 'Noms de la requête', text: 'Une requête dont le sujet ou les noms DNS enfreignent la RFC 5280 (un CN de plus de 64 caractères, un nom DNS avec espace, apostrophe ou tiret bas, comme le nom d’un appareil iOS) est refusée avec sa raison, une fois son défi vérifié et avant sa mise en file, et Intune est informé du refus ; un renouvellement garde les noms que porte son certificat. Construisez un SAN DNS Intune à partir d’une valeur sûre pour le DNS' },
        ]
      },
      {
        title: 'Profils',
        items: [
          { label: 'Segment d’URL', text: 'Chaque profil est servi sur /scep/<segment>/pkiclient.exe, pointez chaque flotte d’appareils ou profil MDM vers sa propre URL' },
          { label: 'Template de certificat', text: 'Quand un template est lié, ses usages de clé (KU/EKU) et sa validité gouvernent chaque certificat émis via le profil' },
          { label: "Digest de signature (v2.251)", text: "Les certificats émis via un profil sont signés avec le condensat de son template, relevé à celui qui correspond à la clé de l’AC, comme préférence que les politiques peuvent écarter. Sans template, le condensat de la clé de l’AC s’applique" },
          { label: 'Challenge par profil', text: 'Chaque profil a son propre mot de passe de défi, stocké chiffré, avec la même fenêtre d’expiration que le challenge global' },
          { label: 'Endpoint par défaut', text: 'L’endpoint /scep/pkiclient.exe sans segment continue de servir la configuration globale' },
          { label: 'Validation Microsoft Intune', text: 'Un profil peut se valider face au challenge SCEP propre à Intune par appareil au lieu d’un mot de passe statique : choisissez une inscription d’application dans l’onglet Inscriptions d’application Intune (permissions SCEP challenge validation + Application.Read.All), l’approbation automatique reste obligatoire ; à la mise à niveau, chaque profil existant reçoit une app nommée d’après lui, dédupliquée par locataire et client' },
          { label: 'Approbation manuelle', text: 'Une requête arrivée via un profil est approuvée avec le template de ce profil (validité, usages de clé), exactement comme l’approbation automatique l’émettrait. Avant l’approbation, le détail montre tout ce qui sera émis ; UCM ne signe rien d’autre' },
          { label: 'Usages interdits aux enrôlés', text: 'Un template lié à un profil ne peut pas porter la signature OCSP, l’horodatage, « any purpose » ou Smartcard Logon, et un renouvellement SCEP ne les reporte jamais ; Smartcard Logon est autorisé quand le profil se valide face à Intune, qui se porte garant de l’identité' },
          { label: 'Certificat RA', text: 'Désactivé par défaut. Activé, le profil a son propre certificat d’autorité d’enregistrement, émis par son AC à l’enregistrement du profil : RSA-3072, digitalSignature et keyEncipherment, l’EKU Certificate Request Agent, 365 jours, remplacé avec une nouvelle clé 30 jours avant sa fin. GetCACert le sert avec la chaîne d’AC jusqu’à la racine, les clients chiffrent leurs requêtes pour lui et il signe les réponses. Windows en a besoin quand le profil Intune désigne l’AC racine ; les appareils Apple ne sont pas encore testés avec. Renouveler le certificat RA le remplace aussitôt, le précédent déchiffrant encore jusqu’à son expiration ; un second renouvellement révoque celui d’avant. Sa clé privée n’est jamais exportée ni utilisée pour un autre rôle. En haute disponibilité, il s’active une fois tous les nœuds en 3.7' },
          { label: 'Assistant SCEP', text: 'L’assistant SCEP (en tête des profils) branche Microsoft Intune, un autre MDM ou un équipement réseau en étapes : l’inscription d’application Entra pour Intune (créée, puis testée), le profil (son AC, son modèle et son mot de passe de défi, généré ou saisi), puis les valeurs à reporter : l’URL de chaque plateforme (Windows sans /pkiclient.exe), le Root Certificate avec son empreinte SHA-1, les usages de clé et la durée du modèle, les certificats de confiance à télécharger en .cer, l’extrait Cisco IOS pour un équipement. Le bouton de chaque étape dit ce qu’il enregistre : fermer garde ce qui est enregistré et la réouverture le reprend tant que la page reste ouverte. Valeurs à reporter, dans le détail d’un profil, les affiche de nouveau' },
        ]
      },
    ],
    tips: [
      'Utilisez des mots de passe de défi uniques par AC pour un meilleur audit de sécurité',
      'L’approbation automatique est pratique mais examinez les requêtes manuellement dans les environnements haute sécurité',
      'URL SCEP : https://votre-serveur:8443/scep/pkiclient.exe pour l’AC configurée, https://your-server:8443/scep/<profile>/pkiclient.exe pour un profil',
      'Les profils Intune nécessitent l’approbation automatique : l’inscription Intune est un aller-retour synchrone de validation puis émission, sans file d’approbation côté Intune',
    ],
    warnings: [
      'Le mot de passe de défi se trouve dans la CSR, qui voyage dans l’enveloppe CMS chiffrée pour l’AC (RFC 8894 §2.4) : le HTTP simple ne l’expose donc pas ; un client qui l’envoie comme attribut signé hors de l’enveloppe l’expose, en HTTP et à tout ce qui journalise la requête',
    ],
  },
  helpGuides: {
    title: 'Serveur SCEP',
    content: `
## Vue d’ensemble

Le protocole d’inscription de certificat simplifié (SCEP) permet aux appareils réseau : routeurs, commutateurs, pare-feu, terminaux gérés par MDM, de demander et d’obtenir automatiquement des certificats.

## Onglets

### Requêtes
Voir toutes les requêtes d’inscription SCEP :
- **En attente** : En attente d’approbation manuelle (si l’approbation automatique est désactivée)
- **Approuvées** : Émises avec succès
- **Rejetées** : Refusées par un administrateur

Le détail d’une demande liste tous les noms qu’elle demande et, tant qu’une politique la retient, cette politique et les noms qu’elle couvre.

### Configuration
Configurer le serveur SCEP :
- **Activer/Désactiver** : Basculer le service SCEP
- **AC de signature** : Sélectionner quelle AC signe les certificats inscrits via SCEP. Les appareils chiffrent leur requête pour cette AC, elle doit donc détenir une clé RSA logicielle : les AC EC, adossées à un HSM, sans clé, hors ligne ou révoquées ne sont pas listées (v2.248)
- **Approbation automatique** : Approuver automatiquement les requêtes avec des mots de passe de défi valides, ou les renouvellements signés par un certificat émis par le même endpoint. L’approbation automatique demande un mot de passe de défi, ou la validation Intune sur un profil : sans lui tout nouvel enrôlement est refusé, elle n’est donc pas enregistrée ; un profil ou un réglage enregistré ainsi auparavant affiche Enrôlement refusé
- **Servir en HTTP simple** : désactivé par défaut. Répond aussi au SCEP sur le port du protocole HTTP (8080 par défaut) pour les clients qui ne peuvent pas utiliser HTTPS, comme sscep. RFC 8894 §7.10 : les messages SCEP sont déjà protégés, TLS n’est donc pas requis ; l’enveloppe CMS garde le mot de passe de défi privé

### Profils
Endpoints d’enrôlement nommés, chacun servi sur sa propre URL :

\`\`\`
https://your-server:8443/scep/<profile>/pkiclient.exe
\`\`\`

Chaque profil est lié à :
- **Sa propre AC** : différentes flottes d’appareils peuvent s’enrôler auprès d’AC différentes
- **Un template de certificat optionnel** : quand un template est lié, ses usages de clé (KU/EKU) et sa validité gouvernent chaque certificat émis via le profil
- **Usages interdits aux enrôlés** : un template lié à un profil ne peut pas porter la signature OCSP, l’horodatage, « any purpose » ou Smartcard Logon, et un renouvellement SCEP ne les reporte jamais ; Smartcard Logon est autorisé quand le profil se valide face à Intune, qui se porte garant de l’identité
- **Un mot de passe de défi par profil** : stocké chiffré, avec la même fenêtre d’expiration que le challenge global (ou la validation Microsoft Intune, voir ci-dessous)
- **Une politique d’approbation** : approbation automatique ou revue manuelle par profil

Pointez chaque flotte d’appareils, profil MDM ou tenant vers sa propre URL de profil. L’endpoint \`/scep/pkiclient.exe\` sans segment continue de servir la configuration globale sans changement.

### Certificat RA
Désactivé par défaut. Activé, le profil reçoit son propre certificat d’autorité d’enregistrement (RA), émis par son AC à l’enregistrement du profil : une clé RSA-3072, digitalSignature et keyEncipherment, l’EKU Certificate Request Agent (1.3.6.1.4.1.311.20.2.1), 365 jours. GetCACert renvoie alors le certificat RA avec la chaîne d’AC jusqu’à la racine, les clients chiffrent leurs requêtes pour le RA, et le RA signe les réponses.

- **Quand l’activer** : Windows, quand le profil SCEP Intune désigne l’AC racine comme Root Certificate. Les appareils Apple n’ont pas encore été testés avec : gardez-les sur un profil sans RA
- **Renouvellement** : remplacé avec une nouvelle clé 30 jours avant sa fin, quand le certificat de l’AC change ou quand il est révoqué ; **Renouveler le certificat RA** dans le détail du profil le remplace aussitôt. Le RA précédent déchiffre encore jusqu’à son expiration : une requête en attente ou un client qui a lu GetCACert juste avant s’inscrit quand même. Un second renouvellement avant l’expiration du RA précédent révoque celui-ci aussitôt (superseded) : seuls le RA courant et le précédent déchiffrent. Renouveler laisse l’ancien RA déchiffrer : si sa clé est suspecte, révoquez aussi l’ancien certificat RA (keyCompromise), qui ne déchiffre alors plus rien
- **Sa clé reste dans UCM** : l’export avec la clé, la récupération de clé, le déploiement de la clé, HTTPS, le vhost public ACME, le certificat SP SAML, la connexion mTLS et une commande du client ACME qui réutilise la clé la refusent tous ; il n’est proposé ni comme répondeur OCSP ni comme signataire TSA, et il se renouvelle depuis le profil, jamais sur place. Le certificat seul peut être exporté
- **Haute disponibilité** : il s’active une fois tous les nœuds en 3.7
- **Mode CA/Browser Forum** : le certificat RA n’est pas un profil de certificat des Baseline Requirements (BR 7.1.2) ; il ne s’active donc pas sur un profil dont l’AC est dans le mode, et le contrôle préalable nomme un profil qui l’a déjà ; SCEP sans RA continue de servir

### Mots de passe de défi
Le mot de passe de défi d’un profil est dans son détail ; celui du profil par défaut, propre à chaque AC, est dans le détail de **Profil par défaut** et sous son AC dans les **Paramètres**. Les appareils doivent inclure un mot de passe de défi valide dans leur requête d’inscription pour s’authentifier.

- **Voir le mot de passe** : Afficher le défi actuel du profil par défaut
- **Régénérer** : Créer un nouveau mot de passe de défi (invalide l’ancien pour les nouvelles inscriptions)

Un renouvellement (RenewalReq) signé par un certificat émis par le même endpoint (profil ou global) est authentifié par ce certificat : son mot de passe de défi n’est pas vérifié, donc un secret régénéré n’empêche pas les appareils enrôlés de renouveler (RFC 8894 §2.4). Un certificat émis ailleurs, par un autre profil, ACME, EST ou l’interface, a toujours besoin du défi de l’endpoint. Un appareil EC envoie quand même un mot de passe, qui sert de clé au chiffrement de sa réponse.

## Flux d’inscription SCEP

1. L’appareil envoie une requête **GetCACert** pour obtenir le certificat de l’AC
2. L’appareil génère une paire de clés et crée une CSR
3. L’appareil enveloppe la CSR avec le **mot de passe de défi** et envoie un **PKCSReq**
4. UCM valide le mot de passe de défi
5. Si l’approbation automatique est activée, UCM signe et retourne le certificat
6. Si l’approbation automatique est désactivée, un administrateur examine et approuve/rejette

### Clés des appareils
L’appareil signe son PKCSReq avec sa propre clé : RSA, ECDSA, Ed25519 ou ML-DSA. Une signature ML-DSA est vérifiée selon la RFC 9882 (condensat SHA-512, identifiant d’algorithme propre à la clé, sans paramètres). Les signatures Ed448 sont refusées, et ML-DSA aussi en mode FIPS quand le module FIPS n’approuve pas ML-DSA. La requête reste chiffrée pour l’AC de signature RSA.

## URL SCEP

\`\`\`
https://your-server:8443/scep/pkiclient.exe            (AC configurée)
https://your-server:8443/scep/<profile>/pkiclient.exe   (endpoint par profil)
https://your-server:8443/cgi-bin/pkiclient.exe         (AC configurée, chemin hérité)
http://your-server:8080/scep/pkiclient.exe             (avec Servir en HTTP simple)
\`\`\`

Les appareils ont besoin de l’URL pour s’inscrire ; \`/scep\` seul est l’interface web, pas un endpoint SCEP. Utilisez une URL de profil pour cibler l’AC, le template et le mot de passe de défi de ce profil.

### Bascule d’AC (GetNextCACert)
GetNextCACert sert le successeur de l’AC de l’endpoint, signé par l’AC actuelle : une autre AC avec le même parent et le même DN de sujet, non révoquée, non hors ligne, détenant une clé RSA logicielle, et expirant plus tard. Une AC qui ne partage que le nom d’affichage n’est jamais servie ; sans successeur, la réponse est 404.

## Approuver/Rejeter des requêtes

Pour les requêtes en attente (approbation automatique désactivée) :
1. Examinez les détails de la requête (sujet, ID de transaction, statut, CSR)
2. Cliquez sur **Approuver** pour signer et émettre le certificat
3. Ou cliquez sur **Rejeter** avec un motif

Une requête arrivée via un profil est émise avec le template de ce profil (validité, usages de clé), exactement comme le ferait l’approbation automatique.

> Le mot de passe de défi se trouve dans la CSR, qui voyage dans l’enveloppe CMS chiffrée pour l’AC (RFC 8894 §2.4) : le HTTP simple ne l’expose donc pas. Un client qui l’envoie comme attribut signé hors de l’enveloppe l’expose : gardez ces clients sur HTTPS.

## Intégration d’appareils

### Cisco IOS
\`\`\`
crypto pki trustpoint UCM
  enrollment url https://your-server:8443/scep/pkiclient.exe
  password <challenge-password>
\`\`\`

### JAMF
Configurez le profil SCEP avec :
- URL du serveur : \`https://your-server:8443/scep/pkiclient.exe\`, ou \`/scep/<profile>/pkiclient.exe\` pour un profil
- Défi : le mot de passe depuis UCM

### Microsoft Intune
Intune ne prend pas en charge un mot de passe de défi statique : il émet son propre défi chiffré par appareil que seule l’API Intune peut valider. Sur un **profil** SCEP (pas le point de terminaison global), activez **Validation du challenge SCEP Microsoft Intune** et fournissez l’ID de locataire, l’ID client et le secret client d’une inscription d’application Entra :

1. Dans Microsoft Entra ID, inscrivez une application et accordez-lui les autorisations d’application **Intune API → SCEP challenge validation** (\`scep_challenge_provider\`) et **Microsoft Graph → Application.Read.All**, toutes deux avec consentement administrateur
2. Dans **Inscriptions d’application Intune**, ajoutez l’inscription d’application une seule fois (nom, ID de locataire, ID client, secret client) et cliquez sur **Tester la connexion** pour confirmer que UCM peut joindre Intune ; choisissez-la ensuite dans le sélecteur **Inscription d’application** du profil. Les profils d’un même locataire la partagent, le secret se renouvelle donc à un seul endroit
3. Dans Intune, pointez l’URL du serveur du profil SCEP de l’appareil vers le point de terminaison \`/scep/<segment>/pkiclient.exe\` de ce profil

Les profils avec Intune activé doivent avoir l'**approbation automatique** activée : l’inscription Intune est un aller-retour synchrone de validation puis émission, sans file d’attente côté Intune pour une revue manuelle.

### Assistant SCEP
L’**assistant SCEP**, en tête des profils, fait cela dans une seule fenêtre : le client (Intune pour Windows ou iOS/iPadOS, un autre MDM, un équipement réseau), l’inscription d’application Entra pour Intune, créée puis testée par son identifiant, le profil avec son AC, son modèle et son mot de passe de défi, puis une fiche des valeurs à reporter. Intune reçoit l’URL du serveur SCEP de chaque plateforme (Windows sans \`/pkiclient.exe\`, que son client ajoute), le Root Certificate et son empreinte SHA-1, les usages de clé et la durée du modèle et les certificats de confiance à déployer d’abord, chacun téléchargeable en \`.cer\` DER ; un MDM ou un équipement reçoit l’URL, le mot de passe de défi, les empreintes de l’AC et, pour un équipement, l’extrait Cisco IOS. L’adresse publique de la fiche n’est pas enregistrée. **Valeurs à reporter**, dans le détail d’un profil, ouvre la fiche d’un profil existant.
`
  }
}
