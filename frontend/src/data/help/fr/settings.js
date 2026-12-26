export default {
  helpContent: {
    title: 'Paramètres',
    subtitle: 'Configuration du système',
    overview: 'Configurez tous les aspects du système UCM. Les paramètres sont organisés par catégorie : général, apparence, e-mail, sécurité, SSO, sauvegarde, audit, base de données, HTTPS, mises à jour et webhooks.',
    sections: [
      {
        title: 'Disposition de la page',
        content: 'Toutes les sections sont sur une seule page, chacune dans son cadre ; le sommaire à gauche les liste en quatre groupes, Instance, Sécurité et audit, Notifications et automatisation, Intégrations Windows, puis À propos (sur un téléphone, la liste Aller à la section, avec les mêmes groupes).',
        items: [
          { label: 'Barre d’enregistrement', text: 'Dans l’en-tête de la page, au-dessus du formulaire, visible quel que soit le défilement (en bas de la page sur un téléphone) : Aucune modification en attente, avec la date et le compte du dernier enregistrement des paramètres quand vous pouvez lire le journal d’audit (un lancement du renouvellement ou un consentement OAuth n’est pas un enregistrement) ; dès qu’un champ change, le nom des champs modifiés (leur section quand un champ n’a pas de libellé), avec Annuler les modifications (retour aux valeurs chargées) et Enregistrer. Enregistrer, ou Entrée dans un champ, envoie chaque section modifiée par sa route habituelle' },
          { label: 'Enregistrement en échec', text: 'Une valeur hors des bornes que la page connaît (port hors de 1 à 65535, durée, nombre, serveur requis, adresse ou URL mal formée) est marquée sur son champ avec ce qui est attendu, et rien ne part tant qu’elle n’est pas corrigée. Une section dont l’enregistrement échoue est marquée À corriger dans le sommaire et nomme l’erreur dans son cadre, et la saisie reste. Les parties qui ont leur propre route (SMTP et alertes d’expiration, syslog, mTLS, CT, renouvellement automatique, mises à jour automatiques, réglages de l’auto-inscription Windows) s’enregistrent ou échouent à part ; les autres champs partent ensemble vers les paramètres généraux en une seule requête : si elle est refusée, chaque section qui en a modifié est marquée et aucune n’est enregistrée' },
          { label: 'Actions propres', text: 'Un test, un import, une génération ou une liste (fournisseurs SSO, webhooks, connexions, profils Windows, sauvegardes) garde son bouton dans sa section et agit aussitôt. Le résultat d’un test (SMTP, syslog, renouvellement) s’affiche à côté du bouton ; ces tests lisent les valeurs enregistrées, enregistrez d’abord vos modifications' },
          { label: 'Liens', text: 'Un lien vers /settings?tab=<section> (vue d’ensemble, palette, autres pages) ouvre la page sur cette section' },
          { label: 'Quitter la page', text: 'Quitter la page avec des modifications en attente ne demande rien : elles sont gardées dans cet onglet et reviennent, toujours en attente, au retour sur la page ; recharger ou fermer l’onglet fait d’abord demander le navigateur' },
          { label: 'Historique des modifications', text: 'Sous les sections, les derniers enregistrements des paramètres tels que le journal d’audit les consigne (avec read:audit)' },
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
          { label: "Inspecteur", text: "Une tâche s’ouvre depuis sa ligne dans l’inspecteur, qui montre toutes les colonnes de la liste, y compris celles qu’une fenêtre étroite replie, et son bouton Exécuter" },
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
          { label: 'Général', text: 'Nom d’hôte syslog (envoyé comme HOSTNAME dans les messages syslog transmis), URL de base et valeurs par défaut à l’échelle du système' },
          { label: 'Apparence', text: 'Famille et mode du thème, thème de l’instance, mode bureau' },
          { label: 'SMTP', text: 'Serveur SMTP, identifiants, éditeur de modèle d’e-mail et notifications d’alerte d’expiration. Prend en charge OAuth2 (XOAUTH2) pour Gmail, Outlook.com et Microsoft 365 en plus de l’authentification historique par mot de passe. Les alertes d’expiration activées demandent au moins un destinataire ; tant qu’une configuration enregistrée n’en a aucun, la section indique qu’aucun e-mail n’est envoyé, et Vérifier maintenant aussi' },
          { label: 'Sécurité', text: 'Politique de mot de passe, durée de session, liste d’accès administrateur, mTLS, chiffrement des clés privées ; le délai d’inactivité et le verrouillage de compte sont sous Général' },
          { label: 'SSO', text: 'Intégration d’authentification unique SAML 2.0, OAuth2/OIDC et LDAP' },
          { label: 'Sauvegarde', text: 'Sauvegardes de base de données manuelles et programmées' },
          { label: 'Audit', text: 'Rétention des journaux, transfert syslog, vérification d’intégrité' },
          { label: 'Base de données', text: 'Backend actif (SQLite ou PostgreSQL natif), taille, nombre de tables, interface de migration bidirectionnelle avec contrôles de sécurité' },
          { label: "Schéma PostgreSQL (v2.251)", text: "Une URL PostgreSQL dont le search_path désigne un schéma autre que public est prise en charge : le contrôle d’intégrité compte les tables de ce schéma, et une migration vers lui réaligne ses séquences" },
          { label: 'HTTPS', text: 'Certificat TLS pour l’interface web UCM. Le certificat appliqué est mémorisé et réappliqué lors de son renouvellement (v2.217) ; le certificat lié est affiché avec un bouton pour le délier et ne plus suivre les renouvellements (v2.218). Un renouvellement par protocole dont UCM ne détient pas la clé laisse HTTPS sur le certificat précédent et le signale, jusqu’à l’import de la clé du certificat renouvelé. Un certificat choisi est comparé aux noms par lesquels cette interface est atteinte (l’adresse dans le navigateur, l’URL de base, UCM_FQDN ou FQDN) : un nom que son nom alternatif du sujet ne couvre pas est indiqué sous le sélecteur, et Appliquer le certificat sélectionné demande une seconde confirmation, Appliquer quand même, qui précise, si HSTS est activé, que les navigateurs refuseront la connexion ; rien n’est vérifié derrière un proxy inverse' },
          { label: 'Mises à jour', text: 'Vérifier les nouvelles versions, voir le journal des modifications, vérification quotidienne planifiée avec installation sans surveillance en opt-in (DEB/RPM)' },
          { label: 'Webhooks', text: 'Webhooks HTTP pour les événements de certificat (émission, révocation, expiration) : URL de LAN interne autorisées, IP de métadonnées cloud bloquées. Authentification sortante optionnelle : Bearer, Basic, API key ou en-tête personnalisé' },
          { label: "Noms de webhooks uniques (v2.251)", text: "Un nom de webhook déjà utilisé est refusé (409), à la création comme au renommage. La mise à jour a renommé les doublons existants « name (2) », « name (3) », du plus ancien au plus récent" },
          { label: 'Déploiement', text: "Cibles de déploiement : connexions SSH/SFTP réutilisables, ou requête d’API HTTP (v2.252) ; chaque déploiement de certificat ou de CRL définit ses propres chemins et sa commande de rechargement facultative (réservé aux admins, v2.215)" },
          { label: 'Active Directory', text: "Connexion AD/LDAP propre à UCM pour les recherches liées aux certificats (résolution de principal Kerberos, sujets dérivés d’AD)" },
          { label: 'Auto-inscription Windows', text: 'Inscription Windows native MS-XCEP/MS-WSTEP : découverte de stratégie, émission de certificats et liaison Kerberos/SPNEGO' },
          { label: 'À propos', text: 'Informations système, Liens & Ressources et le lien Soutenir UCM mènent à Ko-fi (les administrateurs voient aussi une carte Ko-fi masquable une fois par version d’UCM). Avec admin:system, Vérifier la préparation à FIPS liste ce que le mode FIPS refuserait sur cette instance, avec un remède pour chacun, et ne modifie rien' },
          { label: 'Profils de conformité', text: "Dans À propos, avec admin:system : Vérifier le profil liste ce qu’ANSSI, BSI ou EU ACM (règles alignées sur un texte de référence) refuserait ou déconseillerait sur cette instance, sans rien modifier. Avec admin:settings, Profil par défaut des nouvelles AC définit le profil reçu par une AC quand aucun n’est choisi ; les AC existantes ne changent pas" },
        ]
      },
      {
        title: 'Hooks de déploiement (v2.215)',
        content: "Paramètres › Déploiement (réservé aux admins) : connexions SSH/SFTP réutilisables, ou requêtes d’API HTTP, pour les déploiements de certificats et de CRL. Les chemins et la commande de rechargement facultative se règlent sur chaque déploiement SSH.",
        items: [
          { label: 'Cible', text: "Hôte, port, utilisateur SSH. UCM génère une clé ed25519 (installez la clé publique affichée sur la cible) ou accepte une clé privée importée, stockée chiffrée" },
          { label: 'Cible API HTTP (v2.252)', text: "URL, méthode (POST, PUT, PATCH), en-têtes de requête stockés chiffrés et jamais réaffichés, et un modèle de corps avec {{cert_pem}}, {{fullchain_pem}}, {{cn}}, {{serial}}... ainsi que les filtres |json, |jsonstr, |b64 et |urlencode. Un corps JSON est vérifié à l’enregistrement. La clé privée ({{key_pem}}) ne part qu’avec l’accord explicite de la cible et une URL https ; le certificat TLS est toujours vérifié, contre une ancre de confiance collée si l’appliance est auto-signée. Les redirections sont refusées, les adresses de métadonnées cloud et de loopback bloquées. Certificats uniquement : les CRL restent sur les cibles SSH" },
          { label: "Clé d’hôte", text: "Épinglée à la première connexion réussie (trust-on-first-use) ; tout changement ultérieur fait échouer la connexion. Changer l’hôte ré-épingle la clé" },
          { label: 'Commande de rechargement', text: "Une commande facultative, configurée sur chaque liaison de certificat ou de CRL et exécutée après un envoi réussi (par ex. systemctl reload nginx) : exit 0 = succès, pas de templating" },
          { label: 'Liaisons', text: "Les certificats sont attachés depuis le panneau de détails du certificat, les CRL depuis CRL & OCSP. Chaque liaison possède ses chemins, ses options de fichier et sa commande de rechargement" },
          { label: 'Livraison', text: "Les envois s’exécutent de façon asynchrone via une file durable avec réessais et backoff ; statut par livraison, « Déployer maintenant » et réessai manuels, piste d’audit complète" },
          { label: 'Moindre privilège', text: "Utilisez un compte SSH dédié sur chaque cible : accès en écriture aux chemins des certificats et permission de recharger le service, rien de plus" },
          { label: "Assistant", text: "Déployer un certificat ouvre ici le même assistant en quatre étapes ; sa troisième étape demande le certificat. Ce que chaque étape a enregistré le reste si la fenêtre est fermée, et une réouverture reprend où elle s’était arrêtée tant que vous restez sur cet onglet ; une fois l’onglet quitté (y compris pour un autre onglet des Paramètres), l’assistant repart de l’étape 1" },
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
      {
        title: 'Connecteur Active Directory',
        content: 'Connexion LDAP propre à UCM à Active Directory, indépendante de tout fournisseur LDAP configuré sous SSO : celui-là sert à se connecter à UCM, celui-ci aux recherches AD liées aux certificats.',
        items: [
          { label: 'Objectif', text: "Résout un principal de machine ou d’utilisateur Kerberos vers son objet AD, afin qu’UCM puisse dériver un sujet/SAN de certificat, comme le ferait une vraie AC Windows" },
          { label: 'Connecteurs', text: "Un par annuaire (forêt ou domaine), listé avec son realm, le SID de domaine lu et son état de santé. Un connecteur que des profils d’inscription Windows utilisent ne peut pas être supprimé, et le refus les liste, chacun avec un lien vers son éditeur" },
          { label: 'Champs', text: 'Nom, contrôleurs de domaine (un par ligne, chacun par son propre nom d’hôte, essayés dans l’ordre avec basculement), port, LDAPS avec vérification AC facultative, DN de base, DN de liaison et mot de passe (tous deux requis tant que le connecteur est activé)' },
          { label: 'Connecteur désactivé', text: "Un connecteur désactivé ne fait aucune recherche, mais son DN de base nomme encore le realm du profil par défaut en dernier recours, quand ni un connecteur activé, ni le SPN, ni le keytab ne le nomment" },
          { label: 'Tester la connexion', text: "Vérifier la connectivité et les identifiants avant d’enregistrer ; le test lit aussi le SID du domaine" },
          { label: 'Contrôle d’état', text: 'Chaque contrôleur de domaine est sondé par une vraie liaison à l’intervalle de contrôle d’état ; un contrôleur injoignable est ignoré lors de l’inscription jusqu’à son rétablissement. Le verdict s’affiche sur la ligne des paramètres et pour chaque DC' },
        ]
      },
      {
        title: 'Auto-inscription Windows (XCEP/WSTEP)',
        content: "Inscription de certificats Windows native via la découverte de stratégie MS-XCEP et l’émission MS-WSTEP : prend en charge l’inscription manuelle MMC/certreq et l’auto-inscription GPO sans surveillance.",
        items: [
          { label: 'Profils', text: "Un profil par realm Active Directory, choisi d’après le realm du principal Kerberos du client : ses propres AC d’émission et de politique, sous-ensemble de modèles, connecteur AD et keytab ; les comptes UsernamePassword appartiennent au profil par défaut. La liste est paginée et filtrée par le serveur (nom ou realm, AC, état : complet, keytab manquant, connecteur en échec, désactivé)" },
          { label: 'Realm', text: "En majuscules, exactement comme le KDC l’écrit (CORP.EXAMPLE) : un KDC compare les realms caractère par caractère. Le profil par défaut sans realm refuse Kerberos tant qu’aucun n’est renseigné. Un profil désactivé refuse les postes de son realm ; ses clés restent dans le keytab servi, pour que le refus soit audité par realm" },
          { label: 'XCEP', text: "Permet aux clients Windows de découvrir les modèles de certificat disponibles avant l’inscription" },
          { label: 'WSTEP', text: 'Gère la demande et le renouvellement du certificat une fois la stratégie découverte' },
          { label: 'Kerberos/SPNEGO', text: "Lie les points de terminaison authentifiés par Kerberos utilisés pour l’auto-inscription GPO silencieuse (un SPN commun à tous les profils, et un keytab par profil issu du contrôleur de domaine de son realm ; le formulaire liste par realm les entrées du fichier choisi et signale un realm qui n’est pas celui du profil)" },
          { label: 'Liste de contrôle de configuration', text: "Le formulaire de chaque profil liste ce qui lui manque encore : realm, AC d’émission, keytab, un connecteur joignable, un modèle qui autorise l’inscription automatique, le profil activé" },
          { label: "URL de stratégie", text: "Les mêmes pour tous les profils, chacune terminée par /service.svc : ADPolicyProvider_CEP_UsernamePassword pour l’inscription manuelle (le profil par défaut), ADPolicyProvider_CEP_Kerberos pour l’auto-inscription GPO sans surveillance (routage par realm) et ADPolicyProvider_CEP_Certificate pour le renouvellement sans Kerberos (routage par le certificat que présente le client). L’URL Certificat nécessite mTLS activé, en faisant confiance à l’AC d’émission du profil ou à une AC au-dessus, ou un proxy inverse qui transmet le certificat vérifié ; enregistrez-la dans la stratégie de groupe avec le type d’authentification Certificat X.509" },
          { label: "Sujets dérivés d’AD", text: "Les modèles peuvent choisir de dériver leur sujet/SAN depuis Active Directory (via le connecteur AD) pour l’inscription sans surveillance" },
          { label: 'Templates ML-DSA (v2.248)', text: 'Annoncés par l’OID de leur algorithme de clé avec le Microsoft Software Key Storage Provider, pas encore testés avec un vrai client Windows, et masqués en mode FIPS quand le module FIPS n’approuve pas ML-DSA. Le renouvellement par certificat ne peut pas utiliser un certificat ML-DSA (XML-DSig n’a pas de signature ML-DSA) : inscrivez-en un nouveau' },
          { label: "Templates ECDSA (v2.251)", text: "Annoncés en schéma de stratégie 3 avec leur courbe (ECDSA_P256, ECDSA_P384, ECDSA_P521) comme clé de signature et condensat de requête, le plus fort entre le condensat du template et celui de la courbe. Les templates RSA hors mode FIPS restent en schéma 2, où Windows signe sa requête CMC en SHA-1, ce qu’UCM accepte (un PKCS#10 en SHA-1 simple reste refusé)" },
          { label: 'Template nommé dans la requête (v2.252)', text: 'Chaque stratégie annonce son extension de template (szOID_CERTIFICATE_TEMPLATE), que Windows copie dans sa requête : le certificat est émis sous le template choisi sur le client, même si un autre a les mêmes EKU. Une requête qui ne nomme aucun template est appariée par ses EKU. Un template dont tous les EKU ne sont jamais émis à un inscrit, comme la signature OCSP, n’est pas annoncé, et une requête pour lui est refusée' },
          { label: "Template et clé (v2.251)", text: "La clé de la requête doit convenir au template sous lequel elle est émise : même courbe ou même jeu ML-DSA, ou clé RSA au moins aussi longue. Une requête P-384 n’est donc plus émise sous un template P-256 qui partage son EKU. L’enveloppe de requête que Windows signe avec une clé ECDSA est acceptée" },
          { label: "Renouvellement depuis Windows (v2.248)", text: "certreq ... Renew s’authentifie avec le certificat à renouveler comme certificat client TLS : mTLS doit être activé, avec l’AC WSTEP, ou l’un de ses ancêtres, en confiance. Depuis la 3.0, seul un certificat émis par l’inscription Windows se renouvelle ainsi : un certificat signé dans l’interface est refusé et doit être réémis par l’inscription Windows. Un renouvellement conserve le template et les EKU du certificat renouvelé, et son SubjectAltName quand la CSR n’en porte aucun (v2.252)" },
          { label: "Renouvellement par certificat (3.0)", text: "Servi par le profil que le certificat enregistre (un certificat WSTEP 2.x : le profil par défaut), sous son AC d’émission, et refusé quand ce profil a été supprimé ou est désactivé ; chaque refus est audité avec le profil et la raison. Seul le SID est revérifié, par le connecteur du profil : un ordinateur retiré du groupe continue de se renouveler jusqu’à la révocation de son certificat. Sous TLS, il faut que l’AC d’émission du profil soit l’AC mTLS ou en dépende ; les autres profils se renouvellent par Kerberos, où le profil du realm sert et le nouveau certificat l’enregistre" },
          { label: "Durées de moins d’un jour", text: "Un profil dure une heure au moins, et un template de moins d’une heure est annoncé par XCEP et émis par WSTEP pour une heure : le formulaire du profil nomme chacun de ces templates, et l’entrée d’audit de l’émission ou du renouvellement (celle de l’approbation, pour une demande soumise à approbation) donne la durée du template, celle d’une heure à laquelle il a été relevé et, quand moins a été émis, la durée appliquée. Le plafond de validité d’une politique et l’expiration de l’AC d’émission s’appliquent ensuite : WSTEP peut donc encore émettre moins d’une heure ; XCEP ne les annonce pas. Windows tient pour expiré un certificat à moins d’une heure de sa fin, et l’inscription automatique ne renouvelle que dans la période de renouvellement, un cinquième de la durée : sous 5 heures environ, un certificat n’est jamais renouvelé (inscrivez-le de nouveau par l’URL de première inscription ou par un script) ; au-dessus, seulement si un cycle de l’inscription automatique (toutes les 8 heures, et à l’ouverture de session) tombe entre le début de cette période et la dernière heure. Microsoft recommande une période de renouvellement de plus de 8 heures. Le seuil de 5 heures est déduit de deux mesures (une heure jamais renouvelée, 6 heures renouvelées), pas mesuré entre les deux" },
          { label: 'Type de certificat', text: 'Sans Server Auth, un template avec Email Protection ou EFS émet un certificat S/MIME, un avec Client Auth ou Smartcard Logon un certificat client : une requête utilisateur CN=jdoe sans SAN ne reçoit aucun nom DNS depuis son CN. Une requête sans Key Usage reçoit celui que configure le template, sinon celui du type de template : Digital Signature, Key Encipherment et Non Repudiation pour S/MIME ou EFS, Digital Signature et Key Encipherment pour Smartcard Logon, Digital Signature seul pour Client Auth. Tout autre template, ou aucun, émet un certificat serveur' },
          { label: "Kerberos dans Docker", text: "Les images Docker embarquent le backend Kerberos de pyspnego : la liaison Kerberos fonctionne en conteneur comme dans les installations DEB et RPM, sauf en mode FIPS : la bibliothèque Kerberos des images fait sa propre cryptographie, hors du module FIPS, et la liaison y est donc refusée. Une installation par paquet sur RHEL en mode FIPS l’autorise seulement avec la sous-politique cryptographique FIPS:AD-SUPPORT, que votre auditeur FIPS doit accepter : KRB5KDF s’exécute alors hors du module, comme le signale la vérification de la préparation à FIPS. Pour renouveler les certificats en mode FIPS, utilisez la stratégie d’inscription Certificat (/ADPolicyProvider_CEP_Certificate/service.svc) et inscrivez le client la première fois par la liaison UsernamePassword" },
          { label: 'Retirer l’inscription Windows', text: "Une fois qu’aucun profil ne reste (le profil par défaut se supprime en dernier, quand aucun certificat valide n’a été émis par lui) et qu’une bascule, le SPN ou un indicateur de modèle reste : éteint XCEP, WSTEP et Kerberos et efface le SPN en une seule étape, et retire Autoriser l’auto-inscription et Construire le sujet depuis Active Directory des modèles laissés cochés. La section dit ensuite combien de modèles gardent un indicateur. Éteindre WSTEP recharge l’écoute TLS, ce qui lève la limite TLS 1.2. Exige write:xcep, write:wstep et write:kerberos, et write:templates avec read:templates pour retirer les indicateurs des modèles (seul read:templates voit leurs noms)" },
          { label: "Ajouter une forêt", text: "Un assistant en cinq étapes (Réglages, Connecteur AD, Profil, Keytab, Postes) met en place l’inscription Windows d’une forêt Active Directory : il active les bascules partagées et pose le nom du service, teste puis crée le connecteur AD, crée ou complète le profil du realm, et téléverse son keytab après un essai à blanc. Les commandes du contrôleur de domaine (compte de service, SPN, keytab par ktpass ou ktutil) sont composées à partir du nom du service, du realm et du compte saisis ; la dernière étape décrit la GPO et les vérifications d’un poste. Fermer garde ce que chaque étape a enregistré, et une réouverture reprend. Le bouton exige write:xcep, read:kerberos et write:kerberos" },
        ]
      },
      {
        title: 'Renouvellement automatique',
        items: [
          { label: 'Sources', text: 'Le planificateur renouvelle les certificats dont le serveur détient la clé privée : par défaut ceux émis depuis le formulaire ou une requête signée (« manual »), ainsi que les enrôlements SCEP, ACME et EST à clé générée par le serveur. Les appareils qui détiennent leur propre clé se renouvellent via leur protocole. Les certificats émis par une demande approuvée (« approval ») sont renouvelés une fois cette source cochée ; le planificateur ne redemande une approbation que sous une politique qui régit les renouvellements' },
          { label: 'En attente d’approbation', text: 'Un certificat dont le renouvellement est en file d’approbation est laissé à cette décision, tant qu’elle peut intervenir avant l’expiration du certificat' },
          { label: 'Renouvelé entre-temps', text: 'Un certificat qu’un opérateur a renouvelé pendant le lot n’est pas renouvelé une seconde fois ; un certificat supprimé pendant le lot est ignoré' },
          { label: 'Certificats courts', text: 'Le renouvellement ne commence jamais avant le dernier tiers de la durée d’un certificat : un certificat de 27 jours est renouvelé à 9 jours de l’échéance, et non dès son émission' },
          { label: 'Exécuter maintenant', text: 'Exécute immédiatement une passe de renouvellement et signale les certificats arrivant à expiration qu’elle a laissés de côté, comptés par motif : pas encore dans le dernier tiers de leur durée de vie, clé privée non détenue par le serveur, source non sélectionnée' },
          { label: "Digest de signature (v2.251)", text: "Un renouvellement conserve le condensat du certificat d’origine tant qu’il est au moins celui qui correspond à la clé de l’AC et que les politiques l’autorisent ; sinon il suit la règle d’émission : sous une AC P-384 ou P-521, un original en SHA-256 est renouvelé en SHA-384 ou SHA-512" },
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

Configuration à l’échelle du système organisée en onglets. Les modifications prennent effet immédiatement sauf indication contraire.

## Général

- **Nom d’hôte syslog** : Envoyé comme HOSTNAME dans les messages syslog transmis ; le nom d’hôte de la machine si vide
- **URL de base** : URL HTTPS canonique de l’interface d’administration et de l’API ; les autres noms d’hôte et IP y sont redirigés. Les e-mails de réinitialisation de mot de passe pointent vers elle, sinon vers le FQDN du serveur (\`UCM_FQDN\`) ; sans l’un ni l’autre, la page de connexion masque Mot de passe oublié et la réinitialisation est refusée
- **URL de base protocole** : URL de base écrite dans les adresses CDP et OCSP ; utilisez http:// pour éviter les boucles de vérification TLS, ou laissez vide pour utiliser l’URL de base
- **Port HTTP protocole** : Port HTTP simple qui sert CDP et OCSP, et SCEP quand son option Servir en HTTP simple est activée ; 0 le désactive, un changement nécessite un redémarrage
- **Vhost ACME public** : Nom d’hôte concret dans les URL du directory ACME (ex. \`acme.ucm.example.com\`, pas \`*.ucm.example.com\`). Un **SAN de certificat TLS** wildcard \`*.ucm.example.com\` couvre à la fois \`admin.ucm.example.com\` et \`acme.ucm.example.com\`. Configurez le DNS et le TLS du vhost ACME **avant** d’enregistrer : les clients qui relisent le directory basculent immédiatement d’URL.

## Apparence

- **Thème** : Thème de l’instance, ou l’une des sept familles (Atelier, Aurore, Sunset, Métal, Verre, Encre, Phosphore), pour votre compte
- **Mode** : Clair, Sombre ou Système (suit la préférence du système d’exploitation)
- **Forcer le mode bureau** : Désactiver la disposition mobile responsive
- **Thème de l’instance** : La famille et le mode de tout compte qui n’a pas choisi les siens, et de la page de connexion : donnez à un serveur de laboratoire un thème à lui, il se reconnaît d’un coup d’œil. Le modifier demande la permission write:settings

## SMTP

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
- **Ignorer les certificats émis par ACME** : exclut les certificats émis par le serveur ACME d’UCM, que leurs clients renouvellent ; désactivé par défaut

## Sécurité

### Politique de mot de passe
- Longueur minimale (6-32 caractères)
- Exiger majuscules, chiffres, caractères spéciaux

### Gestion de session
- Durée de session (heures, quelle que soit l’activité) ; le délai d’inactivité est sous Général

### Verrouillage de compte
- Max tentatives de connexion et durée de verrouillage, sous Général : ils verrouillent le compte, pas l’adresse IP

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
Cliquez sur **Créer une sauvegarde** pour générer un instantané de la base de données. Les sauvegardes incluent les certificats, AC, clés et paramètres ; le journal d’audit et les autres tables d’historique n’y figurent pas.

Une sauvegarde manuelle s’exécute sur le serveur : la fenêtre montre son avancement, peut l’annuler (aucune archive n’est gardée) et propose de télécharger l’archive quand elle est prête ; fermer la fenêtre ou recharger la page ne l’arrête pas. Une seule sauvegarde manuelle s’exécute à la fois sur toute l’installation.

### Sauvegarde programmée
Configurez des sauvegardes automatiques :
- Fréquence (quotidienne, hebdomadaire, mensuelle, ou désactivée, déconseillé, qui arrête les sauvegardes programmées)
- Rétention en jours : les sauvegardes plus anciennes sont purgées (30 par défaut)
- **Dérivation de clé** : Automatique (Argon2id si disponible, PBKDF2 en mode FIPS), PBKDF2-HMAC-SHA256 ou Argon2id. Les archives écrites avec Argon2id ne peuvent pas être restaurées sur une instance en mode FIPS

### Restauration
Téléversez un fichier de sauvegarde pour restaurer UCM à un état précédent.

- Sauvegardes et restaurations partagent un même verrou : une restauration est refusée (409) pendant une sauvegarde, et une sauvegarde manuelle attend la fin d’une restauration en cours
- En mode HA, une restauration lancée depuis n’importe quel nœud fait d’abord refuser les écritures à tous les nœuds (503), sortis de la rotation du répartiteur jusqu’à sa fin ; elle est refusée, avec le nom du nœud, quand un nœud ne l’a pas acquittée en 30 s. Les nœuds redémarrent ensuite un par un, et chacun sert l’état restauré après son redémarrage
- Une archive créée depuis la 3.0 est restaurée par morceaux, sans limite de taille sauf si \`BACKUP_MAX_ARCHIVE_MB\` en fixe une ; une archive plus ancienne est acceptée jusqu’à \`BACKUP_MAX_UPLOAD_MB\` (512 Mo par défaut). Les deux se règlent dans l’environnement du serveur ; un reverse proxy placé devant UCM conserve sa propre limite de corps de requête
- La restauration se déroule en arrière-plan : au-delà de 25 secondes, sa boîte de dialogue la suit et peut l’annuler jusqu’à sa validation ; pendant ce temps toute écriture est refusée (503), sur un seul nœud aussi, et le bilan s’affiche après la reconnexion que sa fin demande
- Les archives contiennent les orders du client ACME, les demandes d’approbation et les demandes de récupération de clé (v2.251)
- Un fournisseur DNS, un compte AC ACME ou un webhook dont le nom est déjà porté par une autre ligne ici est restauré sous \`name (2)\`
- L’API accepte aussi \`mode=merge\`, qui ajoute l’archive aux données d’ici au lieu de les remplacer

> ⚠ La restauration d’une sauvegarde remplace TOUTES les données actuelles.

## Audit

- **Rétention des journaux** : Nettoyage automatique des anciens journaux après N jours
- **Transfert syslog** : Envoyer les événements à un serveur syslog distant en TLS (RFC 5425), TCP ou UDP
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
- AC créée, modifiée, supprimée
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
5. Définissez optionnellement un **secret** pour la vérification de signature HMAC
6. Cliquez sur **Créer**

### Test
Cliquez sur **Tester** pour envoyer un événement exemple à l’URL du webhook et vérifier qu’il est accessible.
## Métriques Prometheus

Endpoint **\`/metrics\`** opt-in et protégé par jeton.

- Activez-le en définissant un jeton de métriques (Paramètres › Général) ; sans jeton → 404
- Scrapez avec l’en-tête \`Authorization: Bearer <token>\`
- Expose \`ucm_certificates\`, \`ucm_certificate_authorities\`, \`ucm_scheduler_task_*\`, \`ucm_webhook_deliveries\`, \`ucm_acme_*\`

## Historique de livraison des webhooks

Ouvrez l’historique (icône horloge) sur un webhook pour voir ses livraisons.

- Statuts **pending / delivered / failed** avec dernier code HTTP et erreur
- **Réessayer** une livraison manuellement
- File durable avec backoff exponentiel (jusqu’à 5 tentatives)

## Vue du planificateur

Paramètres › Planificateur expose les tâches d’arrière-plan.

- Liste des tâches avec **statut**, **dernière exécution**, **durée** et **échecs**
- **Exécuter maintenant** sur n’importe quelle tâche : attend jusqu’à 30 secondes, et une tâche encore en cours est alors signalée comme démarrée, son résultat apparaissant à un rafraîchissement ultérieur
- Couvre expiration, CRL, livraison webhooks, sauvegardes, renouvellement auto…
- **Processus du planificateur** (v2.251) : les tâches s’exécutent dans un processus dédié, lancé avec le service et relancé en quelques secondes après un plantage ou un rechargement : une tâche longue ne retarde ni les requêtes ni les workers. Un avertissement s’affiche quand il n’a pas donné signe de vie depuis un moment

## Renouvellement automatique

Les paramètres de renouvellement automatique pilotent le planificateur de renouvellement.

- **Sources** : le planificateur renouvelle les certificats dont le serveur détient la clé privée : par défaut ceux émis depuis le formulaire ou une requête signée (« manual »), ainsi que les enrôlements SCEP, ACME et EST à clé générée par le serveur. Les appareils qui détiennent leur propre clé se renouvellent via leur protocole. Les certificats émis par une demande approuvée (« approval ») sont renouvelés une fois cette source cochée ; le planificateur ne redemande une approbation que sous une politique qui régit les renouvellements
- **En attente d’approbation** : un certificat dont le renouvellement est en file d’approbation est laissé à cette décision, tant qu’elle peut intervenir avant l’expiration du certificat
- **Renouvelé entre-temps** : un certificat qu’un opérateur a renouvelé pendant le lot n’est pas renouvelé une seconde fois ; un certificat supprimé pendant le lot est ignoré
- **Certificats courts** : le renouvellement ne commence jamais avant le dernier tiers de la durée d’un certificat : un certificat de 27 jours est renouvelé à 9 jours de l’échéance, et non dès son émission
- **Exécuter maintenant** : exécute immédiatement une passe de renouvellement et signale les certificats arrivant à expiration qu’elle a laissés de côté, comptés par motif : pas encore dans le dernier tiers de leur durée de vie, clé privée non détenue par le serveur, source non sélectionnée

## Sauvegardes planifiées

Paramètres › Sauvegarde permet des sauvegardes automatiques.

- Cadence **quotidienne / hebdomadaire / mensuelle**
- **Rétention** : les sauvegardes plus anciennes que le nombre de jours défini sont purgées
- **Plafond de taille** : un plafond en Mo pour toutes les archives (0 pour aucun) ; les plus anciennes sont supprimées, chacune auditée, jusqu’à ce que le total passe dessous. La rétention ne supprime jamais, sur un nœud seul, l’archive la plus récente qui correspond à son enregistrement de validation, jusqu’à 2 archives sans enregistrement de validation et le minimum conservé, et en HA le minimum conservé : le total peut donc rester au-dessus du plafond, ce qui est signalé
- Sauvegardes **chiffrées** avec le mot de passe de sauvegarde
- **Haute disponibilité** : les archives sont stockées dans PostgreSQL, si bien que chaque nœud les liste, avec le nœud qui les a écrites, et les télécharge ; la rétention s’exécute sur le leader. Elles disparaissent avec la base : téléchargez celles que vous gardez hors du cluster, et sauvegardez PostgreSQL avec ses propres outils


## Connecteur Active Directory

Connexion LDAP propre à UCM à Active Directory, indépendante de tout fournisseur LDAP configuré sous SSO. Celui-ci sert à se connecter à UCM ; celui-ci est utilisé pour les recherches AD liées aux certificats et fonctionne indépendamment du fait que le SSO soit configuré ou non.

- **Connecteurs** : Un par annuaire (forêt ou domaine), listé sous Paramètres › Active Directory avec son nom, son realm, le SID de domaine lu et son état de santé. Un profil d’inscription Windows nomme le connecteur qui sert son realm ; un connecteur que des profils utilisent ne peut pas être supprimé, et le refus les liste, chacun avec un lien vers son éditeur
- **Objectif** : Résout un principal de machine ou d’utilisateur Kerberos vers son objet AD, afin qu’UCM puisse dériver un sujet/SAN de certificat comme le ferait une vraie AC Windows
- **Contrôleurs de domaine** : Un par ligne, chacun par son propre nom d’hôte, sans port ni schéma, essayés dans l’ordre : les recherches basculent sur le suivant quand un DC est hors service. Un nom de domaine seul échoue à la vérification du certificat, car le certificat d’un contrôleur de domaine ne nomme que son propre hôte
- **LDAPS** : Activer pour utiliser LDAP sur SSL/TLS ; **Vérifier le certificat SSL** valide le certificat du DC (éventuellement par rapport à un bundle d’AC personnalisé lorsqu’il n’est pas approuvé publiquement)
- **DN de base** et **DN de liaison / Mot de passe** : le DN de base du domaine, avec ses composants DC (\`DC=corp,DC=example\`, qui nomme aussi le realm Kerberos servi), sur un port de contrôleur de domaine (389 ou 636, pas un Catalogue global), et le compte de service utilisé pour les recherches ; le DN de liaison et le mot de passe sont tous deux requis tant que le connecteur est activé
- **Tester la connexion** : Vérifier la connectivité et les identifiants avant d’enregistrer
- **Intervalle de contrôle d’état** : Chaque contrôleur de domaine est sondé par une vraie liaison à cet intervalle ; un contrôleur injoignable est ignoré lors de l’inscription jusqu’à son rétablissement. Le verdict s’affiche sur la ligne du connecteur et pour chaque DC
- **Connecteur désactivé** : Un connecteur désactivé ne fait aucune recherche, mais son DN de base nomme encore le realm du profil par défaut en dernier recours, quand ni un connecteur activé, ni le SPN, ni le keytab ne le nomment

Les URL de stratégie d’inscription à enregistrer dans la stratégie de groupe sont les mêmes pour tous les profils ; elles s’affichent sous Paramètres › Auto-inscription Windows.

## Auto-inscription Windows (XCEP/WSTEP)

Inscription de certificats Windows native via **MS-XCEP** (découverte de stratégie) et **MS-WSTEP** (émission et renouvellement de certificats) : les mêmes protocoles qu’un vrai ADCS utilise pour l’inscription interactive « Demander un nouveau certificat » dans MMC, \`certreq\`, et l’auto-inscription GPO sans surveillance.

### Profils

Un **profil par realm Active Directory**. UCM oriente un client vers son profil d’après le realm de son principal Kerberos : chaque profil a ses propres AC d’émission et de politique, modèles, connecteur AD et keytab ; les comptes UsernamePassword appartiennent au profil par défaut. La liste est paginée et filtrée par le serveur (nom ou realm, AC, état), si bien que cent profils s’ouvrent aussi vite qu’un seul :
- **Realm** : En majuscules, exactement comme le KDC l’écrit (\`CORP.EXAMPLE\`) : un KDC compare les realms caractère par caractère, un nom en minuscules ne correspond jamais à un ticket. Le formulaire le refuse et dit pourquoi
- **Connecteur** : Le connecteur AD qui sert le realm. Quand son domaine diffère du realm du profil, le formulaire avertit sans bloquer ; le serveur contrôle le couple quand l’un des deux est choisi
- **AC d’émission** et **AC de politique** : L’AC qui émet, et celle qu’XCEP annonce (l’AC d’émission si vide). L’identifiant de politique et les OID de modèles appartiennent au profil : fixés à sa création, ils ne changent pas quand l’une ou l’autre AC change
- **Modèles** : Le sous-ensemble proposé ; aucun coché propose les modèles de l’AC. Un groupe AD exigé et des champs du sujet épinglés peuvent remplacer ceux du modèle pour tout le profil
- **État** : Complet, Keytab manquant, Connecteur en échec ou Désactivé. Un profil désactivé refuse les postes de son realm ; ses clés restent dans le keytab servi, pour que le refus soit prononcé et audité par realm

Le **profil par défaut** est celui dont une installation 2.x a hérité ; il sert la liaison UsernamePassword et porte ses comptes. Une installation neuve n’en a pas : tant qu’aucun profil ne l’est, l’éditeur de profil propose **Profil par défaut** (sur un nouveau profil comme sur un profil enregistré), et les comptes apparaissent une fois la case cochée. Le profil par défaut n’est ensuite ni retiré ni déplacé, ni depuis cet écran ni par l’API ; il ne se supprime qu’en dernier profil. Sans realm, Kerberos est refusé tant qu’un realm n’est pas renseigné (en majuscules, ou lu dans son keytab) ; l’écran le dit.

### Liste de contrôle de configuration, par profil

Le formulaire du profil liste ce qui lui manque encore : realm, AC d’émission, keytab, un connecteur joignable quand il y en a un, un modèle qui autorise l’inscription automatique, et le profil activé.

### Découverte de stratégie (XCEP)

- **Autorité de certification** : L’AC dont les modèles sont annoncés et qui émet des certificats via le profil
- **Validité (jours)** : Validité des certificats émis via WSTEP quand la demande ne correspond à aucun modèle ; sinon, la validité du modèle correspondant s’applique

Un modèle avec un type de clé **ML-DSA** est annoncé par l’OID de son algorithme de clé, avec le Microsoft Software Key Storage Provider et une spécification de clé réservée à la signature. Il est masqué en mode FIPS quand le module FIPS n’approuve pas ML-DSA, et l’inscription depuis un vrai client Windows n’a pas encore été testée.

Un template **ECDSA** est annoncé en schéma de stratégie 3 avec sa courbe (\`ECDSA_P256\`, \`ECDSA_P384\`, \`ECDSA_P521\`) comme clé de signature et condensat de requête, le plus fort entre le condensat du template et celui de la courbe ; les templates RSA hors mode FIPS restent en schéma 2, qui ne nomme aucun condensat de requête : Windows signe alors sa requête CMC en SHA-1, ce qu’UCM accepte comme l’exigent ces clients ; une PKCS#10 simple signée en SHA-1 reste refusée. La clé de la requête doit convenir au template sous lequel elle est émise : même courbe ou même jeu ML-DSA, ou clé RSA au moins aussi longue (v2.251).

Une requête qui nomme son template, par OID (\`szOID_CERTIFICATE_TEMPLATE\`) ou par nom (\`szOID_ENROLL_CERTTYPE\`), est émise sous ce template ; un template que l’AC n’offre pas ou inactif, deux noms pour deux templates, ou des EKU que le template n’émet pas sont refusés. Chaque stratégie annonce l’extension \`szOID_CERTIFICATE_TEMPLATE\` de son template, que Windows CertEnroll copie dans sa requête, ce qui distingue deux templates aux EKU identiques (v2.252). Une requête qui n’en nomme aucun est appariée à un template par ses EKU. Un template dont tous les EKU ne sont jamais émis à un inscrit, comme la signature OCSP, n’est pas annoncé, et une requête pour lui est refusée. Le certificat porte les EKU de son template, pas ceux que la requête demande.

WSTEP ne sert que le type de requête Issue, renouvellements compris, et refuse un message dont le \`wsu:Timestamp\` a expiré depuis plus de 5 minutes. Une PKCS#10 simple ou une requête CMC est reconnue à son contenu quel que soit son ValueType, et chaque réponse porte la CMC Full PKI Response à côté du certificat.

### Kerberos / SPNEGO

Lie les points de terminaison XCEP/WSTEP authentifiés par Kerberos utilisés pour l’auto-inscription GPO silencieuse, afin que les machines et les utilisateurs soient authentifiés par leur ticket Kerberos plutôt que par une invite d’identifiants :
- **Nom de principal de service (SPN)** : p. ex. \`HTTP/ucm.example.com@EXAMPLE.COM\`, commun à tous les profils avec les interrupteurs XCEP, WSTEP et Kerberos
- **Keytab** : Un par profil, généré avec \`ktpass\` ou \`ktutil\` sur le contrôleur de domaine de son realm. Chaque entrée doit être \`HTTP/<host>@<realm of the profile>\` ; le formulaire liste par realm les entrées du fichier choisi et signale un realm qui n’est pas celui du profil. Les keytabs de tous les profils sont servis comme un seul fichier

> ⚠ Kerberos nécessite le **backend \`gssapi\`** côté serveur (les modules Python \`gssapi\` et \`krb5\`, installés tous deux par \`pyspnego[kerberos]\`, plus les bibliothèques Kerberos système) : le paquet SPNEGO de base seul ne suffit pas. Sans lui, l’authentification Kerberos ne fonctionnera pas même si elle est activée ici, et la liaison Kerberos n’est pas annoncée ; un avertissement s’affiche sur l’onglet.

Les images Docker embarquent ce backend depuis la v2.251.

**Ajouter une forêt** : le bouton de l’onglet ouvre un assistant qui met en place une forêt Active Directory en cinq étapes : les bascules partagées et le nom du service (le SPN \`HTTP/<hôte>\`, partagé par toutes les forêts et en lecture seule dès qu’un keytab est servi), un connecteur AD testé avant d’être créé, le profil de son realm, le keytab, puis la GPO et les vérifications d’un poste. Les commandes du contrôleur de domaine (compte de service, SPN, keytab par \`ktpass\` sur un compte neuf ou \`ktutil\` sur un compte existant) sont composées à partir du nom du service, du realm et du compte saisis, c’est pourquoi elles ne sont pas reprises ici ; le keytab passe un essai à blanc, puis est téléversé. Chaque étape enregistre par les mêmes routes que l’onglet, et fermer garde ce qui est enregistré.

Sur un Windows en français : l’assistant nomme la GPO avec les libellés de Windows en anglais ; la console les affiche ainsi (Windows Server 2025) :
- **Group Policy Management** : Gestion de stratégie de groupe
- **Computer Configuration > Policies > Windows Settings > Security Settings > Public Key Policies** : Configuration ordinateur > Stratégies > Paramètres Windows > Paramètres de sécurité > Stratégies de clé publique
- **User Configuration** : Configuration utilisateur
- **Certificate Services Client - Certificate Enrollment Policy** : Client des services de certificats - Stratégie d’inscription des certificats
- **Certificate Services Client - Auto-Enrollment** : Client des services de certificats - Inscription automatique
- **Configuration Model** et **Enabled** : Modèle de configuration et Activé
- **Windows integrated** : Intégrée Windows
- **Validate Server** : Valider le serveur
- **Enable for automatic enrollment and renewal** : Activer pour l’inscription et le renouvellement automatiques
- **Active Directory Enrollment Policy** : Stratégie d’inscription à Active Directory
- **Renew expired certificates, update pending certificates, and remove revoked certificates** : Renouveler les certificats expirés, mettre à jour les certificats en attente et supprimer les certificats révoqués
- **Update certificates that use certificate templates** : Mettre à jour les certificats qui utilisent les modèles de certificats
- **Trusted Root Certification Authorities** : Autorités de certification racines de confiance

**Retirer l’inscription Windows** : une fois qu’aucun profil ne reste et qu’une bascule, le SPN ou un indicateur de modèle reste, l’action sous les profils éteint XCEP, WSTEP et Kerberos et efface le SPN en une seule étape. Elle liste les modèles qui portent encore **Autoriser l’auto-inscription** ou **Construire le sujet depuis Active Directory**, tous cochés : les modèles cochés perdent leurs deux indicateurs, un modèle décoché les garde, et la section dit ensuite combien de modèles gardent un indicateur (un modèle encore marqué est de nouveau proposé si l’inscription Windows est rallumée). Un modèle utilisateur coché dont le motif de CN exige **Construire le sujet depuis Active Directory** perd aussi ce motif, et la fenêtre le signale. Supprimez d’abord les profils (un profil par lequel des certificats valides ont été émis est refusé : révoquez-les d’abord ; le profil par défaut part en dernier), puis les connecteurs AD. Éteindre WSTEP recharge l’écoute TLS, ce qui lève la limite TLS 1.2 du port HTTPS. L’action exige write:xcep, write:wstep et write:kerberos, et write:templates avec read:templates pour retirer les indicateurs des modèles (seul read:templates voit leurs noms). La bibliothèque Kerberos installée à la main reste : le guide d’administration dit comment la retirer.

### URL de stratégie d’inscription

Les mêmes pour tous les profils : Kerberos oriente un client d’après son realm, l’URL Certificat d’après le certificat qu’il présente.
- **Nom d’utilisateur/Mot de passe** (\`/ADPolicyProvider_CEP_UsernamePassword/service.svc\`) : Demande des identifiants ; pour l’inscription interactive « Demander un nouveau certificat », ne nécessite pas Active Directory
- **Kerberos** (\`/ADPolicyProvider_CEP_Kerberos/service.svc\`) : Aucune invite d’identifiants ; nécessite un client joint au domaine et une configuration GPO
- **Certificat** (\`/ADPolicyProvider_CEP_Certificate/service.svc\`) : Ni invite d’identifiants ni Kerberos : le client s’authentifie avec son certificat actuel comme certificat client TLS et lit la stratégie du profil de ce certificat (voir ci-dessous). Nécessite mTLS activé, en faisant confiance à l’AC d’émission du profil ou à une AC au-dessus, ou un proxy inverse qui termine TLS et transmet le certificat vérifié ; l’onglet avertit tant que mTLS est désactivé. Dans la stratégie de groupe, ajoutez-la avec le type d’authentification **Certificat X.509** et la priorité 1, à côté de l’URL de la première inscription avec un nombre plus élevé (10 par exemple) : Windows essaie d’abord le plus petit nombre

### Liaison de renouvellement par certificat

En plus de Nom d’utilisateur/Mot de passe et Kerberos, WSTEP prend en charge le **renouvellement par certificat client**, à l’image des vrais endpoints CES d’ADCS : le client prouve qu’il détient la clé privée d’un certificat **émis par UCM lui-même**, comme certificat client TLS (ce que fait Windows) ou par une signature XML-DSig de la requête de renouvellement (RST). Le certificat présenté est comparé **octet par octet** au certificat stocké pour l’AC configurée, le numéro de série ou le sujet seuls ne suffisent jamais. Cela permet aux clients Windows de renouveler sans surveillance avec leur certificat actuel, sans identifiants ni ticket Kerberos.

Un tel client découvre la stratégie par l’**URL de stratégie Certificat** (\`/ADPolicyProvider_CEP_Certificate/service.svc\`), aux mêmes conditions que le renouvellement : un certificat stocké ici, émis par l’inscription Windows sous un profil activé, ni révoqué, ni expiré, ni remplacé, issu de l’AC d’émission du profil ou d’une ancienne AC qu’il liste, présenté comme certificat client TLS (mTLS activé, ou un proxy qui le transmet). Il lit les modèles de ce profil, annoncés pour le renouvellement par clé : cette URL ne fait que renouveler. Le renouvellement reprend le sujet et le SAN du certificat, signe la demande avec sa clé, et Windows archive l’ancien certificat. Un client sans Kerberos, là où la liaison Kerberos est refusée en mode FIPS par exemple, s’inscrit donc une fois par Nom d’utilisateur/Mot de passe puis se renouvelle avec son seul certificat.

Pour que l’auto-inscription se serve de cette URL, Windows a besoin : de la stratégie de groupe **Certificate Services Client - Auto-Enrollment** activée, avec ses deux cases cochées, **Renew expired certificates, update pending certificates, and remove revoked certificates** et **Update certificates that use certificate templates** (intitulés de Windows en anglais) ; de la case **Enable for automatic enrollment and renewal** cochée sur l’entrée de cette URL et sur celle de la première inscription ; du même ID de stratégie sur l’entrée de cette URL et sur celle de la première inscription, qui doivent donc servir le même profil ; et de l’utilisation étendue de clé **Client Authentication** dans le modèle, puisque le certificat s’authentifie comme client TLS. L’auto-inscription renouvelle alors un certificat par cette URL dès qu’il entre dans sa période de renouvellement : Windows attend 80 % de la durée de vie du certificat et la période de renouvellement qu’annonce UCM, 20 % de la durée de validité du modèle (Microsoft recommande une période de renouvellement de plus de 8 heures). Un certificat inscrit d’abord par Nom d’utilisateur/Mot de passe se renouvelle par cette URL quand les deux partagent l’ID de stratégie du profil. Windows tient pour expiré un certificat auquel il reste moins d’une heure : l’auto-inscription demande alors un nouveau certificat, que cette URL ne peut pas servir, et chaque cycle journalise les événements 80, 82 et 13 (\`NTE_SILENT_CONTEXT\`) ; inscrivez de nouveau l’ordinateur par l’URL de première inscription. Sans la stratégie d’auto-inscription ou sans cette case, Windows ne demande rien : aucune requête n’atteint UCM, et aucune erreur n’apparaît d’un côté ni de l’autre ; \`certreq -machine -q -enroll -cert <thumbprint> renew\` renouvelle dans les deux cas.

XML-DSig n’a pas de méthode de signature ML-DSA : un certificat **ML-DSA** ne peut donc pas se renouveler ainsi, UCM nomme la clé dans son refus et le client inscrit un nouveau certificat.

Windows peut aussi renouveler avec \`certreq ... Renew\`, authentifié par le certificat à renouveler comme certificat client TLS : activez mTLS avec l’AC WSTEP, ou l’un de ses ancêtres, en confiance. Un renouvellement conserve le template et les EKU du certificat renouvelé (v2.248). Depuis la 3.0, seul un certificat émis par l’inscription Windows se renouvelle ainsi : un certificat signé dans l’interface est refusé (\`not issued through Windows enrollment\`) et doit être réémis par l’inscription Windows.

Depuis la 3.0, un renouvellement par certificat est servi par le profil que le certificat enregistre (un certificat WSTEP 2.x : le profil par défaut), sous l’AC d’émission de ce profil, et refusé quand le profil a été supprimé ou est désactivé ; chaque refus est audité avec le profil et la raison. Seul le SID est revérifié, par le connecteur du profil : révoquez le certificat d’un ordinateur retiré du groupe. Le certificat client TLS ne fonctionne que pour un profil dont l’AC d’émission est l’AC mTLS ou une AC qui en dépend, et pour une ancienne AC que le profil liste (ci-dessous) : un certificat que l’écouteur ne reconnaît pas est refusé pendant la poignée de main TLS, avant qu’UCM voie une requête, donc UCM n’audite rien (lire la sortie du client et le journal du service). Les autres profils se renouvellent uniquement par Kerberos (le profil du realm du principal sert et le nouveau certificat l’enregistre), et quand Kerberos refuse (demandeur retiré du groupe AD, profil désactivé) ils ne peuvent pas se renouveler. Le keytab Kerberos garde les clés des profils désactivés, si bien que leurs requêtes sont refusées avec une entrée d’audit : seule la suppression du profil les retire.

Par Kerberos, une demande signée par le certificat valide du demandeur, issu du même profil, le renouvelle quand elle nomme le modèle de ce certificat (ou que le certificat n’en porte aucun, comme un certificat émis avant la 3.0) : le certificat renouvelé est marqué remplacé par le nouveau, comme par la liaison par certificat, l’entrée d’audit est \`certificate.renewed\` et le webhook \`cert.renewed\`, et un second renouvellement du même certificat est refusé par l’une ou l’autre liaison (\`Renewed certificate superseded by a newer one\`). Une demande qui nomme un autre modèle est un enrôlement (\`certificate.issued\`), même quand le certificat qui la signe a déjà été renouvelé. Après un changement d’AC d’émission du profil, un certificat de l’ancienne AC se renouvelle de même : la nouvelle AC l’émet, et l’entrée d’audit \`certificate.renewed\` nomme l’ancien numéro de série et l’ancienne AC.

Après un changement d’AC d’émission du profil, l’AC sortante est ajoutée au profil sous **Anciennes AC qui renouvellent encore**, et l’audit du changement le dit. Un certificat émis par UCM sous le profil par une AC de la liste se renouvelle sur les deux liaisons aux mêmes règles (même modèle, même sujet, valide, enregistré) : l’AC actuelle émet le nouveau certificat, l’ancien est marqué remplacé, et \`certificate.renewed\` nomme l’ancien numéro de série et l’ancienne AC. Une ancienne AC retirée de la liste, révoquée ou supprimée ne renouvelle plus rien dès cet instant : la liaison par certificat refuse le renouvellement, et par Kerberos la demande est jugée comme un enrôlement. La liste ne fait que diminuer : retirez une AC pour arrêter ses renouvellements, par exemple après sa compromission ; une AC qui n’a jamais été l’AC d’émission du profil ne peut pas y figurer. Avec mTLS activé, l’écouteur TLS fait aussi confiance à chaque ancienne AC de la liste qui ne dépend pas de l’AC mTLS, pour que \`certreq ... Renew\` avec un certificat de cette AC atteigne UCM ; un enregistrement qui change ce qu’il reconnaît recharge l’écoute TLS (redémarrage progressif en haute disponibilité). Un certificat client que l’écouteur laisse passer sur une ancienne AC seule ne sert qu’au renouvellement WSTEP et à la découverte de stratégie par certificat : la connexion par certificat, EST et toutes les autres routes ne le voient pas, et tant qu’une ancienne AC est reconnue, il en va de même pour tout certificat client dont l’émetteur n’est pas une AC d’UCM dépendant de l’AC mTLS.

### Extension de sécurité SID (KB5014754)

Lors d’une **émission authentifiée par Kerberos**, UCM intègre le SID AD du demandeur dans l’extension de sécurité SID de Microsoft (\`szOID_NTDS_CA_SECURITY_EXT\`) du certificat émis. Les contrôleurs de domaine l’utilisent pour le **mappage fort de certificats** (KB5014754) : requis depuis l’application par AD du mappage fort pour l’authentification par certificat (connexion par carte à puce, PKINIT). Avec le connecteur AD activé, une requête dont le SID ne peut pas être résolu est refusée plutôt qu’émise sans lui, y compris pour un principal d’un realm autre que le domaine du connecteur. Un renouvellement WSTEP, EST ou SCEP reprend l’extension SID du certificat qu’il renouvelle, jamais celle de la CSR ; si le connecteur AD est activé, ce SID doit encore désigner un compte de l’annuaire.

### Sujets dérivés d’AD

Un modèle de certificat peut choisir **Construire le sujet depuis Active Directory** (Modèles → Inscription) : pour l’auto-inscription GPO sans surveillance, le sujet et le SAN sont dérivés de l’objet AD du demandeur via le connecteur AD au lieu d’exiger que le client en fournisse un, comme pour un modèle ADCS réel configuré pour l’auto-inscription. Sur les endpoints Kerberos, le sujet d’un tel modèle et de chaque modèle machine (types Serveur web, VPN, signature OCSP) vient toujours d’Active Directory, quoi que nomme la requête : un modèle machine prend le nom DNS de l’ordinateur, est refusé à un compte utilisateur, et un modèle « Construire le sujet depuis Active Directory » est refusé à un ordinateur. Un modèle sans l’un ni l’autre garde le sujet fourni par le client, à condition qu’il configure ses EKU, comme tout modèle sur les endpoints Nom d’utilisateur/Mot de passe, qui n’ont pas d’identité d’annuaire pour en construire un. Sur les endpoints Kerberos, une requête qui ne correspond à aucun modèle reçoit aussi son sujet d’Active Directory : le nom DNS d’un ordinateur, celui d’un utilisateur seulement si un modèle l’a choisi, sinon elle est refusée. Indépendamment, **Autoriser l’auto-inscription** annonce le modèle comme \`autoEnroll=true\` dans la stratégie d’inscription de certificats, afin que les clients authentifiés par GPO/Kerberos le demandent automatiquement à la connexion.

## À propos

- **Informations système**, **Liens & Ressources** et le lien **Soutenir UCM** mènent à Ko-fi. Les administrateurs voient aussi une carte Ko-fi masquable une fois par version d’UCM
- **Vérifier la préparation à FIPS** (admin:system) : liste ce que le mode FIPS refuserait sur cette instance (hachages de mots de passe scrypt, autorités Ed25519 sur un module sans EdDSA, sauvegardes Argon2id, PostgreSQL sans TLS, secrets HMAC de moins de 14 octets...), avec un remède pour chacun. Rien n’est modifié. En mode FIPS, ses points bloquants sont aussi écrits dans le journal à chaque démarrage, une ligne d’erreur chacun avec son remède, et l’état du service les porte ; UCM démarre quand même et refuse chaque opération concernée à son usage
`
  }
}
