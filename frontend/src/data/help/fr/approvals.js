export default {
  helpContent: {
    title: 'Demandes d\'approbation',
    subtitle: 'Gestion du flux d\'approbation de certificats',
    overview: 'Examinez et gérez les demandes d\'approbation de certificats. Lorsqu\'une politique exige une approbation, l\'émission du certificat est suspendue jusqu\'à ce que le nombre requis d\'approbateurs aient examiné et approuvé la demande.',
    sections: [
      {
        title: 'Cycle de vie des demandes',
        items: [
          { label: 'En attente', text: 'En attente d\'examen, le certificat ne peut pas encore être émis' },
          { label: 'Approuvée', text: 'Toutes les approbations requises ont été reçues, le certificat peut être émis' },
          { label: 'Rejetée', text: 'Tout rejet arrête immédiatement la demande' },
          { label: 'Expirée', text: 'Non décidée sous sept jours ; clôturée comme expirée et jamais comptée comme en attente' },
          { label: 'Annulée', text: 'Son demandeur a effectué l\'action directement ou approuvé un doublon : personne n\'approuve sa propre demande' },
        ]
      },
      {
        title: 'Origine des demandes',
        items: [
          { label: 'Formulaire d\'émission', text: 'Une demande de certificat correspondant à une politique qui exige une approbation' },
          { label: 'Signature de CSR et signature en masse', text: 'La signature d\'une requête stockée, seule ou depuis Opérations, est mise en file de la même façon ; l\'approbation effectue la signature' },
          { label: 'Renouvellement', text: 'Le renouvellement d\'un certificat, seul ou en masse, est également mis en file ; un renouvellement impossible à honorer (révoqué, clé non détenue par le serveur) est refusé immédiatement' },
          { label: 'Révocation', text: 'La révocation d\'un certificat (seul, en masse, depuis les certificats utilisateur) ou d\'une CA intermédiaire sous une politique de révocation est mise en file ; l\'approbation révoque avec le motif demandé' },
          { label: 'Planificateur', text: 'Sous une politique de renouvellement, le planificateur met le renouvellement en file ; l\'approbation re-signe la clé détenue par le serveur, comme l\'aurait fait le planificateur' },
          { label: 'Administrateurs', text: 'Contournent la file sur tous les chemins, comme sur le formulaire d\'émission' },
        ]
      },
      {
        title: 'Demandes clôturées à votre place',
        items: [
          { label: 'Signée ou renouvelée directement', text: 'Une demande en file dont la cible a entre-temps été signée ou renouvelée par un administrateur est clôturée comme approuvée par cette action et liée au certificat' },
          { label: 'Supprimée ou révoquée', text: 'Une demande dont la cible a été supprimée ou révoquée est clôturée comme rejetée ; une suspension de certificat laisse la demande de renouvellement en attente jusqu\'à la levée de la suspension' },
          { label: 'Déjà satisfaite', text: 'Approuver une demande déjà satisfaite la clôture sur le certificat existant ; approuver l\'une de plusieurs demandes pour la même cible clôture les autres comme approuvées par vous' },
          { label: 'Cible disparue', text: 'Approuver une demande dont la requête stockée, le certificat ou la CA n\'existe plus la clôture comme rejetée' },
          { label: 'Révoquée ou renouvelée entre-temps', text: 'Une révocation en file dont le certificat a été révoqué directement est clôturée comme approuvée ; si le certificat a été renouvelé depuis, elle est clôturée comme rejetée à l\'approbation' },
          { label: 'Échéance', text: 'Une demande attend sept jours ; passé ce délai, elle est clôturée comme expirée, jamais comptée comme en attente, et le planificateur de renouvellement reprend pour son certificat' },
        ]
      },
    ],
    tips: [
      'Tout rejet unique arrête immédiatement l\'approbation : c\'est intentionnel pour la sécurité.',
      'Tant qu\'un renouvellement attend une approbation, le planificateur laisse le certificat à cette décision, tant qu\'elle peut intervenir avant l\'expiration du certificat ; sous une politique de renouvellement, il ne renouvelle jamais sans elle.',
      'Chaque décision et son commentaire sont conservés dans la chronologie d\'approbation de la demande ; le journal d\'audit enregistre les approbations, pas le commentaire, une demande mise en file ni un rejet.',
    ],
  },
  helpGuides: {
    title: 'Demandes d\'approbation',
    content: `
## Vue d'ensemble

La page des approbations affiche toutes les demandes de certificats qui nécessitent une approbation manuelle avant l'émission. Les flux d'approbation sont configurés dans les **politiques** : lorsqu'une politique a « Approbation requise » activé, toute demande de certificat correspondante crée une demande d'approbation ici.

## Cycle de vie des demandes

### En attente
La demande est en attente d'examen. Le certificat ne peut pas être émis tant que le nombre requis d'approbateurs n'a pas approuvé. Les demandes en attente apparaissent en premier par défaut.

### Approuvée
Toutes les approbations requises ont été reçues. Le certificat sera émis automatiquement une fois approuvé.

### Rejetée
Tout rejet unique arrête immédiatement la demande. Le certificat ne sera pas émis. Un commentaire de rejet est requis pour expliquer le motif.

### Expirée
La demande n'a pas été décidée sous sept jours. Les demandes expirées doivent être soumises à nouveau.

### Annulée
Son demandeur a effectué l'action directement, ou approuvé une autre demande pour la même cible : personne n'approuve sa propre demande, elle est donc clôturée sans vote.

## Origine des demandes

Au-delà du formulaire d'émission, une politique qui exige une approbation met aussi en file :
- **Signature de CSR** et **signature en masse** depuis Opérations : l'approbation effectue la signature
- **Renouvellement** et **renouvellement en masse** : l'approbation effectue le renouvellement ; un renouvellement impossible à honorer (certificat révoqué, clé non détenue par le serveur) est refusé immédiatement au lieu d'être mis en file
- **Révocation** (d'un certificat, en masse, d'un certificat utilisateur, d'une CA intermédiaire) sous une politique de révocation : l'approbation révoque avec le motif et la date d'invalidité demandés, après une nouvelle vérification (un certificat renouvelé depuis la demande n'est pas révoqué)
- Le **planificateur de renouvellement**, sous une politique de renouvellement : il met le renouvellement en file une fois, et l'approbation l'effectue comme l'aurait fait le planificateur

Les administrateurs contournent la file sur tous les chemins.

## Demandes clôturées à votre place

- Une demande en file dont la cible a entre-temps été **signée ou renouvelée directement** par un administrateur est clôturée comme approuvée par cette action et liée au certificat
- Une demande dont la cible a été **supprimée ou révoquée** est clôturée comme rejetée ; une suspension de certificat laisse la demande de renouvellement en attente jusqu'à la levée de la suspension
- Approuver une demande **déjà satisfaite** la clôture sur le certificat existant ; approuver l'une de plusieurs demandes pour la même cible clôture les autres comme approuvées par vous
- Approuver une demande dont la requête stockée, le certificat ou la CA **n'existe plus** la clôture comme rejetée
- Une révocation en file dont le certificat a été **révoqué directement** est clôturée comme approuvée (annulée si son demandeur l'a révoqué) ; si le certificat a été **renouvelé** depuis, elle est clôturée comme rejetée à l'approbation ; pendant une suspension du certificat, elle attend la levée de la suspension

Une clôture comme rejetée notifie les webhooks comme le fait un rejet ; une clôture comme approuvée n'envoie aucun webhook.

## Échéance

Une demande attend **sept jours** une décision. Passé ce délai, elle est clôturée comme expirée, n'est jamais comptée comme en attente, et le planificateur de renouvellement reprend pour son certificat. Tant qu'un renouvellement attend une approbation, le planificateur laisse le certificat à cette décision, tant qu'elle peut intervenir avant l'expiration du certificat ; sous une politique de renouvellement, il ne renouvelle jamais sans elle.

## Ce qui sera émis
Avant la décision, le détail et la fenêtre de décision décrivent le certificat tel que son émission le construirait, CSR, type, modèle et options réunis. Une AC intermédiaire est annoncée en premier, avec ses niveaux et ses limites de nom. La signature des réponses OCSP, la signature de code, l’horodatage, l’ouverture de session par carte à puce et « tout usage » ressortent, comme un certificat dont les clients ne vérifient pas la révocation. Ce qu’UCM ajoute à chaque certificat (identifiants de clé, adresses et politique de l’AC) n’est pas listé.

Un renouvellement dit s’il est identique au certificat renouvelé, ou ce qui en diffère. Quand un modèle, une politique ou le remplacement de l’AC change ce qu’une demande en attente émettrait, le détail dit ce qui a changé, les approbations déjà données ne comptent plus et leurs auteurs peuvent approuver de nouveau. UCM ne signe que ce que l’approbateur a lu, et une demande approuvée garde les termes de son approbation.

## Approuver une demande

1. Cliquez sur une demande en attente pour voir ses détails
2. Examinez les détails du certificat, le demandeur et la politique associée
3. Cliquez sur **Approuver** et ajoutez optionnellement un commentaire
4. L'approbation est enregistrée avec votre nom d'utilisateur et l'horodatage

## Rejeter une demande

1. Cliquez sur une demande en attente pour voir ses détails
2. Cliquez sur **Rejeter**
3. Entrez un **motif de rejet** (requis) : il est conservé dans la chronologie de la demande ; un rejet n'écrit aucune entrée dans le journal d'audit
4. La demande est immédiatement arrêtée

> ⚠ Tout rejet unique arrête la demande entière. C'est intentionnel : si un examinateur identifie un problème, l'émission ne doit pas se poursuivre.

## Historique des approbations

Chaque demande maintient un historique d'approbation complet montrant :
- Qui a approuvé ou rejeté (nom d'utilisateur)
- Quand l'action a été effectuée (horodatage)
- Commentaire fourni (le cas échéant)

Cet historique est stocké avec la demande, pas dans le journal d'audit.

## Filtrage

Utilisez la barre de filtre de statut en haut pour afficher :
- **En attente** : Demandes en attente de votre examen
- **Approuvées** : Demandes récemment approuvées
- **Rejetées** : Demandes rejetées avec motifs
- **Total** : Toutes les demandes quel que soit le statut

## Permissions

- **read:approvals** : Voir les demandes d'approbation
- **write:approvals** : Approuver ou rejeter les demandes

> 💡 Configurez les notifications par e-mail dans les politiques pour alerter les approbateurs lorsque de nouvelles demandes arrivent.
`
  }
}
