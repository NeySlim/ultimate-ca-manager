export default {
  helpContent: {
    title: 'Serveur ACME',
    subtitle: 'Des certificats pour les clients ACME',
    overview: 'UCM est le serveur ACME (RFC 8555) de votre réseau : les clients ACME obtiennent des certificats signés par vos AC, avec une AC par domaine au besoin. Les certificats d’une autorité externe sont dans Certificats publics.',
    sections: [
      {
        title: 'Onglets',
        items: [
          { label: 'Onglets', text: 'La ligne d’état sous le titre dit si le serveur répond, l’AC qui signe, l’URL du répertoire à copier et la dernière opération. Les onglets mènent aux comptes, commandes, domaines, identifiants EAB, appareils, certificats émis et, en dernier, aux paramètres. L’adresse garde la vue (?tab=)' },
          { label: 'Comptes', text: 'La page s’ouvre sur les comptes du serveur : puces par état, Contact, Créé le, État et Commandes. Un compte ouvre son détail sur Compte, Commandes et Défis, avec Désactiver le compte… (définitif, RFC 8555, §7.3.6) et Supprimer' },
        ]
      },
      {
        title: "Renewal Information (ARI, RFC 9773)",
        content: "Le serveur ACME local publie une ressource renewalInfo : les clients y apprennent le moment idéal pour renouveler chaque certificat.",
        items: [
          { label: "Fenêtre suggérée", text: "Renvoie une fenêtre début/fin centrée avant l’expiration, pour étaler les renouvellements" },
          { label: "Révocation", text: "Un certificat révoqué renvoie une fenêtre dans le passé → les clients conformes renouvellent immédiatement" },
          { label: "Sans authentification", text: "renewalInfo est un simple GET, ni compte ni JWS requis (RFC 9773)" },
          { label: "Proxy ACME (v2.252)", text: "Pour un certificat émis via le proxy, la fenêtre de l’AC en amont est relayée avec son Retry-After, conservée jusqu’à une heure. La fenêtre est calculée localement quand l’AC n’annonce pas de renewalInfo ou ne donne pas de réponse exploitable, ou quand le certificat est révoqué dans UCM" },
        ]
      },
      {
        title: 'Serveur ACME local',
        items: [
          { label: 'Configuration', text: 'Activer/désactiver le serveur ACME intégré, sélectionner l’AC par défaut' },
          { label: 'Domaines locaux', text: 'Associer des domaines internes à des AC spécifiques pour l’émission multi-AC' },
          { label: 'Comptes', text: 'Voir et gérer les comptes clients ACME enregistrés' },
          { label: 'E-mail du compte (v2.218)', text: 'L’e-mail de contact d’un compte local peut être modifié depuis son panneau de détails. Selon la RFC 8555, le contact appartient au client ACME : sa prochaine mise à jour de compte peut donc écraser la valeur' },
          { label: 'Historique', text: 'Suivre toutes les commandes d’émission de certificats ACME' },
                  { label: 'Orders locaux (v2.217)', text: 'La vue Commandes liste les orders du serveur intégré avec filtre de statut, suppression unitaire et purge ; les orders expirés non émis sont purgés automatiquement toutes les 6 h, et un digest de signature par défaut s’applique aux orders sans profil. Depuis la v2.218, la purge supprime aussi les défis frères résiduels encore pending des autorisations déjà validées, et depuis la v2.252 les nonces expirés et utilisés' },
                  { label: 'Profils et templates (v2.221)', text: 'Les profils de certificat (draft-ietf-acme-profiles) sont publiés dans le directory et choisis par le client à chaque order. Chaque profil fixe validité et digest et peut lier un template de certificat, dont les KU/EKU gouvernent alors le certificat émis' },
                  { label: 'Profil par défaut', text: 'La plupart des clients ne demandent aucun profil. Le profil par défaut, choisi sous les profils, s’applique à leurs commandes ; sans lui, elles reçoivent 90 jours et le digest par défaut' },
                  { label: 'Révocation (v2.248)', text: 'Le certificat envoyé par un client pour le révoquer doit correspondre octet pour octet à celui stocké. Seule une clé de certificat RSA ou EC P-256, P-384 ou P-521 peut signer la requête elle-même : révoquez un certificat ML-DSA, EdDSA ou Brainpool avec le compte qui l’a commandé' },
                  { label: 'Révocation par autorisations (v2.252)', text: 'Un compte détenant des autorisations valides et non expirées pour chaque nom et adresse IP d’un certificat émis par ce serveur ACME peut le révoquer, même si un autre compte l’a commandé (RFC 8555 §7.6). Les autorisations accordées par approbation automatique ne comptent pas' },
                  { label: 'Domaines approuvés automatiquement', text: 'Une autorisation accordée par approbation automatique ne sert que tant que son domaine est approuvé automatiquement. Décochez l’option ou retirez le domaine, et le client doit répondre de nouveau à un défi' },
                  { label: 'Dates demandées (v2.252)', text: 'Une commande peut demander notBefore et notAfter (duration de cert-manager, --not-after de lego) : le certificat porte exactement ces dates. Une fenêtre plus longue que la validité du profil, hors de celle de l’AC émettrice, interdite par une politique ou déjà passée est refusée au lieu d’être émise avec d’autres dates' },
                  { label: 'Expiration (v2.252)', text: 'Une commande expirée, ou dont l’autorisation valide a expiré, ne peut plus être finalisée : elle devient invalide et le client passe une nouvelle commande. Une autorisation valide expirée est lue comme expirée' },
                  { label: 'Défis (v2.252)', text: 'Lire un défi avec une charge utile vide ne démarre jamais sa validation : le client envoie {} pour cela. Un certificat tls-alpn-01 doit porter exactement le nom ou l’adresse IP validé comme nom alternatif du sujet' },
                  { label: 'Identités CAA (v2.252)', text: 'Le répertoire annonce les identifiants CAA configurés dans caaIdentities, sinon l’hôte ACME public, la même liste que celle contre laquelle la finalisation vérifie les enregistrements CAA' },
        ]
      },
      {
        title: 'Identifiants EAB (côté serveur)',
        content: 'Lorsque UCM joue le rôle de serveur ACME, le External Account Binding (RFC 8555 §7.3.4) permet d’exiger des identifiants pré-émis avant qu’un client puisse créer un compte :',
        items: [
          { label: 'Émettre', text: 'Générer une nouvelle paire kid + clé HMAC depuis ACME → Identifiants EAB' },
          { label: 'Distribuer', text: 'Transmettre le kid + HMAC au client (cert-manager, certbot, acme.sh)' },
          { label: 'Lier', text: 'Le client signe un JWS avec la clé MAC sur newAccount pour lier son compte ACME' },
          { label: 'Révocation', text: 'Révoquer un kid à tout moment, les comptes existants continuent, les nouvelles liaisons sont refusées. Pour faire une rotation, créez un nouveau kid et révoquez l’ancien' },
          { label: 'Audit', text: 'Émission, rotation et révocation sont auditées sous l’opérateur qui les a effectuées' },
          { label: 'Restrictions de domaines', text: 'Limiter un identifiant aux domaines qu’il peut demander : * (tous), *.example.com (tous les sous-domaines), ou une liste explicite, une liste vide bloque entièrement l’émission. Appliqué sur new-order/new-authz, serveur et proxy ; pertinent seulement quand l’EAB est exigé' },
          { label: 'Types de validation, profils et limites', text: 'Limiter un identifiant à des types de validation (DV, OV, IV, EV, ou Sans type : aucune politique du CA/Browser Forum), lus dans le modèle du profil ACME, sinon dans le mode CA/Browser Forum de l’AC, sinon dans la politique propre de l’AC avec sa CPS quand c’est un OID réservé, et à des profils ACME ; ajouter des limites d’émission, par exemple 10 certificats toutes les 10 minutes, pour tous les types ou un seul. Un type ou un profil exclu refuse new-order (unauthorized) ; une limite atteinte refuse new-order et finalize (rateLimited, avec Retry-After). Serveur ACME intégré seulement' },
        ]
      },
      {
        title: 'Appareils (attestation Apple)',
        content: 'Un appareil Apple obtient un certificat pour une clé protégée par son matériel : Apple atteste quel appareil détient la clé, et UCM n’émet que pour les appareils de la liste. Le service est désactivé tant qu’il n’est pas activé dans ACME → Appareils.',
        items: [
          { label: 'Réglages', text: 'L’AC émettrice (jamais une AC en mode CA/Browser Forum), le profil ACME qui fixe la durée et le modèle, et la présence du numéro de série ou de l’UDID dans le certificat (absent par défaut)' },
          { label: 'Liste', text: 'Une entrée par appareil : son numéro de série ou son UDID exactement tel qu’il l’affiche, casse comprise, puis le nom et les adresses que portent ses certificats. Ajoutez-les un par un ou importez un CSV' },
          { label: 'Profil de l’appareil', text: 'La charge utile Apple prend l’URL du répertoire des appareils affichée dans l’onglet, avec une clé liée au matériel et une attestation (HardwareBound et Attest à true). Ce répertoire ne demande pas de liaison de compte externe et ne commande que des certificats d’appareil' },
          { label: 'Ce qui est émis', text: 'Le certificat porte la clé attestée et les noms de l’entrée. Rien d’autre de la demande n’est repris ; un nom demandé qui n’est pas dans l’entrée la fait refuser' },
          { label: 'Retirer ou désactiver', text: 'Les commandes nouvelles et en cours sont refusées. Les certificats déjà émis restent valides : le retrait les liste et propose de les révoquer' },
          { label: 'Vie privée', text: 'D’une attestation, UCM ne garde que l’empreinte de la clé et le format. Le numéro de série ou l’UDID commandé reste aussi dans la commande et son autorisation (supprimées environ 7 jours plus tard si rien n’a été émis, sinon gardées jusqu’à la suppression de la commande ou de son compte), dans sa demande d’approbation s’il y en a une, et dans le journal d’audit pour la durée de conservation de ce journal (sans limite par défaut), même une fois l’appareil retiré' },
        ]
      },
      {
        title: 'ACME sur IP internes / privées',
        content: 'La validation HTTP-01 et TLS-ALPN-01 fonctionne nativement pour les cibles RFC1918, loopback, .lan / .local / .corp, le mode de déploiement principal de UCM.',
        items: [
          { label: 'Bascule', text: 'Paramètres → Autoriser les adresses privées et internes (par défaut : activé)' },
          { label: 'Bascule', text: 'Certificats publics, Paramètres → Autoriser une AC ACME en boucle locale, pour une AC hébergée sur 127.0.0.1 (par défaut : désactivé) ; elle vaut aussi pour le test de connexion, la création et l’enregistrement d’un compte d’AC, et les URL d’annuaire et d’amont du proxy des réglages' },
          { label: 'Toujours bloqué', text: 'Les IP de métadonnées cloud (169.254.169.254, fd00:ec2::254, etc.) sont bloquées inconditionnellement' },
        ]
      },
      {
        title: 'Résolution multi-AC',
        content: 'Lorsqu’un client ACME demande un certificat, UCM résout l’AC de signature dans cet ordre :',
        items: [
          '1. Mappage de domaine local : correspondance exacte du domaine, puis domaine parent',
          '2. Mappage de domaine DNS : vérifie l’AC émettrice configurée pour le fournisseur DNS',
          '3. Valeur par défaut globale : l’AC définie dans la configuration du serveur ACME',
          '4. Seulement si aucune étape ci-dessus n’a choisi d’AC : la première AC intermédiaire capable de signer (clé privée, en ligne, valide, non révoquée), proposée à l’émission et sans limite (mode CA/Browser Forum, contraintes de noms, usage étendu de clé sans authentification de serveur) ; à défaut, la première AC capable de signer, racine comprise',
          'Une AC choisie (mappage de domaine ou valeur par défaut) qui ne peut pas signer (supprimée, sans clé privée, hors ligne ou révoquée) fait refuser la commande : aucune autre AC ne signe à sa place',
        ]
      },
      {
        title: 'Certificats d’adresse IP (RFC 8738)',
        content: 'Le serveur ACME local peut émettre des certificats pour des adresses IPv4 et IPv6, pas seulement des noms DNS. Utilisez le type d’identifiant « ip » dans la commande.',
        items: [
          { label: 'Identifiant', text: 'Commande avec { "type": "ip", "value": "192.0.2.10" } (IPv4) ou un littéral IPv6 comme 2001:db8::1' },
          { label: 'Défis', text: 'Seuls HTTP-01 et TLS-ALPN-01 sont proposés, DNS-01 est interdit pour les identifiants IP selon RFC 8738' },
          { label: 'SNI TLS-ALPN-01', text: 'La validation utilise la forme reverse-DNS (in-addr.arpa / ip6.arpa) comme nom d’hôte SNI' },
          { label: 'SAN émis', text: 'Le certificat porte un SAN iPAddress ; les commandes mixtes DNS + IP sont prises en charge' },
          { label: 'IP internes', text: 'Les adresses RFC1918 et loopback se valident nativement, le mode de déploiement principal de UCM' },
        ]
      },
      {
        title: 'Validation DNS persistante (dns-persist-01)',
        content: 'Le serveur ACME local peut valider des domaines via un enregistrement TXT persistant lié au compte ACME (draft-ietf-acme-dns-persist) : renouvellement sans écriture DNS. Opt-in, désactivé par défaut.',
        items: [
          { label: 'Enregistrement', text: 'Créez _validation-persist.<domain> TXT "<issuer-domain>; accounturi=<account URL>", l’objet challenge annonce les deux valeurs attendues' },
          { label: 'Activation', text: 'Paramètres → Validation DNS persistante (dns-persist-01)' },
          { label: 'Wildcard / sous-domaines', text: 'Ajoutez policy=wildcard pour autoriser aussi les certificats wildcard et les sous-domaines du nom validé' },
          { label: 'persistUntil', text: 'persistUntil=<unix timestamp> optionnel : bloque les nouvelles validations après cette date' },
          { label: 'Sécurité', text: 'L’enregistrement donne au compte la capacité d’émission tant qu’il existe, supprimez le TXT pour la révoquer' },
        ]
      },
    ],
    tips: [
      'URL du répertoire ACME : https://votre-serveur:port/acme/directory',
      'Quand UCM est le serveur ACME, émettez vos propres identifiants EAB dans ACME → Identifiants EAB',
      'Pour Kubernetes/cert-manager : voir les manifests de référence sous examples/kubernetes/cert-manager/',
      'Utilisez les domaines locaux pour attribuer différentes AC à différents domaines internes',
      'L’AC émettrice doit pouvoir signer : clé privée détenue, en ligne et non révoquée',
      'Les domaines génériques (*.example.com) nécessitent la validation DNS-01',
    ],
    warnings: [
      'La validation de domaine est requise : votre serveur doit être accessible ou le DNS configuré',
    ],
  },
  helpGuides: {
    title: 'Serveur ACME',
    content: `
## Vue d’ensemble

UCM contient un serveur ACME (Automated Certificate Management Environment, RFC 8555) : les clients ACME de votre réseau obtiennent des certificats signés par vos AC. Les certificats que UCM obtient d’une autorité externe sont dans le chapitre **Certificats publics**.

## Serveur ACME local

### Configuration
- **Activer/Désactiver** : Basculer le serveur ACME intégré
- **AC par défaut** : Sélectionner quelle AC signe les certificats par défaut
- **Conditions d’utilisation** : titre et texte Markdown optionnels, servis par UCM et liés depuis le répertoire

### URL du répertoire ACME
\`\`\`
https://your-server:8443/acme/directory
\`\`\`

Les clients comme certbot, acme.sh ou Caddy utilisent cette URL pour découvrir les points de terminaison ACME.

### Domaines locaux (multi-AC)
Associez des domaines internes à des AC spécifiques. Cela permet à différents domaines d’être signés par différentes AC.

1. Cliquez sur **Ajouter un domaine**
2. Entrez le domaine (par ex. \`internal.corp\` ou \`*.dev.local\`)
3. Sélectionnez la **AC émettrice**
4. Activez/désactivez l'**approbation automatique**
5. Cliquez sur **Enregistrer**

### Ordre de résolution des AC
Lorsqu’un client ACME demande un certificat, UCM détermine l’AC de signature dans cet ordre :
1. **Mappage de domaine local** : Correspondance exacte, puis correspondance de domaine parent
2. **Mappage de domaine DNS** : L’AC configurée pour le fournisseur DNS
3. **Valeur par défaut globale** : L’AC définie dans la configuration du serveur ACME
4. **Première disponible** : seulement si rien ci-dessus n’a choisi d’AC, la première AC intermédiaire capable de signer (clé privée, en ligne, valide, non révoquée), proposée à l’émission et sans limite (mode CA/Browser Forum, contraintes de noms, usage étendu de clé sans authentification de serveur) ; à défaut, la première AC capable de signer, racine comprise

Une AC choisie par un mappage de domaine ou comme valeur par défaut qui ne peut pas signer (supprimée, sans clé privée, hors ligne ou révoquée) fait refuser la commande : aucune autre AC ne signe à sa place.

### Identifiants EAB (côté serveur)
Quand UCM est le serveur ACME (ou le proxy), vous pouvez exiger le **External Account Binding** : les clients doivent présenter un kid + une clé HMAC pré-émis pour enregistrer un compte. Émettez et révoquez les identifiants depuis **ACME → Identifiants EAB**.

Chaque identifiant peut être restreint aux **domaines pour lesquels il peut demander des certificats** :
- \`*\` : tout domaine (valeur par défaut pour les identifiants nouveaux et préexistants)
- \`*.example.com\` : le domaine et tous ses sous-domaines
- Une liste explicite de domaines
- Une **liste vide bloque entièrement l’émission** pour cet identifiant

Les restrictions sont appliquées sur new-order et new-authz, à la fois sur le serveur ACME intégré et sur le proxy. Elles n’ont de sens que quand l'**EAB est exigé** : sinon les clients peuvent simplement s’enregistrer sans identifiant.

Chaque identifiant peut aussi être limité à des **types de validation** (DV, OV, IV, EV, ou *Sans type* pour un certificat sans politique du CA/Browser Forum), lus dans le modèle lié au profil ACME, sinon dans le mode CA/Browser Forum de l’AC, sinon dans la politique propre de l’AC avec sa CPS quand c’est un OID réservé, et à des **profils ACME**. Les **limites d’émission** comptent les certificats émis pour les comptes liés à l’identifiant sur une fenêtre glissante, de 1 seconde à 10 ans, pour tous les types ou un seul (par exemple 10 DV toutes les 10 minutes et 5 OV toutes les 5 heures) ; toutes les limites s’appliquent. Un type ou un profil exclu refuse new-order avec \`unauthorized\` ; une limite atteinte refuse new-order et finalize avec \`rateLimited\` et un Retry-After qui dit quand la commande pourra aboutir. La liste montre chaque limite avec son usage (\`3 / 10 sur 10 minutes\`). Ces limites ne s’appliquent qu’au serveur ACME intégré.

### Appareils (attestation Apple)
**ACME → Appareils** permet aux appareils Apple de la liste d’obtenir un certificat pour une clé protégée par leur matériel (brouillon IETF *device-attest-01*). Désactivé par défaut.

1. Choisissez l’AC émettrice, et un profil ACME si 90 jours d’authentification client ne conviennent pas, puis activez le service
2. Ajoutez les appareils : numéro de série ou UDID exactement tel que l’appareil l’affiche, casse comprise, et le nom que portent ses certificats
3. Mettez l’URL du répertoire des appareils dans la charge utile du certificat ACME de votre MDM, avec les valeurs de **Valeurs du profil Apple** (**Paramètres**), et l’AC racine du certificat TLS d’UCM dans le même profil

- Un appareil inscrit par User Enrollment, dont l’attestation ne contient ni numéro de série ni UDID, ne peut pas être identifié et est refusé
- Un appareil absent de la liste ne l’apprend qu’une fois son attestation vérifiée ; le refus et son numéro sont dans le journal d’audit
- Deux certificats d’un même appareil coexistent : aucun ne révoque l’autre
- Retirer ou désactiver un appareil refuse ses commandes nouvelles et en cours, et ne révoque rien de soi-même

### Comptes
Voir les comptes clients ACME enregistrés :
- ID du compte et e-mail de contact
- Date d’inscription
- Nombre de commandes

### Historique
Parcourir les certificats émis via ACME :
- Nom commun
- Statut
- Émetteur
- Date d’expiration
- Source

### Dates demandées
Une commande peut porter \`notBefore\` et \`notAfter\` (cert-manager avec une \`duration\`, \`--not-after\` de lego). Le certificat est émis avec exactement ces dates, ou la demande est refusée comme \`malformed\` : une fenêtre plus longue que la validité du profil (15 minutes de décalage d’horloge exclues), hors de la validité de l’AC émettrice, ou déjà passée. Une fenêtre plus longue que la validité maximale d’une politique est refusée à la finalisation comme \`malformed\` et la commande devient invalide ; une fenêtre qui finit au-delà d’un horizon de type de clé est refusée comme \`badCSR\` et la commande reste prête pour une CSR avec une autre clé. Sans elles, la validité du profil s’applique.

### Révocation
Un client révoque avec la clé de son compte ou avec la clé du certificat lui-même, et le certificat envoyé doit correspondre octet pour octet à celui stocké : un numéro de série seul ne suffit jamais. Un compte détenant des autorisations valides et non expirées pour chaque nom et chaque adresse IP d’un certificat émis par ce serveur ACME peut aussi le révoquer, quel que soit celui qui l’a commandé ; les autorisations accordées par approbation automatique ne comptent pas. Seule une clé RSA ou EC P-256, P-384 ou P-521 peut signer une requête ACME ; un certificat ML-DSA, EdDSA ou Brainpool se révoque donc avec le compte qui l’a commandé, et UCM l’indique dans son refus. Une autorisation accordée par approbation automatique ne sert que tant que son domaine est approuvé automatiquement : décochez l’option ou retirez le domaine, et les commandes non finalisées deviennent invalides. Une autorisation prouvée par un défi reste valide jusqu’à son expiration. Quand un certificat attend une approbation, la demande liste les noms dont le contrôle n’a pas été prouvé.

## Certificats d’adresse IP (RFC 8738)

Le serveur ACME local peut émettre des certificats pour des **adresses IP** (IPv4 et IPv6), pas seulement des noms DNS. Utile pour les services internes, les équipements et les hôtes adressés directement par IP.

### Commander un certificat IP
Utilisez le type d’identifiant \`ip\` dans la commande ACME :
\`\`\`json
{
  "identifiers": [
    { "type": "ip", "value": "192.0.2.10" },
    { "type": "ip", "value": "2001:db8::1" }
  ]
}
\`\`\`
Les commandes mixtes DNS + IP sont également prises en charge.

### Validation
- **HTTP-01** et **TLS-ALPN-01** sont les seuls défis proposés pour les identifiants IP. **DNS-01 est interdit** pour les IP par la RFC 8738.
- **HTTP-01** se connecte directement à l’IP (les littéraux IPv6 sont entre crochets, ex. \`http://[2001:db8::1]/...\`).
- **TLS-ALPN-01** utilise la forme reverse-DNS de l’IP (\`in-addr.arpa\` / \`ip6.arpa\`) comme nom d’hôte SNI.

- **TLS-ALPN-01** exige que le SubjectAltName du certificat de validation contienne exactement le nom ou l’IP validé, rien d’autre.

### Certificat émis
Le certificat signé contient une entrée SubjectAltName **iPAddress** pour chaque IP validée. La CSR peut aussi placer l’une des adresses IP de la commande dans son common name.

> 💡 Les adresses internes (RFC1918, loopback) se valident nativement : le mode de déploiement principal de UCM. Les IP de métadonnées cloud restent bloquées.

## Validation DNS persistante (dns-persist-01)

Le serveur ACME local prend en charge **dns-persist-01** (draft-ietf-acme-dns-persist) : validation via un enregistrement TXT **persistant** lié au compte ACME, les renouvellements ne nécessitent aucune écriture DNS.

### Mise en place
1. Activez-le dans **Paramètres → Validation DNS persistante** (désactivé par défaut).
2. Créez l’enregistrement une seule fois :
\`\`\`
_validation-persist.app.example.com. IN TXT "ca.example.com; accounturi=https://ca.example.com/acme/acct/<id>"
\`\`\`
L’objet challenge annonce les valeurs attendues \`accounturi\` et \`issuer-domain-names\`.

### Options
- \`policy=wildcard\` : autorise aussi les certificats wildcard et les sous-domaines du nom validé (un enregistrement sur un domaine parent couvre ses enfants)
- \`persistUntil=<unix-timestamp>\` : bloque les nouvelles validations après cette date

> ⚠️ L’enregistrement donne la capacité d’émission à la clé du compte ACME tant qu’il existe : supprimez le TXT pour la révoquer.

## Utiliser certbot

\`\`\`
# Enregistrer un compte (Let’s Encrypt : par défaut)
certbot register --agree-tos --email admin@example.com

# Enregistrer avec une AC ACME personnalisée + EAB
certbot register \\
  --server 'https://acme.zerossl.com/v2/DV90' \\
  --eab-kid 'your-key-id' \\
  --eab-hmac-key 'your-hmac-key' \\
  --agree-tos --email admin@example.com

# Demander un certificat avec clé ECDSA
certbot certonly --server https://your-server:8443/acme/directory \\
  --standalone -d myserver.internal.corp \\
  --key-type ecdsa --elliptic-curve secp256r1

# Renouveler
certbot renew --server https://your-server:8443/acme/directory
\`\`\`

## Utiliser acme.sh

\`\`\`
# Par défaut (Let’s Encrypt)
acme.sh --issue -d example.com --standalone

# AC ACME personnalisée avec EAB et ECDSA
acme.sh --issue \\
  --server 'https://acme-v02.harica.gr/acme/TOKEN/directory' \\
  --eab-kid 'your-key-id' \\
  --eab-hmac-key 'your-hmac-key' \\
  --keylength ec-256 \\
  -d example.com --standalone
\`\`\`

> ⚠ Pour ACME interne, les clients doivent faire confiance à l’AC UCM. Installez le certificat de l’AC racine dans le magasin de confiance du client.

## Renewal Information (ARI, RFC 9773)

Le serveur ACME local annonce \`renewalInfo\` dans son directory et sert une **fenêtre de renouvellement suggérée** par certificat.

- Fenêtre centrée avant l’expiration → renouvellements étalés dans le temps
- Certificat révoqué → fenêtre dans le passé (renouveler tout de suite)
- GET non authentifié sur \`/acme/renewalInfo/<certID>\`
- Proxy ACME : la fenêtre de l’AC en amont est relayée avec son Retry-After pour un certificat émis via le proxy ; calculée localement quand l’AC n’en a pas ou ne répond pas

`
  }
}
