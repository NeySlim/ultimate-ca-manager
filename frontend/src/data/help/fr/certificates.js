export default {
  helpContent: {
    title: 'Certificats',
    subtitle: 'Émettre, gérer et surveiller les certificats',
    overview: 'Gestion centralisée de tous les certificats X.509. Émettez de nouveaux certificats depuis vos AC, importez des certificats existants, suivez les dates d’expiration et gérez les renouvellements et révocations.',
    sections: [
      {
        title: "Linting de conformité",
        content: "Le bouton « Linter » sur le détail d’un certificat le passe dans des linters de standards et affiche les anomalies. Purement informatif, ne bloque jamais l’émission.",
        items: [
          { label: "Profils", text: "RFC 5280 (toujours pertinent), CA/Browser Forum Baseline Requirements (certificats TLS serveur) et ETSI EN 319 412 (certificats qualifiés et liés à eIDAS, y compris qcStatements)" },
          { label: "Sévérités", text: "Les résultats sont gradés : fatal, error, warning, notice, info" },
          { label: "Moteur", text: "Propulsé par pkilint (et zlint si son binaire est présent) : dépendance serveur optionnelle" },
          { label: "PKI interne", text: "Les règles CA/Browser Forum visent les certificats publics ; attendez-vous à des anomalies non applicables sur une PKI interne" },
        ]
      },
      {
        title: 'Statut des certificats',
        definitions: [
          { term: 'Valide', description: 'Dans la période de validité et non révoqué' },
          { term: 'À renouveler', description: 'Expirera dans les 30 jours' },
          { term: 'Expiré', description: 'Après la date « Not After »' },
          { term: 'Révoqué', description: 'Explicitement révoqué (publié dans la CRL)' },
          { term: 'Chaîne révoquée', description: 'Non révoqué lui-même, mais émis sous une AC révoquée : sa chaîne n’est plus valide. Marqué AC révoquée à côté de son état, hors des Valides et des À renouveler' },
          { term: 'Orphelin', description: 'L’AC émettrice n’existe plus dans le système' },
          { term: 'Archivé', description: 'Version précédente d’un certificat renouvelé, ou certificat qu’un appareil a renouvelé par son protocole (SCEP, EST, WSTEP, ACME, répondeur OCSP), conservé pour l’historique ; listé sous l’onglet « Archivés »' },
        ]
      },
      {
        title: 'Actions',
        items: [
          { label: 'Émettre', text: 'Deux étapes. Configurer : modèle, autorité, nom commun, source de la clé (générée dans UCM, ou CSR fournie, qui rejoint la liste des CSR puis est signée), algorithme de clé, validité (un nombre de secondes, minutes, heures, jours ou années, en jours par défaut, 60 secondes au moins) ou date de fin, noms alternatifs typés ; Avancé regroupe le type de certificat, les EKU, le sujet complet, la paire hybride et les extensions personnalisées. La colonne de droite dit ce que le modèle et les politiques de l’AC imposent. Une autorité ou un modèle n’est choisi pour vous que s’il est le seul ; Avancé reste replié tant que vous ne l’ouvrez pas, sa ligne repliée disant quand le modèle y pose des valeurs. Vérifier montre exactement la demande qui va partir et porte seule le bouton Émettre ; un écran de résultat propose ensuite de voir, de télécharger ou de déployer le certificat ou, quand une politique exige une approbation, dit que la demande l’attend et mène à elle. Un formulaire fermé sans émettre garde son brouillon pour sa prochaine ouverture, en mémoire seulement et jamais avec une clé ni un mot de passe; sous une validité, ici et dans chaque formulaire qui en demande une (modèles, politiques, profils ACME, création d’AC, signature de CSR, mTLS, protocoles), une ligne donne sa durée approchée (≈ 1 an et 4 mois, ≈ 3 heures) et la fin qu’il aurait s’il était émis maintenant, à l’heure près sous deux jours. Les AC, les certificats croisés et le signataire TSA restent en jours. Sans aucune autorité pour signer, le formulaire mène à l’assistant qui en crée une' },
          { label: 'Importer', text: 'Importer un certificat existant (PEM, DER ou PKCS#12)' },
          { label: 'Renouveler', text: 'En place depuis la v2.214 : mêmes id/refid, nouveaux numéro de série et période de validité, le certificat remplacé est conservé avec sa clé comme version précédente, et la fenêtre dit ce qu’il devient. Un certificat révoqué ne peut pas être renouvelé. Une seule fenêtre : la date de fin actuelle et celle d’après, la validité, seule chose à changer (inchangée, la durée actuelle est gardée, une heure pour une heure, et un certificat sans expiration est renouvelé sans expiration ; saisie, elle dure au moins 60 secondes et finit avant le 31 décembre 9999), et, replié, ce qui ne change pas. Elle avertit quand l’AC finit avant ou quand le certificat renouvelé ne durerait pas plus longtemps. Un certificat d’une AC Microsoft ne demande qu’une confirmation, l’AC fixe la durée. Les politiques et l’expiration de l’AC la plafonnent toujours' },
          { label: 'Versions précédentes', text: 'Les détails d’un certificat listent celles que ses renouvellements et imports ont remplacées : numéro de série, dates, état et révocation prévue, que La garder jusqu’à son terme annule. Ouvrez-en une pour la télécharger, exporter ou récupérer sa clé, ou la révoquer. Elles sont absentes de la liste et de tous les décomptes : l’onglet Archivés et une recherche par numéro de série les trouvent' },
          { label: 'Renouvelé par son client', text: 'Un certificat demandé par ACME, le proxy ACME, SCEP, EST ou l’inscription Windows est renouvelé par le client qui détient sa clé. Son Aperçu le dit, et nomme le certificat qui en a remplacé un du proxy ACME' },
          { label: 'Dupliquer', text: 'Dans le menu ⋯ du panneau de détail : ouvre le formulaire d’émission prérempli depuis le certificat (sujet, SAN, type et taille de clé, validité, utilisation de la clé, EKU, OCSP Must-Staple, les extensions qu’UCM accepte, son AC et son modèle tant que vous pouvez encore les utiliser), pour ne changer que ce qui diffère. Un duplicata est une nouvelle émission sous les règles du jour : une nouvelle clé est toujours générée ; la clé, le numéro de série, les identifiants de clé, l’AIA, le CDP, les SCT et l’algorithme de signature ne sont jamais copiés, et une notice au-dessus du formulaire liste ce qui n’a pas été repris. Proposé à qui peut émettre sur au moins une AC ; un certificat d’AC se duplique comme AC, depuis la page Autorités' },
          { label: 'Préremplir depuis un fichier', text: 'En haut du formulaire d’émission : choisissez ou collez un certificat (PEM ou DER ; un fichier .p12, .pfx ou .key est refusé, et d’un PEM seuls les blocs de certificat sont lus) pour préremplir le formulaire selon les règles de Dupliquer. Rien n’est enregistré. Un fichier ne porte pas de modèle ; son AC émettrice est choisie quand l’AKI du fichier est le SKI d’une AC depuis laquelle vous pouvez émettre, sinon laissée vide et signalée dans l’avis. D’un fichier de plusieurs certificats le premier est lu, et l’avis le dit. Un certificat d’AC est refusé : il préremplit Créer une AC, dans la page Autorités' },
          { label: 'Créer un modèle depuis le certificat', text: 'Dans le menu ⋯ du panneau de détail : l’éditeur de modèle prérempli depuis le certificat (O, OU, C, ST et L de son sujet, utilisation de la clé, EKU, validité, type, type de clé, politiques sans qualificateur, l’OID de type de validation du CA/Browser Forum placé en premier même porteur de la CPS de l’AC et sans anyPolicy, qcStatements, extensions acceptées), Appliquer les types de SAN autorisés activé, avec les types de SAN du certificat. Le nom commun et l’e-mail restent à chaque demande, et rien n’est enregistré avant Créer. Demande write:templates' },
          { label: 'Utilisation de la clé', text: 'Dans Avancé du formulaire d’émission : les bits d’utilisation de la clé à demander, ceux que le certificat portera déjà cochés (ceux du modèle, sinon ceux du type) ; Vérifier les nomme à nouveau. Ce que vous changez l’emporte sur le modèle, ceux que la clé ne peut pas honorer sont retirés à l’émission et nommés dans le résultat, et des bits autres que ceux du modèle sont enregistrés comme un écart. keyCertSign et cRLSign ne sont jamais proposés' },
          { label: 'Renommer', text: 'Définir un nom d’affichage indépendant du CN (par défaut le CN, ou le premier nom DNS des SAN pour les certificats sans CN)' },
          { label: 'Commentaire', text: 'Une note en texte brut à côté du nom d’affichage, 4 000 caractères au plus, retours à la ligne conservés : Ajouter un commentaire ou Modifier le commentaire dans l’Aperçu du panneau de détail, pour qui peut modifier les certificats ; un texte vide le supprime, et une modification n’est journalisée que par sa longueur. La recherche de la liste et la recherche globale le trouvent, le bouton Colonnes ajoute sa colonne et l’export de la liste le contient' },
          { label: 'Révoquer', text: 'Marquer comme révoqué avec un motif, apparaîtra dans la CRL. Ses versions précédentes encore valides sont révoquées avec lui, sauf si vous décochez la case, ce que ne permet pas une politique qui soumet la révocation à approbation. Pour Compromission de la clé, le message nomme les autres certificats encore valides sur la clé. Quand les clients ne peuvent pas encore l’apprendre, le certificat le dit, avec la cause et ce qu’il faut faire' },
          { label: 'Certificats de courte durée', text: 'Un certificat valable 7 jours ou moins (de notBefore à notAfter, la définition du CA/Browser Forum) est de courte durée. Sous une AC créée depuis la 3.7, il ne porte ni pointeur de CRL ni pointeur OCSP, et porte l’extension noRevAvail (RFC 9608), sauf les certificats de signature durable (horodatage, signature de code ou de documents, protection des e-mails) ; la liste et le panneau de détail le marquent De courte durée. Sa révocation fait qu’UCM cesse de s’y fier : aucune CRL ne la liste et aucun pointeur OCSP n’est publié, mais le répondeur OCSP répond révoqué s’il est interrogé. Le panneau de détail dit à partir de quand il passe à renouveler, le dernier tiers de sa vie, et ce qui reste se lit en heures et minutes. Gardez les horloges d’UCM et des clients synchronisées par NTP' },
          { label: 'Lever la suspension', text: 'Annuler la suspension d’un certificat révoqué avec le motif « Suspension de certificat », restaure le statut valide' },
          { label: 'Révoquer un certificat suspendu', text: 'Un certificat suspendu peut aussi être révoqué définitivement avec un autre motif, sans repasser par valide. La CRL et l’OCSP donnent alors le nouveau motif, et la date d’invalidité est le début de la suspension sauf si une est fournie' },
          { label: 'Révocation auprès de l’AC ACME', text: "Révoquer un certificat obtenu via ACME (par le client, ou par le proxy sous un compte amont détenu par UCM) le révoque aussi auprès de cette AC, qu’il soit révoqué seul, en masse, par une demande approuvée, comme certificat utilisateur, avec l’inscription ou l’utilisateur auquel il appartient, comme membre lié d’une paire, ou par sa clé auprès du serveur ACME propre à UCM. Si l’AC ne confirme pas, la révocation reste due et est renvoyée par la tâche de renouvellement ; une suspension reste dans UCM, ACME n’en ayant pas. Si aucun compte d’UCM ne peut parler pour lui, il reste local et un avertissement indique de le révoquer directement auprès de l’AC. Le motif est envoyé quand il vaut keyCompromise, affiliationChanged, superseded, cessationOfOperation ou privilegeWithdrawn" },
          { label: 'Exporter', text: 'Choisir PEM, DER, PKCS#7, PKCS#12, JKS ou la clé privée seule ; les formats qui portent la clé restent listés, grisés, quand UCM ne la détient pas ou que vous ne pouvez pas exporter de clé. La fenêtre montre ce que contiendra le fichier (chaîne, AC racine, clé) avant le téléchargement. Quand une AC de la chaîne est inconnue d’UCM, la fenêtre la nomme : importez-la depuis la page Autorités. Un serveur n’a pas besoin de la racine' },
          { label: 'Mode compatibilité PKCS#12 (v2.222)', text: 'Les dialogues d’export proposent un profil 3DES/SHA-1 pour les importeurs qui refusent l’archive AES-256 par défaut comme un mot de passe incorrect : Android 15 et antérieur, macOS 14 et antérieur, Windows Server 2016 et antérieur, Java ancien. Désactivé par défaut, il protège moins bien le fichier' },
          { label: 'Comparer', text: 'Comparaison côte à côte de deux à quatre certificats : cochez-les, puis Comparer dans la barre de sélection. La comparaison s’ouvre dans une fenêtre détachée (dans un dialogue au téléphone), une colonne par certificat : sujet, émetteur, validité, algorithme et taille de clé, noms alternatifs, utilisations de la clé, empreintes, numéro de série et toutes les autres extensions ; une ligne identique pour tous est fusionnée en une cellule marquée Identique, une ligne qui diffère est marquée d’un trait près de son libellé et, dans une liste, « + » marque l’élément que tous les certificats n’ont pas ; Ne montrer que les différences masque les lignes identiques' },
          { label: 'Détacher', text: 'Détacher dans une fenêtre, dans les options du panneau de détail, place le certificat dans une fenêtre au-dessus de la page, avec ses sections et ses actions ; ouvrez-en plusieurs pour les regarder côte à côte. Voir Navigation pour déplacer, redimensionner et fermer les fenêtres' },
          { label: 'Exporter la liste', text: 'Le bouton d’export de la barre d’outils et Exporter… de la barre de sélection ouvrent une même fenêtre : les certificats en PEM, ou leurs métadonnées (nom, description, émetteur, source, état, expiration, algorithme, numéro de série, modèle, commentaire) en CSV ou JSON, jamais une clé privée. Une fois la page entière cochée, Sélectionner les N résultats prend tous les résultats de la recherche et des filtres, 10 000 au plus' },
          { label: 'Actions groupées', text: 'Cochez des lignes : Renouveler, Révoquer ou Supprimer dans la barre de sélection agissent sur toutes par les routes d’Import et export. Renouveler et Révoquer pour write:certificates, Supprimer pour delete:certificates, détenus sur au moins une AC. Révoquer demande le motif et, pour une paire hybride, s’il faut révoquer l’autre membre. Renouveler dit ce que deviennent les versions précédentes, avec le même choix ; quand une politique soumet les révocations à approbation, seul un administrateur peut choisir autre chose que les garder. Elles portent sur les lignes cochées seulement, jamais sur la sélection de tous les résultats. Un rapport nomme ensuite chaque certificat refusé par le serveur, avec son motif (un certificat valide sous une AC qui publie doit être révoqué avant de pouvoir être supprimé), et la liste est relue' },
          { label: 'Filtres', text: 'Le bouton Filtres au bout de la barre d’outils porte le filtre de modèle (certificats modifiés par rapport à leur modèle, rappelé par une pastille amovible une fois actif) et les filtres enregistrés : la recherche, l’état et les filtres sous un nom, dans ce navigateur, appliqués de nouveau en un clic' },
          { label: "Autres extensions (v2.251)", text: "Les détails des certificats et des AC listent sous Autres extensions celles pour lesquelles UCM n’a pas de section, avec leur OID, leur nom s’il est connu, leur criticité et leur valeur brute. Le formulaire d’émission peut ajouter des extensions personnalisées à celles du template" },
          { label: "Clés compromises (v2.251)", text: "Une clé révoquée pour Compromission de la clé n’est plus jamais certifiée, ni la clé d’une AC révoquée pour Compromission de l’AC, même après la suppression de son certificat : ni par le formulaire, ni par une CSR, un renouvellement, une approbation, ACME, EST, SCEP, l’inscription Windows, une AC Microsoft ou SSH. Le remplacement exige une nouvelle clé" },
          { label: "Certificats du client ACME (v2.251)", text: "Un certificat obtenu par le client ACME est lui aussi renouvelé en place, avec son id et son refid conservés. Les copies que d’anciens renouvellements ont importées comme nouvelles lignes restent dans l’inventaire jusqu’à leur archivage ou suppression" },
        ]
      },
      {
        title: 'Accès limité à certaines AC',
        content: 'Un rôle ou un groupe peut donner à votre compte ses permissions sur les certificats sur certaines AC seulement. La page ne contient alors que ce que ces AC atteignent.',
        items: [
          { label: 'Liste', text: 'Seulement les certificats des AC que vous pouvez lire ; le filtre d’AC liste ces AC, et les décomptes et les exports ne contiennent qu’eux' },
          { label: 'Actions', text: 'Chaque certificat propose les actions que vos permissions donnent sur sa propre AC : un certificat que vous pouvez lire sans le révoquer n’affiche pas Révoquer. Émettre apparaît quand vous pouvez émettre sur au moins une AC, et le formulaire d’émission ne propose que ces AC. Importer n’apparaît qu’avec read:certificates et write:certificates sur toutes les AC' },
          { label: 'Liens', text: 'Un certificat d’une autre AC ouvert par un lien affiche L’élément n°N n’existe plus., comme un certificat supprimé' },
          { label: 'Import', text: 'Un certificat dont l’émetteur n’est pas l’une de vos AC, y compris une AC qu’UCM ne détient pas, est refusé : `The certificate was not issued by a CA in your scope`' },
          { label: 'Paires hybrides', text: 'Révoquer un membre avec son partenaire, renouveler un membre et l’export du lot hybride exigent que les deux membres soient dans vos AC' },
          { label: 'Actions en masse', text: 'Un certificat hors de vos AC échoue comme Not found, comme un certificat qui n’existe pas ; les autres sont traités' },
        ]
      },
      {
        title: 'EKU supplémentaires personnalisés (RFC 5280 §4.2.1.12)',
        content: 'Le formulaire d’émission (dans Avancé, des usages à cocher et un champ Autre OID) et la modale de signature de CSR (un sélecteur multi-valeurs « EKU supplémentaires ») ajoutent des OID Extended Key Usage en plus des EKU par défaut du type de certificat :',
        items: [
          { label: 'Catalogue', text: '26 EKU connus dans une liste déroulante (Microsoft RDP 1.3.6.1.4.1.311.54.1.2, smartcard logon, document signing, IPsec, Kerberos PKINIT, etc.)' },
          { label: 'OID libre', text: 'Tout OID pointé bien formé respectant ^[0-2](?:\\.(?:0|[1-9]\\d*)){1,15}$' },
          { label: 'Limite', text: 'Jusqu’à 16 OID au total par certificat' },
          { label: 'Fusion (jamais remplacement)', text: 'Les EKU par défaut du type (par ex. serverAuth) restent verrouillés, les extras s’ajoutent par-dessus' },
          { label: 'Refusé', text: 'anyExtendedKeyUsage (2.5.29.37.0) est explicitement interdit' },
        ]
      },
      {
        title: 'Paires de certificats hybrides (RFC 9763)',
        content: 'Un certificat classique (A) et un certificat ML-DSA (B) pour le même sujet, liés : B porte l’extension relatedCertificate qui désigne A par son empreinte. Les clients qui connaissent ML-DSA vérifient les deux ; les autres continuent d’utiliser A.',
        items: [
          { label: 'Émission', text: 'Cochez « Émettre une paire hybride » dans Avancé du formulaire d’émission et choisissez la clé classique et le niveau ML-DSA ; les deux viennent de la même AC, avec le même sujet, les mêmes noms et la même validité, et B n’affirme aucun key usage ni EKU absent de A. Proposé seulement quand les politiques de l’AC autorisent les deux, jamais en mode FIPS. Sous les profils ANSSI, BSI et EU ACM, ML-DSA-65 et ML-DSA-87 ne sont proposés que dans la paire. Une politique qui exige une approbation refuse la paire pour l’instant' },
          { label: 'Lien par requête', text: 'Une CSR portant une relatedCertRequest signée par la clé de A (Signer une CSR, ACME, EST, WSTEP) émet un B lié à A. A doit être détenu ici, valide, non révoqué et être un certificat d’entité finale ; un B plus récent désignant le même A reprend la paire' },
          { label: 'Lié', text: 'Chaque membre porte une marque de lien après son nom dans la liste et un badge Lié dans ses détails, avec un lien qui ouvre l’autre membre ; le bouton Colonnes ajoute une colonne Lié à la liste' },
          { label: 'Révocation', text: 'Révoquer un membre, seul ou en masse, révoque aussi l’autre, sauf si vous décochez « Révoquer aussi le certificat lié », par ex. pour garder A quand seule la clé ML-DSA est compromise ; sous une politique qui exige une approbation, les deux partent ensemble. Un avertissement nomme l’autre membre quand il n’a pas pu être révoqué. La révocation ACME ne révoque que le certificat présenté' },
          { label: 'Renouvellement', text: 'Renouveler l’un des membres renouvelle les deux, manuellement, en masse ou automatiquement, et le nouveau B désigne le nouveau A. Un membre renouvelé seul ne désigne que le certificat que désignait l’original ; une fois celui-ci renouvelé entre-temps, révoqué, archivé ou expiré, il quitte la paire et le renouvellement dit pourquoi. Un membre illisible fait refuser le renouvellement' },
          { label: 'Export', text: 'Le format Lot hybride télécharge un ZIP des deux certificats, et des deux clés quand vous incluez la clé et pouvez exporter les clés' },
        ]
      },
      {
        title: 'Fichiers certificats sur disque (v2.140)',
        items: [
          { label: 'Auto-matérialisés', text: 'Les fichiers .crt / .key sont écrits sous data/certs/ pour chaque chemin de création (UI, signature CSR, ACME, SCEP, import)' },
          { label: 'AC aussi', text: 'Les fichiers .crt / .key des AC sont écrits sous data/cas/ via le même mécanisme' },
          { label: 'Filet de sécurité', text: 'Un scan de régénération au démarrage reconstruit tout fichier manquant depuis la base' },
          { label: 'Non bloquant', text: 'Les erreurs d’écriture sont loguées mais n’interrompent jamais la transaction DB' },
        ]
      },
      {
        title: 'Déploiement (v2.215)',
        content: "Poussez ce certificat vers des hôtes distants en SSH/SFTP ou vers une API HTTP, réservé aux admins, les cibles se gèrent dans Enrôlement › Déploiement.",
        items: [
          { label: 'Attacher une cible', text: "Depuis le panneau de détails du certificat : choisissez une cible de déploiement et définissez des chemins de destination absolus pour le certificat, la clé privée et/ou la chaîne complète (au moins un). La chaîne complète omet l’AC racine sauf si Inclure l’AC racine est coché. Une chaîne qu’UCM ne peut pas compléter est envoyée telle quelle, et le déploiement nomme l’AC manquante" },
          { label: 'API HTTP (v2.252)', text: "Une cible HTTP n’a pas de chemins : à l’émission, au renouvellement et avec Déployer maintenant, UCM envoie une requête construite à partir du modèle de corps de la cible (certificat, chaîne, sujet, numéro de série, et la clé privée seulement si la cible l’autorise)" },
          { label: 'Même hôte', text: "Pour déployer sur l’hôte UCM lui-même, utilisez une cible SFTP sur 127.0.0.1 avec un compte SSH dédié ; le service isolé ne peut pas écrire hors de son répertoire de données" },
          { label: 'Automatique', text: "À l’émission et au renouvellement, les fichiers liés sont transférés à nouveau et la commande de rechargement de ce déploiement de certificat s’exécute ; les livraisons sont mises en file avec réessais" },
          { label: 'Fichiers', text: "Écrits de façon atomique aux chemins exacts configurés (le répertoire parent doit exister) : clé 0600, certificat/chaîne 0644" },
          { label: 'Déployer maintenant', text: "Envoi manuel depuis le panneau de détails, avec le statut de livraison et la dernière erreur affichés par cible" },
          { label: 'Renouvellement sans la clé', text: "Un renouvellement EST, SCEP ou WSTEP déplace les déploiements vers le nouveau certificat, sauf celui qui envoie la clé privée quand UCM ne détient pas la nouvelle clé : il affiche Ne suit pas le renouvellement, apparaît dans la cloche et la vue d’ensemble, et propose Rattacher au certificat renouvelé dès qu’UCM détient la clé ou que le déploiement cesse de l’envoyer. Importer la clé le déplace de lui-même" },
          { label: "Assistant", text: "Déployer sur un serveur, dans le menu ⋯ du certificat ou à côté de Attacher une cible dans sa section Déploiement, le relie à un serveur en quatre étapes : la cible (existante ou nouvelle), l’accès (la clé publique d’UCM et la commande qui l’autorise, puis un test de connexion), les fichiers, puis le premier envoi et ce que fera le renouvellement automatique. Quand ce réglage global est désactivé et renouvellerait ce certificat, une case l’active pour tous les certificats dont UCM détient la clé" },
        ]
      },

    ],
    tips: [
      'Ajoutez une étoile ⭐ aux certificats importants pour les ajouter à vos favoris',
      'Les onglets au-dessus de la liste filtrent par état et comptent chacun ; l’onglet fait partie de l’adresse, un rechargement ou un lien partagé le conserve. La recherche, le tri, la page et les filtres par AC, étiquette d’AC, source, modèle et type de validation en font partie aussi ; une adresse sans eux montre toute la liste, le navigateur ne gardant aucun filtre de côté. Les certificats ouverts dans le panneau de détail font aussi partie de l’adresse (item pour celui affiché, open pour ceux que vous gardez ouverts) : un rechargement les rouvre tous',
      'Un clic n’importe où sur une ligne ouvre son certificat dans le panneau de détail, sauf sur sa case ou ses boutons et à la fin d’une sélection de texte ; au clavier, le nom et le chevron le font. Une ligne garde une seule action, Exporter. L’en-tête du panneau de détail porte Exporter et Renouveler ; son ⋯ ouvre la fenêtre Actions du certificat : copier le nom commun, voir son activité dans le journal d’audit, révoquer, puis dupliquer, créer un modèle depuis le certificat, lint, ajout de la clé, renommer, favoris, ajout de l’AC émettrice au magasin de confiance, et supprimer. Cochez des lignes pour comparer deux certificats ou les exporter ; tant que des lignes sont cochées, les noms et les actions de ligne attendent. Inspecter l’autorité, dans la chaîne, l’ouvre dans la page des Autorités. Échap ferme le panneau de détail depuis n’importe où dans la page',
      'La colonne Expiration donne des heures et minutes sous deux jours, des jours sous 60, puis des mois, puis des années et des mois (5 h 12 min, 45 j, 16 mois, 1 a 4 mois, 9 a, Échu), la fin avec son heure pour un certificat de courte durée ; survolez-la pour la date et l’heure exactes. La liste montre 25 certificats par page par défaut (12, 50 ou 100 au choix, retenu), avec un champ de numéro de page pour aller à n’importe quelle page. Colonnes ouvre une fenêtre pour choisir les colonnes ; le nom et l’état restent toujours affichés, et une colonne vide sur toute la page s’efface, toujours cochée. Chaque colonne s’affiche en entier tant que la place le permet ; faute de place, le nom et les textes longs cèdent ensemble, puis la liste replie ses colonnes les moins utiles, la description puis les qualificatifs, et son pied dit combien ; une colonne repliée reste cochée dans Colonnes. Un en-tête qui trie est un bouton sur toute sa cellule, marqué de deux petits triangles, la colonne triée se lit en gras avec une flèche, l’ordre reste dans l’adresse et, au téléphone, un sélecteur Trier par et un bouton qui montre le sens tiennent lieu d’en-têtes. Le bouton de densité fait passer les lignes de 36 à 44 px, sur toutes les listes de l’interface. Sous 800 px de large, chaque certificat est une fiche avec son état et sa date d’expiration, et le panneau de détail prend tout l’écran ; la page défile jusqu’à ses pages. Dans un panneau de détail étroit, l’aperçu garde deux colonnes, la chaîne de confiance sous la validité ; Plus de détails le suit et, dans le panneau de détail ancré à droite ou une fenêtre détachée, reste visible au pied du panneau',
      'Le renouvellement conserve le même enregistrement (id, refid, date de création). Renouveler depuis la page génère une nouvelle clé ; le renouvellement automatique conserve la clé. Un certificat dont UCM ne détient pas la clé (enrôlement SCEP, EST, WSTEP ou ACME, import sans la clé) est refusé (409) : renouvelez-le par son protocole ou signez une nouvelle demande',
      'Besoin d’un EKU non-standard (Microsoft RDP, smartcard logon, document signing) ? Ajoutez-le via « EKU supplémentaires » plutôt que d’éditer les modèles',
      'Quand une politique ou l’expiration de l’AC émettrice raccourcit la validité demandée, le résultat l’indique : "Issued for N day(s) instead of the M requested", avec la raison',
      'Une signature RSA-PSS s’affiche avec son hachage et la longueur du sel, p. ex. RSASSA-PSS SHA-256 (salt 32)',
      'Dans une vue liée (ouverte depuis la vue d’ensemble), les filtres du lien s’affichent en puces sous la barre d’outils ; retirer une puce retire ce filtre, Effacer tous les filtres quitte la vue liée, et vos filtres enregistrés restent intacts. Quand rien ne correspond, Réinitialiser les filtres efface la recherche et les filtres ; le lien des clés faibles de la carte de conformité s’affiche en une seule puce, Conformité : Clé faible, RSA < 3072',
      'Échap ferme d’abord un menu ouvert de la barre d’outils (un filtre, les filtres prédéfinis, l’export), puis le panneau de détail ; le focus revient à la ligne qui l’a ouvert',
      'La recherche trouve aussi un nom alternatif : DNS, IP, e-mail, URI ou UPN',
    ],
    warnings: [
      'La révocation est généralement permanente : sauf pour « Suspension de certificat » qui peut être levée (unhold) ou rendue permanente avec un autre motif',
      'Un certificat valide non révoqué ne peut pas être supprimé seul : Supprimer explique pourquoi et propose « Révoquer, puis supprimer », pour que la révocation atteigne la CRL/OCSP ; les révocations survivent à la suppression',
      'Sous une AC détenue sans sa clé (une AC publique importée), ou sans AC, UCM ne publie aucune révocation : Supprimer retire un certificat valide sans le révoquer, et un administrateur lève une révocation faite là par Lever la révocation, après une confirmation consignée au journal d’audit. La révocation d’une AC dont UCM détient la clé ne se lève jamais, sauf une suspension par Lever la suspension',
      'UCM signe uniquement en SHA-256, SHA-384 ou SHA-512 : SHA-224 et les noms de hachage inconnus sont refusés au lieu d’être remplacés par SHA-256',
      'Renouveler ne répond pas à une clé exposée : émettez un autre certificat avec une nouvelle clé, déployez-le, puis révoquez celui-ci avec le motif Compromission de la clé',
    ],
  },
  helpGuides: {
    title: 'Certificats',
    content: `
## Vue d’ensemble

Gestion centralisée de tous les certificats X.509. Émettez de nouveaux certificats, importez des certificats existants, suivez les dates d’expiration, gérez les renouvellements et révocations.

## Statut des certificats

- **Valide** : Dans la période de validité et non révoqué
- **À renouveler** : Expirera dans les 30 jours
- **Expiré** : Après la date « Not After »
- **Révoqué** : Explicitement révoqué, publié dans la CRL
- **Chaîne révoquée** : Non révoqué lui-même, mais son AC émettrice ou une AC au-dessus est révoquée, ou la chaîne d’AC boucle : la chaîne n’est plus valide (RFC 5280). La liste et le panneau de détail le marquent **AC révoquée** à côté de son état, avec l’AC et sa date de révocation dans l’infobulle ; l’onglet **Chaîne** avertit en tête et marque cette AC avec sa date et son motif. Compté à part, hors des Valides et des À renouveler ; un certificat expiré ou révoqué garde cet état
- **Orphelin** : L’AC émettrice n’existe plus dans UCM
- **Archivé** : Version précédente d’un certificat renouvelé, ou certificat qu’un appareil a renouvelé par son protocole (SCEP, EST, WSTEP, ACME, répondeur OCSP), conservé pour l’historique

## Émettre un certificat

1. Cliquez sur **Émettre un certificat**
2. Sélectionnez la **AC de signature** (doit posséder une clé privée)
3. Remplissez le sujet (CN obligatoire, autres champs optionnels)
4. Ajoutez des noms alternatifs du sujet (SAN) : noms DNS, IP, e-mails. Un nom DNS suit la RFC 5280 : étiquettes séparées par des points, un joker seulement comme première étiquette, ni espace ni point final ; un nom internationalisé est émis sous sa forme A-label. Un CN serveur ou combiné contenant un tiret bas (\`my_host.example.com\`) est refusé quand il serait le nom DNS du certificat, c’est-à-dire sans SAN fourni et avec un modèle qui autorise les noms DNS. Une adresse e-mail du sujet va aussi dans le SAN, quel que soit le type
5. Choisissez le type et la taille de la clé
6. Définissez la période de validité
7. Appliquez optionnellement un **modèle** pour préremplir les paramètres
8. Cliquez sur **Émettre un certificat**

### Utiliser les modèles
Les modèles préremplissent l’utilisation de la clé, l’utilisation étendue de la clé, les valeurs par défaut du sujet et la validité. Sélectionnez un modèle avant de remplir le formulaire pour gagner du temps.

## Importer des certificats

Formats pris en charge :
- **PEM** : Certificats simples ou groupés
- **DER** : Format binaire
- **PKCS#12 (P12/PFX)** : Certificat + clé + chaîne (mot de passe requis)
- **PKCS#7 (P7B)** : Chaîne de certificats sans clés

## Renouveler un certificat

Depuis la v2.214, le renouvellement met à jour le certificat **en place** :
- Même enregistrement : **id, refid et date de création ne changent jamais** : les intégrations conservent leurs références
- Mêmes sujet et SAN ; nouveaux numéro de série et période de validité
- Renouveler depuis la page génère **une nouvelle clé** ; le renouvellement automatique conserve la clé
- Un certificat dont UCM ne détient pas la clé (enrôlement SCEP, EST, WSTEP ou ACME, import sans la clé) est refusé (409) : renouvelez-le par son protocole d’enrôlement ou signez une nouvelle demande
- Le certificat remplacé n’est pas révoqué par le renouvellement : il est conservé, avec sa clé, comme **version précédente**. La fenêtre dit ce qu’il devient : le révoquer une fois le nouveau déployé (par défaut quand un déploiement peut le prouver), après un nombre de jours, maintenant, ou le garder jusqu’à son terme
- Un certificat importé par-dessus un certificat enregistré de mêmes sujet et émetteur laisse aussi le remplacé, avec sa clé, parmi les versions précédentes, jusqu’à son terme. Un certificat plus ancien est refusé
- Quand une politique soumet les révocations à approbation, seul un administrateur peut choisir autre chose que **La garder jusqu’à son terme** : renouvelez, puis demandez la révocation de la version précédente
- **Une fois le nouveau déployé** veut dire une heure après que chaque déploiement l’a envoyé et que sa commande de rechargement a réussi. Une cible HTTP, ou un déploiement sans commande de rechargement, ne prouve rien : la version précédente reste valide jusqu’à son terme. Un déploiement suspendu retient la révocation jusqu’à ce qu’il soit activé et livré, ou retiré
- \`renewed_at\` / \`renewed_times\` tracent l’historique des renouvellements
- Un certificat révoqué ne peut pas être renouvelé (409) : émettez-en un nouveau à la place
- **Renouveler** demande la validité du nouveau certificat sous forme d’une quantité et d’une unité (secondes, minutes, heures, jours ou années, 60 secondes au moins), préremplie avec la durée actuelle ; les politiques d’émission et l’expiration de l’AC la plafonnent toujours
- **Renouvellement par EST, SCEP ou WSTEP** enregistre un nouveau certificat : ses déploiements et la liaison HTTPS se déplacent vers lui. Un déploiement qui envoie la clé privée, ainsi que la liaison HTTPS, restent sur le certificat précédent quand UCM ne détient pas la nouvelle clé : le déploiement affiche **Ne suit pas le renouvellement**, la cloche et la vue d’ensemble le listent, et l’événement \`certificate.binding_left_behind\` est envoyé. **Rattacher au certificat renouvelé** dès qu’UCM détient sa clé ou que le déploiement cesse d’envoyer la clé ; importer la clé du certificat renouvelé les déplace de lui-même

**Suppression** : un certificat valide non révoqué ne peut pas être supprimé seul : **Supprimer** explique pourquoi et propose **Révoquer, puis supprimer**, pour que les parties utilisatrices voient le changement. Les révocations sont persistées indépendamment de l’enregistrement du certificat et survivent à la suppression. Sous une AC détenue sans sa clé (une AC publique importée), ou pour un certificat lié à aucune AC, UCM ne signe ni CRL ni réponse OCSP : **Supprimer** retire un certificat valide sans le révoquer, et le dit. Un certificat obtenu d’une AC Microsoft ou par ACME doit toujours être révoqué d’abord : UCM en informe son AC, qui publie la révocation.

## Révoquer un certificat

1. Sélectionnez le certificat → **Révoquer**
2. Choisissez un motif de révocation (Compromission de clé, Compromission d’AC, Changement d’affiliation, Remplacement, Cessation d’activité, Suspension de certificat, etc.)
3. Lisez ce que la révocation changera pour ce certificat (dans la CRL, par OCSP ou dans UCM seulement, définitif ou non), puis confirmez

UCM signe aussitôt de nouveau la CRL de l’AC émettrice. Quand les clients ne peuvent pas encore apprendre la révocation (l’AC est hors ligne, ou sa CRL n’a pas pu être signée), le message, le certificat et **À traiter** le disent, avec la cause et ce qu’il faut faire.

Les versions précédentes du certificat encore valides sont révoquées avec lui, sauf si vous décochez la case, ce que ne permet pas une politique qui soumet la révocation à approbation. Avec le motif Compromission de la clé, UCM ne certifie plus jamais la clé : le remplacement exige une nouvelle clé. Le message nomme alors les autres certificats encore valides sur cette clé : révoquez-les aussi. Compromission de l’AC parle de la clé de l’AC qui a émis le certificat.

Un certificat obtenu via ACME (par le client ACME, ou par le proxy sous un compte amont détenu par UCM) est aussi révoqué auprès de cette AC, qu’il soit révoqué seul, en masse, par une demande approuvée, comme certificat utilisateur, avec l’inscription ou l’utilisateur auquel il appartient, comme membre lié d’une paire, ou par sa clé auprès du serveur ACME propre à UCM. Si l’AC ne confirme pas, la révocation reste due et est renvoyée par la tâche de renouvellement jusqu’à ce que l’AC confirme ou que le certificat expire ; une suspension reste dans UCM, ACME n’en ayant pas. Si aucun compte d’UCM ne peut parler pour lui, la révocation reste locale et un avertissement indique de la révoquer directement auprès de l’AC. Le motif est envoyé quand il vaut keyCompromise, affiliationChanged, superseded, cessationOfOperation ou privilegeWithdrawn.

> ⚠ La révocation est généralement permanente : sauf pour la **Suspension de certificat** qui peut être levée.

### Lever la suspension

Si un certificat a été révoqué avec le motif **Suspension de certificat**, il peut être restauré au statut valide :

1. Ouvrez le certificat révoqué dans le panneau de détail
2. Le bouton **Lever la suspension** apparaît dans la barre d’actions (uniquement pour les révocations de type Suspension de certificat)
3. Cliquez sur **Lever la suspension** pour restaurer le certificat
4. Le certificat retrouve le statut valide, la CRL est régénérée et le cache OCSP est mis à jour

> 💡 La suspension de certificat est utile pour les suspensions temporaires (par exemple, appareil perdu, enquête en cours).

### Lever une révocation locale

Une révocation faite sous une AC détenue sans sa clé n’a jamais été publiée. Un administrateur (\`admin:system\`) la lève depuis les actions du certificat par **Lever la révocation**, après une confirmation : chaque copie enregistrée du certificat redevient valide et son enregistrement de révocation est supprimé, si bien qu’un nouvel import et la réparation horaire le laissent valide. Le journal d’audit consigne \`certificate_local_revocation_lifted\`. Une révocation enregistrée par une version antérieure a pu être publiée si l’AC détenait alors sa clé dans UCM : la confirmation le dit. Une clé révoquée comme compromise reste refusée par UCM après la levée. Une AC dont UCM détient la clé (logicielle, HSM ou fournisseur de clés), une AC hors ligne ou une AC dotée d’un répondeur OCSP délégué publie ses révocations, une AC qui obtient sa clé publie celles enregistrées avant, et une CRL qu’UCM a signée pour l’AC après une révocation peut la lister : elles ne se lèvent jamais, sauf une **Suspension de certificat** par **Lever la suspension** (RFC 5280 §5.3.1). Une CRL externe servie par UCM ne publie que ce qu’elle liste : une révocation qu’elle ne liste pas reste locale, et un certificat valide qu’elle ne liste pas se supprime sans révocation. Ne se lève pas non plus une révocation qu’UCM transmet à une AC Microsoft ou à une AC ACME, ni une révocation dont UCM ne garde aucun enregistrement.

### Révoquer définitivement un certificat suspendu

Un certificat suspendu peut être révoqué avec un autre motif (par exemple Compromission de clé une fois l’enquête confirmée) depuis le même bouton **Révoquer**, sans être rendu valide entre-temps. La CRL et l’OCSP donnent le nouveau motif ; sauf si une date d’invalidité est fournie, le début de la suspension est enregistré comme la date à laquelle le certificat est devenu invalide.

## Exporter des certificats

Formats d’exportation :
- **PEM** : Certificat seul
- **PEM + Chaîne** : Certificat avec ses AC émettrices (**Inclure la chaîne AC**) ; l’AC racine n’est ajoutée que si **Inclure l’AC racine** est coché
- **DER** : Format binaire
- **PKCS#12** : Certificat + clé + chaîne, protégé par mot de passe
> ⚠ L’export de la **clé privée** (PKCS#12/PFX, JKS ou fichier de clé) exige la permission **read:private_keys**, réservée aux admins. Les rôles qui ne la détiennent pas, y compris le rôle Opérateur intégré, doivent récupérer les clés archivées par le flux **Récupération de clés**, soumis à approbation.

## Déployer sur un serveur
**Déployer sur un serveur**, dans le menu ⋯ du détail d’un certificat ou à côté de **Attacher une cible** dans sa section **Déploiement** (administrateurs), relie le certificat à une cible SSH ou HTTP en quatre étapes :
1. **Cible** : une cible existante, ou une nouvelle
2. **Accès** : pour SSH, la clé publique d’UCM et la commande qui l’autorise sur le serveur, puis un test de connexion ; pour HTTP, un test de l’API
3. **Fichiers** : où le serveur reçoit les fichiers ; **Mettre le déploiement en file** l’enregistre et met en file le premier envoi
4. **Envoi et renouvellement** : le premier envoi, et ce que fera le renouvellement automatique pour ce certificat ; quand ce réglage global est désactivé et renouvellerait le certificat, une case l’active pour tout certificat dont UCM détient la clé

**Déployer un certificat**, dans Enrôlement › Déploiement, ouvre le même assistant, qui demande le certificat à sa troisième étape.

## Paires de certificats hybrides (RFC 9763)

Une paire hybride lie un certificat classique (**A**, RSA ou EC) et un certificat post-quantique (**B**, ML-DSA) pour le même sujet. B porte l’extension non critique **relatedCertificate**, qui désigne A par son empreinte, afin qu’une partie utilisatrice puisse exiger les deux.

- **Émission** : cochez **Émettre une paire hybride** dans Avancé du formulaire d’émission (ou envoyez \`hybrid\` dans \`POST /api/v2/certificates\`) pour émettre les deux depuis la même AC, avec le même sujet, les mêmes noms et la même validité. B copie les extensions de A avec son propre identifiant de clé et son propre key usage, et n’affirme aucun key usage ni EKU absent de A. Sous les profils de conformité ANSSI, BSI et EU ACM, ML-DSA-65 et ML-DSA-87 ne sont acceptés que comme B : jamais seuls, et ML-DSA-44 pas du tout
- **Lien par requête** : une CSR portant une **relatedCertRequest** signée par la clé de A émet un B lié à A, via Signer une CSR, ACME, EST ou WSTEP. A doit être détenu par UCM, valide, non révoqué, être un certificat d’entité finale émis par une AC de cette instance dont la chaîne est valide à cet instant, et la requête ne doit pas avoir plus de 7 jours. Un certificat plus récent qui désigne le même A reprend la paire, et le précédent la quitte. Un certificat fourni en ligne à l’emplacement indiqué par la requête doit être A ; les autres emplacements ne sont pas récupérés
- **Révoquer** l’un des membres, seul ou en masse, révoque l’autre, sauf si **Révoquer aussi le certificat lié** est décoché. Sous une politique qui exige une approbation, la paire part ensemble, et sous deux politiques d’approbation différentes sur les deux membres, une seule demande attend la plus exigeante. Si l’autre membre ne peut pas être révoqué, la réponse l’indique (\`related_not_revoked\`) et il faut le révoquer séparément. ACME revokeCert ne révoque que le certificat présenté (RFC 8555)
- **Renouveler** l’un des membres, à la main, en masse ou automatiquement, renouvelle les deux, et le nouveau B désigne le nouveau A : UCM détient les deux clés et renouvelle la paire d’un seul tenant. Un membre renouvelé seul ne désigne que le certificat que désignait l’original : une fois celui-ci renouvelé entre-temps, révoqué, archivé ou expiré, le membre renouvelé ne porte plus l’extension relatedCertificate et quitte la paire, et le renouvellement dit pourquoi (un avertissement après un renouvellement depuis cette page, le journal d’audit dans tous les cas). L’autre membre quitte aussi la paire quand l’un est supprimé. Le renouvellement est refusé, sans rien changer, quand l’autre membre ou l’extension relatedCertificate ne se lit pas
- **Exporter** : le format **hybrid-bundle** est un ZIP des deux certificats, et des deux clés privées quand la clé est incluse ; il est refusé quand aucun des deux certificats ne désigne plus l’autre

> ⚠ Une politique qui exige une approbation refuse pour l’instant d’émettre une paire hybride : émettez-la sous une politique sans approbation.

## Accès limité à certaines AC

Un rôle ou un groupe peut donner à votre compte ses permissions sur les certificats sur certaines AC seulement. La page ne contient alors que ce que ces AC atteignent :
- La liste, ses décomptes, le filtre d’AC et les exports ne contiennent que les certificats des AC que vous pouvez lire
- Chaque certificat propose les actions que vos permissions donnent sur sa propre AC. **Émettre** apparaît quand vous pouvez émettre sur au moins une AC, et le formulaire d’émission ne propose que ces AC. **Importer** n’apparaît qu’avec read:certificates et write:certificates sur toutes les AC
- Un certificat d’une autre AC ouvert par un lien affiche *L’élément n°N n’existe plus.*, comme un certificat supprimé
- Importer un certificat dont l’émetteur n’est pas l’une de vos AC, y compris une AC qu’UCM ne détient pas, est refusé : \`The certificate was not issued by a CA in your scope\`
- Révoquer un membre d’une paire hybride avec son partenaire, renouveler un membre et l’export du lot hybride exigent que les deux membres soient dans vos AC
- Dans une action en masse, un certificat hors de vos AC échoue comme *Not found*, comme un certificat qui n’existe pas ; les autres sont traités

## Favoris

Ajoutez une étoile ⭐ aux certificats importants pour les marquer. Les favoris sont listés dans la palette de commandes (Ctrl+K).

## Comparer des certificats

Cochez deux à quatre certificats dans la liste et cliquez sur **Comparer** dans la barre de sélection pour les voir côte à côte dans une fenêtre détachée (un dialogue au téléphone) : sujet, émetteur, validité, algorithme et taille de clé, noms alternatifs, utilisations de la clé, empreintes, numéro de série et les autres extensions, une colonne par certificat. Une ligne identique pour tous est fusionnée en une seule cellule marquée *Identique* ; une ligne qui diffère est marquée d’un trait près de son libellé, et dans une liste (noms, usages, extensions) « + » marque l’élément que tous les certificats n’ont pas. **Ne montrer que les différences** masque les lignes identiques.

**Détacher dans une fenêtre**, dans les options du panneau de détail, ouvre le certificat dans une fenêtre au-dessus de la page, avec les mêmes sections et actions. Plusieurs fenêtres restent ouvertes à la fois, même sur d’autres pages : faites-en glisser une par sa barre de titre, redimensionnez-la par un bord ou un coin, ou utilisez le bouton de déplacement au début de sa barre de titre avec les flèches (Maj et les flèches pour la taille). Son bouton Agrandir, ou un double-clic sur la barre de titre, l’étend sur la page, à côté du menu, puis lui rend sa place et sa taille la fois suivante ; la fenêtre de comparaison a le même bouton. Le pied du menu latéral liste les fenêtres ouvertes pour en ramener une devant ; la croix ou Échap la ferme.

## Actions groupées

Cochez des certificats dans la liste et utilisez **Renouveler**, **Révoquer** ou **Supprimer** dans la barre de sélection pour agir sur tous à la fois, par les mêmes routes qu’Import et export. Chaque bouton s’affiche pour qui détient son droit sur au moins une AC : write:certificates pour Renouveler et Révoquer, delete:certificates pour Supprimer. **Révoquer** demande le motif et, quand la sélection contient un membre d’une paire hybride, s’il faut révoquer aussi l’autre membre. Ces actions portent sur les lignes cochées seulement : une fois tous les résultats sélectionnés, elles sont désactivées et seul l’export prend tous les résultats.

Une confirmation nomme les certificats sélectionnés. Quand le serveur en refuse, un rapport liste chacun avec son motif, par exemple un certificat valide sous une AC qui publie ses révocations, à révoquer avant de le supprimer. La liste est ensuite relue et la sélection vidée.

## Filtrage et recherche

- **Onglets d’état** : Tous, À renouveler, Valides, Expirés, Révoqués et Archivés, plus Orphelins et Chaîne révoquée quand il y en a ; chacun affiche son compteur, sauf Archivés. L’onglet fait partie de l’adresse : un rechargement ou un lien partagé le conserve
- **Filtre par AC** : Afficher les certificats d’une AC spécifique
- **Filtre par étiquette d’AC** : Afficher les certificats dont l’AC émettrice porte une étiquette, la sienne ou celle d’une AC parente, ou aucune (**Sans étiquette**, certificats sans AC connue compris) ; proposé dès qu’une AC en porte une
- **Filtre par source** : Filtrer selon la manière dont le certificat est entré dans UCM (émis, importé, ACME, SCEP, etc.)
- **Filtre par type de validation** : DV, OV, IV, EV ou aucun, le type CA/Browser Forum lu dans l’OID de politique du certificat lui-même. La liste marque ce type après le nom, en texte (son infobulle donne le nom complet et l’OID), et l’en-tête du panneau de détail à côté de l’état ; le filtre fait partie de l’adresse
- **Filtre par modèle** (dans la fenêtre **Filtres** au bout de la barre d’outils, rappelé par une pastille une fois actif) : Trouver les certificats **modifiés depuis le modèle** : émis depuis un modèle mais avec le type de clé ou la validité explicitement remplacés au moment de la demande. Les champs divergents sont listés sur le détail du certificat ; l’enregistrement est figé à l’émission
- **Recherche textuelle** : Recherche par sujet, émetteur, nom d’affichage, commentaire, numéro de série ou nom alternatif (DNS, IP, e-mail, URI, UPN)
- **Tri** : Par nom, date d’expiration, date de création, statut
- **Colonnes** : nom commun, description, état, émetteur, source, expiration et algorithme de clé par défaut ; le bouton **Colonnes** ajoute la note de conformité, le lien hybride, la date de création et le commentaire
- **Actions d’une ligne** : Exporter sur la ligne ; les autres dans le panneau de détail qu’ouvre un clic sur la ligne : Exporter et Renouveler dans son en-tête, Renommer, Révoquer, Supprimer et le reste dans son menu ⋯
- **Panneau de détail** : s’ouvre à côté de la liste, ou par-dessus quand la liste y perdrait ses colonnes principales ; une autre ligne prend sa place. Sa place et sa taille suivent votre compte sur toutes les pages. Un certificat ouvert depuis une autre page (la recherche, une approbation, une autorité) vient ici, dans ce panneau de détail. Tirez son bord ou utilisez les flèches du clavier dessus pour le redimensionner, ou agrandissez-le sur la page. Son menu ⋯ le place sous la liste, le détache, ou garde le certificat ouvert : ceux que vous gardez sont en onglets, et ceux qui ne tiennent pas passent dans un menu +N. Ses onglets sont Aperçu, Chaîne, Extensions, Historique et PEM ; l’Historique donne les dates de la fiche et, avec read:audit, les 100 dernières entrées du journal d’audit de ce certificat
## Linting de conformité

Le bouton **Linter** (détail d’un certificat) vérifie la conformité aux standards X.509. Informatif uniquement.

- **RFC 5280** : profil X.509 IETF, toujours pertinent
- **CA/Browser Forum** : Baseline Requirements pour certificats TLS publics (bruit attendu sur PKI interne)
- Sévérités : fatal / error / warning / notice / info
- Moteur : pkilint (+ zlint si présent) : dépendance serveur optionnelle, dégradation gracieuse si absente

`
  }
}
