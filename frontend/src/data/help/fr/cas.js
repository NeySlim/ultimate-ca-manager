export default {
  helpContent: {
    title: 'Autorités de certification',
    subtitle: 'Gérer votre hiérarchie PKI',
    overview: 'Créez et gérez les autorités de certification racines et intermédiaires. Construisez une chaîne de confiance complète pour votre organisation. Les AC avec des clés privées peuvent signer des certificats directement.',
    sections: [
      {
        title: 'Vues',
        items: [
          { label: 'Onglets', text: 'Toutes, Racines, Intermédiaires et Expirées, chacun avec son compteur, puis Hors ligne, Révoquées et En attente du certificat quand il y en a. L’onglet fait partie de l’adresse' },
          { label: 'Vue arbre', text: 'La hiérarchie de confiance, ouverte par défaut à côté du panneau de l’autorité sélectionnée : chaque racine avec ses sous-autorités à sa droite, repliée au-delà du premier niveau. Un nœud montre son état, ses certificats et ses sous-autorités ; un pointillé relie une AC à celle qui l’a signée en croisé. Les racines sans sous-autorité tiennent sur une ligne, et celles qui n’ont pas non plus de certificat se replient dans un seul groupe dès qu’elles sont nombreuses' },
          { label: 'Clavier', text: 'Dans l’arbre, les flèches déplacent, droite et gauche déplient et replient, Entrée ou un clic sélectionne l’AC et la montre dans le panneau latéral ; l’AC sélectionnée fait partie de l’adresse' },
          { label: 'Recherche', text: 'Filtre l’arbre et la liste sur le nom, le nom commun et le sujet ; l’arbre garde la branche qui mène à chaque résultat' },
          { label: 'Panneau latéral', text: 'À côté de l’arbre (dessous sur un téléphone) : identité, clé, émission et révocation de l’AC sélectionnée, son émetteur, ses sous-autorités et ses certificats croisés en liens, sa CRL (numéro, publication, prochaine mise à jour, alerte un jour avant) et l’état de son répondeur OCSP. Sous le nom, une barre qui reste visible quand le panneau défile porte l’action principale (Émettre, Restaurer l’AC quand elle est hors ligne, Importer le certificat tant qu’elle attend le sien) et Certificats, la liste de ce qu’elle a émis ; Autres actions (⋯) réunit le reste : Télécharger la chaîne, export, CSR, duplication, révocation, mise hors ligne, épinglages de modèles, suppression. Les autres détails (contraintes, extensions, empreintes, PEM, métadonnées) sont repliés dessous. Une AC ouverte depuis une autre page (chaîne d’un certificat, palette de commandes, approbation) s’ouvre ici' },
          { label: 'Vue liste', text: 'Tableau plat triable à côté du panneau latéral, 25 autorités par page (10, 50 ou 100 au choix) : une action par ligne (télécharger le certificat) et un chevron qui montre l’AC dans le panneau ; sur un téléphone, chaque AC est une carte qui s’ouvre d’un appui n’importe où' },
          { label: 'Sélection dans la liste', text: 'Dans la vue liste (l’arbre n’en a pas), cochez des autorités pour les Exporter en PEM ou les Supprimer ensemble, comme dans Import et export. Supprimer demande delete:cas sur toutes les AC. Les AC filles cochées partent avant leurs parentes : une racine s’en va avec les intermédiaires cochées avec elle ; un rapport nomme chaque AC refusée par le serveur, avec son motif. Une recherche ou un onglet retire de la sélection les AC qu’il masque' },
        ]
      },
      {
        title: 'Actions',
        items: [
          { label: 'Créer une AC', text: 'Un seul bouton ; la boîte de dialogue propose une racine auto-signée, une intermédiaire signée par une AC parente, ou une AC signée par une AC externe (CSR)' },
          { label: 'Dupliquer', text: 'Dans Autres actions (⋯) du panneau latéral, proposé à qui peut créer une AC (write:cas) : ouvre Créer une AC prérempli depuis l’AC (type, AC parente tant qu’elle peut signer, sujet sans son nom commun, type et taille de clé, fournisseur HSM tant qu’il est connecté, validité, longueur de chemin, contraintes de noms, nom de l’AC dans les URL, condensat, schéma RSA, profil de conformité, utilisation de la clé, serverAuth, ainsi que les contraintes de politique, inhibitAnyPolicy et les adresses SIA). Le nom commun est laissé vide : la RFC 5280 permet deux AC du même nom, mais beaucoup de clients construisent alors une mauvaise chaîne. Une nouvelle clé est toujours générée ; le numéro de série, les identifiants de clé, la signature et les dates ne sont jamais copiés. Le CDP, l’OCSP, l’AIA, la DPC et les autres réglages des détails de l’AC se règlent à nouveau sur la nouvelle AC, et une notice au-dessus du formulaire liste ce qui n’a pas été repris. Une AC révoquée, expirée ou sans clé peut aussi être dupliquée' },
          { label: 'Préremplir depuis un fichier', text: 'En haut de Créer une AC : choisissez ou collez un certificat d’AC (PEM ou DER ; un fichier .p12, .pfx ou .key est refusé, et d’un PEM seuls les blocs de certificat sont lus) pour préremplir le formulaire selon les règles de Dupliquer, le nom commun laissé vide. Rien n’est enregistré. Un fichier ne porte ni profil de conformité ni clé HSM ; l’AC parente est choisie quand l’AKI du fichier est le SKI d’une AC que vous pouvez lire et qui peut encore signer (elle détient sa clé et n’est ni expirée, ni révoquée, ni sous une AC révoquée, ni hors ligne, ni en attente de son certificat), sinon laissée vide et signalée dans l’avis. D’un fichier de plusieurs certificats le premier est lu, et l’avis le dit. Un certificat qui n’est pas celui d’une AC est refusé : il préremplit Émettre un certificat' },
          { label: 'Importer une AC', text: 'Importer un certificat d’AC existant (avec ou sans clé privée)' },
          { label: 'Exporter', text: 'PEM, DER ou PKCS#12 (P12/PFX) avec protection par mot de passe' },
          { label: 'Révoquer', text: 'Révoquer une AC intermédiaire auprès de son AC parente : publiée dans la CRL et l’OCSP du parent, et l’AC ne peut plus signer (définitif)' },
          { label: 'Réparation de chaîne', text: 'Corriger automatiquement les relations parent-enfant rompues. Son bandeau s’affiche de lui-même quand une AC est orpheline, qu’un enregistrement attend sa réparation ou qu’une réparation est en cours ; sinon Rapprochement, dans le menu ⋯ de l’en-tête, l’ouvre' },
          { label: 'Importer la clé privée', text: 'Rattacher la clé privée d’une AC qui ne détient que son certificat, pour qu’elle puisse signer' },
          { label: 'Utiliser une clé du HSM', text: 'Pour une AC importée sans sa clé, restée dans un HSM : choisir le fournisseur, puis l’une de ses clés dont la clé publique est celle du certificat. Avant que l’AC ne l’utilise, UCM vérifie que le certificat valide une signature produite par la clé choisie ; une clé déjà tenue par une autre AC est affichée mais ne peut pas être choisie' },
          { label: 'Clé et validité', text: 'RSA-3072 par défaut, locale ou HSM. Validité de 1, 2, 3, 5, 10, 15 ou 20 ans, Personnalisée (jours), ou Sans expiration pour une racine ou une intermédiaire sous une AC sans expiration, hors mode CA/Browser Forum (notAfter 9999-12-31, RFC 5280). Une AC RSA-2048 qui dépasserait 2030 est signalée : l’ANSSI accepte RSA-2048 jusqu’à fin 2030, l’ETSI TS 119 312 jusqu’à fin 2026' },
          { label: 'Post-quantique (ML-DSA)', text: "ML-DSA-44, ML-DSA-65 ou ML-DSA-87 (FIPS 204, niveaux NIST 2, 3 et 5), générées en logiciel ou sur un fournisseur HSM qui prend en charge ML-DSA ; en mode FIPS, seule une clé logicielle, proposée quand le module FIPS approuve ML-DSA (l’image Docker -fips le fait). Une clé ML-DSA signe sans digest séparé : l’AC, ses CRL et ses réponses OCSP n’ont donc aucun digest à choisir. Une AC ML-DSA peut signer des certificats RSA ou EC, et une AC RSA ou EC peut signer une intermédiaire ML-DSA" },
          { label: 'EdDSA (Ed25519, Ed448)', text: "Clés Ed25519 ou Ed448 pour une AC racine, intermédiaire ou externe, en logiciel uniquement (aucun fournisseur HSM ne signe en EdDSA) et masquées en mode FIPS sauf si le module FIPS approuve EdDSA (l’image Docker -fips le fait). Comme ML-DSA, une clé EdDSA signe sans digest, et la hiérarchie peut mélanger RSA, EC ou ML-DSA. Les navigateurs, Windows (CryptoAPI/CNG) et les clients SCEP n’acceptent pas ce qu’une AC EdDSA signe, quelle que soit la clé du certificat final : réservez-la aux consommateurs OpenSSL, Go ou Java 15+. SCEP et XCEP refusent une telle AC" },
          { label: "Import EdDSA (v2.251)", text: "Une clé d’AC Ed25519 ou Ed448 peut être importée avec son certificat, ou ensuite avec Importer la clé privée" },
          { label: "Condensat par défaut (v2.251)", text: "Sous une AC P-384 ou P-521, ce qui est signé sans condensat choisi (EST, SCEP, WSTEP, Sign CSR, formulaire d’émission, orders ACME sans condensat, CRL) utilise SHA-384 ou SHA-512 ; les politiques bornent les certificats, pas les CRL. Les CRL déjà émises ne changent pas : la suivante applique la règle" },
          { label: "Pas de clé privée (v2.247)", text: "Une AC détenue sans sa clé privée est marquée Pas de clé privée, avec une action Importer la clé privée. Les sélecteurs d’AC indiquent combien d’AC ils écartent faute de pouvoir signer" },
          { label: 'Contraintes de noms', text: 'Contraintes avancées (RFC 5280) : les sous-arbres permis et exclus (DNS, plage IP, e-mail) limitent les noms que l’AC peut certifier. Pour une AC signée en externe, ils sont fixés par l’AC signataire' },
          { label: 'Schéma de signature RSA', text: "PKCS#1 v1.5 par défaut, ou RSA-PSS (sel aussi long que le hachage) pour une AC RSA avec une clé locale, PKCS#11 ou OpenBao. Il s’applique aux certificats, CRL, réponses OCSP et réponses SCEP signés par l’AC ; les horodatages restent en PKCS#1 v1.5, le schéma que vérifie openssl ts -verify. « Signer avec RSA-PSS » dans les détails de l’AC fait basculer une AC existante dans un sens ou dans l’autre : les certificats déjà émis conservent leur signature" },
          { label: 'Profil de conformité', text: "ANSSI, BSI ou EU ACM : des règles alignées sur un texte de référence encadrent ce que l’AC émet (types de clé, hachages, schéma RSA, horizons de dates et, pour EU ACM, une clé d’AC conservée sur HSM). À choisir à la création (une AC intermédiaire se voit proposer le profil de sa parente, sinon le profil par défaut défini dans Réglages, À propos). Sur une AC existante, le champ des détails permet de rattacher, changer ou retirer le profil : la vérification du profil s’exécute d’abord sur cette AC, ses constats sont listés, puis vous confirmez que les règles ne valent que pour les émissions futures, rien de ce qui est déjà émis n’est re-signé. Nécessite write:cas, et admin:system pour rattacher ou changer" },
          { label: "Listes d’émission", text: "Masquer à l’émission, dans les détails de l’AC, retire une AC (une racine, en général) des listes d’AC d’Émettre un certificat, de Signer un CSR, de la signature en masse de CSR, des certificats mTLS utilisateur (Mon compte, Utilisateurs et groupes) et du certificat de signature TSA. Un lien sous ces listes, Afficher les AC masquées, la rétablit au besoin, et une AC déjà choisie reste listée. Les réglages de protocoles (ACME, EST, SCEP, XCEP/WSTEP), la parente d’une nouvelle AC et la signature croisée la listent toujours. Nécessite write:cas" },
          { label: 'Nom et description', text: "Modifier, à côté du Nom affiché dans les détails de l’AC, change le nom sous lequel UCM présente l’AC partout (arbre, listes, sélecteurs, réglages des protocoles, entrées du journal d’audit à venir) et une description libre de 1000 caractères au plus. Le certificat n’est pas touché : son sujet garde son nom commun. L’import d’AC, l’import d’un certificat d’AC et l’import intelligent acceptent aussi les deux, le CN étant le nom par défaut, et un nouvel import garde le nom donné depuis. Les deux reviennent d’une sauvegarde, et chaque changement est audité avec l’ancienne et la nouvelle valeur. Droit requis : write:cas" },
          { label: "Étiquette", text: "Un mot libre par AC (un client, un site, production, test ; 64 caractères au plus) qui classe les AC et les certificats dans les listes. Elle ne donne ni ne retire aucun droit et n’entre jamais dans un certificat, une CRL ou une décision d’émission. Elle se pose à la création de l’AC, par Modifier à côté du Nom affiché, ou dans l’import intelligent pour les AC qu’il crée (une AC déjà présente garde la sienne). Une AC sans étiquette prend celle de son plus proche parent étiqueté, aussitôt quand celle-ci change : les détails indiquent alors Héritée d’une AC parente. Prod et prod sont une même étiquette, enregistrée dans la graphie qu’une autre AC lui donne déjà. Dès qu’une AC en porte une, les deux vues l’affichent et la barre d’outils filtre par étiquette, ou sans étiquette ; le filtre fait partie de l’adresse. Droit requis pour la changer : write:cas" },
          { label: 'Sujet unique', text: "Imposer, dans les détails de l’AC, lui fait refuser un certificat dont le sujet (RFC 5280 §4.1.2.6) est déjà porté sous elle par un certificat d’une autre entité, qu’il soit valide, expiré, révoqué ou remplacé : un nom certifié reste attaché à son entité. La même entité se reconnaît à la même clé publique, au renouvellement d’un de ses certificats (renouveler, renouvellement automatique, simplereenroll EST, RenewalReq SCEP, renouvellement WSTEP), au même compte ACME ou au même SID Windows. Un sujet vide, les certificats d’AC et les services qu’UCM certifie pour lui-même ne sont pas contrôlés. Émettre un certificat et Signer un CSR nomment alors le certificat qui porte le sujet et proposent Émettre pour la même entité : l’opérateur atteste que le nouveau certificat est pour l’entité qui porte déjà ce sujet, le certificat rejoint cette entité (l’ancien et le nouveau se renouvellent ensuite normalement, renouvellement automatique compris) et le journal d’audit inscrit l’attestation ; les protocoles n’ont pas de dérogation. Un sujet que plusieurs entités portent déjà (partagé avant l’activation de l’option, ou importé) reste partagé : rien ne dit de quelle entité il s’agit, donc ses renouvellements sont refusés tels quels et son renouvellement automatique échoue ; seuls Émettre un certificat et Signer un CSR passent, avec cette confirmation. L’activer est permis quand des sujets sont déjà partagés : leur nombre et les premiers d’entre eux sont affichés. Désactivé par défaut. Nécessite write:cas" },
          { label: 'Certificats courts', text: 'Dans les détails de l’AC : un certificat de 7 jours ou moins émis par l’AC ne porte ni pointeur de CRL ni pointeur OCSP (noRevAvail, RFC 9608), sauf si Conserver les pointeurs est actif, une dérogation pour les clients qui en exigent un. Les AC créées avant la 3.7 l’ont active' },
          { label: 'Parente invérifiable', text: "Une AC dont UCM ne peut pas vérifier la clé de la parente (SLH-DSA, GOST) est importée sans parente. Ses détails nomment la parente probable (même sujet que son émetteur, même identifiant de clé quand les deux en portent un) et l’algorithme ; Rattacher à cette parente demande une confirmation explicite, revérifie tout et garde qui l’a donnée et quand. La réparation de chaîne garde le lien, un réimport aussi tant que cette AC reste la parente probable, et Retirer le lien le défait. Une signature qui ne vérifie pas n’est jamais rattachée. Nécessite write:cas" },
          { label: 'Mettre en place une PKI', text: 'Mettre en place une PKI, dans l’en-tête de la page et sur la page vide (la carte de démarrage de l’aperçu y mène aussi), construit une première hiérarchie dans une seule fenêtre en quatre étapes : l’adresse des protocoles par laquelle commence chaque pointeur CRL, OCSP et AIA (réglable sur place avec write:settings et admin:settings), la racine, l’AC émettrice, puis la vérification de ce que porte réellement le certificat de l’AC émettrice. Les pointeurs de la racine doivent être actifs avant la création de l’AC émettrice : son certificat les recopie une seule fois, à sa signature, et seule une nouvelle AC émettrice peut porter un pointeur activé ensuite. Le bouton de chaque étape dit ce qu’il enregistre ; fermer garde ce qui a été créé et la réouverture le reprend. Une clé sur HSM, une AC signée par une AC externe ou des réglages avancés passent par le formulaire complet de création d’AC. Requiert write:cas et read:settings' },
        ]
      },
      {
        title: 'AC signées en externe (mode CSR, v2.214)',
        content: 'Le type de création « Signée par une AC externe (CSR) » couvre le schéma de racine hors ligne : la paire de clés vit dans UCM, le certificat est signé ailleurs. La clé privée ne quitte jamais UCM.',
        items: [
          { label: 'Créer', text: 'UCM génère la paire de clés (locale ou HSM) et un CSR de type AC, le CSR est téléchargé automatiquement' },
          { label: 'En attente de certificat', text: "L’AC en attente ne peut ni signer, ni être exportée, ni être parente, ni passer hors ligne tant que son certificat n’est pas installé" },
          { label: 'Téléverser le certificat', text: 'Collez ou téléversez le certificat signé en externe (PEM/DER). Sa clé publique doit correspondre à la clé privée stockée ; les contraintes d’AC sont vérifiées' },
          { label: 'Chaîne', text: "Liée automatiquement lorsque l’émetteur est connu de UCM, importez la racine externe (certificat seul) pour une chaîne complète" },
          { label: 'Renouveler via CSR', text: 'Réémet un CSR depuis la même clé (SKI stable) ; faites-le signer en externe et téléversez le nouveau certificat' },
          { label: 'Après renouvellement', text: "Le certificat remplacé reste valide jusqu’à son notAfter, UCM affiche son numéro de série après le téléversement ; révoquez-le auprès de la racine externe s’il ne doit plus être approuvé" },
        ]
      },
      {
        title: 'Certificats croisés',
        content: 'Un certificat croisé porte le sujet et la clé d’une AC sous un autre émetteur : les clients qui ne font confiance qu’à cette autre racine peuvent ainsi construire un chemin. Il se place à côté du certificat propre de l’AC et ne le remplace jamais.',
        items: [
          { label: 'Où', text: 'Détails de l’AC › Certificats croisés ; une AC qui en porte un affiche un badge Signée en croisé' },
          { label: 'Rattacher', text: 'Collez ou choisissez un certificat (PEM ou DER) émis par une autre AC pour la clé de cette AC ; les contraintes de noms ou de politique qu’il porte sont signalées' },
          { label: 'Signer en croisé', text: 'Signe la clé de cette AC avec une autre AC détenue dans UCM, avec une validité et une longueur de chemin' },
          { label: 'Servir', text: 'Au plus un par AC est servi dans la chaîne par défaut (TLS, PKCS#12, ACME, WSTEP, TSA, déploiements, AIA .cer et .pem). Un certificat révoqué, expiré ou pas encore valide, ou celui d’une AC révoquée, n’est jamais servi' },
          { label: 'Révoquer', text: 'Publie le certificat croisé dans la CRL et l’OCSP de l’AC qui l’a émis, quand UCM détient cette AC. Cette AC garde son propre certificat' },
          { label: 'Détacher', text: 'Retire seulement le certificat croisé d’UCM : les clients acceptent un certificat encore valide jusqu’à son expiration ou sa révocation' },
          { label: 'Certificats remplacés', text: 'Chaque fois que le certificat d’une AC est remplacé, UCM garde l’ancien dans les détails de l’AC. Les clients l’acceptent jusqu’à son expiration, sauf si vous le révoquez' },
          { label: 'Chaîne à présenter', text: 'Les exports et les liaisons de déploiement peuvent imposer la chaîne par défaut, la racine auto-signée ou un certificat croisé. ACME propose les autres chaînes comme alternatives (certbot --preferred-chain)' },
          { label: 'Import', text: 'Un certificat sur la clé d’une AC détenue est rattaché à une racine auto-signée ; sur une intermédiaire, le 409 propose Rattacher comme certificat croisé ou Remplacer. L’import intelligent le rattache à côté d’une racine détenue ou le signale comme écarté' },
          { label: 'Chaîne encore liée', text: 'Détails de l’AC › Chaîne encore liée à cette AC liste les certificats, les sous-AC actives, les liaisons de déploiement et les envois de CRL qui passent encore par l’AC, directement ou via un certificat croisé, pour savoir quand une ancienne racine peut être retirée ; un client qui a mis une chaîne en cache n’est pas compté' },
          { label: 'Réparation', text: 'La barre sous les statistiques liste les enregistrements qu’un ancien import a abîmés : Convertir en certificat croisé (nécessite delete:cas) et Restaurer comme principal. Rien ne s’exécute seul' },
        ]
      },
      {
        title: 'AC adossées HSM',
        items: [
          { label: 'Stockage de la clé', text: 'Choisissez Local (en base de données, chiffrée sous la clé maître) ou HSM lors de la création de l’AC' },
          { label: 'Générer une nouvelle clé', text: 'Créer une nouvelle clé de signature sur le fournisseur HSM sélectionné' },
          { label: 'Utiliser une clé existante', text: 'Lier l’AC à une clé de signature inutilisée déjà présente sur le HSM' },
          { label: 'Pas d’export de clé privée', text: 'Les clés adossées HSM ne quittent jamais le HSM, les exports PKCS#12, JKS et clé seule sont désactivés' },
          { label: 'Prérequis', text: 'Configurer et connecter un fournisseur HSM dans HSM au préalable. Le formulaire liste tous les fournisseurs avec leur état ; un fournisseur non connecté dit pourquoi (jamais testé depuis sa création ou sa dernière modification, ou le message de son dernier test en échec) avec Tester la connexion pour qui a write:hsm, et l’AC ne peut pas être créée dessus tant qu’il n’est pas connecté' },
          { label: 'Une autorité par clé', text: 'La liste des clés existantes ne propose que des clés inutilisées : une clé HSM sert une seule autorité, X.509 ou SSH. Une clé qu’une AC tient déjà est refusée (409) avec le nom de cette AC' },
          { label: 'Supprimer l’AC', text: 'Sa clé reste dans le HSM, où elle peut encore signer : pour la détruire, supprimez-la sur la page HSM' },
          { label: 'Droit requis', text: 'Créer une AC sur une clé HSM exige read:hsm en plus de write:cas ; sans lui, le choix HSM est désactivé' },
        ]
      },
      {
        title: 'Mode hors ligne',
        items: [
          { label: 'Objectif', text: "Protéger la clé privée d’une AC (typiquement une racine) contre l’usage runtime tout en gardant son certificat, sa chaîne et sa dernière CRL disponibles" },
          { label: 'Protégée par mot de passe', text: 'La clé est chiffrée avec un mot de passe utilisateur (PKCS#8) et reste en base. Restauration en saisissant le mot de passe.' },
          { label: 'Exportée en fichier', text: 'La clé est exportée en PEM chiffré téléchargeable une fois et retirée de la base. Restauration en re-téléversant le fichier avec son mot de passe.' },
          { label: 'Politique de mot de passe', text: "Le mot de passe suit la politique de complexité UCM (longueur et classes de caractères). S’il est perdu, la clé est irrécupérable." },
          { label: 'Effet sur la signature', text: "La signature de CSR, l’émission de certificats et le renouvellement sont bloqués hors ligne. La dernière CRL reste servie jusqu’à ce que vous en téléversiez une nouvelle, signée auprès de la clé ; l’OCSP répond via un répondeur délégué, sinon uniquement depuis les réponses déjà en cache, jusqu’à leur nextUpdate." },
          { label: 'CRL avant la mise hors ligne', text: 'Mettre hors ligne indique quand la CRL de l’AC arrive à échéance, ou qu’elle n’en a aucune, et peut d’abord en publier une plus longue (90, 180 ou 365 jours), car UCM ne peut pas en signer tant que l’AC est hors ligne. Cette durée devient la validité de CRL de l’AC' },
          { label: 'CRL au retour', text: 'Quand vous restaurez l’AC, UCM signe aussitôt sa CRL si des révocations ont été faites entre-temps' },
          { label: 'Sous-AC', text: 'Les AC racines et intermédiaires peuvent être mises hors ligne indépendamment' },
        ]
      },
      {
        title: "Numéros de série non positifs",
        content: "La RFC 5280 §4.1.2.2 exige un numéro de série positif. Une AC dont le certificat porte un numéro nul ou négatif continue de fonctionner : son détail, la liste des AC et la vérification de conformité le signalent, et le journal la nomme au plus une fois par AC et par processus, quand l’AC est lue.",
        items: [
          { label: "Avertissement", text: "Le détail de l’AC affiche Numéro de série non positif (RFC 5280 §4.1.2.2) avec l’action adaptée ; la liste la marque Certificat non conforme" },
          { label: "Racine", text: "Réémettre la racine avec la même clé signe un nouveau certificat avec le même sujet, la même clé, le même SKI et les mêmes extensions sous un numéro de série positif aléatoire, jusqu’à la fin de l’ancien ou pour la durée choisie. Exige write:cas et est audité" },
          { label: "Certificat remplacé", text: "Conservé sous Certificats remplacés dans les détails de l’AC, d’où il peut être téléchargé ; ce que l’AC a signé avant se vérifie avec l’un comme avec l’autre" },
          { label: "Émetteur et numéro", text: "Un certificat dont l’identifiant de clé d’autorité désigne l’AC par son ancien numéro ne se chaîne plus qu’au certificat remplacé : UCM les compte, donne un lien vers les 100 premiers (les certificats seulement à un compte qui peut les lire) et demande une confirmation avant" },
          { label: "Intermédiaire", text: "Pas de réémission ici : son AC parente doit la réémettre" },
          { label: "Illisible", text: "Si la bibliothèque cryptography refuse le certificat, l’AC reste listée d’après son sujet et ses dates enregistrés, marquée illisible, et ne peut plus signer" },
        ]
      },
      {
        title: 'CRL externes pour les AC sans clé (v2.215)',
        content: "Une AC dont UCM ne peut pas utiliser la clé (AC hors ligne, import du certificat seul) ne peut pas signer sa propre CRL, téléversez à la place une CRL générée auprès de la clé hors ligne.",
        items: [
          { label: 'Où', text: "Panneau de détails de l’AC › Liste de révocation (CRL) : affiche le numéro de la CRL servie, le nombre d’entrées, thisUpdate/nextUpdate, et un avertissement dès que nextUpdate est dépassé" },
          { label: 'Téléversement', text: "CRL complètes (non delta) uniquement, au format PEM ou DER. La signature doit se vérifier avec le certificat de l’AC et l’émetteur doit correspondre à son sujet" },
          { label: 'Révocations absentes', text: 'Une CRL à laquelle manquent des révocations qu’UCM connaît n’est pas installée tant que vous ne l’avez pas confirmée. UCM nomme d’abord chaque certificat manquant' },
          { label: 'Monotonie', text: 'Un téléversement plus ancien que la CRL actuellement servie (numéro de CRL ou thisUpdate) est refusé, émettez-la avec un numéro de CRL supérieur' },
          { label: 'Publication', text: "La CRL téléversée est servie au chemin CDP existant de l’AC, et l’OCSP répond « révoqué » pour les numéros de série qu’elle liste" },
          { label: 'Flux de travail', text: "Révoquez auprès de la racine hors ligne, générez la CRL de la racine dans l’environnement isolé (air-gap), puis téléversez-la ici, la clé de la racine ne passe jamais en ligne" },
          { label: 'AC filles', text: "Une AC fille gérée dans UCM dont la CRL liste le certificat actuel est révoquée définitivement, avec la date, le motif et la date d’invalidité de l’entrée ; listée en suspension (certificateHold), elle ne peut pas émettre tant que la dernière CRL de son émetteur la liste en suspension. Chacune est journalisée et comptée dans le message de l’import" },
        ]
      },
      {
        title: "Mode CA/Browser Forum",
        content: "Une AC dans ce mode ne signe que des certificats de serveur TLS conformes aux Baseline Requirements 2.3.2 du CA/Browser Forum : chaque certificat que signe sa clé, par toutes les voies, est contrôlé puis analysé par pkilint, et celui qui enfreint une exigence est refusé avec cette exigence, rien n’est signé.",
        items: [
          { label: "Activer", text: "Dans le panneau de l’AC, Mode CA/Browser Forum › Activer lance d’abord le contrôle préalable : blocages, avertissements et informations, chacun avec sa section des BR et un lien vers le réglage à corriger (URL de base des protocoles, identité CAA, points de distribution, CRL, OCSP). La confirmation n’est possible que sans blocage ; la liste et le panneau marquent alors l’AC CA/B" },
          { label: "Type de validation", text: "DV, OV, IV ou EV, DV proposé, pour les certificats dont le modèle n’en nomme aucun (ACME sans profil, EST, SCEP) ; le type du modèle l’emporte. UCM ne vérifie aucune identité : ne choisissez OV, IV ou EV que pour ce que vous avez validé vous-même" },
          { label: "Ce qu’il refuse", text: "Les certificats autres que de serveur TLS (mTLS, S/MIME, signature de code, horodatage), l’inscription Windows (WSTEP), une clé générée par UCM, quelle que soit la voie (clé du formulaire d’émission, renouvellement avec nouvelle clé, serverkeygen d’EST : envoyez un CSR ; une clé importée n’est pas refusée), les noms internes et .onion, et une validité demandée au-delà du maximum des BR" },
          { label: "Refus et notices", text: "Le formulaire d’émission, la signature de CSR, les renouvellements, les approbations et Créer une AC listent chaque violation avec sa section, son texte et son code ; une durée plafonnée sous le maximum et les avertissements de pkilint arrivent en notices après l’émission" },
          { label: "Clés faibles Debian", text: "Les listes ne sont pas livrées : UCM les télécharge quand une AC entre dans le mode, à un commit fixé, vérifie leur SHA-256 et les garde dans son dossier de données. Sans accès HTTPS sortant, copiez-y les sept fichiers à la main (guide d’administration) ; sans elles le mode est refusé" },
          { label: "CAA", text: "L’AC vérifie CAA contre ses propres noms de domaine d’émetteur (les identifiants CAA d’ACME, sinon l’hôte ACME public), jamais l’hôte que nomme une demande ; sans aucun, le mode ne peut pas être activé" },
          { label: "CRL et OCSP", text: "La régénération automatique de la CRL reste active ; CRL complètes seulement, valides 10 jours au plus (ARL d’une racine qui ne certifie que des AC : 12 mois), une nouvelle toutes les 94 heures au plus, jamais certificateHold ; réponses OCSP valides 8 heures au moins" },
          { label: "Création", text: "Créer une AC propose le mode pour une racine ; une AC subordonnée TLS d’une AC dans le mode y est aussi. Les deux exigent une URL de base des protocoles en http et un nom de domaine d’émetteur CAA, et passent les blocages du contrôle préalable" },
          { label: "Désactiver et le passé", text: "Désactiver est refusé pour une AC subordonnée TLS d’une AC dans le mode (BR 1.1). Rien de ce qui a été émis avant l’activation ne change : le contrôle préalable compte les certificats actifs que le mode refuserait" },
          { label: "Haute disponibilité", text: "Le mode ne peut pas être activé tant qu’un nœud antérieur à 3.7 tourne, et aucun nœud ne doit revenir à une version antérieure une fois une AC dans le mode" },
        ]
      },
    ],
    tips: [
      'Les AC avec une icône de clé (🔑) possèdent une clé privée et peuvent signer des certificats',
      'Mettez l’AC racine hors ligne une fois que vos intermédiaires fonctionnent et que sa CRL dépasse votre prochaine cérémonie',
      'Utilisez « Exportée en fichier » pour le meilleur isolement air-gap ; « Protégée par mot de passe » pour une restauration rapide en place',
      'L’exportation PKCS#12 inclut la chaîne complète et est idéale pour la sauvegarde',
      'Les appareils acceptent vos certificats une fois qu’ils détiennent la racine : le guide donne les étapes pour chaque système, sous Faire reconnaître la racine',
    ],
    warnings: [
      "Une AC ML-DSA ne peut pas encore être exportée en PKCS#12 ni en JKS : exportez le certificat et la clé privée en PEM. Les clients sans prise en charge de ML-DSA (OpenSSL avant 3.5, la plupart des navigateurs aujourd’hui) ne peuvent pas vérifier ce qu’elle signe",
      'Une AC ne peut pas être supprimée seule tant qu’elle a des AC intermédiaires ou des certificats émis : révoquez-les et supprimez-les d’abord, ou cochez Supprimer aussi ce qu’elle a émis dans son dialogue Supprimer',
      'Les clés privées sont stockées chiffrées sous la clé maître ; perdre la base de données, ou la clé maître sans sauvegarde UCM, signifie perdre les clés',
      'Les mots de passe du mode hors ligne ne sont PAS récupérables : stockez-les dans votre coffre-fort avant de confirmer',
      'Un certificat croisé ne remplace jamais le certificat propre d’une AC : une intermédiaire qui serait re-certifiée sous un autre émetteur est refusée (409) sauf si vous la rattachez comme certificat croisé ou remplacez le certificat actuel ; un roulement de racine sous le même nom d’émetteur le remplace',
      'Une racine auto-signée écrasée ou supprimée n’est pas récupérée par Convertir en certificat croisé : restaurez-la depuis une sauvegarde, ou fournissez son certificat à Restaurer comme principal',
      "Le mode CA/Browser Forum rend les certificats conformes aux profils ; la validation des domaines et des identités, la PC et la DPC, les audits et la protection de la clé restent à la charge de l’opérateur : être dans le mode ne rend pas une AC publiquement reconnue",
    ],
  },
  helpGuides: {
    title: 'Autorités de certification',
    content: `
## Vue d’ensemble

Les autorités de certification (AC) constituent la base de votre PKI. UCM prend en charge les hiérarchies d’AC multi-niveaux avec des AC racines, des AC intermédiaires et des sous-AC.

## Types d’AC

### AC racine
Un certificat auto-signé qui sert d’ancre de confiance. Les AC racines devraient idéalement être conservées hors ligne dans les environnements de production. Dans UCM, une AC racine n’a pas de parent.

### AC intermédiaire
Signée par une AC racine ou une autre AC intermédiaire. Utilisée pour la signature quotidienne des certificats. Les AC intermédiaires limitent le rayon d’impact en cas de compromission.

### Sous-AC
Toute AC signée par une AC intermédiaire, créant des niveaux de hiérarchie plus profonds.

## Vues

Les onglets sous le titre comptent les AC (Toutes, Racines, Intermédiaires, Expirées, puis Hors ligne, Révoquées et En attente du certificat quand il y en a) et filtrent la page ; l’onglet fait partie de l’adresse. Le champ de recherche filtre sur le nom, le nom commun et le sujet. Hiérarchie et Liste, à côté de lui, basculent entre les deux vues ; l’autorité montrée dans le panneau latéral fait partie de l’adresse.

### Vue arbre
La vue par défaut. Chaque racine à la tête d’une hiérarchie est dessinée avec ses sous-autorités à sa droite, repliée au-delà du premier niveau ; un nœud donne son état, le nombre de ses certificats et de ses sous-autorités, et un pointillé relie une AC à celle qui l’a signée en croisé. Une racine sans sous-autorité tient sur une seule ligne, et les racines qui n’ont pas non plus de certificat se replient dans un seul groupe dès qu’elles sont nombreuses. Les flèches parcourent l’arbre, droite et gauche déplient et replient, et Entrée ou un clic sélectionne l’AC.

### Panneau latéral
À côté de l’arbre (dessous sur un téléphone), l’AC sélectionnée montre son identité, sa clé, ce qu’elle a émis et sa révocation : l’émetteur, les sous-autorités et les certificats croisés sont des liens qui les sélectionnent, la CRL donne son numéro, sa publication et sa prochaine mise à jour (avec une alerte un jour avant), et le répondeur OCSP se lit actif ou inactif. Sous le nom, une barre qui reste visible quand le panneau défile commence par l’action principale : **Émettre** ouvre le formulaire d’émission sur cette AC, **Restaurer l’AC** prend sa place quand l’AC est hors ligne, **Importer le certificat** tant qu’elle attend le sien. **Certificats** ouvre la liste des certificats sur cette AC. **Autres actions** (⋯) réunit le reste : **Télécharger la chaîne** (sa chaîne PEM), l’export, la CSR, la duplication, la révocation, la mise hors ligne, les épinglages de modèles et la suppression. Les autres détails (contraintes, extensions, empreintes, PEM, métadonnées) sont repliés dessous. Une AC ouverte depuis une autre page s’ouvre ici.

### Vue liste
Tableau plat avec colonnes triables, à côté du panneau latéral, 25 autorités par page (10, 50 ou 100 au choix). Une ligne porte une action (télécharger le certificat) et un chevron qui montre l’AC dans le panneau. Sur un téléphone, chaque AC est une carte qui montre les mêmes informations et son chevron ; un appui n’importe où sur elle montre l’AC.

### Étiquettes
Une **étiquette** est un mot libre posé sur une AC (un client, un site, production, test) qui classe les AC et les certificats dans les listes. Elle ne donne ni ne retire aucun droit et n’entre jamais dans un certificat, une CRL ou une décision d’émission. Une AC sans étiquette prend celle de son plus proche parent étiqueté : étiqueter une racine étiquette toute sa branche, et une sous-AC qui a la sienne la garde. Le filtre par étiquette apparaît ici et sur la page Certificats dès qu’une AC en porte une, avec **Sans étiquette** pour le reste.

## Créer une AC

### Mettre en place une PKI
**Mettre en place une PKI**, dans l’en-tête de la page et sur la page vide, construit une première hiérarchie dans une boîte de dialogue en quatre étapes :
1. **Adresse** : l’adresse de protocole par laquelle commence chaque pointeur CRL, OCSP et AIA, en HTTP simple et joignable par les clients (un réglage global)
2. **Racine** : une racine existante, ou une nouvelle avec ses pointeurs CRL, OCSP et AIA activés
3. **AC émettrice** : une AC émettrice existante sous cette racine, ou une nouvelle ; les premières CRL sont produites
4. **Vérification** : les pointeurs que porte réellement le certificat de l’AC émettrice, et ceux des certificats qu’elle émettra

Le certificat d’une AC intermédiaire copie les pointeurs de son parent au moment où il est signé, et rien ne les ajoute ensuite : c’est pourquoi ceux de la racine sont activés d’abord. Le bouton de chaque étape dit ce qu’il enregistre ; fermer garde ce qui a été créé, et une réouverture le reprend. Une clé HSM, une AC signée par une AC externe ou les réglages avancés passent par **Créer une AC**.

### Créer une AC racine
1. Cliquez sur **Créer une AC** et choisissez le type racine dans la boîte de dialogue
2. Remplissez les champs du sujet (CN, O, OU, C, ST, L)
3. Sélectionnez l’algorithme de clé (RSA 2048/3072/4096, ECDSA P-256/P-384/P-521, ML-DSA 44/65/87, EdDSA Ed25519/Ed448) : RSA-3072 par défaut
4. Définissez la période de validité : 1, 2, 3, 5, 10, 15 ou 20 ans, **Personnalisée (jours)**, ou **Sans expiration** (notAfter 9999-12-31) pour une racine, ou une intermédiaire sous une AC sans expiration (typiquement 10-20 ans pour les AC racines)
5. Cliquez sur **Créer**

### Créer une AC intermédiaire
1. Cliquez sur **Créer une AC** et choisissez le type intermédiaire dans la boîte de dialogue
2. Sélectionnez la **AC parente** (doit posséder une clé privée)
3. Remplissez les champs du sujet
4. Définissez la période de validité (typiquement 5-10 ans)
5. Cliquez sur **Créer**

> ⚠ La validité de l’AC intermédiaire ne peut pas dépasser celle de son AC parente.

Le formulaire signale une AC RSA-2048 qui dépasserait 2030 : l’ANSSI accepte RSA-2048 jusqu’à fin 2030, l’ETSI TS 119 312 jusqu’à fin 2026. Choisissez RSA-3072 ou plus. Sous **Contraintes avancées (RFC 5280)**, les sous-arbres permis et exclus (DNS, plage IP, e-mail) limitent les noms que l’AC peut certifier.

### AC post-quantiques (ML-DSA)
**ML-DSA-44**, **ML-DSA-65** et **ML-DSA-87** (FIPS 204) sont listées avec leur niveau de sécurité NIST (2, 3 et 5). La clé est générée en logiciel, ou sur un fournisseur HSM qui gère ML-DSA (voir AC adossées HSM) ; en mode FIPS, seule une clé logicielle est proposée, quand le module FIPS approuve ML-DSA (l’image Docker \`-fips\` le fait, RHEL 9 et Ubuntu 24.04 non).

- Une clé ML-DSA signe sans digest séparé : le champ digest disparaît, et un digest envoyé par l’API est ignoré avec un avertissement. Les CRL et les réponses OCSP de l’AC suivent la même règle.
- Les hiérarchies peuvent se mélanger : une racine ML-DSA peut signer une intermédiaire RSA ou EC, et une AC RSA ou EC peut signer une intermédiaire ML-DSA, qui utilise alors le digest de sa parente.
- Une AC ML-DSA s’exporte en PEM ou DER, pas en PKCS#12 ni en JKS. Les clients sans prise en charge de ML-DSA (OpenSSL avant 3.5, la plupart des navigateurs aujourd’hui) ne peuvent pas vérifier ce qu’elle signe.

### AC EdDSA (Ed25519, Ed448)
Des clés **Ed25519** et **Ed448** peuvent être générées pour une AC racine, intermédiaire ou externe, ou importées avec ou après le certificat de l’AC. La clé est une clé logicielle (aucun fournisseur HSM ne signe en EdDSA), et en mode FIPS l’algorithme n’est proposé que si le module FIPS l’approuve (l’image Docker \`-fips\` le fait, RHEL 9 et Ubuntu 24.04 non).

- Une clé EdDSA signe sans digest, comme ML-DSA : le champ digest disparaît, et les CRL et les réponses OCSP suivent la même règle.
- Les hiérarchies peuvent se mélanger : une AC EdDSA peut signer des intermédiaires et des certificats RSA, EC ou ML-DSA, et inversement.
- Les navigateurs, Windows (CryptoAPI/CNG) et les clients SCEP n’acceptent pas les certificats signés par une AC EdDSA, quelle que soit la clé du certificat final. SCEP et XCEP/WSTEP refusent une telle AC. Utilisez-la là où les consommateurs sont OpenSSL, Go ou Java 15+.

### Créer une AC signée en externe (mode CSR, v2.214)
Pour le schéma de racine hors ligne : la clé de l’AC émettrice vit dans UCM, son certificat est signé ailleurs :
1. Cliquez sur **Créer une AC** et choisissez le type **Signée par une AC externe (CSR)**
2. Renseignez le sujet et les paramètres de clé (locale ou HSM) : la validité est décidée par le signataire externe
3. Validez : UCM génère la paire de clés et un CSR de type AC (téléchargé automatiquement)
4. Faites signer le CSR par votre AC racine externe/hors ligne
5. De retour sur l’AC (badge **En attente de certificat**), cliquez sur **Téléverser le certificat** et fournissez le certificat signé (PEM ou DER)

UCM n’active l’AC que si la clé publique du certificat correspond à la clé privée stockée et que les contraintes d’AC sont respectées. La chaîne se lie automatiquement lorsque l’émetteur est connu de UCM : importez la racine externe (certificat seul) pour une chaîne complète. Tant qu’elle n’est pas activée, l’AC en attente ne peut ni signer, ni être exportée, ni être AC parente, ni passer hors ligne.

Pour renouveler, utilisez **Renouveler via CSR** : un nouveau CSR est émis **depuis la même clé** (le SKI reste stable), signé en externe, puis téléversé via le même flux.

## Importer une AC

Importez des certificats d’AC existants via :
- **Fichier PEM** : Certificat au format PEM
- **Fichier DER** : Format binaire DER
- **PKCS#12** : Certificat + clé privée en bundle (nécessite un mot de passe)

Lors de l’importation sans clé privée, l’AC peut vérifier les certificats mais ne peut pas en signer de nouveaux.

Un certificat qui porte le sujet et la clé d’une AC déjà présente dans UCM, sous un autre émetteur, est un certificat croisé et ne remplace jamais le certificat propre de l’AC. Sur une racine auto-signée, il est rattaché comme certificat croisé. Sur une intermédiaire, et lors du téléversement après **Renouveler via CSR**, l’import est refusé (409) et propose **Rattacher comme certificat croisé** ou **Remplacer** ; un roulement de racine (même nom d’émetteur, nouvelle clé) remplace le certificat comme un renouvellement. L’import intelligent rattache celui trouvé à côté d’une racine détenue et le liste dans le résultat ; celui qu’il ne peut pas rattacher est écarté et signalé. Un certificat qui porte le nom d’une AC déjà présente dans UCM mais une autre clé ne la remplace pas : l’import intelligent l’ajoute comme seconde AC, et un import par l’API est refusé (409).

## Exporter une AC

Formats d’exportation :
- **PEM** : Certificat encodé en Base64
- **DER** : Format binaire
- **PKCS#12 (P12/PFX)** : Certificat + clé privée + chaîne, protégé par mot de passe

Lorsqu’un certificat croisé offre un autre chemin, la fenêtre d’exportation affiche **Chaîne à présenter** : la chaîne par défaut servie par UCM, la racine auto-signée ou un certificat croisé.

> 💡 L’exportation PKCS#12 inclut la chaîne de certificats complète et est idéale pour la sauvegarde.

## Certificats croisés

Un certificat croisé porte le sujet et la clé d’une AC sous la signature d’une autre AC. Les clients qui ne font confiance qu’à l’autre racine construisent par lui un chemin vers votre AC, ce qui permet de renouveler ou migrer une racine sans les casser. Il se place à côté du certificat propre de l’AC, qui n’est jamais remplacé. Une AC qui en porte un affiche un badge **Signée en croisé**.

Dans les détails de l’AC, **Certificats croisés** les liste :
- **Rattacher** : collez ou choisissez un certificat émis par une autre AC pour la clé de cette AC (PEM ou DER). Les contraintes de noms ou de politique qu’il porte sont signalées.
- **Signer en croisé** : signe la clé de cette AC avec une autre AC détenue dans UCM ; choisissez la validité et la longueur de chemin.
- **Servir / Ne plus servir** : au plus un par AC est servi, dans la chaîne par défaut de TLS, PKCS#12, ACME, WSTEP, TSA et des déploiements, et par les URL AIA \`.cer\` et \`.pem\`. Un certificat révoqué, expiré ou pas encore valide, celui d’une AC révoquée ou celui dont la clé est compromise, est conservé et exportable mais jamais servi.
- **Révoquer** : le publie dans la CRL et l’OCSP de l’AC qui l’a émis, quand UCM détient cette AC. Cette AC garde son propre certificat.
- **Exporter** et **Détacher**. Détacher le retire seulement d’UCM : les clients acceptent un certificat croisé encore valide jusqu’à son expiration ou sa révocation.

Les exports et les liaisons de déploiement peuvent imposer une autre chaîne (**Chaîne à présenter** / **Variante de chaîne**). Le serveur ACME propose les autres chaînes comme alternatives, choisies par un client avec \`--preferred-chain\`. Les changements parviennent aux clients après la prochaine émission ou le prochain déploiement, et après les 24 heures de cache des URL AIA.

### Réparer des enregistrements abîmés

Une barre sous les statistiques des AC liste les enregistrements qu’un ancien import a laissés : un doublon qui détient le certificat croisé d’une racine également détenue (**Convertir en certificat croisé** déplace ses enfants et certificats vers la racine et supprime le doublon), ou une clé partagée par des certificats distincts sans enregistrement auto-signé (**Restaurer comme principal** reprend le certificat auto-signé). Rien n’est modifié sans un clic. Une racine auto-signée écrasée ou supprimée ne revient que depuis une sauvegarde ou par **Restaurer comme principal**.

## Certificats remplacés

Chaque fois que le certificat d’une AC est remplacé, UCM garde l’ancien sous **Certificats remplacés**, dans les détails de l’AC. Les clients l’acceptent jusqu’à son expiration, sauf si vous le révoquez avec **Révoquer**.

## Clés privées

Les AC avec une **icône de clé** (🔑) ont une clé privée stockée dans UCM et peuvent signer des certificats. Les AC sans clé sont en mode confiance uniquement : elles valident les chaînes mais ne peuvent pas émettre.

### Stockage des clés
Les clés privées sont stockées dans la base de données UCM, chiffrées sous la clé maître que UCM crée au premier démarrage (voir Paramètres › Sécurité). Pour une sécurité renforcée, envisagez d’utiliser un fournisseur HSM (voir la page HSM).

## Réparation de chaîne

Si les relations parent-enfant sont rompues (par exemple, après une importation), utilisez la **Réparation de chaîne** pour reconstruire automatiquement la hiérarchie basée sur la correspondance Émetteur/Sujet.

## Renouveler une AC

UCM ne réémet pas le certificat d’une AC qu’il a signée : pour remplacer une AC proche de son expiration, créez une nouvelle AC et émettez sous elle. Une AC signée par une AC externe se renouvelle avec **Renouveler via CSR**, qui réémet un CSR depuis la même clé pour que l’AC externe le signe (voir AC signées en externe).

## Révoquer une AC intermédiaire

Une AC intermédiaire dont la clé est compromise ou qui est mise hors service est révoquée auprès de son AC parente, comme un certificat :

1. Sélectionnez l’AC intermédiaire et cliquez sur **Révoquer l’AC**
2. Choisissez la raison RFC 5280 (compromission de clé, compromission d’AC, cessation d’activité, ...)
3. Regardez **Autres certificats de la même clé** : les certificats que l’AC avait auparavant et ses certificats croisés. Une compromission de la clé coche tous ceux qu’UCM peut révoquer ; pour un autre motif, cochez ceux que vous voulez. Un certificat marqué **À révoquer chez** doit être révoqué par l’AC qu’il nomme
4. Confirmez : la révocation est définitive

Ce qui se passe ensuite :
- Le numéro de série de l’AC est publié dans la **CRL de l’AC parente** (régénérée immédiatement) et le **répondeur OCSP** du parent répond \`revoked\` avec la raison
- L’AC révoquée **ne peut plus rien signer** : certificats, CSR, renouvellements, sous-AC, et les AC situées en dessous non plus
- Les certificats qu’elle a émis ne sont plus approuvés par les clients qui valident la chaîne ; sa propre CRL et son OCSP continuent d’être servis jusqu’à la suppression de l’AC
- Supprimer l’AC révoquée conserve son entrée dans la CRL du parent jusqu’à l’expiration initiale du certificat
- Si d’autres certificats de la clé sont encore valides, un avis dans les détails de l’AC les nomme, avec **Les révoquer**
- Quand le parent ne peut pas publier la révocation (hors ligne, ou sa clé absente d’UCM), l’AC le dit, avec la cause et ce qu’il faut faire

> ⚠ Une AC racine ne peut pas être révoquée depuis UCM (auto-signée : les parties utilisatrices la retirent de leurs magasins de confiance), et une intermédiaire signée par une racine externe est révoquée auprès de cette racine. Sa CRL peut ensuite être servie depuis UCM (voir Mode hors ligne).

## Supprimer une AC

La suppression est refusée (409) tant que l’AC a des AC intermédiaires, a émis des certificats, ou est liée à un profil SCEP ou à un autre service. Révoquez et supprimez ses certificats, et supprimez ses enfants d’abord.

**Supprimer** sur une AC qui a émis des sous-AC ou des certificats propose **Supprimer aussi ce qu’elle a émis**, avec leur nombre : une fois le nom de l’AC saisi, l’AC, toutes les sous-AC en dessous et tous les certificats qu’elles ont émis partent en une seule transaction, tous ou aucun. Il faut delete:cas, et delete:certificates sur chaque AC de l’arbre. Un profil SCEP ou d’inscription Windows, un domaine ACME ou une autre liaison sur une AC de l’arbre refuse toujours la suppression, et le dialogue la nomme. La CRL et le répondeur OCSP de ces AC s’arrêtent, les certificats valides sont supprimés sans être révoqués (si les parties de confiance doivent cesser de s’y fier, révoquez l’AC du sommet auprès de son parent avant de supprimer, car elle ne peut plus l’être ensuite, ou retirez-la des magasins de confiance), et chaque suppression a sa propre entrée d’audit. Les certificats encore valides d’une AC en mode CA/Browser Forum font exception : ils sont révoqués d’abord, chacun par la révocation habituelle, pour le motif choisi dans le dialogue (Cessation d’activité par défaut), et restent révoqués si la suppression échoue ensuite. Les certificats suspendus d’une telle AC sont révoqués définitivement. Ces révocations sont les vôtres : il faut write:certificates sur chacune de ces AC, et une politique qui exige une approbation pour révoquer refuse la suppression, sauf pour un administrateur : demandez d’abord les révocations par le circuit d’approbation, puis supprimez. Une clé conservée dans un HSM y reste. La barre de sélection supprime sans cette option.

Dans la vue liste, cochez plusieurs autorités et utilisez **Supprimer** dans la barre de sélection (delete:cas sur toutes les AC) pour les supprimer en une action ; **Exporter PEM** télécharge leurs certificats. Les AC filles partent avant leurs parentes : une racine s’en va avec les intermédiaires cochées avec elle. Un rapport nomme chaque autorité refusée par le serveur, avec son motif.

Supprimer une AC dont la clé est dans un HSM ne détruit jamais cette clé : elle reste dans le module, où elle peut encore signer, et une autre AC peut l’utiliser. Pour la détruire, supprimez-la sur la page **HSM**.

## AC adossées HSM

UCM peut stocker la clé de signature d’une AC sur un module matériel de sécurité (HSM) externe au lieu de la base de données chiffrée locale. C’est l’option recommandée pour les AC racines et intermédiaires en production.

### Quand l’utiliser
- Exigences de conformité (FIPS 140-2/3, eIDAS, Critères communs)
- Défense en profondeur : les clés ne peuvent pas être exfiltrées même si l’hôte UCM est compromis
- Gestion centralisée des clés sur plusieurs outils PKI

### Prérequis
1. Ouvrez **HSM** et configurez un fournisseur (PKCS#11 / OpenBao / etc.)
2. Vérifiez que le fournisseur est **Actif** et **Connecté**

### Étape par étape
1. Ouvrez **Créer une AC**
2. Renseignez le sujet et la validité comme d’habitude
3. Dans **Stockage de la clé**, basculez de *Local* à **HSM**
4. Choisissez le fournisseur HSM
5. Choisissez un mode de clé :
   - **Générer une nouvelle clé** : fournissez une étiquette (lettres/chiffres/_/-) et choisissez l’algorithme (RSA-2048/3072/4096 ou EC-P256/P384/P521, RSA-3072 par défaut ; Brainpool sur PKCS#11, ML-DSA sur les fournisseurs listés dans la page HSM)
   - **Utiliser une clé existante** : choisissez une clé de signature inutilisée déjà présente sur le HSM
6. Validez. UCM crée le certificat d’AC et le lie à la clé HSM.

### Limitations
- Les clés privées adossées HSM **ne peuvent pas être exportées**. Les options d’export PKCS#12, JKS et clé seule sont masquées pour les AC HSM. Seul le certificat (PEM/DER/P7B) peut être exporté.
- Il n’y a **pas de migration en place** entre Local et HSM. Pour « déplacer » une AC locale existante sur un HSM, créez une nouvelle AC sur le HSM et réémettez les certificats.
- Les clés existantes proposées dans *Utiliser une clé existante* sont filtrées sur les clés asymétriques de signature non encore liées à une autorité, X.509 ou SSH : une clé HSM sert une seule autorité.
- Créer une AC sur une clé HSM exige la permission \`read:hsm\` en plus de \`write:cas\` ; sans elle, le choix **HSM** est désactivé.

## Mode hors ligne

Sortez la clé de signature d’une AC de l’usage runtime sans supprimer l’AC. Le certificat, la chaîne et la dernière CRL restent servis ; les opérations de signature (signer un CSR, émettre un certificat, renouveler, nouvelles CRL) sont bloquées. L’OCSP répond via un répondeur délégué, sinon uniquement depuis les réponses déjà en cache, jusqu’à leur nextUpdate.

C’est la façon standard de protéger une AC racine entre des cérémonies rares, tout en gardant son ancre de confiance et son infrastructure de révocation en ligne.

### Deux modes

**Protégée par mot de passe** : la clé privée reste en base de données UCM, chiffrée (PKCS#8) avec un mot de passe que vous choisissez. Pour remettre l’AC en ligne, cliquez sur **Restaurer** et ressaisissez le mot de passe. Rapide et pratique ; la sécurité dépend de la robustesse du mot de passe et de la non-compromission d’UCM.

**Exportée en fichier** : la clé privée est exportée en fichier PEM chiffré par mot de passe téléchargé une fois. La clé est ensuite **retirée de la base**. Pour remettre l’AC en ligne, cliquez sur **Restaurer**, téléversez le fichier et saisissez le mot de passe. C’est l’option la plus forte (vrai air-gap) mais vous êtes pleinement responsable du fichier : si vous le perdez, la clé est irrécupérable.

### Règles de mot de passe
Le mot de passe suit la politique de complexité standard UCM : longueur minimale, mélange de classes de caractères, pas de séquences triviales. Mêmes règles que les mots de passe utilisateurs.

### Étape par étape. Mettre hors ligne
1. Ouvrez l’AC dans le panneau de détail
2. Cliquez sur **Mettre hors ligne**
3. Lisez jusqu’à quand vaut la CRL de l’AC. UCM ne peut pas en signer tant que l’AC est hors ligne : une fois échue, les clients qui vérifient la révocation peuvent refuser ce que l’AC a émis. Si elle arrive à échéance avant votre prochaine cérémonie, ou s’il n’y en a aucune, choisissez 90, 180 ou 365 jours et cliquez sur **Publier la CRL**. Puis cliquez sur **Continuer**
4. Choisissez un mode (*Protégée par mot de passe* ou *Exportée en fichier*)
5. Saisissez le mot de passe deux fois
6. Confirmez. Pour *Exportée en fichier*, la clé chiffrée est téléchargée immédiatement : stockez-la en sécurité.

### Étape par étape. Restaurer
1. Ouvrez l’AC hors ligne dans le panneau de détail
2. Cliquez sur **Restaurer**
3. Saisissez le mot de passe
4. Pour *Exportée en fichier* : sélectionnez aussi le fichier de clé téléchargé précédemment
5. Confirmez. Les opérations de signature reprennent immédiatement, et UCM signe aussitôt la CRL de l’AC si des révocations ont été faites entre-temps.

### Effet sur les opérations
| Opération | En ligne | Hors ligne |
|---|---|---|
| Émettre un certificat | Autorisé | **Bloqué** |
| Signer un CSR | Autorisé | **Bloqué** |
| Renouveler un certificat émis | Autorisé | **Bloqué** |
| Servir la dernière CRL | Autorisé | Autorisé (téléversez-en une nouvelle signée auprès de la clé) |
| OCSP | Autorisé | Répondeur délégué, ou réponses en cache jusqu’à nextUpdate |
| Exporter le certificat / la chaîne | Autorisé | Autorisé |
| Supprimer l’AC | Autorisé | Autorisé |

> ⚠ Les mots de passe du mode hors ligne ne sont **pas récupérables**. Stockez-les dans votre coffre-fort avant de confirmer. Mot de passe perdu = AC inutilisable = réémission complète de la hiérarchie subordonnée.

## Faire reconnaître la racine

Un appareil accepte les certificats de votre PKI dès qu’il fait confiance à votre racine. N’installez que le certificat racine : jamais une intermédiaire, que les serveurs envoient, et jamais une clé privée.

1. Ouvrez l’AC racine, puis **Autres actions** (⋯) › **Exporter**, et prenez le certificat au format PEM. Si un système demande un fichier \`.crt\`, renommez-le
2. Relevez l’empreinte SHA-256 dans les détails de l’AC
3. Comparez-la sur chaque appareil avant d’accepter. Transmettez-la par un autre canal que le fichier : qui fait faire confiance à une autre racine sur un appareil peut se faire passer pour n’importe quel site

### Windows
- **Un ordinateur**, dans une invite de commandes ouverte en tant qu’administrateur : \`certutil -addstore -f Root root.crt\`
- **Un domaine** : dans Gestion de stratégie de groupe, modifiez une stratégie liée aux ordinateurs, ouvrez **Configuration ordinateur › Stratégies › Paramètres Windows › Paramètres de sécurité › Stratégies de clé publique**, puis importez le fichier sous **Autorités de certification racines de confiance**. Les ordinateurs le reçoivent à la prochaine actualisation de leurs stratégies, ou tout de suite avec \`gpupdate /force\`

Edge et Chrome lisent ce magasin.

### Firefox
Sous Windows et macOS, les versions récentes acceptent les racines qu’un administrateur a installées dans le système. Ailleurs : **Paramètres › Vie privée et sécurité › Certificats › Afficher les certificats › Autorités › Importer**, et cochez la confiance pour les sites web. Pour de nombreux ordinateurs, utilisez la stratégie \`Certificates\` de Firefox.

### macOS
Importez le fichier dans **Trousseaux d’accès**, trousseau **Système**, ouvrez le certificat, puis **Se fier › Lors de l’utilisation de ce certificat : Toujours approuver**. Dans un terminal :

\`\`\`bash
sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain root.crt
\`\`\`

### iPhone et iPad
1. Ouvrez le fichier sur l’appareil, puis installez le profil qu’il apporte, dans **Réglages**
2. Activez la racine dans **Réglages › Général › Informations › Réglages des certificats**. Sans cette étape, elle est installée mais pas approuvée

Une racine envoyée par un outil de gestion des appareils (MDM) ne demande pas de seconde étape.

### Android
Dans **Paramètres**, cherchez **Certificat d’AC** (selon l’appareil, le libellé affiché est \`Certificat CA\`) et installez le fichier : l’emplacement dépend de la marque. Chrome l’accepte, mais beaucoup d’applications ignorent les racines qu’un utilisateur ajoute.

### Linux
Debian et Ubuntu (le nom du fichier doit finir par \`.crt\`) :

\`\`\`bash
sudo cp root.crt /usr/local/share/ca-certificates/
sudo update-ca-certificates
\`\`\`

RHEL et Fedora :

\`\`\`bash
sudo cp root.crt /etc/pki/ca-trust/source/anchors/
sudo update-ca-trust
\`\`\`

Firefox, Java et quelques autres programmes tiennent leur propre liste.

> ⚠ Une racine ne se révoque jamais : quand elle est retirée du service, ou sa clé exposée, supprimez-la de chaque appareil.

## Mode CA/Browser Forum

Une AC dans le mode CA/Browser Forum ne signe que des certificats de serveur TLS conformes aux Baseline Requirements (version 2.3.2). Chaque certificat que signe sa clé, par toutes les voies (formulaire d’émission, signature de CSR, renouvellement, approbation, ACME, EST, SCEP, certificat croisé, répondeur OCSP), est contrôlé puis analysé par pkilint avant la signature ; celui qui enfreint une exigence est refusé avec cette exigence et sa section, et rien n’est signé.

### Ce que le mode refuse
- Les certificats autres que de serveur TLS : client seul (mTLS), S/MIME, signature de code, horodatage, sans EKU
- L’inscription Windows (WSTEP) : l’extension de modèle Microsoft sort du profil des certificats d’abonné
- Une clé générée par UCM, quelle que soit la voie qui l’apporte : la clé du formulaire d’émission, un renouvellement avec nouvelle clé, un CSR créé dans UCM, une clé d’AC ou de HSM, \`/serverkeygen\` d’EST. Envoyez un CSR dont le demandeur a généré la clé. Une clé privée importée ou téléversée appartient à l’abonné et n’est pas refusée. Une clé que UCM détenait déjà lors de la montée en 3.7 est présumée générée, son origine n’étant pas enregistrée avant : l’abonné envoie alors un CSR avec une nouvelle clé. **Renouveler** génère une nouvelle clé dans UCM et est refusé : un certificat d’une AC dans le mode se renouvelle en signant une nouvelle CSR de l’abonné, et le formulaire d’émission choisit la CSR quand l’AC choisie est dans le mode
- Les clés faibles, les noms internes, les noms \`.onion\`, et les noms dont les enregistrements CAA ne nomment pas l’AC
- Une validité demandée au-delà du maximum de BR 6.3.2 ; une durée venue d’un modèle, d’un profil ou d’une valeur par défaut est plafonnée un jour en dessous, avec une notice
- Les signatures hors des profils de certificats des BR : aucun jeton d’horodatage signé par la clé d’une AC dans le mode, aucun certificat RA SCEP sous elle, et \`POST /api/v2/hsm/keys/{id}/sign\` répond \`409\` pour la clé HSM d’une AC, qui ne signe que par son AC
- Une sous-AC TLS laissée hors du mode : celle signée depuis une CSR, importée, ou dont le certificat en attente est installé sous une AC dans le mode y entre aussi, et publie sa CRL dès qu’elle détient sa clé ; celle qui ne peut pas la publier est refusée
- L’activation sur un certificat d’AC ou un certificat croisé révoqué sans motif que sa CRL publierait : le révoquer à nouveau avec son motif (\`POST /api/v2/cas/{id}/revoke\`, ou \`POST /api/v2/cas/{id}/cross-certificates/{xid}/revoke\` depuis l’AC que certifie le croisé) lui donne ce motif, sa date de révocation gardée, sous les mêmes politiques d’approbation

Le mode rend les certificats conformes ; la validation des domaines hors ACME et des identités (OV, IV, EV), la PC et la DPC, les audits et la protection de la clé de l’AC restent à la charge de l’opérateur.

### L’activer
1. Ouvrez l’AC, section **Mode CA/Browser Forum**, **Activer**
2. Lisez le contrôle préalable : blocages, avertissements et informations, chacun avec sa section des BR, son code et un lien vers le réglage qui le corrige (réglages généraux pour l’URL de base des protocoles, réglages ACME pour l’identité CAA, page CRL/OCSP pour les points de distribution et la CRL, réglages de sécurité pour la validité des réponses OCSP)
3. Corrigez les blocages et rouvrez **Activer**
4. Choisissez le type de validation par défaut (DV proposé), puis confirmez

La liste des AC et le panneau marquent alors l’AC **CA/B**. Le type de validation par défaut s’applique aux certificats dont le modèle n’en nomme aucun (ACME sans profil, EST, SCEP). **Désactiver** est refusé pour une AC subordonnée TLS d’une AC dans le mode (BR 1.1). Activer le mode ne modifie ni ne révoque rien de ce qui a été émis : le contrôle préalable compte les certificats actifs que le mode refuserait, et leur révocation (BR 4.9.1.1) est une décision de l’opérateur.

### Refus
Le formulaire d’émission, la signature de CSR, les renouvellements, les approbations (SCEP compris) et Créer une AC listent chaque violation avec sa section, son texte et son code. Une durée plafonnée et les avertissements de pkilint s’affichent en notices après l’émission.

### Listes Debian de clés faibles
UCM ne les livre pas (leur source ne déclare aucune licence) : il télécharge les sept fichiers d’un commit fixé quand une AC entre dans le mode, vérifie le SHA-256 de chacun et garde le résultat dans son dossier de données. Le premier contrôle préalable peut prendre une minute. Sans accès HTTPS sortant (un proxy est pris en compte), téléchargez les fichiers ailleurs, vérifiez-les avec le tableau du guide d’administration et copiez-les dans \`cabf/debian_weak_keys/\` du dossier de données, puis activez le mode. Sans les listes, l’activation est refusée, et une AC dans le mode ne signe rien.

### CAA, CRL et OCSP
L’AC vérifie CAA contre ses propres noms de domaine d’émetteur (identifiants CAA d’ACME, sinon l’hôte ACME public), jamais l’hôte que nomme une demande. La régénération automatique de la CRL reste active, CRL complètes seulement, valides 10 jours au plus (12 mois pour l’ARL d’une racine qui ne certifie que des AC), une nouvelle toutes les 94 heures au plus, jamais certificateHold. Les réponses OCSP sont valides 8 heures au moins.

### Créer une AC dans le mode
**Créer une AC** propose le mode pour une racine ; une AC subordonnée TLS d’une AC dans le mode y est aussi, et le formulaire le dit. L’AC exige une URL de base des protocoles en http et un nom de domaine d’émetteur CAA, publie sa CRL dès le départ et passe les blocages du contrôle préalable, sinon rien n’est créé. Pendant une mise à jour progressive en haute disponibilité, le mode attend qu’aucun nœud antérieur à 3.7 ne tourne.
`
  }
}