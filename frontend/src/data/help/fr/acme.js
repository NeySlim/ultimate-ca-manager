export default {
  helpContent: {
    title: 'ACME',
    subtitle: 'Gestion automatisée des certificats',
    overview: 'UCM prend en charge deux modes ACME : client ACME pour les certificats publics depuis toute AC conforme RFC 8555 (Let’s Encrypt, ZeroSSL, HARICA, etc.), et serveur ACME local pour l’automatisation PKI interne avec mappage multi-AC de domaines.',
    sections: [
      {
        title: 'Onglets',
        items: [
          { label: 'Comptes', text: 'La page s’ouvre sur les comptes du serveur : puces par état, Contact, Créé le, État et Commandes. Un compte ouvre son détail sur Compte, Commandes et Défis, avec Désactiver le compte… (définitif, RFC 8555, §7.3.6) et Supprimer' },
          { label: 'Copier l’URL du répertoire', text: 'Dans l’en-tête de la page : l’URL du répertoire que visent les clients ACME' },
          { label: 'Onglets', text: 'Les onglets sous l’en-tête mènent aux vues, en trois groupes séparés : le serveur ACME local (comptes, commandes, domaines, identifiants EAB, appareils, réglages), le client (réglages, commandes, AC amont, fournisseurs DNS, domaines) et les certificats émis. Un onglet compte ce que sa vue liste ; les flèches du clavier passent d’un onglet à l’autre, et la palette de commandes trouve chaque vue par son nom. Les onglets qui ne tiennent pas passent dans Plus, au bout de la rangée, avec leurs compteurs ; la vue affichée reste toujours dans la rangée. L’adresse garde la vue (?tab=)' },
          { label: 'Réglages du client', text: 'Un formulaire enregistré en une seule requête, les bornes du serveur vérifiées avant (renouvellement de 1 à 60 jours, attentes DNS, port TLS-ALPN)' },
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
        title: 'Client ACME',
        items: [
          { label: 'Client', text: 'Demander des certificats depuis toute AC ACME, Let’s Encrypt, ZeroSSL, HARICA ou personnalisée' },
          { label: 'Commandes du client', text: 'Les commandes du client ont leur propre vue, avec des puces par état, les échecs de renouvellement sur la ligne, et leur détail avec les actions que leur état permet' },
          { label: 'Autorités de certification (AC)', text: 'Un ou plusieurs comptes par AC, plusieurs comptes peuvent partager la même URL de répertoire (ex. deux comptes Let’s Encrypt pour une séparation administrative) ; une URL de répertoire vide vaut Let’s Encrypt Production' },
          { label: 'Serveur personnalisé', text: 'Définir une URL de répertoire ACME personnalisée pour utiliser toute AC conforme RFC 8555' },
          { label: 'EAB', text: 'Prise en charge de la liaison de compte externe pour les AC nécessitant une pré-inscription (ZeroSSL, HARICA, etc.)' },
          { label: 'Types de clés', text: 'RSA-2048, RSA-4096, ECDSA P-256, ECDSA P-384, Brainpool P-256 ou P-384, ML-DSA-44, ML-DSA-65 ou ML-DSA-87 pour les clés de certificat ; ML-DSA n’est pas proposé sur un build qui ne l’inclut pas, ni en mode FIPS quand le module FIPS ne l’approuve pas. Un défaut configuré que cette instance ne sait pas générer fait échouer la commande au lieu de retomber sur RSA-2048 (v2.248)' },
          { label: 'Clé réutilisée en mode FIPS', text: 'Réutiliser la clé d’un certificat source est refusé quand le mode FIPS n’approuve pas cette clé, ML-DSA compris (v2.248)' },
          { label: 'Clés de compte', text: 'Algorithmes ES256 (P-256), ES384 (P-384) ou RS256 pour les clés de compte ACME' },
          { label: 'Fournisseurs DNS', text: 'Configurer les fournisseurs de défi DNS-01 (Cloudflare, Route53, Tencent DNSPod, Plesk, etc.). Plesk passe par son API XML ; Verify TLS Certificate peut être désactivé pour un panneau auto-signé et un délai de propagation DNS ajouté' },
          { label: 'Custom Command', text: 'Type de fournisseur DNS exécutant un hook installé par l’administrateur de l’hôte dans /etc/ucm/dns-hooks pour créer/supprimer les TXT, détails de l’enregistrement passés via les variables d’environnement DOMAIN, RECORD_NAME, RECORD_VALUE, TTL, ACTION. La commande nomme le fichier du hook (sans chemin), puis ses arguments ; sans shell, timeout configurable' },
          { label: 'Domaines', text: 'Associer des domaines aux fournisseurs DNS pour la validation automatique' },
          { label: 'HTTP-01', text: 'UCM sert le fichier de challenge de ses orders en attente sur /.well-known/acme-challenge/ via le port du protocole HTTP (8080 par défaut) : redirigez ce chemin depuis le port 80 du domaine vers UCM. Verify vérifie d’abord le fichier, et les orders HTTP-01 se renouvellent automatiquement' },
          { label: "Renouvellement en place (v2.251)", text: "Un renouvellement conserve l’id et le refid du certificat : la liaison HTTPS, les liaisons de déploiement et les webhooks le suivent. Les certificats que d’anciens renouvellements ont importés comme nouvelles lignes restent dans l’inventaire : archivez-les ou supprimez-les à la main" },
          { label: "Orders interrompus (v2.251)", text: "Un order laissé en traitement par un redémarrage repasse en attente avec un message, prêt pour Verify Challenge, en 15 minutes environ. Un certificat que l’AC a émis avant un redémarrage ou un import échoué est récupéré par Check Status, la finalisation ou le prochain renouvellement" },
          { label: "Orders en attente périmés (v2.251)", text: "La tâche de renouvellement supprime, avec leurs enregistrements TXT, les orders en attente depuis plus de 7 jours dont l’order chez l’AC a expiré ou dont l’expiration est inconnue, et audite chaque suppression. Les enregistrements TXT d’un order dont la validation a échoué sont supprimés dès qu’il est invalide" },
          { label: "Liste des orders (v2.251)", text: "La vue Commandes du client charge tous les orders, jusqu’à 5000, quatre pages à la fois, et réessaie une page refusée en 429 après son Retry-After. Une page toujours manquante laisse les orders obtenus, avec un avis que la liste est partielle" },
          { label: "Échecs de renouvellement (v2.251)", text: "Un order affiche son nombre de renouvellements échoués, avec la dernière erreur et sa date. Après 5 échecs de renouvellement planifié, il est retenté une fois par jour, et chaque échec, manuel compris, émet l’événement acme_order.renewal_failed" },
          { label: "Renouvellement automatique par order (v2.251)", text: "Un order sélectionné affiche un interrupteur Renouvellement automatique qui arrête ou reprend son renouvellement. Supprimer un certificat après l’avoir révoqué désactive le renouvellement de son order, avec un message" },
          { label: "Fournisseur DNS par order (#495)", text: "Un order DNS-01 sélectionné propose le choix du fournisseur DNS (le fournisseur manuel compris), et les orders cochés dans la liste passent ensemble sur un autre avec Changer de fournisseur DNS, chaque order étant jugé à part. Le prochain renouvellement utilise le nouveau fournisseur ; un order de proxy, le renouvellement d’un autre order, un order HTTP-01 et un order en cours sont refusés" },
          { label: "Un renouvellement à la fois (v2.251)", text: "Un renouvellement ou une finalisation verrouille son order : un second lancé entre-temps reçoit un 409, et le planificateur ignore l’order" },
          { label: "Compte ou fournisseur manquant (v2.251)", text: "Un order dont le compte AC a été supprimé, dont le fournisseur DNS est désactivé, ou qui réutilise la clé d’un certificat supprimé s’arrête avant l’AC avec un message qui dit quoi faire. Supprimer ou désactiver un compte AC est refusé (409) tant que des orders émis se renouvellent par lui" },
          { label: "Clés compromises (v2.251)", text: "Une clé révoquée pour compromission, quelle que soit l’AC qui a émis son certificat, est refusée (409) à la requête et avant qu’un renouvellement n’ouvre un order, même après la suppression de ce certificat. Un renouvellement réglé pour réutiliser une telle clé en génère une nouvelle" },
          { label: "Révocation auprès de l’AC", text: "Révoquer un certificat obtenu via ACME (par le client, ou par le proxy sous un compte amont détenu par UCM) le révoque aussi auprès de cette AC, qu’il soit révoqué seul, en masse, par une demande approuvée, comme certificat utilisateur, avec l’inscription ou l’utilisateur auquel il appartient, comme membre lié d’une paire, ou par sa clé auprès du serveur ACME propre à UCM. Si l’AC ne confirme pas, la révocation reste due et est renvoyée par la tâche de renouvellement ; une suspension reste dans UCM, ACME n’en ayant pas. Si aucun compte d’UCM ne peut parler pour lui, il reste local et un avertissement indique de le révoquer directement auprès de l’AC. Le motif est envoyé quand il vaut keyCompromise, affiliationChanged, superseded, cessationOfOperation ou privilegeWithdrawn" },
          { label: "Révocation au renouvellement (v2.251)", text: "Avec Révoquer l’ancien certificat après renouvellement activé (ACME local › Politique de renouvellement), l’AC reçoit la raison locale quand c’est keyCompromise, affiliationChanged, superseded ou cessationOfOperation, et aucune sinon. Une révocation échouée est retentée par la tâche de renouvellement jusqu’à l’expiration du certificat, en émettant acme_order.revocation_failed" },
          { label: "Seuil de renouvellement (v2.249)", text: "Le seuil Jours avant expiration s’applique quand l’AC ne suggère aucune fenêtre de renouvellement (ARI). Un certificat dont la durée de vie est inférieure à 1,5 fois ce seuil se renouvelle plutôt dans son dernier tiers" },
          { label: "Noms longs (v2.249)", text: "Un premier nom de plus de 64 caractères est placé seul dans le nom alternatif du sujet, marqué critique, au lieu de faire échouer la finalisation" },
          { label: "Domaine et wildcard (v2.252)", text: "Un order pour un domaine et son wildcard reçoit une valeur TXT par autorisation sous le nom partagé, et les fournisseurs DNS ajoutent chaque valeur à côté des autres. DuckDNS, Hurricane Electric et FreeDNS gardent une seule valeur par nom : un tel order est donc refusé avant d’interroger l’AC, tout comme un order DuckDNS qui nomme deux hôtes sous un même sous-domaine ; demandez-les dans des orders séparés, l’un après l’autre" },
          { label: "Nettoyage TXT (v2.252)", text: "Le nettoyage ne supprime que la valeur TXT de son order : un autre order, ou le wildcard et l’apex qui partagent le nom, gardent la leur. DuckDNS, Hurricane Electric et FreeDNS ne tiennent qu’une valeur par nom : ils l’effacent seulement si aucun autre order en cours n’utilise le nom" },
          { label: "Noms uniques (v2.251)", text: "Un nom de fournisseur DNS ou de compte AC externe déjà utilisé est refusé (409), à la création comme au renommage. La mise à jour a renommé les doublons existants « nom (2) », « nom (3) », du plus ancien au plus récent" },
          { label: "Équipe Vercel (v2.251)", text: "Le fournisseur Vercel accepte un Team ID facultatif pour les domaines appartenant à une équipe" },
          { label: 'Fournisseur RFC 2136 (v2.252)', text: 'Le serveur DNS peut être un nom d’hôte. Une Zone renseignée est utilisée pour les noms qu’elle contient ; pour les autres noms, ou quand elle est vide, la zone est lue dans le SOA que renvoie le serveur configuré, puis auprès du résolveur système' },
          { label: 'Moment de renouvellement ARI (v2.252)', text: 'Quand l’AC suggère une fenêtre de renouvellement, chaque certificat se renouvelle lors de la dernière passe de 6 heures précédant un instant aléatoire tiré une fois dans cette fenêtre. La fenêtre est revérifiée après le Retry-After de l’AC, borné entre une minute et un jour, et jamais une fois le certificat expiré (RFC 9773)' },
          { label: 'Erreurs de l’AC (v2.252)', text: 'Une page d’erreur de l’AC qui n’est pas un problème ACME (un 503 HTML) est signalée avec son statut HTTP et son Retry-After' },
          { label: "Jeton RcodeZero (v2.251)", text: "RcodeZero exige un jeton d’API avec accès en lecture et écriture à la zone, pas un jeton limité à la permission ACME" },
          { label: "Checkdomain (v2.251)", text: "Checkdomain supprime une valeur en réécrivant les enregistrements de la zone sans elle, comme le documente son API, après avoir lu toutes les pages. Le SOA, le NS de l’apex et les copies www générées sont exclus de cette réécriture" },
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
                  { label: 'Dates demandées (v2.252)', text: 'Une commande peut demander notBefore et notAfter (duration de cert-manager, --not-after de lego) : le certificat porte exactement ces dates. Une fenêtre plus longue que la validité du profil, hors de celle de l’AC émettrice, interdite par une politique ou déjà passée est refusée au lieu d’être émise avec d’autres dates' },
                  { label: 'Expiration (v2.252)', text: 'Une commande expirée, ou dont l’autorisation valide a expiré, ne peut plus être finalisée : elle devient invalide et le client passe une nouvelle commande. Une autorisation valide expirée est lue comme expirée' },
                  { label: 'Défis (v2.252)', text: 'Lire un défi avec une charge utile vide ne démarre jamais sa validation : le client envoie {} pour cela. Un certificat tls-alpn-01 doit porter exactement le nom ou l’adresse IP validé comme nom alternatif du sujet' },
                  { label: 'Identités CAA (v2.252)', text: 'Le répertoire annonce les identifiants CAA configurés dans caaIdentities, sinon l’hôte ACME public, la même liste que celle contre laquelle la finalisation vérifie les enregistrements CAA' },
        ]
      },
      {
        title: 'Proxy ACME',
        items: [
          { label: 'Configurer le proxy', text: 'Configurer le proxy (sur toute vue du client ACME) le fait en quatre étapes : un fournisseur DNS (créé, puis testé), ses zones (chacune testée, puis ajoutée), un compte d’AC amont (existant, ou créé depuis un préréglage : Let’s Encrypt par défaut, ZeroSSL, Google Trust Services, HARICA, une autre AC ; testé, créé, enregistré, puis placé sur /acme/proxy/directory ou sur son propre chemin), puis l’URL du proxy et les configurations certbot, acme.sh et Traefik à copier. Le bouton de chaque étape dit ce qu’il enregistre : fermer garde ce qui est enregistré et la prochaine ouverture le reprend' },
          { label: 'Compte AC en amont', text: 'Sélectionnez l’un des comptes dans Autorités de certification (AC) : son URL de répertoire (Let’s Encrypt, ZeroSSL, toute AC RFC 8555) et ses identifiants EAB sont définis sur ce compte' },
          { label: 'État du compte', text: 'Indique si UCM est enregistré auprès de l’AC en amont. Les comptes sont auto-enregistrés à la première requête proxy' },
          { label: 'Test de connexion', text: 'Vérifiez la connectivité avec l’AC en amont et vérifiez si des identifiants EAB sont requis' },
          { label: 'Réinitialiser le compte', text: 'Effacez l’inscription en amont du compte AC sélectionné pour forcer une nouvelle inscription' },
          { label: 'Identifiants EAB', text: 'Identifiants External Account Binding pour les AC qui les exigent (ex: ZeroSSL, Google Trust), saisis sur le compte AC dans Autorités de certification (AC)' },
          { label: 'Défis DNS', text: 'UCM gère les défis DNS-01 pour le compte des clients en utilisant les fournisseurs DNS configurés' },
          { label: 'Purge des certificats remplacés', text: 'Bascule opt-in : quand un ordre proxy se finalise, les certificats précédemment importés par des ordres proxy pour exactement le même ensemble de domaines sont supprimés. Les certificats révoqués sont toujours conservés ; les certificats hors proxy ne sont jamais touchés. Désactivé par défaut' },
                  { label: 'Pre-checks clients (v2.217)', text: 'Le proxy publie aussi les valeurs TXT dns-01 calculées avec la clé de compte de chaque client : les pre-checks de propagation de lego/Traefik/Caddy passent sans être désactivés, sauf sur DuckDNS, Hurricane Electric et FreeDNS, qui ne tiennent qu’une valeur : désactivez-y le pre-check du client ; un new-order retenté renvoie l’order encore pending du compte' },
          { label: "Compatibilité des clients (v2.246)", text: "Avec EAB exigé, une recherche onlyReturnExisting et un new-account avec une clé enregistrée renvoient le compte existant (cert-manager). L’URL du compte répond aux lectures, aux mises à jour de contact et à la désactivation, la désactivation d’autorisation est acceptée (lego), et les réponses de challenge portent Link rel=\"up\"" },
          { label: 'Erreurs en amont (v2.252)', text: 'Une erreur de l’AC en amont parvient au client avec son type (rateLimited, badCSR, rejectedIdentifier, alreadyRevoked...), son statut, ses sous-problèmes et son Retry-After. Les erreurs sur le compte en amont du proxy restent serverInternal' },
          { label: 'Profils et validité (v2.252)', text: 'Le répertoire liste les profils de l’AC en amont. Un profil, notBefore et notAfter demandés par le client sont transmis en amont, un new-order réessayé ne réutilise un order en attente que s’il les porte, et un profil que l’AC en amont n’offre pas est refusé avec invalidProfile' },
          { label: 'Enregistrement TXT refusé (v2.252)', text: 'Quand le fournisseur DNS refuse l’enregistrement TXT, le défi n’est pas soumis en amont : l’order, ses autorisations et ses défis deviennent invalides, aucun de ses autres défis n’est soumis, et le message du fournisseur est journalisé et conservé sur l’order. Les enregistrements TXT d’un order invalide ou désactivé sont supprimés' },
          { label: 'Échec de soumission du défi (v2.252)', text: 'Quand l’AC en amont refuse la réponse au défi (nonce refusé plus de trois fois, limite de débit), ou répond par une 5xx ou rien sans que l’autorisation montre le défi pris en compte, l’order devient invalide avec l’erreur en amont et le reste même si l’AC le valide plus tard. Ses enregistrements TXT sont supprimés (deux minutes plus tard tant que l’AC peut encore en lire un, ou lors de la passe d’entretien des orders toutes les 15 minutes quand un redémarrage a interrompu ce délai) ; le prochain order du client sur les mêmes noms est validé à nouveau, ou est prêt aussitôt quand l’AC les a déjà validés' },
          { label: 'Contrôles de la CSR (v2.252)', text: 'À la finalisation, la CSR doit nommer exactement les identifiants de l’order, dans son CN ou son SAN (RFC 8555 §7.4) : sinon elle est refusée avec badCSR avant que quoi que ce soit n’atteigne l’AC en amont' },
          { label: 'Autorisation désactivée (v2.252)', text: 'Un order dont le client a désactivé l’autorisation reste invalide et ne reçoit aucun certificat, même quand l’order d’un autre compte sur le même order en amont est émis (RFC 8555 §7.5.2)' },
          { label: 'URL inconnues (v2.252)', text: 'Une URL ou une méthode qu’aucune route ne sert sous /acme ou /acme/proxy reçoit un document de problème malformed avec un lien vers le répertoire, en 405 avec Allow quand une autre méthode est servie, comme un GET sur une ressource en POST seul (RFC 8555 §6.3)' },
          { label: 'Lectures de défi (v2.252)', text: 'Le proxy lit un défi via son autorisation, jamais par un POST-as-GET sur le défi, qui démarre la validation chez certaines AC avant que le TXT n’existe. Le changement de clé n’est pas proposé par le répertoire du proxy' },
        ]
      },
      {
        title: 'DNS UPDATE (RFC 2136) pour le proxy ACME',
        items: [
          { label: 'Fonction', text: 'Les clients utilisent leur solveur rfc2136 standard (certbot, lego, cert-manager, acme.sh, win-acme, Posh-ACME) et le dirigent vers UCM. UCM crée toujours l’enregistrement TXT avec son propre fournisseur DNS' },
          { label: 'Clés', text: 'Créez des clés pour chaque compte proxy dans Autorités de certification (AC). Une clé peut être liée à un identifiant EAB : elle ne fonctionne alors que pour les commandes du compte ACME enregistré avec cet identifiant. UCM affiche le secret une seule fois' },
          { label: 'Modifications acceptées', text: 'UCM accepte uniquement un enregistrement TXT sous _acme-challenge avec la valeur qu’il attend pour la commande. Il refuse les autres modifications. Il répond toujours NOERROR à une suppression' },
          { label: 'Port et réseau', text: 'Définissez le port du listener dans la section Proxy ACME (0 le désactive, 1024 à 65535, redémarrage nécessaire). À utiliser uniquement sur le réseau interne. Pour utiliser le port 53, redirigez-le dans Docker ou Kubernetes, ou avec le pare-feu' },
          { label: 'Algorithmes', text: 'hmac-sha256, hmac-sha384 et hmac-sha512. UCM refuse md5 et sha1, valeurs par défaut de nombreux clients : définissez l’algorithme dans chaque client. cert-manager ne prend pas en charge sha384, et win-acme le calcule de façon incorrecte' },
          { label: 'Découverte de la zone (SOA)', text: 'Les clients demandent l’enregistrement SOA pour trouver la zone, et UCM y répond. win-acme envoie à la place des mises à jour de test, et utilise toujours le port 53' },
          { label: 'Vérifications DNS des clients', text: 'Certains clients vérifient l’enregistrement TXT dans le DNS public avant de continuer (lego, cert-manager, acme.sh). Ils ont besoin d’un résolveur qui voit la zone publique, ou d’un délai d’attente : --dns.propagation-wait (lego), --dnssleep (acme.sh), --dns01-recursive-nameservers (cert-manager)' },
        ]
      },
      {
        title: 'Identifiants EAB (côté serveur)',
        content: 'Lorsque UCM joue le rôle de serveur ACME, le External Account Binding (RFC 8555 §7.3.4) permet d’exiger des identifiants pré-émis avant qu’un client puisse créer un compte :',
        items: [
          { label: 'Émettre', text: 'Générer une nouvelle paire kid + clé HMAC depuis ACME → EAB Credentials' },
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
        title: 'Résolveurs DNS personnalisés (DNS-01)',
        items: [
          { label: 'Mode', text: 'ACME → Let’s Encrypt → résolveurs DNS-01 : Automatique (résolveurs listés, autoritaires, publics, puis système), Résolveur système uniquement, ou Résolveurs listés uniquement. Les modes restreints n’interrogent jamais les résolveurs publics, pour les réseaux qui les bloquent' },
          { label: 'Split-horizon', text: 'Utile lorsque votre serveur autoritaire est interne mais la vue publique est cachée ailleurs' },
          { label: 'Enregistrements obsolètes', text: 'Évite la mise en cache des résolveurs publics pendant les renouvellements rapides' },
          { label: 'Entrées host:port', text: 'IP séparées par des virgules avec un port optionnel (127.0.0.1:5353, [2001:db8::53]:5300), chaque résolveur gardant son propre port : par ex. un BIND en loopback seul ou dnsmasq sur un port alternatif' },
        ]
      },
      {
        title: 'ACME sur IP internes / privées',
        content: 'La validation HTTP-01 et TLS-ALPN-01 fonctionne nativement pour les cibles RFC1918, loopback, .lan / .local / .corp, le mode de déploiement principal de UCM.',
        items: [
          { label: 'Bascule', text: 'ACME → ACME Local → Autoriser les adresses privées et internes (par défaut : activé)' },
          { label: 'Bascule', text: 'Réglages du client → Autoriser une AC ACME en boucle locale, pour une AC hébergée sur 127.0.0.1 (par défaut : désactivé) ; elle vaut aussi pour le test de connexion, la création et l’enregistrement d’un compte d’AC, et les URL d’annuaire et d’amont du proxy des réglages' },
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
          '4. Seulement si aucune étape ci-dessus n’a choisi d’AC : la première AC capable de signer (clé privée, en ligne, non révoquée)',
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
          { label: 'Activation', text: 'ACME → ACME local → Validation DNS persistante (dns-persist-01)' },
          { label: 'Wildcard / sous-domaines', text: 'Ajoutez policy=wildcard pour autoriser aussi les certificats wildcard et les sous-domaines du nom validé' },
          { label: 'persistUntil', text: 'persistUntil=<unix timestamp> optionnel : bloque les nouvelles validations après cette date' },
          { label: 'Sécurité', text: 'L’enregistrement donne au compte la capacité d’émission tant qu’il existe, supprimez le TXT pour la révoquer' },
        ]
      }
    ],
    tips: [
      'URL du répertoire ACME : https://votre-serveur:port/acme/directory',
      'Utilisez une URL de répertoire personnalisée pour se connecter à ZeroSSL, HARICA ou toute AC RFC 8555',
      'Les identifiants EAB (Key ID + clé HMAC) sont fournis par votre AC lors de l’inscription',
      'Quand UCM est le serveur ACME, émettez vos propres identifiants EAB dans ACME → EAB Credentials',
      'Pour Kubernetes/cert-manager : voir les manifests de référence sous examples/kubernetes/cert-manager/',
      'Les clés ECDSA P-256 offrent une sécurité équivalente à RSA-2048 avec une taille bien plus petite',
      'Utilisez les domaines locaux pour attribuer différentes AC à différents domaines internes',
      'L’AC émettrice doit pouvoir signer : clé privée détenue, en ligne et non révoquée',
      'Les domaines génériques (*.example.com) nécessitent la validation DNS-01',
      'Chaque compte AC conserve sa propre inscription en amont : basculer le proxy sur un autre compte utilise celle de ce compte',
      'Utilisez l’URL du proxy avec certbot : certbot certonly --server https://votre-serveur:port/acme/proxy/directory',
    ],
    warnings: [
      'La validation de domaine est requise : votre serveur doit être accessible ou le DNS configuré',
      'Changer le type de clé du compte nécessite de ré-enregistrer votre compte ACME',
    ],
  },
  helpGuides: {
    title: 'ACME',
    content: `
## Vue d’ensemble

UCM prend en charge ACME (Automated Certificate Management Environment) en deux modes :

- **Client ACME** : Obtenir des certificats depuis toute AC conforme RFC 8555 (Let’s Encrypt, ZeroSSL, HARICA ou personnalisée)
- **Serveur ACME local** : Serveur ACME intégré pour l’automatisation PKI interne avec support multi-AC

## Client ACME

### Paramètres du client
Gérez la configuration de votre client ACME :
- **Environnement** : Staging (test) ou Production (certificats réels)
- **E-mail de contact** : Requis pour l’enregistrement du compte
- **Renouvellement automatique** : Renouveler automatiquement les certificats avant l’expiration
- **Type de clé de certificat** : RSA-2048, RSA-4096, ECDSA P-256, ECDSA P-384, Brainpool P-256 ou P-384, ML-DSA-44, ML-DSA-65 ou ML-DSA-87. ML-DSA n’est pas proposé sur un build qui ne l’inclut pas, ni en mode FIPS quand le module FIPS ne l’approuve pas. Un type configuré que cette instance ne sait pas générer fait échouer la commande au lieu de retomber sur RSA-2048
- **Algorithme de clé de compte** : ES256, ES384 ou RS256 pour la signature du compte ACME
- **Renouvellement en place** (v2.251) : un renouvellement conserve l’id et le refid du certificat, donc sa liaison HTTPS, ses liaisons de déploiement et ses webhooks le suivent
- **Renouvellements échoués** (v2.251) : la liste des orders affiche le nombre d’échecs et la dernière erreur ; après 5 échecs de renouvellement planifié, un order est retenté une fois par jour. L’interrupteur **Renouvellement automatique** d’un order sélectionné arrête ou reprend son renouvellement
- **Liste des orders** (v2.251) : tous les orders sont chargés, quatre pages à la fois ; une page toujours manquante après ses nouvelles tentatives laisse un avis que la liste est partielle
- **Clés compromises** (v2.251) : une clé révoquée pour compromission est refusée (409) à la requête et avant tout renouvellement qui ouvrirait un order
- **Révocation auprès de l’AC** : Un certificat obtenu via ACME (par le client ACME, ou par le proxy sous un compte amont détenu par UCM) est aussi révoqué auprès de cette AC, qu’il soit révoqué seul, en masse, par une demande approuvée, comme certificat utilisateur, avec l’inscription ou l’utilisateur auquel il appartient, comme membre lié d’une paire, ou par sa clé auprès du serveur ACME propre à UCM. Si l’AC ne confirme pas, la révocation reste due et est renvoyée par la tâche de renouvellement jusqu’à ce que l’AC confirme ou que le certificat expire ; une suspension reste dans UCM, ACME n’en ayant pas. Si aucun compte d’UCM ne peut parler pour lui, la révocation reste locale et un avertissement indique de la révoquer directement auprès de l’AC. Le motif est envoyé quand il vaut keyCompromise, affiliationChanged, superseded, cessationOfOperation ou privilegeWithdrawn.

### Serveur ACME personnalisé
Utilisez toute AC conforme RFC 8555, pas seulement Let’s Encrypt :

| Fournisseur AC | URL du répertoire |
|---|---|
| **Let’s Encrypt** | *(par défaut, laisser vide)* |
| **ZeroSSL** | \`https://acme.zerossl.com/v2/DV90\` |
| **HARICA** | \`https://acme-v02.harica.gr/acme/<token>/directory\` |
| **Google Trust** | \`https://dv.acme-v02.api.pki.goog/directory\` |

Définissez l’URL du répertoire de votre AC comme **URL du répertoire ACME** de son compte dans **Autorités de certification (AC)**.

### Autorités de certification (AC)
Gérez tous les comptes externes avec lesquels UCM s’enregistre :

- **Plusieurs comptes par AC autorisés** : plusieurs comptes peuvent partager la même URL de répertoire (ex. deux comptes Let’s Encrypt avec des e-mails de contact différents pour la séparation administrative, utile avec dns-persist-01). La ligne du compte, pas l’URL, sert d’identité.
- **URL de répertoire vide** : vaut par défaut Let’s Encrypt Production.
- **Compte par défaut** : utilisé quand une demande ne sélectionne aucun compte ; les recherches par URL renvoient le compte par défaut.
- **Import** : importez la clé privée d’un compte existant à la création : les enveloppes PKCS#8, SEC1/X9.62 (\`BEGIN EC PRIVATE KEY\`) et PKCS#1 (\`BEGIN RSA PRIVATE KEY\`) sont acceptées ; l’algorithme est déduit automatiquement.
- **Point de terminaison proxy dédié** : chaque compte peut exposer \`/acme/proxy/<slug>/directory\` avec son propre slug.

### Liaison de compte externe (EAB)
Certains AC nécessitent des identifiants EAB pour lier votre compte ACME à un compte existant chez l’AC :

1. Inscrivez-vous sur le portail de votre AC pour obtenir le **Key ID EAB** et la **clé HMAC**
2. Entrez les deux valeurs (**Identifiant de clé EAB**, **Clé HMAC EAB**) sur le compte AC dans **Autorités de certification (AC)**
3. La clé HMAC est encodée en base64url (fournie par l’AC)

> 💡 EAB est requis par ZeroSSL, HARICA, Google Trust Services et la plupart des AC d’entreprise.

### ECDSA vs RSA

| Type de clé | Taille | Sécurité | Performance |
|---|---|---|---|
| **RSA-2048** | 2048 bits | Standard | Référence |
| **RSA-4096** | 4096 bits | Supérieure | Plus lent |
| **ECDSA P-256** | 256 bits | ≈ RSA-3072 | Beaucoup plus rapide |
| **ECDSA P-384** | 384 bits | ≈ RSA-7680 | Plus rapide |

Les clés ECDSA sont recommandées pour les déploiements modernes : plus petites, plus rapides et tout aussi sécurisées.

### Source de la clé
Lors d’une demande de certificat, choisissez d’où vient la clé privée :

- **Générer une nouvelle clé** *(défaut)* : UCM crée une paire de clés à chaque ordre
- **Réutiliser la clé au renouvellement** : conserve la même clé privée d’un renouvellement à l’autre (nécessaire pour DANE/TLSA et le key pinning) ; la première émission génère la clé, les renouvellements la rechargent
- **Fournir un CSR externe** : collez un CSR PEM généré ailleurs ; UCM le soumet au finalize et la clé privée n’entre jamais dans UCM. Les domaines du CSR doivent correspondre exactement aux identifiants de l’ordre

En mode FIPS, réutiliser la clé d’un certificat source est refusé quand FIPS n’approuve pas cette clé (ML-DSA compris).

### Preflight (test à blanc)
**Lancer le preflight** sur le formulaire de demande valide toute la requête contre le répertoire **staging** de Let’s Encrypt, sans consommer les limites de production :

- Vérifie la syntaxe des domaines, l’e-mail de contact, le compte ACME / EAB et la connectivité AC
- Le mode **Complet** crée un ordre staging et prévisualise les enregistrements TXT \`_acme-challenge\` exacts à publier
- **Validation seule** vérifie configuration et connectivité sans créer d’ordre
- Peut vérifier la propagation DNS des TXT une fois les enregistrements ajoutés

> 💡 Les AC personnalisées n’ont pas d’endpoint staging : le preflight ne valide alors que la configuration et la connectivité.

### Fournisseurs DNS
Configurez les fournisseurs de défi DNS-01 pour la validation de domaine. Les fournisseurs pris en charge incluent :
- Cloudflare
- AWS Route 53
- Azure DNS
- Google Cloud DNS
- DigitalOcean
- OVH
- Tencent Cloud DNSPod
- Plesk (API XML) : **Verify TLS Certificate** peut être désactivé pour un panneau auto-signé, et un délai de propagation DNS ajouté
- Et plus encore

Chaque fournisseur nécessite des identifiants API spécifiques au service DNS.

Le nettoyage ne supprime que la valeur TXT de son order : un autre order, ou le wildcard et l’apex qui partagent le nom, gardent la leur ; DuckDNS, Hurricane Electric et FreeDNS ne tiennent qu’une valeur par nom : ils l’effacent seulement si aucun autre order en cours ne l’utilise, et refusent un order pour un domaine et son wildcard (v2.252). Vercel accepte un **Team ID** facultatif pour les domaines appartenant à une équipe, et RcodeZero exige un jeton avec accès en lecture et écriture à la zone. Un nom de fournisseur déjà utilisé est refusé (v2.251). Le fournisseur RFC 2136 accepte un nom d’hôte comme serveur DNS et utilise une **Zone** renseignée pour les noms qu’elle contient ; sinon la zone provient du SOA que renvoie le serveur configuré (v2.252).

#### Fournisseur Custom Command
Pour les services DNS sans pilote natif, le fournisseur **Custom Command** exécute un hook installé par l’administrateur de l’hôte pour créer ou supprimer l’enregistrement TXT. Les détails de l’enregistrement sont passés en variables d’environnement :

- \`DOMAIN\` : domaine de base en cours de validation
- \`RECORD_NAME\` : nom complet de l’enregistrement TXT (\`_acme-challenge.example.com\`)
- \`RECORD_VALUE\` : contenu du TXT (digest du défi)
- \`TTL\` : TTL de l’enregistrement en secondes
- \`ACTION\` : \`create\` ou \`delete\`

La commande commence par le **nom d’un hook** de \`/etc/ucm/dns-hooks\` (un nom de fichier, sans chemin), suivi de ses arguments. Le répertoire et le hook doivent appartenir à root et n’être modifiables par personne d’autre ; un lien qui sort du répertoire est refusé, si bien que la permission ACME ne choisit jamais ce qui s’exécute. Le hook s’exécute sans shell (ni pipes ni expansion) et est tué après un timeout configurable (5-300 s, 60 par défaut). Utilisez un petit script wrapper pour relier n’importe quel outillage DNS externe. Le **Working directory**, libre pour qui modifie le fournisseur, devient le répertoire courant du hook : un hook qui lance un chemin relatif ou \`python3 -m\` charge du code de ce répertoire, donnez-lui donc des chemins absolus. En HA, un order peut s’exécuter sur n’importe quel nœud : installez le hook sur chacun.

### Résolveurs DNS personnalisés
**Résolveurs DNS-01** choisit où UCM recherche les enregistrements TXT \`_acme-challenge\` : **Automatique** (résolveurs listés, puis serveurs autoritaires de la zone, puis résolveurs publics, puis résolveur système), **Résolveur système uniquement** ou **Résolveurs listés uniquement**. Les modes restreints n’interrogent jamais les résolveurs publics, pour les réseaux qui les bloquent. Les entrées sont des IP séparées par des virgules avec un port optionnel, par ex. \`127.0.0.1:5353\` ou \`[2001:db8::53]:5300\`.

### Challenges HTTP-01
UCM sert le fichier de challenge de ses orders en attente sur \`/.well-known/acme-challenge/<token>\`, via le port du protocole HTTP (8080 par défaut). L’AC le récupère sur le port 80 du domaine : redirigez donc ce chemin vers UCM depuis votre reverse proxy, ou liez UCM au port 80. **Verify Challenge** récupère d’abord le fichier et ne soumet pas s’il n’est pas servi ; **Force verification** soumet quand même. Les orders HTTP-01 se renouvellent automatiquement.

### Domaines
Associez vos domaines aux fournisseurs DNS. Lors de la demande d’un certificat pour un domaine, UCM utilise le fournisseur associé pour créer les enregistrements de défi DNS-01.

1. Cliquez sur **Ajouter un domaine**
2. Entrez le nom de domaine (par ex. \`example.com\` ou \`*.example.com\`)
3. Sélectionnez le fournisseur DNS
4. Cliquez sur **Enregistrer**

> 💡 Les certificats génériques (\`*.example.com\`) nécessitent la validation DNS-01.


## Mode Proxy ACME

Le proxy ACME permet aux clients internes de demander des certificats à une AC publique (Let’s Encrypt, ZeroSSL, etc.) via UCM, sans accès direct à Internet. UCM agit comme intermédiaire, gérant les défis DNS-01 et transférant les requêtes à l’AC en amont.

### Quand utiliser le mode proxy
- Serveurs internes sans accès direct à Internet
- Gestion centralisée des défis DNS-01 via les fournisseurs DNS configurés dans UCM
- Audit et suivi de toutes les émissions de certificats publics

### Boîte de dialogue de mise en place
**Configurer le proxy**, dans toute vue du client ACME, met en place le proxy en quatre étapes ; le bouton de chacune dit ce qu’il enregistre, si bien que fermer garde ce qui a été enregistré :
1. **Fournisseur DNS** : un fournisseur existant, ou un nouveau, créé puis testé
2. **Domaines** : chaque nouvelle zone est testée avec ce fournisseur, puis ajoutée
3. **Compte de l’AC amont** : un compte existant, ou un nouveau à partir d’un préréglage (Let’s Encrypt, ZeroSSL, Google Trust Services, HARICA ou une autre AC), testé, enregistré auprès de l’AC et placé sur le proxy
4. **Clients** : l’URL d’annuaire du proxy et des configurations à copier pour certbot, acme.sh et Traefik

### Configuration
1. Ouvrez **ACME**, vue **Réglages du client**
2. Faites défiler jusqu’à la section **Proxy ACME**
3. Sélectionnez un **Compte AC en amont** dans **Autorités de certification (AC)** (Let’s Encrypt, Actalis, ZeroSSL, URL personnalisée, EAB)
4. Cliquez sur **Tester la connexion** pour vérifier la connectivité avec l’AC en amont
5. Enregistrez le compte amont si nécessaire (e-mail + **Enregistrer le compte**)
6. UCM enregistre automatiquement un compte à la première requête proxy si ce n’est pas déjà fait

### Chemins proxy dédiés (multi-AC)
Chaque compte AC externe peut exposer son propre endpoint proxy ACME :

1. Ouvrez la vue **AC amont**
2. Modifiez ou créez un compte AC
3. Activez **Exposer via le proxy ACME**
4. Définissez un **Chemin proxy (slug)** unique : ex. \`actalis-production\`, \`letsencrypt-staging\`
5. Enregistrez : l’URL apparaît dans la section proxy et sur la fiche du compte

Les clients utilisent :
\`\`\`
https://your-ucm-server:8443/acme/proxy/<slug>/directory
\`\`\`

Le chemin par défaut legacy reste disponible pour le compte sélectionné dans les réglages proxy :
\`\`\`
https://your-ucm-server:8443/acme/proxy/directory
\`\`\`

Slugs réservés (interdits) : \`directory\`, \`new-order\`, \`challenge\`, \`acct\`, etc.

### Gestion des comptes
- Le **badge de statut du compte** indique si UCM est enregistré auprès de l’AC en amont
- Chaque compte AC conserve sa propre inscription en amont : basculer sur un autre compte utilise celle de ce compte, enregistrée à la première requête proxy si nécessaire
- Utilisez le bouton **Réinitialiser le compte** pour effacer manuellement les identifiants si nécessaire
- **Test de connexion** vérifie si le répertoire en amont est accessible et si un EAB est requis

### Purge des certificats remplacés
Chaque renouvellement via le proxy importe un nouveau certificat dans l’inventaire, si bien que les certificats remplacés s’accumulent avec le temps. La bascule **Purger les certificats remplacés** (réglages proxy) nettoie automatiquement : quand un ordre proxy se finalise, les certificats précédemment importés par des ordres proxy pour **exactement le même ensemble de domaines** sont supprimés.

- **Les certificats révoqués sont toujours conservés** : la trace de révocation reste intacte
- Les certificats non émis via le proxy ne sont jamais touchés
- Désactivé par défaut

### Utilisation du proxy
Dirigez vos clients ACME internes vers le répertoire proxy de l’AC cible.

**URL par slug** (recommandé lorsque plusieurs AC sont exposées) :
\`\`\`
https://your-ucm-server:8443/acme/proxy/<slug>/directory
\`\`\`

**URL par défaut** (compte sélectionné dans les réglages proxy) :
\`\`\`
https://your-ucm-server:8443/acme/proxy/directory
\`\`\`

Exemple avec certbot (remplacez \`<slug>\` par votre slug AC) :
\`\`\`
certbot certonly \\
  --server https://your-ucm-server:8443/acme/proxy/<slug>/directory \\
  --preferred-challenges dns-01 \\
  --authenticator manual \\
  --manual-auth-hook /bin/true \\
  --manual-cleanup-hook /bin/true \\
  --non-interactive --agree-tos -m you@example.com \\
  -d subdomain.example.com
\`\`\`

> 💡 Les identifiants EAB du compte AC en amont sont distincts de l’EAB client : ils authentifient UCM auprès de l’AC en amont, pas vos clients auprès de UCM. Définissez-les sur ce compte dans **Autorités de certification (AC)**.

> ⚠ Prérequis : le domaine (ou un domaine parent couvrant les sous-domaines) doit être configuré dans ACME Domains avec un fournisseur DNS. Le proxy ne gère que dns-01.

> ⚠ Évitez les demandes simultanées pour le même FQDN (Certbot + interface UCM) : le second enregistrement TXT peut écraser le premier.

Les erreurs de l’AC en amont parviennent au client avec leur type ACME, leur statut et leur Retry-After (une limite de débit est un 429 \`rateLimited\`, pas une panne du proxy). Un profil, \`notBefore\` et \`notAfter\` sont transmis en amont ; un profil que l’AC en amont ne liste pas est refusé avec \`invalidProfile\`. Quand le fournisseur DNS refuse l’enregistrement TXT, le défi n’est pas soumis en amont et l’order devient invalide, avec le message du fournisseur dans les journaux. Quand l’AC en amont refuse la réponse au défi, ou répond par une 5xx ou rien sans que l’autorisation montre le défi pris en compte, l’order devient aussi invalide définitivement avec l’erreur en amont et ses enregistrements TXT sont supprimés : le prochain order du client est validé à nouveau. Une CSR qui ne nomme pas exactement les identifiants de l’order est refusée avec \`badCSR\` avant d’atteindre l’AC en amont (v2.252).

> ℹ️ En environnement lab / certificat auto-signé, ajoutez \`--no-verify-ssl\` à Certbot.

### DNS UPDATE (RFC 2136)
Les clients qui ne peuvent utiliser qu’un solveur rfc2136 standard peuvent aussi utiliser le proxy ACME. Ils envoient la mise à jour DNS à UCM, et UCM crée l’enregistrement TXT avec son propre fournisseur DNS.

#### Configuration
1. Activez **Exposer via le proxy ACME** sur le compte AC et définissez un chemin de proxy (voir ci-dessus)
2. Dans la section **Proxy ACME**, définissez le **port du listener DNS UPDATE** (0 le désactive, 1024 à 65535). Redémarrez UCM pour l’appliquer
3. Rendez le port accessible uniquement depuis le réseau interne. Pour le port 53, redirigez-le vers le listener dans Docker ou Kubernetes, ou avec le pare-feu
4. Sur la carte du compte AC, cliquez sur **Clés DNS UPDATE (RFC 2136)**, puis sur **Nouvelle clé**
5. Choisissez un algorithme (hmac-sha256 par défaut) et, si besoin, un identifiant EAB
6. Copiez le secret et l’extrait de configuration pour votre client. UCM affiche le secret une seule fois

#### Ce que UCM accepte
- Uniquement les enregistrements TXT sous \`_acme-challenge\` avec la valeur que UCM attend pour la commande
- UCM répond toujours NOERROR à une suppression
- Une clé fonctionne pour le compte proxy auquel elle appartient. Avec un lien EAB, elle ne fonctionne que pour les commandes du compte ACME enregistré avec cet identifiant
- Révoquez une clé pour l’arrêter immédiatement. Supprimez une clé révoquée pour la retirer

#### Notes sur les clients
- **Algorithme** : UCM refuse les valeurs par défaut de nombreux clients (HMAC-MD5, hmac-sha1). Définissez hmac-sha256 (ou sha512) dans chaque client
- **certbot** : \`dns_rfc2136_server\` doit être une adresse IP. Définissez \`dns_rfc2136_algorithm = HMAC-SHA256\`
- **lego** : définissez \`DNSUPDATE_TSIG_ALGORITHM\`. La valeur par défaut est hmac-sha1. Utilisez \`--dns.propagation-wait\` si lego ne voit pas la zone publique
- **cert-manager** : ne prend en charge que HMACSHA256 et HMACSHA512, pas sha384. Il trouve la zone avec ses résolveurs récursifs : définissez \`--dns01-recursive-nameservers\` sur un résolveur qui voit la zone publique
- **acme.sh** : utilisez \`dns_nsupdate\` avec \`NSUPDATE_KEY\` qui pointe vers le fichier de clé BIND. Utilisez \`--dnssleep\` si les vérifications du DNS public échouent
- **win-acme** : envoie toujours la mise à jour au port 53 (\`--serverport\` sert de délai d’attente) : redirigez donc le port 53 vers le listener UCM. Il calcule hmac-sha384 de façon incorrecte : utilisez sha256
- **Posh-ACME** : \`DDNSNameserver\` est obligatoire. Sans lui, nsupdate envoie la mise à jour au MNAME de la zone sur le port 53

Exemple (acme.sh) :
\`\`\`
export NSUPDATE_SERVER="ucm.example.com"
export NSUPDATE_SERVER_PORT="8053"
export NSUPDATE_KEY="/etc/ucm-tsig.key"
acme.sh --issue --dns dns_nsupdate --server https://ucm.example.com/acme/proxy/<slug>/directory -d www.example.com --dnssleep 30
\`\`\`

> ⚠ Utilisez le listener uniquement sur le réseau interne. Ne le publiez pas sur Internet.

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
4. **Première disponible** : seulement si rien ci-dessus n’a choisi d’AC, la première AC capable de signer (clé privée, en ligne, non révoquée)

Une AC choisie par un mappage de domaine ou comme valeur par défaut qui ne peut pas signer (supprimée, sans clé privée, hors ligne ou révoquée) fait refuser la commande : aucune autre AC ne signe à sa place.

### Identifiants EAB (côté serveur)
Quand UCM est le serveur ACME (ou le proxy), vous pouvez exiger le **External Account Binding** : les clients doivent présenter un kid + une clé HMAC pré-émis pour enregistrer un compte. Émettez et révoquez les identifiants depuis **ACME → EAB Credentials**.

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
Un client révoque avec la clé de son compte ou avec la clé du certificat lui-même, et le certificat envoyé doit correspondre octet pour octet à celui stocké : un numéro de série seul ne suffit jamais. Un compte détenant des autorisations valides et non expirées pour chaque nom et chaque adresse IP d’un certificat émis par ce serveur ACME peut aussi le révoquer, quel que soit celui qui l’a commandé ; les autorisations accordées par approbation automatique ne comptent pas. Seule une clé RSA ou EC P-256, P-384 ou P-521 peut signer une requête ACME ; un certificat ML-DSA, EdDSA ou Brainpool se révoque donc avec le compte qui l’a commandé, et UCM l’indique dans son refus.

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
1. Activez-le dans **ACME → ACME local → Validation DNS persistante** (désactivé par défaut).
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
