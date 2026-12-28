export default {
  helpContent: {
    title: 'Importation et exportation',
    subtitle: 'Migration de données et sauvegarde',
    overview: 'Importez des certificats depuis des sources externes et exportez vos données PKI. L’importation intelligente détecte automatiquement les types de fichiers. L’intégration OPNsense importe à la demande les certificats et AC d’un pare-feu.',
    sections: [
      {
        title: 'Importation',
        items: [
          { label: 'Importation intelligente', text: 'Téléversez n’importe quel fichier de certificat, UCM détecte automatiquement le format (PEM, DER, P12, P7B), ou une archive ZIP, TAR ou TAR.GZ de ces fichiers' },
          { label: 'Import OPNsense', text: 'Connectez-vous à un pare-feu OPNsense et importez ses certificats et AC, une fois par exécution (pas de synchronisation continue)' },
        ]
      },
      {
        title: 'Exportation',
        items: [
          { label: 'Exporter les certificats', text: 'Téléchargement en masse des certificats en bundle PEM ou PKCS#7' },
          { label: 'Exporter les AC', text: 'Téléchargement en masse des certificats et chaînes d’AC' },
        ]
      },
      {
        title: 'Intégration OPNsense',
        items: [
          { label: 'Connexion', text: 'Fournir l’hôte et le port OPNsense, la clé API et le secret API' },
          { label: 'Tester la connexion', text: 'Vérifier la connectivité avant l’importation' },
          { label: 'Sélectionner les éléments', text: 'Choisir quels certificats et AC importer' },
        ]
      },
    ],
    tips: [
      'L’importation intelligente gère les bundles PEM avec plusieurs certificats dans un seul fichier',
      'Testez la connexion OPNsense avant d’exécuter une importation complète',
      'Les fichiers PKCS#12 nécessitent le mot de passe correct pour importer les clés privées',
      'Les certificats post-quantiques (ML-DSA, SLH-DSA) et les clés ML-DSA s’importent en PEM ou DER, et les certificats portent un badge Post-quantique ; UCM ne sait pas encore lire une clé ML-DSA dans un fichier PKCS#12',
    ],
  },
  helpGuides: {
    title: 'Importation et exportation',
    content: `
## Vue d’ensemble

Importez des certificats depuis des sources externes et exportez vos données PKI pour la sauvegarde ou la migration.

## Importation intelligente

L’assistant d’importation intelligente détecte automatiquement les types de fichiers et les traite :

### Formats pris en charge
- **PEM** : Certificats, AC et clés simples ou groupés ; le texte avant ou après les blocs (comme l’écrit \`openssl x509 -text\`) et une marque d’ordre des octets sont ignorés
- **DER** : Certificat, clé ou CSR binaire
- **PKCS#12 (P12/PFX)** : Certificat + clé + chaîne (nécessite un mot de passe)
- **PKCS#7 (P7B)** : Chaîne de certificats sans clés
- **ZIP, TAR, TAR.GZ** : Archive des fichiers ci-dessus, dans n’importe quel dossier

Un fichier est refusé dès son ajout s’il ne contient ni bloc PEM, ni une valeur DER (les espaces, fins de ligne ou octets nuls qui la suivent sont ignorés), ni cette valeur en base64 sans ligne d’en-tête, et n’est pas une archive. Une importation compte au plus 1000 fichiers et textes collés, ceux des archives compris, et 5 Mo une fois décompressés. Un fichier ou un bloc qui ne donne rien est signalé par une erreur qui nomme le fichier, ou la position du bloc dans le texte collé, et sa raison quand elle est connue (un PKCS#12 envoyé sans son mot de passe, par exemple).

### Archives
Chaque fichier d’une archive est lu comme s’il avait été ajouté seul, et porte le nom de l’archive et de son dossier. Le mot de passe d’une archive ouvre les clés chiffrées et les fichiers PKCS#12 qu’elle contient, pas l’archive : une archive chiffrée doit d’abord être extraite. Une archive dans une archive est refusée ; les liens et les fichiers que l’importation ne lit pas sont nommés dans un avertissement et laissés de côté. Les archives envoyées sont elles aussi limitées à 5 Mo, et un fichier binaire (DER, PKCS#12) compte pour sa taille en base64, un tiers de plus que sur le disque.

### Comment ça fonctionne
1. Cliquez sur **Importer** ou glissez des fichiers sur la zone de dépôt
2. UCM analyse chaque fichier et identifie son contenu
3. Examinez les éléments détectés (AC, certificats, clés)
4. Cliquez sur **Importer** pour les ajouter à UCM

> 💡 L’importation intelligente gère les bundles PEM avec plusieurs certificats dans un seul fichier. Elle distingue automatiquement les AC des certificats d’entité finale.

### Certificats post-quantiques
Les certificats **ML-DSA** (FIPS 204) et **SLH-DSA** (FIPS 205) s’importent en PEM ou DER, de même que les clés privées ML-DSA. Ils sont affichés avec leur niveau de sécurité, par ex. *ML-DSA-65 (niveau 3)*, et un badge **Post-quantique**. UCM ne sait pas encore lire une clé ML-DSA dans un fichier PKCS#12 : importez le certificat et la clé en PEM.

## Intégration OPNsense

Importez les certificats et AC d’un pare-feu OPNsense, à la demande (UCM ne les maintient pas synchronisés) :

### Configuration
1. Dans OPNsense, créez une clé API (Système → Accès → Utilisateurs → Clés API)
2. Dans UCM, entrez l’hôte et le port OPNsense, la clé API et le secret API
3. Cliquez sur **Tester la connexion** : cela vérifie la connexion et liste les certificats et AC disponibles

### Importation
1. Sélectionnez les éléments que vous souhaitez importer
2. Cliquez sur **Importer N sélectionnés** (N compte les éléments sélectionnés)

UCM importe les certificats avec leurs clés privées (si disponibles) et préserve la hiérarchie des AC.

## Exporter les certificats

Exportation en masse de tous les certificats :
- **PEM** : Tous les certificats dans un seul bundle PEM
- **Bundle P7B** : Tous les certificats dans un seul fichier PKCS#7

## Exporter les AC

Exportation en masse de toutes les autorités de certification :
- **PEM** : Chaîne de certificats au format PEM
- **Chaîne complète** : Racine → Intermédiaire → Sous-AC

## Migration entre instances UCM

Pour migrer d’une instance UCM à une autre :
1. Créez une **sauvegarde** sur la source (Paramètres → Sauvegarde)
2. Installez UCM sur la destination
3. **Restaurez** la sauvegarde sur la destination

Les certificats, les AC, les clés privées qu’UCM stocke, les utilisateurs et les paramètres suivent avec l’archive. Ceux-ci ne suivent pas :
- **Les clés conservées dans un HSM** : connectez le même module à la destination
- **Le journal d’audit** et les autres historiques : la destination commence les siens. Exportez le journal que vous devez conserver avant de retirer la source (**Activité**, **Exporter le journal**)
- **La CRL d’une AC dont UCM ne détient pas la clé** : téléversez-la de nouveau
`
  }
}
