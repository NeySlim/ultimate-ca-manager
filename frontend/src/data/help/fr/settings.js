export default {
  helpContent: {
    title: 'Paramètres',
    subtitle: 'Configuration du système',
    overview: 'Configurez l’instance UCM : adresses, sécurité, connexion, e-mail et alertes, journaux, sauvegarde, base de données et mises à jour.',
    sections: [
      {
        title: 'Disposition de la page',
        content: 'Une section par écran. Le menu de gauche les liste en quatre groupes : Instance, Sécurité, Alertes et journaux, Maintenance (sur un téléphone, la liste Aller à la section). Le déploiement, le renouvellement automatique et tout ce qui touche à Windows ont leurs propres pages dans le groupe Enrôlement du menu.',
        items: [
          { label: 'Trouver un réglage', text: 'Le champ en haut trouve un réglage par son nom, sa section ou sa clé, et l’ouvre : une partie repliée s’ouvre sur le réglage trouvé. Les flèches choisissent, Entrée ouvre, Échap efface' },
          { label: 'Enregistrer', text: 'Une barre apparaît à la première modification, dans l’en-tête de la page, au-dessus du formulaire (en bas de la page sur un téléphone) : elle nomme ce qui a changé, avec Annuler les modifications et Enregistrer. Enregistrer, ou Entrée dans un champ, enregistre cette section. Les parties qui ont leur propre route (syslog, mTLS, alertes d’expiration) s’enregistrent ou sont refusées à part ; ce qui est refusé reste à l’écran avec sa raison' },
          { label: 'Quitter', text: 'Avec une modification en attente ou refusée, ouvrir une autre section ou une autre page, revenir en arrière ou fermer l’onglet pose d’abord la question : continuer la saisie, abandonner les modifications, ou enregistrer et quitter' },
          { label: 'Valeur refusée', text: 'Une valeur hors bornes (port hors de 1 à 65535, durée, serveur requis, adresse ou URL mal formée) est marquée sur son champ avec ce qui est attendu, et rien ne part tant qu’elle n’est pas corrigée' },
          { label: 'Actions propres', text: 'Un test, un import, une génération ou une liste (fournisseurs, webhooks, sauvegardes) agit aussitôt, sans la barre. Un test lit les valeurs enregistrées : enregistrez d’abord vos modifications' },
          { label: 'Liens', text: '/settings?tab=<section> ouvre une section. Les adresses des sections déplacées mènent à leur nouvelle page' },
        ]
      },
      {
        title: "Métriques Prometheus",
        content: "Endpoint /metrics optionnel exposant des compteurs (certificats, AC, planificateur, webhooks, ACME) au format Prometheus.",
        items: [
          { label: "Activation", text: "Définissez un jeton de métriques dans Paramètres › Général ; sans jeton, l’endpoint renvoie 404 (désactivé)" },
          { label: "Authentification", text: "Scrapez avec Authorization: Bearer <token>" },
          { label: "Compteurs", text: "ucm_certificates, ucm_certificate_authorities, ucm_scheduler_task_*, ucm_webhook_deliveries, ucm_acme_*" },
        ]
      },
      {
        title: "Vhost ACME public",
        content: "Paramètres › Général : nom d’hôte et port publics pour les URL du directory ACME derrière un reverse proxy.",
        items: [
          { label: "Admin", text: "admin.ucm.example.com, GUI et API (mTLS selon politique)" },
          { label: "ACME", text: "acme.ucm.example.com, /acme/* et /acme/proxy/* (sans mTLS client)" },
          { label: "TLS wildcard", text: "Nom concret (ex. acme.ucm.example.com). Un SAN *.ucm.example.com sur le certificat couvre le TLS admin et ACME, ne pas saisir *.ucm.example.com comme vhost" },
          { label: "Avant enregistrement", text: "DNS et TLS opérationnels pour le vhost ACME d’abord : les clients qui relisent le directory basculent les URL immédiatement, et les renouvellements échouent si le vhost est injoignable" },
          { label: "ID certificat TLS", text: "Métadonnée du certificat déployé sur le vhost ACME (ex. wildcard)" },
        ]
      },
      {
        title: "Historique de livraison des webhooks",
        content: "Chaque endpoint webhook conserve un journal de livraison avec statut, tentatives et nouvelle tentative manuelle.",
        items: [
          { label: "Statuts", text: "pending / delivered / failed, avec le dernier code HTTP et l’erreur" },
          { label: "Réessayer", text: "Remettre manuellement en file un événement échoué ou déjà livré" },
          { label: "Asynchrone", text: "Les livraisons partent d’une file durable avec backoff exponentiel (jusqu’à 5 tentatives)" },
        ]
      },
      {
        title: "Vue du planificateur",
        content: "Paramètres › Planificateur liste les tâches d’arrière-plan avec leur statut et leur dernière exécution.",
        items: [
          { label: "Tâches", text: "Vérifications d’expiration, rafraîchissement CRL, livraison webhooks, sauvegardes planifiées, renouvellement auto, etc." },
          { label: "Exécuter", text: "Déclencher n’importe quelle tâche à la demande" },
          { label: "Visibilité", text: "État en toutes lettres (réussie, en échec, sautée), dernière exécution, dernière durée et nombre d’exécutions par tâche ; sur un téléphone chaque tâche est une carte avec son bouton Exécuter" },
          { label: "Panneau de détail", text: "Une tâche s’ouvre depuis sa ligne dans le panneau de détail, qui montre toutes les colonnes de la liste, y compris celles qu’une fenêtre étroite replie, et son bouton Exécuter" },
          { label: "Processus du planificateur (v2.251)", text: "Les tâches s’exécutent dans un processus de planification dédié, lancé avec le service et relancé en quelques secondes après un plantage ou un rechargement : une tâche longue ne retarde ni les requêtes ni les workers. Il occupe environ 150 Mo de mémoire" },
          { label: "Statut périmé (v2.251)", text: "Quand le processus du planificateur n’a pas donné signe de vie depuis un moment, l’onglet avertit que le statut affiché peut être obsolète" },
          { label: "Tâches longues (v2.251)", text: "Exécuter attend jusqu’à 30 secondes le résultat. Une tâche encore en cours est alors signalée comme démarrée et toujours en cours, et son résultat apparaît à un rafraîchissement ultérieur" },
        ]
      },
      {
        title: "Sauvegardes planifiées",
        content: "Sauvegardes chiffrées et automatiques de la base de données, à cadence configurable et avec rétention.",
        items: [
          { label: "Cadence", text: "Quotidienne / hebdomadaire / mensuelle, ou Désactivée (déconseillé), qui arrête les sauvegardes programmées" },
          { label: "Rétention", text: "Les sauvegardes plus anciennes que le nombre de jours défini (30 par défaut) sont purgées" },
          { label: "Plafond de taille", text: "Un plafond en Mo pour toutes les archives (0 pour aucun) : les plus anciennes sont supprimées, chacune auditée, jusqu’à ce que le total passe dessous. La rétention ne supprime jamais, sur un nœud seul, l’archive la plus récente qui correspond à son enregistrement de validation, jusqu’à 2 archives sans enregistrement de validation et le minimum conservé, et en HA le minimum conservé : le total peut rester au-dessus du plafond, ce qui est signalé. Une sauvegarde manuelle ne supprime rien. Réglages > Sauvegarde affiche la place occupée" },
          { label: "Chiffrement", text: "Les sauvegardes sont chiffrées avec le mot de passe de sauvegarde configuré. Activer la planification en demande un, et Effacer le mot de passe désactive aussi la planification ; une planification restée active sans mot de passe ne produit aucune archive, et la section le signale tant qu’aucun n’est défini" },
          { label: "Haute disponibilité", text: "En HA, les archives sont stockées dans PostgreSQL : chaque nœud les liste, avec le nœud qui les a écrites, et les télécharge, et la rétention s’exécute sur le leader. Elles disparaissent avec la base : téléchargez celles que vous gardez hors du cluster, et sauvegardez PostgreSQL avec ses propres outils" },
          { label: "Dérivation de clé", text: "Automatique (Argon2id si disponible, PBKDF2 en mode FIPS), PBKDF2-HMAC-SHA256 ou Argon2id. Les archives écrites avec Argon2id ne peuvent pas être restaurées sur une instance en mode FIPS" },
        ]
      },
      {
        title: "Sauvegarde manuelle",
        items: [
          { label: "En tâche de fond", text: "Créer une sauvegarde s’exécute sur le serveur : la fenêtre montre quelle partie de la base est exportée et propose de télécharger l’archive quand elle est prête. Une sauvegarde finie en 25 secondes se télécharge aussitôt, comme avant. Fermer la fenêtre ou recharger la page ne l’arrête pas : Créer une sauvegarde la montre de nouveau" },
          { label: "Annuler", text: "Annuler la sauvegarde l’arrête entre deux parties de l’export : aucune archive n’est gardée et son fichier temporaire est supprimé" },
          { label: "Une à la fois", text: "Une seule sauvegarde manuelle s’exécute à la fois sur toute l’installation, cluster HA compris : une seconde est refusée (409) et nomme celle en cours. Une sauvegarde qui trouve le verrou de sauvegarde tenu par une sauvegarde programmée ou une restauration attend jusqu’à 15 secondes, puis est refusée (409)" },
        ]
      },
      {
        title: 'Restauration (v2.251)',
        items: [
          { label: "Remplacer ou fusionner", text: "Restaurer depuis une sauvegarde remplace les données d’ici par celles de l’archive et supprime ce que l’archive ne contient pas ; l’entrée d’audit liste ce qui a été supprimé. L’API accepte aussi mode=merge, qui ajoute l’archive aux données d’ici" },
          { label: "Bilan et taille", text: "Le sélecteur accepte les tailles d’archive que le serveur accepte : il lit l’en-tête de l’archive pour appliquer le plafond de son format avant l’envoi, laisse au serveur un fichier qu’il ne reconnaît pas, et montre la progression de l’envoi. Quand la restauration se termine avec quelque chose à faire, un bilan reste affiché jusqu’à sa fermeture : ce qui a été restauré, puis une liste À faire avec une ligne par avertissement (sections non restaurées, AC dont la CRL n’a pu être signée, secrets à ressaisir, liaisons de déploiement ramenées à la chaîne automatique) et l’état du redémarrage. Sans rien à faire, la page se recharge après deux secondes. Une archive sans données ne restaure rien, et le bilan le dit. Il est conservé avec la tâche de fond de la restauration ; la restauration elle-même est consignée dans le journal d’audit" },
          { label: "Verrou partagé", text: "Sauvegardes et restaurations partagent un même verrou : une restauration est refusée (409) pendant une sauvegarde, et une sauvegarde manuelle attend la fin d’une restauration en cours" },
          { label: "Mode HA", text: "En mode HA, une restauration lancée depuis n’importe quel nœud fait d’abord refuser les écritures à tous les nœuds (503), sortis de la rotation du répartiteur jusqu’à sa fin ; elle est refusée, avec le nom du nœud, quand un nœud ne l’a pas acquittée en 30 s. Les nœuds redémarrent ensuite un par un, et chacun sert l’état restauré après son redémarrage" },
          { label: "Limite de téléversement", text: "Une archive créée depuis la 3.0 est restaurée par morceaux et n’a pas de limite de taille, sauf si BACKUP_MAX_ARCHIVE_MB en fixe une. Une archive plus ancienne est acceptée jusqu’à BACKUP_MAX_UPLOAD_MB (512 Mo par défaut). Les deux se règlent dans l’environnement du serveur et un refus nomme son paramètre. Un reverse proxy placé devant UCM conserve sa propre limite de corps de requête" },
          { label: "Contenu d’une archive", text: "Les archives incluent les orders du client ACME, les demandes d’approbation et les demandes de récupération de clé. Restaurer une archive écrite avant cette version laisse ces lignes ici telles quelles" },
          { label: "Mêmes noms", text: "Un fournisseur DNS, un compte AC ACME ou un webhook dont le nom est déjà porté par une autre ligne ici est restauré sous « name (2) », et le résultat de restauration renvoyé par l’API le liste" },
          { label: "Identifiants et historique", text: "Un remplacement dont le journal d’audit vient de l’archive, ou qui restaure cette même base, rend à chaque certificat et à chaque AC son identifiant d’archive : les entrées d’audit qui le nomment sont bien les siennes. Un identifiant tenu ici par une autre ligne donne un identifiant neuf, nommé dans la liste À faire. Une entrée d’audit restaurée dont l’identifiant n’est pas celui de son objet ici (venue d’une autre installation, ou après un tel identifiant neuf) est marquée : l’historique de l’objet qui porte cet identifiant ici la laisse de côté, et Inspecter le certificat ou Voir l’autorité y est désactivé" },
          { label: "Paramètres qui désignent une ligne", text: "Les AC émettrices SCEP et ACME, les répondeurs OCSP et paramètres similaires suivent les lignes archivées. Depuis une archive plus ancienne restaurée sur une autre installation, ils sont vidés et doivent être choisis de nouveau" },
          { label: "Restauration en arrière-plan", text: "La restauration se déroule en arrière-plan, dans le processus du planificateur. Au-delà de 25 secondes, la boîte de dialogue montre son avancement et un bouton Annuler la restauration, qui ne restaure rien tant que la restauration n’est pas validée. Pendant qu’elle tourne, toute écriture est refusée (503), sur un seul nœud comme en HA, et les lectures, l’OCSP et les CRL restent servis. Sur un seul nœud avec SQLite, pendant que la restauration écrit les lignes de l’archive, sa transaction tient la base : seuls l’avancement, le bouton Annuler et les contrôles de santé répondent alors, toute autre requête reçoit 503 avec Retry-After et l’OCSP répond tryLater. Elle se termine en fermant toutes les sessions : la boîte de dialogue demande de se reconnecter, et le bilan s’affiche après la reconnexion. Une connexion refusée entre-temps (503 ; en HA jusqu’au redémarrage de ce nœud) est retentée seule par la page de connexion, après le délai demandé par le serveur, et un bouton Réessayer maintenant la retente aussitôt. Une connexion par clé de sécurité n’est jamais retentée seule : Réessayer maintenant redemande la clé. Rien d’autre ne tourne à côté d’une restauration : une sauvegarde ou une vérification lancée pendant ce temps est refusée (409). Une restauration validée qui n’a pas pu se terminer le dit dans un message qui reste affiché jusqu’à sa fermeture : redémarrez l’application avant de l’utiliser" },
        ]
      },
      {
        title: "Mises à jour automatiques (v2.215)",
        content: "Paramètres › Mises à jour : vérification quotidienne en arrière-plan des nouvelles versions, et installation sans surveillance optionnelle.",
        items: [
          { label: "Canal", text: "« Versions stables » ne suit que les releases finales ; « Versions candidates » n’accepte en plus que les versions rcN, jamais les alpha/bêta" },
          { label: "Notification", text: "Une version nouvellement disponible déclenche l’événement webhook/e-mail system.update_available, une fois par version" },
          { label: "Versions majeures", text: "Les mises à jour restent dans la version majeure installée, sur les deux canaux. La dernière version finale de la version majeure suivante (installée + 1) est proposée à part, avec son propre bouton Mettre à niveau et une confirmation ; les mises à jour automatiques ne l’installent jamais, et system.update_available est émis une fois par version majeure proposée, avec major_upgrade positionné" },
          { label: "Installation auto", text: "Désactivée par défaut. Une fois activée, UCM télécharge, vérifie et installe la mise à jour à l’heure choisie, puis redémarre, installations DEB/RPM uniquement" },
          { label: "Somme de contrôle", text: "Une installation sans surveillance exige le SHA256 publié de la release pour vérification ; une installation manuelle vérifie aussi dès qu’une somme de contrôle est publiée" },
          { label: "Docker", text: "Les conteneurs ne peuvent pas se mettre à jour eux-mêmes, la vérification et la notification fonctionnent toujours ; récupérez la nouvelle image pour mettre à jour" },
          { label: 'Mode HA', text: 'En mode HA sur DEB/RPM, Installer la mise à jour et l’installation auto mettent les nœuds à jour un par un ; le nœud suivant démarre quand le précédent est revenu sur la nouvelle version. L’écran montre les nœuds terminés, le nœud en cours et le nœud où l’opération s’est arrêtée avec la raison ; Reprendre continue à partir de là. Docker et Kubernetes laissent cela à l’orchestrateur' },
          { label: 'Popup post-mise à jour', text: 'Optionnel (v2.217) : affiche une fois les notes de version après l’installation d’une mise à jour, par utilisateur. Désactivé par défaut' },
        ]
      },
      {
        title: "HSTS (Strict Transport Security)",
        content: "Politique HSTS configurable par l’opérateur afin que les instances utilisant des certificats auto-signés lors de la configuration initiale puissent s’exclure entièrement.",
        items: [
          { label: "Défaut", text: "HSTS activé, includeSubDomains, max-age 1 an (rétrocompatible)" },
          { label: "Désactivation", text: "Désactiver pour les instances avec certificats auto-signés lors de la configuration initiale (évite le verrouillage navigateur)" },
          { label: "Variable d’env.", text: "UCM_HSTS_ENABLED, UCM_HSTS_INCLUDE_SUBDOMAINS, UCM_HSTS_MAX_AGE dans /etc/ucm/ucm.env priment sur la base" },
          { label: "Sous-domaines", text: "Retirer includeSubDomains lorsque les sous-domaines hébergent des services distincts avec leurs propres certificats" },
        ]
      },
      {
        title: 'Catégories',
        items: [
          { label: 'Général', text: 'Adresse publique, dates et heures, état du service ; repliés : les adresses inscrites dans les certificats et ACME, les métriques Prometheus et, avec read:audit, les derniers enregistrements des réglages' },
          { label: 'Apparence', text: 'Famille et mode du thème, thème de l’instance, mode bureau' },
          { label: 'E-mail et alertes', text: 'Serveur SMTP, identifiants, éditeur de modèle d’e-mail et notifications d’alerte d’expiration. Prend en charge OAuth2 (XOAUTH2) pour Gmail, Outlook.com et Microsoft 365 en plus de l’authentification historique par mot de passe. Les alertes d’expiration activées demandent au moins un destinataire ; tant qu’une configuration enregistrée n’en a aucun, la section indique qu’aucun e-mail n’est envoyé, et Vérifier maintenant aussi. Les AC ont leurs propres jours d’alerte' },
          { label: 'Sécurité', text: 'Connexion et sessions (inactivité, durée, verrouillage, 2FA), politique de mot de passe, chiffrement des clés privées, anomalies ; repliés : liste d’accès administrateur, mTLS, HSTS, OCSP et révocation, récupération de clé, clé de session' },
          { label: 'Authentification unique', text: 'Intégration d’authentification unique SAML 2.0, OAuth2/OIDC et LDAP' },
          { label: 'Sauvegarde', text: 'Si une sauvegarde existe et de quand date la dernière, puis en créer une ou restaurer depuis un fichier ; la planification et les archives stockées sont dessous' },
          { label: 'Hors sauvegarde', text: 'Les clés détenues dans un HSM, qui restent dans le module, et le journal d’audit. Les archives sont conservées sur ce serveur et sont perdues avec lui : téléchargez celles que vous gardez vers un autre emplacement' },
          { label: 'Audit et export du journal', text: 'Rétention des journaux, transfert syslog et nom d’hôte envoyé' },
          { label: 'Base de données', text: 'Backend actif (SQLite ou PostgreSQL natif), taille, nombre de tables, interface de migration bidirectionnelle avec contrôles de sécurité' },
          { label: "Schéma PostgreSQL (v2.251)", text: "Une URL PostgreSQL dont le search_path désigne un schéma autre que public est prise en charge : le contrôle d’intégrité compte les tables de ce schéma, et une migration vers lui réaligne ses séquences" },
          { label: 'HTTPS', text: 'Certificat TLS pour l’interface web UCM. Le certificat appliqué est mémorisé et réappliqué lors de son renouvellement (v2.217) ; le certificat lié est affiché avec un bouton pour le délier et ne plus suivre les renouvellements (v2.218). Un renouvellement par protocole dont UCM ne détient pas la clé laisse HTTPS sur le certificat précédent et le signale, jusqu’à l’import de la clé du certificat renouvelé. Un certificat choisi est comparé aux noms par lesquels cette interface est atteinte (l’adresse dans le navigateur, l’URL de base, UCM_FQDN ou FQDN) : un nom que son nom alternatif du sujet ne couvre pas est indiqué sous le sélecteur, et Appliquer le certificat sélectionné demande une seconde confirmation, Appliquer quand même, qui précise, si HSTS est activé, que les navigateurs refuseront la connexion ; rien n’est vérifié derrière un proxy inverse' },
          { label: 'Mises à jour', text: 'Vérifier les nouvelles versions, voir le journal des modifications, vérification quotidienne planifiée avec installation sans surveillance en opt-in (DEB/RPM)' },
          { label: 'Webhooks', text: 'Webhooks HTTP pour les événements de certificat (émission, révocation, expiration) : URL de LAN interne autorisées, IP de métadonnées cloud bloquées. Authentification sortante optionnelle : Bearer, Basic, API key ou en-tête personnalisé' },
          { label: 'Filtre d’AC', text: 'Un webhook limité à une AC ne reçoit que les événements de cette AC. Les événements liés à aucune AC sont écartés' },
          { label: 'Contenu personnalisé', text: 'Un webhook peut envoyer le corps JSON que son destinataire attend : un modèle avec l’événement, un résumé lisible et tout champ de l’événement' },
          { label: "Noms de webhooks uniques (v2.251)", text: "Un nom de webhook déjà utilisé est refusé (409), à la création comme au renommage. La mise à jour a renommé les doublons existants « name (2) », « name (3) », du plus ancien au plus récent" },
          { label: 'Mises à jour et à propos', text: 'Informations système, Liens & Ressources et le lien Soutenir UCM mènent à Ko-fi (les administrateurs voient aussi une carte Ko-fi masquable une fois par version d’UCM). Avec admin:system, Vérifier la préparation à FIPS liste ce que le mode FIPS refuserait sur cette instance, avec un remède pour chacun, et ne modifie rien' },
          { label: 'Profils de conformité', text: "Dans Mises à jour et à propos, avec admin:system : Vérifier le profil liste ce qu’ANSSI, BSI ou EU ACM (règles alignées sur un texte de référence) refuserait ou déconseillerait sur cette instance, sans rien modifier. Avec admin:settings, Profil par défaut des nouvelles AC définit le profil reçu par une AC quand aucun n’est choisi ; les AC existantes ne changent pas" },
        ]
      },
      {
        title: 'SMTP OAuth2 (XOAUTH2)',
        content: 'Authentification OAuth2 moderne pour le mail sortant, remplaçant les flux app-password historiques que Microsoft et Google déprécient :',
        items: [
          { label: 'Gmail', text: 'Configurer un client OAuth2 Google Cloud avec le scope https://mail.google.com/' },
          { label: 'Microsoft 365 / Outlook.com', text: 'Enregistrer une application Azure AD avec la permission déléguée SMTP.Send' },
          { label: 'Jetons de rafraîchissement', text: 'UCM stocke le jeton de rafraîchissement et renouvelle les jetons d’accès automatiquement avant chaque envoi' },
          { label: 'Repli', text: 'L’authentification par mot de passe reste supportée si OAuth2 n’est pas configuré' },
        ]
      },
    ],
    tips: [
      'Regardez le pied du menu latéral pour vérifier que le service répond',
      'Testez les paramètres SMTP avant de vous fier aux notifications par e-mail',
      'Personnalisez le modèle d’e-mail avec votre marque à l’aide de l’éditeur HTML/Texte intégré',
      'Programmez des sauvegardes automatiques pour les environnements de production',
      'Le basculement SQLite ↔ PostgreSQL est bidirectionnel : l’UI exécute des contrôles de sûreté (driver chargé, cible joignable, cible vide) avant migration',
    ],
    warnings: [
      'Le changement du certificat HTTPS recharge l’écoute TLS sans redémarrage, en conteneur aussi (HA : redémarrage progressif)',
      'La modification des paramètres de sécurité peut verrouiller les utilisateurs : vérifiez l’accès avant d’enregistrer',
    ],
  },
  helpGuides: {
    title: 'Paramètres',
    content: `
## Vue d’ensemble

Configuration de tout le système, une section par écran. Une modification est enregistrée par le bouton Enregistrer de sa section ; quitter avec des modifications en attente pose d’abord la question.

## Général

- **URL de base** : URL HTTPS canonique de l’interface d’administration et de l’API ; les autres noms d’hôte et IP y sont redirigés. Les e-mails de réinitialisation de mot de passe pointent vers elle, sinon vers le FQDN du serveur (\`UCM_FQDN\`) ; sans l’un ni l’autre, la page de connexion masque Mot de passe oublié et la réinitialisation est refusée
- **URL de base protocole** : URL de base écrite dans les adresses CDP et OCSP ; utilisez http:// pour éviter les boucles de vérification TLS, ou laissez vide pour utiliser l’URL de base
- **Port HTTP protocole** : Port HTTP simple qui sert CDP et OCSP, et SCEP quand son option Servir en HTTP simple est activée ; 0 le désactive, un changement nécessite un redémarrage
- **Vhost ACME public** : Nom d’hôte concret dans les URL du directory ACME (ex. \`acme.ucm.example.com\`, pas \`*.ucm.example.com\`). Un **SAN de certificat TLS** wildcard \`*.ucm.example.com\` couvre à la fois \`admin.ucm.example.com\` et \`acme.ucm.example.com\`. Configurez le DNS et le TLS du vhost ACME **avant** d’enregistrer : les clients qui relisent le directory basculent immédiatement d’URL.

## Apparence

- **Thème** : Thème de l’instance, ou l’une des sept familles (Atelier, Aurore, Sunset, Métal, Verre, Encre, Phosphore), pour votre compte
- **Mode** : Clair, Sombre ou Système (suit la préférence du système d’exploitation)
- **Forcer le mode bureau** : Désactiver la disposition mobile responsive
- **Thème de l’instance** : La famille et le mode de tout compte qui n’a pas choisi les siens, et de la page de connexion : donnez à un serveur de laboratoire un thème à lui, il se reconnaît d’un coup d’œil. Le modifier demande la permission write:settings

## E-mail et alertes

Configurez SMTP pour les notifications par e-mail (alertes d’expiration, invitations d’utilisateurs) :
- **Hôte SMTP** et **Port**
- **Nom d’utilisateur** et **Mot de passe**
- **Chiffrement** : Aucun, STARTTLS ou SSL/TLS
- **Adresse d’expédition** : Adresse e-mail de l’expéditeur
- **Type de contenu** : HTML, texte brut ou les deux
- **Destinataires des alertes** : Une ou plusieurs adresses séparées par des virgules ; une adresse invalide est signalée sous le champ et n’est pas gardée

Cliquez sur **Tester** pour envoyer un e-mail de test et vérifier la configuration.

### Éditeur de modèle d’e-mail

Cliquez sur **Modifier le modèle** pour ouvrir l’éditeur de modèle, un dialogue large où la source est à côté de son aperçu en direct (sur un écran large seulement) :
- **HTML** : modifiez le modèle d’e-mail HTML ; l’aperçu à droite suit la saisie
- **Texte brut** : modifiez la version texte brut pour les clients e-mail qui ne prennent pas en charge HTML
- Les variables du format choisi sont listées au-dessus de la source : \`{{title}}\`, \`{{content}}\`, \`{{datetime}}\`, \`{{instance_url}}\`, et \`{{logo}}\` et \`{{title_color}}\` en HTML
- **Réinitialiser**, présent pour un modèle personnalisé, restaure le modèle UCM intégré après confirmation
- **Enregistrer** garde les deux versions ; **Fermer** ou Échap quitte sans enregistrer

### Alertes d’expiration

Lorsque SMTP est configuré, activez les alertes automatiques d’expiration de certificats :
- Basculez les alertes on/off
- Sélectionnez les seuils d’avertissement (90j, 60j, 30j, 14j, 7j, 3j, 1j)
- Lancez **Vérifier maintenant** pour déclencher une analyse immédiate
- **Jours d’alerte avant expiration des AC** : les AC ont leurs propres jours, de 365 à 1. Une AC n’est annoncée qu’aux jours plus courts que sa durée de vie, et les AC échéant ensemble partagent un seul message
- Une adresse que le serveur de messagerie refuse est de nouveau tentée au passage suivant. **Vérifier maintenant** la nomme
- **Ignorer les certificats émis par ACME** : exclut les certificats émis par le serveur ACME d’UCM, que leurs clients renouvellent ; désactivé par défaut

## Sécurité

### Politique de mot de passe
- Longueur minimale (6-32 caractères)
- Exiger majuscules, chiffres, caractères spéciaux

### Gestion de session
- Déconnexion après inactivité (minutes) et durée de session (heures, quelle que soit l’activité). Une durée hors bornes déjà enregistrée est lue comme la valeur acceptée la plus proche, ou comme la valeur par défaut, et le journal système nomme le réglage

### Verrouillage de compte
- Max tentatives de connexion et durée de verrouillage : ils verrouillent le compte, pas l’adresse IP

### Liste d’accès administrateur
Limiter l’interface web et l’API de gestion aux adresses IP et réseaux CIDR listés ; les protocoles PKI restent accessibles de partout. Voir le guide des paramètres de sécurité.

### Application de la 2FA
Exiger que tous les utilisateurs activent l’authentification à deux facteurs.

### Chiffrement des clés privées
Chiffrez toutes les clés privées stockées en base de données avec AES-128 (Fernet, avec HMAC-SHA256), protégées par un fichier de clé maître. La section affiche l’état du chiffrement et les compteurs de clés **chiffrées / non chiffrées**. Deux variables d’environnement opt-in rendent l’absence de clé fatale au démarrage : \`UCM_REQUIRE_DB_ENCRYPTION_KEY\` (chiffrement des secrets d’intégration) et \`UCM_REQUIRE_KEY_ENCRYPTION\` (chiffrement des clés privées).
Une nouvelle installation crée la clé maître à son premier démarrage (dans un conteneur, seulement si \`/etc/ucm\` est un volume à part) ; la section Sécurité des Paramètres affiche l’état du chiffrement, et la Vue d’ensemble affiche une bannière tant qu’aucune clé n’est chargée.

> 💡 Les paramètres sensibles (session, verrouillage, HSTS, URL publique, serveur et compte SMTP, modèle d’e-mail, politique de mot de passe) exigent la permission **admin:settings** : les champs sont verrouillés pour les opérateurs.

> ⚠ Une liste qui n’inclut pas votre propre adresse est refusée. Si vous perdez tout de même l’accès, définissez \`UCM_ADMIN_ALLOWLIST_DISABLE=1\` et redémarrez UCM.

## SSO (Authentification unique)

### SAML 2.0
- Fournissez à votre IDP l'**URL de métadonnées SP** : \`/api/v2/sso/saml/metadata\`
- Ou configurez manuellement : téléversez/liez le XML de métadonnées IDP, configurez l’Entity ID et l’URL ACS
- Mappez les attributs IDP aux champs utilisateur UCM (nom d’utilisateur, e-mail, rôle)

### OAuth2 / OIDC
- URL d’autorisation et URL de jeton
- Client ID et Client Secret
- URL d’info utilisateur (pour la récupération d’attributs)
- Scopes (openid, profile, email)
- Création automatique d’utilisateurs à la première connexion SSO

### LDAP
- Nom d’hôte du serveur, port (389/636), bascule SSL
- DN de liaison et mot de passe (compte de service)
- DN de base et filtre utilisateur
- Mappage d’attributs (nom d’utilisateur, e-mail, nom complet)

> 💡 Gardez toujours un compte admin local comme repli en cas de panne SSO.

## Sauvegarde

### Sauvegarde manuelle
Cliquez sur **Créer une sauvegarde** pour générer un instantané de la base de données. Il contient les certificats, les AC, les clés privées qu’UCM stocke, les utilisateurs et les paramètres. Il ne contient pas les clés conservées dans un HSM, qui restent dans le module, ni le journal d’audit et les autres tables d’historique. Son mot de passe se saisit deux fois : sans lui, l’archive ne pourra jamais être ouverte.

Une sauvegarde manuelle s’exécute sur le serveur : la fenêtre montre son avancement, peut l’annuler (aucune archive n’est gardée) et propose de télécharger l’archive quand elle est prête ; fermer la fenêtre ou recharger la page ne l’arrête pas. Une seule sauvegarde manuelle s’exécute à la fois sur toute l’installation.

Les archives sont conservées sur ce serveur et sont perdues avec lui : téléchargez celles que vous gardez vers un autre emplacement.

### Sauvegarde programmée
Configurez des sauvegardes automatiques :
- Fréquence (quotidienne, hebdomadaire, mensuelle, ou désactivée, déconseillé, qui arrête les sauvegardes programmées)
- Rétention en jours : les sauvegardes plus anciennes sont purgées (30 par défaut)
- **Dérivation de clé** : Automatique (Argon2id si disponible, PBKDF2 en mode FIPS), PBKDF2-HMAC-SHA256 ou Argon2id. Les archives écrites avec Argon2id ne peuvent pas être restaurées sur une instance en mode FIPS

### Restauration
**Restaurer depuis un fichier** prend un fichier de sauvegarde et remet UCM dans son état. Le rapport dit ce qui est revenu et ce qui reste à faire ; le reste est replié.

- Sauvegardes et restaurations partagent un même verrou : une restauration est refusée (409) pendant une sauvegarde, et une sauvegarde manuelle attend la fin d’une restauration en cours
- En mode HA, une restauration lancée depuis n’importe quel nœud fait d’abord refuser les écritures à tous les nœuds (503), sortis de la rotation du répartiteur jusqu’à sa fin ; elle est refusée, avec le nom du nœud, quand un nœud ne l’a pas acquittée en 30 s. Les nœuds redémarrent ensuite un par un, et chacun sert l’état restauré après son redémarrage
- Une archive créée depuis la 3.0 est restaurée par morceaux, sans limite de taille sauf si \`BACKUP_MAX_ARCHIVE_MB\` en fixe une ; une archive plus ancienne est acceptée jusqu’à \`BACKUP_MAX_UPLOAD_MB\` (512 Mo par défaut). Les deux se règlent dans l’environnement du serveur ; un reverse proxy placé devant UCM conserve sa propre limite de corps de requête
- La restauration se déroule en arrière-plan : au-delà de 25 secondes, sa boîte de dialogue la suit et peut l’annuler jusqu’à sa validation ; pendant ce temps toute écriture est refusée (503), sur un seul nœud aussi, et le bilan s’affiche après la reconnexion que sa fin demande
- Les archives contiennent les orders du client ACME, les demandes d’approbation et les demandes de récupération de clé (v2.251)
- Un fournisseur DNS, un compte AC ACME ou un webhook dont le nom est déjà porté par une autre ligne ici est restauré sous \`name (2)\`
- L’API accepte aussi \`mode=merge\`, qui ajoute l’archive aux données d’ici au lieu de les remplacer

> ⚠ La restauration d’une sauvegarde remplace TOUTES les données actuelles.

## Audit et export du journal

- **Rétention des journaux** : Nettoyage automatique des anciens journaux après N jours
- **Transfert syslog** : Envoyer les événements à un serveur syslog distant en TLS (RFC 5425), TCP ou UDP
- **Nom d’hôte syslog** : Envoyé comme HOSTNAME dans les messages syslog transmis ; le nom d’hôte de la machine si vide
- **Vérification d’intégrité** : Vérifier la chaîne de hachages qui relie chaque entrée d’audit ; la chaîne est toujours active, il n’y a rien à activer

## Base de données

UCM prend en charge deux backends de base de données :

- **SQLite** (par défaut) : basé sur fichier, sans configuration, idéal pour un nœud unique
- **PostgreSQL 13+** : recommandé pour la haute disponibilité, le multi-instance ou si vous opérez déjà un cluster PG géré

Le backend actif est sélectionné par la variable d’environnement \`DATABASE_URL\`. Si elle n’est pas définie, UCM utilise SQLite dans \`DATA_DIR/ucm.db\`.

### Panneau d’état
- Backend actif (sqlite / postgresql) et la version de son moteur
- Taille de la base et nombre de tables

### Tester la connexion
Validez une \`DATABASE_URL\` (ex. \`postgresql://user:pass@host:5432/ucm\`) avant de basculer. Le test ouvre une vraie connexion et signale toute erreur. Les serveurs PostgreSQL antérieurs à la version 13 sont rejetés, UCM nécessite PostgreSQL 13 ou plus récent.

### Basculer le backend
Persiste \`DATABASE_URL\` dans \`/etc/ucm/ucm.env\` (DEB/RPM) et redémarre UCM. Seules les tables des comptes, rôles, SSO et MFA sont copiées vers le nouveau backend, pour que vous puissiez toujours vous connecter ; utilisez **Migrer** d’abord si vous voulez conserver vos autres données.

Basculer et migrer redemandent votre mot de passe, ou le code de votre application d’authentification pour un compte qui se connecte seulement par son fournisseur d’identité ; un tel compte sans application d’authentification doit d’abord en configurer une. Le test, la bascule et la migration exigent une session ouverte : une clé d’API ne peut pas les appeler.

### Migrer les données
Copie toutes les lignes du backend actuel vers le backend cible. Fonctionne dans les deux sens (SQLite ↔ PostgreSQL) :

1. La base source est sauvegardée dans \`/opt/ucm/data/backups/db_migration/\`
2. Le schéma est créé sur la cible via SQLAlchemy
3. Les contraintes FK sont désactivées pendant le chargement
4. Les colonnes sont appariées par nom ; seules les colonnes héritées connues sont ignorées, et toute autre colonne absente de la cible fait refuser la migration
5. Les séquences PostgreSQL sont réinitialisées après le chargement
6. Le service redémarre automatiquement (DEB/RPM) : sur Docker, définissez \`DATABASE_URL\` dans votre fichier compose et redémarrez le conteneur manuellement

**Contrôles de sécurité (échec rapide, source intacte) :**
- La cible doit être vide. Si l’une de ses tables contient déjà des lignes, la migration est refusée avec un HTTP 409 et un indice de nettoyage :
  - PostgreSQL : \`psql ... -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'\`
  - PostgreSQL dans un schéma autre que \`public\` (un \`search_path\` dans l’URL) : l’indice nomme ce schéma, dont la migration réaligne les séquences (v2.251)
  - SQLite : supprimez le fichier cible \`.db\`
- Si la migration échoue en cours de route, la source est intacte et le message d’erreur indique la sauvegarde source. Réinitialisez la cible avant de réessayer.

> ⚠ Effectuez toujours une sauvegarde complète d’UCM (Paramètres → Sauvegarde) avant de migrer entre backends.

## HTTPS

Gérez le certificat TLS utilisé par l’interface web UCM :
- Voir les détails du certificat actuel
- Importer un nouveau certificat (PEM ou PKCS#12)
- Générer un certificat auto-signé
- Quand le certificat lié est renouvelé par un protocole sans que sa clé parvienne à UCM, la page le signale : HTTPS continue de servir le certificat précédent jusqu’à l’import de la clé du certificat renouvelé, ce qui l’applique

- Appliquer, régénérer ou renouveler le certificat recharge l’écoute TLS sans arrêter le service, en conteneur aussi (HA : redémarrage progressif des nœuds)
- *Renouvelé, pas encore servi* signifie que l’écoute présente encore un autre certificat que celui du disque : le journal du service dit pourquoi le rechargement a échoué

## Mises à jour

- Vérifier les nouvelles versions UCM depuis les releases GitHub
- Voir le journal des modifications pour les mises à jour disponibles
- Version actuelle et informations de build
- **Mise à jour automatique** : sur les installations prises en charge (DEB/RPM), cliquez sur **Installer la mise à jour** pour télécharger et installer automatiquement la dernière version
- **Mode HA** : sur DEB/RPM, **Installer la mise à jour** et l’installation auto mettent les nœuds à jour un par un, et l’écran suit la mise à jour progressive (nœuds terminés, nœud en cours, paquet de chaque nœud, nœud où elle s’est arrêtée et pourquoi, **Reprendre**)
- **Canal de mise à jour** : stable, pré-version (versions candidates) ou dev

## Webhooks

Les webhooks sont listés dans un tableau qui se cherche par nom, adresse ou événement, se trie par chaque colonne et se pagine au-delà de dix webhooks.

Configurez des webhooks HTTP pour notifier les systèmes externes lors d’événements :

### Événements pris en charge
- Certificat émis, révoqué, renouvelé, bientôt expiré, expiré, importé, supprimé
- AC créée, modifiée, supprimée, expirant bientôt, expirée
- Échec du renouvellement automatique, échec du déploiement
- CSR soumise, approuvée, rejetée
- Modèle créé, modifié
- ACME preflight, échec de renouvellement, échec de révocation
- Mise à jour disponible, lancée, installée, en échec

Les imports de certificats et les modifications de modèles faits depuis l’interface web n’émettent pas leur événement.

### Authentification

Authentification sortante optionnelle (s’ajoute à la signature HMAC optionnelle) :

- **Aucune** : Pas d’en-tête d’authentification (webhooks publics)
- **Bearer** : Authorization: Bearer {token}
- **Basic** : Authorization: Basic base64(username:password)
- **Clé API** : En-tête personnalisé (p.ex. X-Api-Key: {token})
- **Personnalisée** : Authorization: {scheme} {token} (p.ex. auth-key VALUE)

Les tokens sont stockés chiffrés et jamais renvoyés dans l’UI.

### Créer un webhook
1. Cliquez sur **Ajouter un webhook**
2. Entrez l'**URL** (HTTPS recommandé ; http:// est accepté)
3. Sélectionnez les **événements** auxquels s’abonner
4. Choisissez le **type d’authentification** et fournissez les identifiants (optionnel)
5. Choisissez optionnellement une **AC** : le webhook ne reçoit alors que les événements de cette AC, et les événements liés à aucune AC sont écartés
6. Définissez optionnellement un **secret** pour la vérification de signature HMAC
7. Cliquez sur **Créer**

### Contenu personnalisé
Quand le service destinataire attend ses propres champs, ouvrez **Contenu personnalisé** en fin de formulaire et écrivez le corps JSON qu’il attend. Vide, le corps d’UCM est envoyé.

\`\`\`json
{"title": "UCM: {{event}}", "desp": "{{summary}}", "tags": ["UCM"]}
\`\`\`

- \`{{event}}\`, \`{{timestamp}}\`, \`{{summary}}\` (une phrase lisible, en anglais), \`{{data}}\` et tout champ de l’événement par son chemin : \`{{data.certificate.common_name}}\`
- Entre guillemets, une valeur est échappée et ne peut pas casser le corps ; \`{{data|json}}\`, sans guillemets, écrit une valeur JSON entière
- Un champ que l’événement ne porte pas est vide, ou \`null\` avec \`|json\`
- Un modèle qui ne donnerait pas un JSON valide est refusé à l’enregistrement ; le test et les nouvelles tentatives utilisent le modèle, et la signature porte sur le corps envoyé

### Test
Cliquez sur **Tester** pour envoyer un événement exemple à l’URL du webhook et vérifier qu’il est accessible.
## Métriques Prometheus

Endpoint **\`/metrics\`** opt-in et protégé par jeton.

- Activez-le en définissant un jeton de métriques (Paramètres › Général) ; sans jeton → 404
- Scrapez avec l’en-tête \`Authorization: Bearer <token>\`
- Expose \`ucm_certificates\`, \`ucm_certificate_authorities\`, \`ucm_scheduler_task_*\`, \`ucm_webhook_deliveries\`, \`ucm_acme_*\`

## Historique de livraison des webhooks

**Voir les livraisons**, dans le menu d’un webhook, montre ses livraisons.

- Statuts **pending / delivered / failed** avec dernier code HTTP et erreur
- **Réessayer** une livraison manuellement
- File durable avec backoff exponentiel (jusqu’à 5 tentatives)

## Vue du planificateur

Paramètres › Planificateur expose les tâches d’arrière-plan.

- Liste des tâches avec **statut**, **dernière exécution**, **durée** et **échecs**
- **Exécuter maintenant** sur n’importe quelle tâche : attend jusqu’à 30 secondes, et une tâche encore en cours est alors signalée comme démarrée, son résultat apparaissant à un rafraîchissement ultérieur
- Couvre expiration, CRL, livraison webhooks, sauvegardes, renouvellement auto…
- **Processus du planificateur** (v2.251) : les tâches s’exécutent dans un processus dédié, lancé avec le service et relancé en quelques secondes après un plantage ou un rechargement : une tâche longue ne retarde ni les requêtes ni les workers. Un avertissement s’affiche quand il n’a pas donné signe de vie depuis un moment

## Sauvegardes planifiées

Paramètres › Sauvegarde permet des sauvegardes automatiques.

- Cadence **quotidienne / hebdomadaire / mensuelle**
- **Rétention** : les sauvegardes plus anciennes que le nombre de jours défini sont purgées
- **Plafond de taille** : un plafond en Mo pour toutes les archives (0 pour aucun) ; les plus anciennes sont supprimées, chacune auditée, jusqu’à ce que le total passe dessous. La rétention ne supprime jamais, sur un nœud seul, l’archive la plus récente qui correspond à son enregistrement de validation, jusqu’à 2 archives sans enregistrement de validation et le minimum conservé, et en HA le minimum conservé : le total peut donc rester au-dessus du plafond, ce qui est signalé
- Sauvegardes **chiffrées** avec le mot de passe de sauvegarde
- **Haute disponibilité** : les archives sont stockées dans PostgreSQL, si bien que chaque nœud les liste, avec le nœud qui les a écrites, et les télécharge ; la rétention s’exécute sur le leader. Elles disparaissent avec la base : téléchargez celles que vous gardez hors du cluster, et sauvegardez PostgreSQL avec ses propres outils

## Mises à jour et à propos

- **Informations système**, **Liens & Ressources** et le lien **Soutenir UCM** mènent à Ko-fi. Les administrateurs voient aussi une carte Ko-fi masquable une fois par version d’UCM
- **Vérifier la préparation à FIPS** (admin:system) : liste ce que le mode FIPS refuserait sur cette instance (hachages de mots de passe scrypt, autorités Ed25519 sur un module sans EdDSA, sauvegardes Argon2id, PostgreSQL sans TLS, secrets HMAC de moins de 14 octets...), avec un remède pour chacun. Rien n’est modifié. En mode FIPS, ses points bloquants sont aussi écrits dans le journal à chaque démarrage, une ligne d’erreur chacun avec son remède, et l’état du service les porte ; UCM démarre quand même et refuse chaque opération concernée à son usage
`
  }
}
