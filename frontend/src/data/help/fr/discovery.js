export default {
  helpContent: {
    title: 'Découverte de certificats',
    subtitle: 'Trouver les certificats TLS sur votre réseau',
    overview: 'Analysez votre réseau pour trouver les certificats TLS déployés sur les serveurs et terminaux, et rapprochez-les de votre inventaire PKI géré. Localisez les certificats non suivis, détectez les changements et surveillez les certificats en voie d’expiration hors du contrôle d’UCM.',
    sections: [
      {
        title: 'Vues',
        items: [
          { label: 'Analyses', text: 'La page s’ouvre sur les analyses, une par profil de scan : sa plage, ce que sa dernière exécution a trouvé et quand, et l’état de cette exécution (Terminée, En échec, En cours, Planifiée, Jamais lancée). Un nom l’ouvre dans le panneau de détail, avec Analyser maintenant, Modifier… et Supprimer…' },
          { label: 'Certificats trouvés', text: 'Tous les certificats rencontrés par les analyses, avec hôte, émetteur, expiration et état ; la recherche, les pastilles d’état et le filtre par analyse sont appliqués par le serveur. Un nom ouvre le certificat : ses problèmes, sa version TLS et son chiffrement, la chaîne envoyée par le serveur, son PEM, et Télécharger et importer. Les certificats cochés s’enregistrent ou s’importent ensemble' },
          { label: 'Historique des analyses', text: 'Chaque exécution, d’une analyse ou d’une analyse rapide, de la plus récente à la plus ancienne. Une exécution s’ouvre sur ses hôtes : le nombre de chaque résultat, puis chaque hôte avec la raison d’un échec, y compris pendant le scan. Filtrez, cherchez et exportez en CSV ou JSON. Les hôtes sont conservés pour la dernière exécution de chaque analyse et pour les 20 dernières analyses rapides, les totaux pour toutes' },
        ]
      },
      {
        title: 'Analyse',
        items: [
          { label: 'Scan rapide', text: 'Scan ponctuel sans enregistrer de profil, saisissez cibles et ports, les résultats arrivent en direct' },
          { label: 'Cibles', text: 'Une par ligne, ou séparées par des virgules : nom d’hôte, IP, plage IPv4 (192.0.2.0/24) ou hôte:port (mail.example.com:465). Un joker DNS (*.example.com), une plage IPv6 et une plage IPv4 de plus de 65 536 hôtes sont refusés dans le formulaire : l’analyse n’atteint aucun hôte pour les deux premiers et refuse le troisième' },
          { label: 'Ports', text: 'Ports TCP séparés par des virgules (p. ex. 443, 8443, 636), ou le préréglage des ports courants' },
          { label: 'Protocole', text: 'Ce qui est échangé avant TLS, pour chaque port de l’analyse ou de l’analyse rapide : Automatique ouvre STARTTLS sur les ports 25 et 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) et 21 (FTP) et TLS direct ailleurs ; choisissez SMTP, IMAP, POP3, LDAP ou FTP pour un tel service sur un autre port. Un certificat trouvé indique le protocole avec lequel il a été lu, et une nouvelle tentative le conserve' },
          { label: 'Options avancées', text: 'Résolution DNS inverse (enregistrements PTR), désactivée par défaut : active, chaque scan cherche le nom de chaque hôte qui a présenté un certificat, deux secondes au plus chacun, et rafraîchit les noms gardés. Délai d’attente et concurrence' },
          { label: 'Noms DNS inverses', text: 'La colonne Hôte montre le nom d’un hôte (son nom SNI, sinon son nom DNS inverse) au-dessus de son adresse, et la recherche porte sur les deux. Résoudre tous les noms, ou Résoudre les noms de ce profil quand la liste est filtrée sur une analyse, cherche les noms en tâche de fond, huit à la fois et deux secondes au plus chacun ; Résoudre le nom, dans le panneau d’un certificat, le fait pour un hôte. Un nom trouvé par le système (fichier hosts compris) remplace l’ancien. Quand il n’en trouve pas, l’enregistrement PTR est demandé directement aux serveurs DNS : un nom inexistant ou sans enregistrement PTR efface l’ancien, un délai dépassé ou un serveur qui ne répond pas le garde' },
          { label: 'Planification', text: 'Les profils s’exécutent manuellement ou automatiquement toutes les 1h / 6h / 12h / 24h / 7j' },
          { label: 'Notifications', text: 'Alertes e-mail sur nouveaux certificats, changements de certificat ou expiration imminente. Un certificat trouvé via SNI sur une cible IP est compté comme nouveau à chaque scan' },
        ]
      },
      {
        title: 'Statuts des résultats',
        items: [
          { label: 'En inventaire', text: 'L’empreinte SHA-256 du certificat correspond à un certificat de l’inventaire UCM. Il change dès que le certificat est importé ou émis' },
          { label: 'Hors inventaire', text: 'Trouvé sur le réseau mais absent de l’inventaire, candidat à une prise en gestion. Cela ne dit que sa place dans l’inventaire : sa date de fin porte sa validité, en jours à l’approche, ou Expiré' },
          { label: 'Version précédente', text: 'Le serveur sert encore un certificat déjà renouvelé dans UCM : installez-y le nouveau' },
          { label: 'En erreur', text: 'Le terminal a répondu mais sa poignée de main TLS ou son certificat a échoué (SNI rejeté, certificat illisible). Une connexion refusée, un délai dépassé, un échec DNS ou réseau ne laisse aucune ligne ici : l’hôte figure parmi les hôtes de l’exécution. Relancez une ligne, ou Réessayer toutes les erreurs de la page courante' },
          { label: 'Modifié', text: 'Un terminal présentant un certificat différent du scan précédent est signalé avec un horodatage Dernier changement' },
        ]
      },
    ],
    tips: [
      'Filtrez les certificats trouvés avec les pastilles d’état : Tous, En inventaire, Hors inventaire, Expirent sous 30 jours, Expirés, En erreur. Les deux pastilles d’expiration laissent de côté les lignes en erreur',
      'L’export télécharge en CSV les certificats trouvés que montrent la recherche, l’état et le filtre par analyse',
      'Planifiez un scan quotidien de vos sous-réseaux serveurs avec la notification de nouveau certificat activée',
    ],
    warnings: [
      'Lancer des scans et gérer les profils exige des permissions admin ; un sous-réseau de profil est plafonné à 1024 adresses (/22), un CIDR saisi comme cible à 65 536 hôtes',
    ],
  },
  helpGuides: {
    title: 'Découverte de certificats',
    content: `
## Vue d’ensemble

La découverte de certificats analyse votre réseau pour trouver les certificats TLS déployés sur les serveurs et terminaux, et les rapproche de votre inventaire PKI géré. Utilisez-la pour localiser les certificats non suivis, détecter les changements et surveiller les certificats en voie d’expiration hors du contrôle d’UCM.

## Vues

### Analyses
La page s’ouvre sur les analyses, une par profil de scan : sa plage, ce que sa dernière exécution a trouvé et quand, et l’état de cette exécution (**Terminée**, **En échec**, **En cours**, **Planifiée**, **Jamais lancée**). Un nom ouvre l’analyse dans le panneau de détail : **Aperçu** donne ses propriétés et sa description, **Exécutions** ses exécutions ; **Analyser maintenant**, **Modifier…** et **Supprimer…** demandent admin:system. **Nouvelle analyse…** en crée une.

### Certificats trouvés
Tous les certificats rencontrés par les analyses, avec hôte, émetteur, expiration et état. Un nom ouvre le certificat dans le panneau de détail : sujet, émetteur, validité, extensions et empreintes, et, pour un certificat en erreur, l’erreur et une indication sur sa cause.

Le panneau montre ce que montrerait le vérificateur SSL : les problèmes, la version TLS et le chiffrement, la **Chaîne** envoyée par le serveur et le **PEM**. **Télécharger et importer** enregistre le certificat ou l’importe dans UCM, avec sa chaîne dans le magasin de confiance si on le demande ; une clé privée n’en fait jamais partie. Cochez plusieurs certificats, puis **Télécharger ou importer…**, pour les traiter ensemble. Un certificat lu en dernier par une version antérieure montre sa chaîne et sa version TLS après l’analyse suivante.

La colonne Hôte montre le nom de l’hôte (son nom SNI, sinon son nom DNS inverse) au-dessus de son adresse, et la recherche porte sur les deux noms. **Résoudre tous les noms** (ou **Résoudre les noms de ce profil**, quand la liste est filtrée sur une analyse) cherche les noms en tâche de fond, huit à la fois et deux secondes au plus chacun, puis recharge la liste ; **Résoudre le nom**, dans le panneau d’un certificat, le fait pour un hôte. Un nom trouvé par le système (fichier hosts compris) remplace l’ancien. Quand il n’en trouve pas, l’enregistrement PTR est demandé directement aux serveurs DNS : un nom inexistant ou sans enregistrement PTR efface l’ancien, un délai dépassé ou un serveur qui ne répond pas le garde.

### Historique des analyses
Chaque exécution, d’une analyse ou d’une analyse rapide, de la plus récente à la plus ancienne. Une exécution s’ouvre sur ses **Hôtes** : le nombre de chaque résultat (nouveau certificat, modifié, inchangé, échec TLS, sans réponse, refusé, nom inconnu, injoignable, non autorisé, vérification en échec), puis chaque hôte avec la raison de son échec. Un résultat restreint la liste, la recherche trouve un hôte, un nom ou une erreur, et le menu ⋯ exporte la liste en CSV ou JSON. Les hôtes apparaissent pendant le scan, et un scan interrompu garde ceux qu’il avait lus. Ils sont conservés pour la dernière exécution de chaque analyse et pour les 20 dernières analyses rapides ; les totaux sont conservés pour toutes les exécutions.

## Scan rapide

Lancez un scan ponctuel sans enregistrer de profil :

1. Cliquez sur **Analyse rapide…**
2. Saisissez la **plage**, une cible par ligne ou séparées par des virgules : nom d’hôte, IP, plage IPv4 (\`192.0.2.0/24\`) ou \`hôte:port\` (\`mail.example.com:465\`). Un joker DNS, une plage IPv6 et une plage IPv4 de plus de 65 536 hôtes sont refusés dans le formulaire
3. Saisissez les **ports** : ports TCP séparés par des virgules (p. ex. \`443, 8443, 636\`), ou choisissez le préréglage des ports courants
4. Ajustez éventuellement les **options avancées** : résolution DNS inverse (enregistrements PTR), délai d’attente, concurrence
5. Cliquez sur **Démarrer le scan** : la progression s’affiche en direct via WebSocket

Le **Protocole** d’une analyse ou d’une analyse rapide vaut pour tous ses ports : **Automatique** ouvre STARTTLS sur les ports 25 et 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) et 21 (FTP) et TLS direct sur tout autre port ; choisissez SMTP, IMAP, POP3, LDAP ou FTP pour un tel service sur un autre port. Un certificat trouvé indique le protocole avec lequel il a été lu, un serveur qui ne propose pas STARTTLS est listé en erreur, et une nouvelle tentative garde le protocole.

## Profils de scan

Les profils enregistrent une configuration de cibles pour un usage répété :

- **Cibles et ports** : mêmes formats que le scan rapide
- **Planification** : manuelle, ou automatique toutes les 1h / 6h / 12h / 24h / 7j
- **Notifications** : alertes e-mail lorsque de nouveaux certificats sont découverts, lorsqu’un certificat change sur un terminal, ou lorsque des certificats découverts arrivent à expiration. Un certificat trouvé via SNI sur une cible IP est compté comme nouveau à chaque scan

Lancez une analyse à la demande avec **Analyser maintenant** dans son panneau de détail, ou laissez le planificateur la lancer à l’intervalle configuré.

## Statuts des résultats

- **En inventaire** : L’empreinte SHA-256 du certificat correspond à un certificat de l’inventaire UCM
- **Hors inventaire** : Trouvé sur le réseau mais absent de l’inventaire : candidat à une prise en gestion
- **Version précédente** : Le serveur sert encore un certificat déjà renouvelé dans UCM : installez-y le nouveau
- **En erreur** : Le terminal a répondu mais sa poignée de main TLS ou son certificat a échoué (SNI rejeté, certificat illisible). Une connexion refusée, un délai dépassé, un échec DNS ou réseau ne laisse aucune ligne ici : l’hôte figure parmi les hôtes de l’exécution

### Détection des changements
Lorsqu’un terminal présente un certificat différent du scan précédent, le changement est enregistré (empreinte précédente conservée, horodatage **Dernier changement**) et peut déclencher une notification.

## Filtrage et export

- **Pastilles d’état** : Tous, En inventaire, Hors inventaire, Expirent sous 30 jours, Expirés, En erreur. Les deux pastilles d’expiration comptent et listent les certificats qui expirent dans les 30 jours ou ont déjà dépassé leur date de fin, sans les lignes en erreur
- **Filtre par profil** : Restreindre les résultats à un profil de scan
- **Export** : Télécharger en CSV les certificats trouvés que montrent la recherche, l’état et le filtre par analyse
- **Réessayer** : Relancer individuellement les cibles en erreur, ou **Réessayer toutes les erreurs** affichées sur la page courante
- **Résoudre tous les noms** (ou **Résoudre les noms de ce profil**) : noms DNS inverses des hôtes trouvés, en tâche de fond ; **Résoudre le nom** dans le volet d’un certificat pour un seul hôte

## Limites et sécurité

- Un sous-réseau de profil est plafonné à 1024 adresses (équivalent d’un /22 IPv4), un CIDR saisi comme cible à 65 536 hôtes ; jusqu’à 1000 cibles par scan de profil
- Les plages privées RFC1918 et le loopback sont analysables : modèle de déploiement on-prem d’UCM ; les plages link-local, multicast et réservées sont bloquées
- Les scans lancés à la main et les modifications de profils sont journalisés dans l’audit ; les exécutions planifiées ne le sont pas

## Permissions

- **read:certificates** : Consulter les certificats découverts, les profils et l’historique
- **admin:system** : Créer/modifier des profils et lancer des scans
- **write:certificates** : Importer les certificats trouvés dans UCM
- **delete:certificates** : Supprimer des résultats découverts

> 💡 Planifiez un scan quotidien de vos sous-réseaux serveurs et activez la notification de nouveau certificat : cela repère les certificats déployés en dehors de votre processus PKI.
`
  }
}
