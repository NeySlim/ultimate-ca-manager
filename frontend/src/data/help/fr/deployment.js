export default {
  helpContent: {
    title: 'Déploiement',
    subtitle: 'Cibles, historique, renouvellement automatique',
    overview: 'Envoyez les certificats et les CRL aux serveurs qui s’en servent, et renouvelez-les avant leur expiration.',
    sections: [
      {
        title: 'Onglets',
        items: [
          { label: 'Cibles', text: 'Les serveurs et équipements qu’UCM peut joindre. Déployer un certificat ouvre l’assistant' },
          { label: 'Historique', text: 'Les 200 dernières livraisons de toutes les cibles, celles en échec avec leur cause et Réessayer' },
          { label: 'Renouvellement automatique', text: 'Quand et pour quels certificats le serveur renouvelle de lui-même, et qui est prévenu' },
        ]
      },
      {
        title: 'Hooks de déploiement (v2.215)',
        content: "Enrôlement › Déploiement (réservé aux admins) : connexions SSH/SFTP réutilisables, ou requêtes d’API HTTP, pour les déploiements de certificats et de CRL. Les chemins et la commande de rechargement facultative se règlent sur chaque déploiement SSH.",
        items: [
          { label: 'Cible', text: "Hôte, port, utilisateur SSH. UCM génère une clé ed25519 (installez la clé publique affichée sur la cible) ou accepte une clé privée importée, stockée chiffrée" },
          { label: 'Cible API HTTP (v2.252)', text: "URL, méthode (POST, PUT, PATCH), en-têtes de requête stockés chiffrés et jamais réaffichés, et un modèle de corps avec {{cert_pem}}, {{fullchain_pem}}, {{cn}}, {{serial}}... ainsi que les filtres |json, |jsonstr, |b64 et |urlencode. Un corps JSON est vérifié à l’enregistrement. La clé privée ({{key_pem}}) ne part qu’avec l’accord explicite de la cible et une URL https ; le certificat TLS est toujours vérifié, contre une ancre de confiance collée si l’appliance est auto-signée. Les redirections sont refusées, les adresses de métadonnées cloud et de loopback bloquées. Certificats uniquement : les CRL restent sur les cibles SSH" },
          { label: "Clé d’hôte", text: "Épinglée à la première connexion réussie (trust-on-first-use) ; tout changement ultérieur fait échouer la connexion. Changer l’hôte ré-épingle la clé" },
          { label: 'Commande de rechargement', text: "Une commande facultative, configurée sur chaque liaison de certificat ou de CRL et exécutée après un envoi réussi (par ex. systemctl reload nginx) : exit 0 = succès, pas de templating. Un envoi dispose de 150 secondes en tout : démarrez un service lent en arrière-plan, p. ex. systemctl --no-block restart tomcat" },
          { label: 'Liaisons', text: "Les certificats sont attachés depuis le panneau de détails du certificat, les CRL depuis CRL & OCSP. Chaque liaison possède ses chemins, ses options de fichier et sa commande de rechargement" },
          { label: 'Livraison', text: "Les envois s’exécutent de façon asynchrone via une file durable avec réessais et backoff ; statut par livraison, « Déployer maintenant » et réessai manuels, piste d’audit complète" },
          { label: 'Moindre privilège', text: "Utilisez un compte SSH dédié sur chaque cible : accès en écriture aux chemins des certificats et permission de recharger le service, rien de plus" },
          { label: "Assistant", text: "Déployer un certificat ouvre ici le même assistant en quatre étapes ; sa troisième étape demande le certificat. Ce que chaque étape a enregistré le reste si la fenêtre est fermée, et une réouverture reprend où elle s’était arrêtée tant que vous restez sur cet onglet ; une fois l’onglet quitté (y compris pour un autre onglet de cette page), l’assistant repart de l’étape 1" },
        ]
      },
      {
        title: 'Renouvellement automatique',
        items: [
          { label: 'Sources', text: 'Le planificateur renouvelle les certificats dont le serveur détient la clé privée : par défaut ceux émis depuis le formulaire ou une requête signée (« manual »), ainsi que les enrôlements SCEP, ACME et EST à clé générée par le serveur. Les appareils qui détiennent leur propre clé se renouvellent via leur protocole. Les certificats émis par une demande approuvée (« approval ») sont renouvelés une fois cette source cochée ; le planificateur ne redemande une approbation que sous une politique qui régit les renouvellements' },
          { label: 'En attente d’approbation', text: 'Un certificat dont le renouvellement est en file d’approbation est laissé à cette décision, tant qu’elle peut intervenir avant l’expiration du certificat' },
          { label: 'Renouvelé entre-temps', text: 'Un certificat qu’un opérateur a renouvelé pendant le lot n’est pas renouvelé une seconde fois ; un certificat supprimé pendant le lot est ignoré' },
          { label: 'Échec', text: 'Un e-mail par échec, aux adresses définies ici ou à défaut aux destinataires des alertes d’expiration. Le certificat reste dans À traiter jusqu’à ce qu’il soit renouvelé, remplacé, archivé ou révoqué' },
          { label: 'Version précédente', text: 'Le certificat qu’un renouvellement remplace est révoqué une heure après que chaque déploiement a envoyé le nouveau et que sa commande de rechargement a réussi. Une cible HTTP, ou un déploiement sans commande de rechargement, ne prouve rien : la version précédente reste valide jusqu’à son terme. Un déploiement suspendu retient la révocation jusqu’à ce qu’il soit activé et livré, ou retiré' },
          { label: 'Certificats courts', text: 'Le renouvellement ne commence jamais avant le dernier tiers de la durée d’un certificat : un certificat de 27 jours est renouvelé à 9 jours de l’échéance, et non dès son émission' },
          { label: 'Exécuter maintenant', text: 'Exécute immédiatement une passe de renouvellement et signale les certificats arrivant à expiration qu’elle a laissés de côté, comptés par motif : pas encore dans le dernier tiers de leur durée de vie, clé privée non détenue par le serveur, source non sélectionnée' },
          { label: "Digest de signature (v2.251)", text: "Un renouvellement conserve le condensat du certificat d’origine tant qu’il est au moins celui qui correspond à la clé de l’AC et que les politiques l’autorisent ; sinon il suit la règle d’émission : sous une AC P-384 ou P-521, un original en SHA-256 est renouvelé en SHA-384 ou SHA-512" },
        ]
      },
    ],
    tips: [],
    warnings: [],
  },
  helpGuides: {
    title: 'Déploiement',
    content: `
## Vue d’ensemble

Envoyez les certificats et les CRL aux serveurs qui s’en servent, et renouvelez-les avant leur expiration.

## Cibles

- **SSH/SFTP** : UCM écrit le certificat, sa chaîne et sa clé aux chemins de chaque déploiement, puis lance sa commande de rechargement
- **API HTTP** : UCM envoie une requête dont vous écrivez le corps ; la clé privée ne part que si la cible l’autorise, en https
- **Tester la connexion** vérifie une cible sans rien envoyer. Les autres actions (modifier, clé publique, supprimer) sont dans le menu en bout de ligne
- **Déployer un certificat** ouvre l’assistant : certificat, cible, chemins, première livraison

## Historique

Chaque livraison avec sa cible, sa date et son résultat. Une livraison en échec donne sa cause ; **Réessayer** la renvoie. Celles en attente sont relancées d’elles-mêmes, de plus en plus tard.

## Renouvellement automatique

Les paramètres de renouvellement automatique pilotent le planificateur de renouvellement.

- **Sources** : le planificateur renouvelle les certificats dont le serveur détient la clé privée : par défaut ceux émis depuis le formulaire ou une requête signée (« manual »), ainsi que les enrôlements SCEP, ACME et EST à clé générée par le serveur. Les appareils qui détiennent leur propre clé se renouvellent via leur protocole. Les certificats émis par une demande approuvée (« approval ») sont renouvelés une fois cette source cochée ; le planificateur ne redemande une approbation que sous une politique qui régit les renouvellements
- **En attente d’approbation** : un certificat dont le renouvellement est en file d’approbation est laissé à cette décision, tant qu’elle peut intervenir avant l’expiration du certificat
- **Renouvelé entre-temps** : un certificat qu’un opérateur a renouvelé pendant le lot n’est pas renouvelé une seconde fois ; un certificat supprimé pendant le lot est ignoré
- **Échec** : un e-mail par échec, aux adresses définies ici ou à défaut aux destinataires des alertes d’expiration. Le certificat reste dans **À traiter** jusqu’à ce qu’il soit renouvelé, remplacé, archivé ou révoqué
- **Version précédente** : ce que devient le certificat qu’un renouvellement remplace. Par défaut, il est révoqué une heure après que chaque déploiement a envoyé le nouveau et que sa commande de rechargement a réussi. Une cible HTTP, ou un déploiement sans commande de rechargement, ne prouve rien : la version précédente reste valide jusqu’à son terme. Un déploiement suspendu retient la révocation jusqu’à ce qu’il soit activé et livré, ou retiré
- **Certificats courts** : le renouvellement ne commence jamais avant le dernier tiers de la durée d’un certificat : un certificat de 27 jours est renouvelé à 9 jours de l’échéance, et non dès son émission
- **Exécuter maintenant** : exécute immédiatement une passe de renouvellement et signale les certificats arrivant à expiration qu’elle a laissés de côté, comptés par motif : pas encore dans le dernier tiers de leur durée de vie, clé privée non détenue par le serveur, source non sélectionnée
`
  }
}
