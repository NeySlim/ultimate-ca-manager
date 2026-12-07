export default {
  helpContent: {
    title: 'Outils de certificat',
    subtitle: 'Décoder, convertir et vérifier les certificats',
    overview: 'Une suite d’outils pour travailler avec les certificats, CSR et clés. Décodez les certificats pour inspecter leur contenu, convertissez entre formats, vérifiez les points de terminaison SSL distants et vérifiez les correspondances de clés.',
    sections: [
      {
        title: 'Disposition de la page',
        content: 'Le sommaire à gauche liste les cinq outils ; l’outil choisi s’affiche dans son cadre. Son bouton le lance sur la ligne sous les champs, qui dit alors le résultat ; le détail suit en dessous. Un fichier se lit par Choisir un fichier…, sous chaque champ PEM.',
        items: [
          { label: 'Changer d’outil', text: 'Choisir un autre outil efface le résultat du précédent' },
          { label: 'Liens', text: 'Un lien vers /tools?tab=<outil> (ssl-checker, csr-decoder, cert-decoder, key-matcher, converter) ouvre cet outil' },
        ],
      },
      {
        title: 'Outils disponibles',
        items: [
          { label: 'Vérificateur SSL', text: 'Se connecter à un hôte distant et inspecter le certificat qu’il présente et la chaîne qu’il envoie ; enregistrer le certificat (PEM ou DER, la chaîne en PEM) ou l’importer dans UCM. Exige admin:system, comme la découverte réseau' },
          { label: 'Décodeur de CSR', text: 'Collez une CSR au format PEM pour voir son sujet, ses SAN et ses infos de clé' },
          { label: 'Décodeur de certificat', text: 'Collez un certificat au format PEM pour inspecter son sujet, son émetteur, sa validité, sa clé, ses SAN, ses usages de clé et ses empreintes ; CDP, AIA et politiques ne sont pas affichés' },
          { label: 'Vérificateur de correspondance de clé', text: 'Vérifier qu’un certificat, une CSR et une clé privée correspondent' },
          { label: 'Convertisseur', text: 'Convertir entre les formats PEM, DER, PKCS#12 et PKCS#7' },
        ]
      },
      {
        title: 'Détails du convertisseur',
        items: [
          'Conversion PEM ↔ DER',
          'PEM → PKCS#12 avec mot de passe et chaîne complète',
          'PKCS#12 → extraction PEM',
          'PEM → PKCS#7 (P7B) regroupement de chaîne',
        ]
      },
    ],
    tips: [
      'Le vérificateur SSL prend en charge les ports personnalisés : utilisez-le pour vérifier tout service TLS',
      'Le vérificateur de correspondance de clé compare les clés publiques, ML-DSA compris : une clé privée ML-DSA doit contenir sa graine, un fichier de clé ne contenant que la forme étendue est refusé',
      'Le convertisseur préserve la chaîne de certificats complète lors de la création de PKCS#12',
      'Les décodeurs nomment une clé post-quantique avec son niveau de sécurité NIST, par ex. ML-DSA-65 (niveau 3), sans taille en bits',
      'UCM ne sait pas encore écrire une clé ML-DSA dans un PKCS#12 ou un JKS : exportez-la plutôt en PEM avec la clé privée',
    ],
  },
  helpGuides: {
    title: 'Outils de certificat',
    content: `
## Vue d’ensemble

Une boîte à outils pour inspecter, convertir et vérifier les certificats sans quitter UCM.

## Vérificateur SSL

Inspecter le certificat SSL/TLS d’un serveur distant. Le vérificateur ouvre une connexion vers n’importe quel hôte et port : il n’est donc proposé qu’avec la permission **admin:system**, comme la découverte réseau ; les adresses de bouclage et de métadonnées cloud sont refusées.

1. Entrez le **nom d’hôte** (par ex. \`google.com\`)
2. Changez optionnellement le **port** (par défaut : 443)
3. Cliquez sur **Vérifier SSL**

Les résultats incluent :
- Sujet et émetteur du certificat
- Dates de validité
- SAN (noms alternatifs du sujet)
- Type et taille de la clé
- Version du protocole TLS

La chaîne présentée par le serveur suit, à partir de son certificat, chacun suivi de son émetteur quel que soit l’ordre d’envoi ; elle est montrée telle que présentée, sans être vérifiée.

**Enregistrer le certificat** garde ce qui a été lu, sans nouvelle connexion :
- **Télécharger** : PEM ou DER du certificat du serveur ; avec **Inclure la chaîne**, le PEM contient aussi les certificats d’AC de son chemin d’émission, dans cet ordre, sans la racine auto-signée (le pair possède déjà ses ancres de confiance, RFC 8446 §4.4.2)
- **Importer dans UCM** (permission **write:certificates**) : le certificat du serveur va dans les Certificats par l’import habituel, qui ne remplace jamais un certificat déjà enregistré ; avec **Inclure la chaîne**, les certificats d’AC de ce chemin, racine comprise, vont dans le magasin de confiance (permission **write:truststore**). Les autres certificats envoyés par le serveur ne sont ni enregistrés ni importés. Un refus (doublon, permission) s’affiche à côté de son certificat

## Décodeur de CSR

Analyser et afficher le contenu d’une CSR :

1. Collez une CSR au format PEM
2. Cliquez sur **Décoder**

Affiche : Sujet, SAN, algorithme de clé, taille de clé, algorithme de signature.

## Décodeur de certificat

Analyser et afficher les détails d’un certificat :

1. Collez un certificat au format PEM
2. Cliquez sur **Décoder**

Affiche : Sujet, émetteur, SAN, validité, numéro de série, utilisation de la clé, extensions, empreintes.

## Vérificateur de correspondance de clé

Vérifier qu’un certificat, une CSR et une clé privée correspondent :

1. Collez le PEM du **certificat**
2. Collez le PEM de la **clé privée** (optionnellement chiffrée : fournissez le mot de passe)
3. Collez optionnellement le PEM de la **CSR**
4. Cliquez sur **Vérifier les clés**

UCM compare les clés publiques (RSA, EC, EdDSA, ML-DSA). Une correspondance confirme qu’ils forment une paire valide. Une clé privée ML-DSA doit contenir sa graine : un fichier de clé ne contenant que la forme étendue est refusé.

## Clés post-quantiques

Les décodeurs et le vérificateur SSL nomment une clé **ML-DSA** ou **SLH-DSA** avec son niveau de sécurité NIST, par ex. *ML-DSA-65 (niveau 3)*. Ces clés n’ont pas de taille en bits. UCM ne sait pas encore écrire une clé ML-DSA dans un PKCS#12 ou un JKS, la boîte de dialogue d’export les grise donc : exportez plutôt en PEM avec la clé privée.

## Convertisseur

Convertir entre les formats de certificat et de clé :

### PEM → DER
Convertit un PEM encodé en Base64 en format binaire DER.

### PEM → PKCS#12
Crée un fichier P12/PFX protégé par mot de passe à partir de :
- PEM du certificat
- PEM de la clé privée
- Certificats de chaîne optionnels
- Mot de passe pour le fichier P12

### PKCS#12 → PEM
Extrait le certificat, la clé et la chaîne d’un fichier P12 :
- Téléversez le fichier P12
- Entrez le mot de passe
- Téléchargez les composants PEM extraits

### PEM → PKCS#7
Regroupe plusieurs certificats dans un seul fichier P7B (sans clés).

> 💡 Le convertisseur préserve la chaîne de certificats complète lors de la création de fichiers PKCS#12.
`
  }
}
