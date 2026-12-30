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
          { label: 'Vérificateur SSL', text: 'Se connecter à un hôte distant, ou à une liste d’hôtes, 4 à la fois, et inspecter le certificat que chacun présente et la chaîne qu’il envoie ; enregistrer le certificat (PEM ou DER, la chaîne en PEM) ou l’importer dans UCM, un hôte ou toute la liste d’un coup. Exige admin:system, comme la découverte réseau' },
          { label: 'Décodeur de CSR', text: 'Collez une CSR au format PEM pour voir son sujet, ses SAN et ses infos de clé' },
          { label: 'Décodeur de certificat', text: 'Collez un certificat ou une chaîne complète pour inspecter son sujet, son émetteur, sa validité, sa clé, ses SAN, ses usages de clé et ses empreintes, les certificats qui l’accompagnent en dessous ; l’enregistrer ou l’importer comme au vérificateur SSL. CDP, AIA et politiques ne sont pas affichés' },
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
      'Le champ Protocole ouvre STARTTLS avant de lire le certificat d’un serveur de messagerie, d’annuaire ou de fichiers : Automatique le fait sur les ports 25 et 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) et 21 (FTP) ; choisissez le protocole pour un tel service sur un autre port',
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

1. Entrez un **hôte** par ligne (par ex. \`google.com\`) : un hôte, \`hôte:port\`, \`[IPv6]:port\` ou une URL https, autant qu’il en faut ; sous le champ, leur nombre et la durée maximale de la vérification si aucun ne répond (15 secondes par hôte, 4 hôtes à la fois)
2. Changez optionnellement le **port** (par défaut : 443), pris pour une ligne qui n’en donne pas
3. Cliquez sur **Vérifier SSL** ; une liste qui atteint la limite de requêtes d’UCM attend le délai donné par le serveur, toutes ses vérifications ensemble, puis réessaie l’hôte ; un hôte d’une liste que le serveur, trop occupé, n’a pas vérifié est réessayé, jusqu’à ce que le serveur n’ait répondu à aucun hôte pendant une minute. Ces attentes s’ajoutent à la durée affichée, et **Arrêter** y met fin

**Protocole** dit ce qui est échangé avant TLS, pour chaque hôte de la liste : **Automatique** ouvre STARTTLS sur les ports 25 et 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) et 21 (FTP) et TLS direct sur tout autre port ; **TLS direct**, SMTP, IMAP, POP3, LDAP ou FTP en impose un. STARTTLS n’envoie aucun identifiant et compte dans les 15 secondes par hôte ; un serveur qui ne le propose pas, ou le refuse, est signalé avec son protocole. Le résultat indique le protocole utilisé.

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

Avec plusieurs hôtes, 4 sont vérifiés en même temps, dans l’ordre de la liste, chacun par la même route et les mêmes contrôles d’adresse qu’un hôte seul ; pendant la vérification, la progression donne le temps maximal restant, et **Arrêter** laisse finir les vérifications en cours et ne vérifie pas les suivants. Un tableau les résume (hôte, état, expiration, émetteur, erreur) et chaque ligne vérifiée s’ouvre sur son résultat complet, avec ses propres **Télécharger** et **Importer dans UCM**. Une ligne qui ne peut être vérifiée (URL http, port hors de 1 à 65535) est signalée avant toute vérification ; un hôte donné deux fois n’est vérifié qu’une fois. Un hôte seul affiche son résultat comme avant.

Une fois la liste terminée ou arrêtée, **Enregistrer les certificats de la liste** porte sur chaque hôte qui a renvoyé un certificat, avec son propre **Inclure la chaîne**. **Télécharger ssl-certificates.zip** construit dans le navigateur une archive ZIP d’un PEM par hôte (\`hôte_port.pem\`, ou \`hôte_port-fullchain.pem\` avec la chaîne ; un nom déjà pris par un autre fichier, casse ignorée, reçoit \`-2\`). **Importer dans UCM** ouvre d’abord une confirmation : combien de certificats seront importés, lesquels vont dans les Autorités de certification et lesquels ne partent pas sans **write:cas**, et, avec la chaîne et **write:truststore**, chaque AC distincte destinée au magasin de confiance (nom, racine auto-signée ou non, empreinte SHA-256, nombre d’hôtes qui la présentent). La chaîne est établie par les noms, sans vérifier de signature, et une racine ajoutée au magasin de confiance devient une ancre de confiance : comparez ces empreintes avec une source de confiance. Rien n’est envoyé avant cette confirmation ; ensuite chaque certificat part une fois, l’un après l’autre, par les routes de l’import unitaire (un certificat ou une AC que deux hôtes partagent est envoyé une fois, chaque hôte gardant sa ligne au compte rendu), une limite de requêtes est attendue, et **Arrêter**, ou quitter la page, n’envoie plus rien. Le compte rendu donne pour chaque élément son hôte, sa destination, son résultat et le motif du serveur ; « déjà enregistré » est compté à part et n’est pas un échec : importer de nouveau une liste se termine sans erreur. Aucune nouvelle vérification ne démarre pendant l’import.

**Garder les résultats actuels**, proposé dès qu’une liste est affichée et décoché par défaut, ajoute la vérification suivante à cette liste au lieu de la remplacer : un nouvel hôte s’ajoute à la fin, un hôte déjà présent (même nom quelle que soit la casse ou un point final, même port) est revérifié dans sa propre ligne, qui reçoit un panneau d’enregistrement neuf. Une ligne présente que **Arrêter** laisse non revérifiée garde son résultat précédent ; la progression compte les hôtes de cette vérification, la ligne de résultat toute la liste.

## Décodeur de CSR

Analyser et afficher le contenu d’une CSR :

1. Collez une CSR au format PEM
2. Cliquez sur **Décoder**

Affiche : Sujet, SAN, algorithme de clé, taille de clé, algorithme de signature.

## Décodeur de certificat

Analyser et afficher les détails d’un certificat :

1. Collez un certificat, une chaîne complète ou un paquet PKCS#7 au format PEM, ou choisissez un fichier (DER, PKCS#7, PKCS#12 sans mot de passe)
2. Cliquez sur **Décoder**

Affiche : Sujet, émetteur, SAN, validité, numéro de série, utilisation de la clé, identifiant de clé de l’autorité (avec l’émetteur et le numéro de série du certificat de l’AC quand il les porte), empreintes.

Tous les certificats donnés sont lus, 32 au plus. Le certificat décodé est celui qui n’émet aucun des autres ; les autres sont listés dessous, d’abord son chemin d’émission (l’émetteur de chacun par son nom, un certificat d’AC préféré à un autre du même nom), puis le reste dans l’ordre donné. La liste n’est pas vérifiée.

**Enregistrer le certificat** fonctionne comme au vérificateur SSL ; **Inclure la chaîne** n’est proposé que si plusieurs certificats ont été donnés. Avant l’import, la page dit où va le certificat : un certificat d’AC va dans les Autorités de certification, sans clé privée sauf s’il complète une demande qui l’attend dans UCM, dont il prend alors la clé (la page le dit), et demande la permission **write:cas** ; tout autre va dans les Certificats. D’un PKCS#12, seul le certificat est importé, jamais sa clé privée.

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
