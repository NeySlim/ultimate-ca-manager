export default {
  helpContent: {
    title: 'Récupération de clés',
    subtitle: 'Récupérer les clés privées archivées sous double contrôle',
    overview: 'La récupération de clés permet de retrouver la clé privée archivée d’un certificat déjà émis via un flux de travail soumis à approbation et entièrement audité. Elle existe pour les clés qui n’ont pas été exportées au moment de l’émission (le préréglage ne le permettait pas, ou l’export a été omis) et qui sont nécessaires plus tard, avec une piste d’approbation attachée à la récupération.',
    sections: [
      {
        title: 'Flux de travail',
        items: [
          { label: 'Demande', text: 'Un utilisateur demande la récupération de la clé archivée d’un certificat spécifique, avec un motif' },
          { label: 'Approbation (quatre yeux)', text: 'Un administrateur examine et approuve ; avec le double contrôle activé (par défaut), le demandeur ne peut pas approuver sa propre demande' },
          { label: 'Téléchargement', text: 'Une fois approuvée, la clé est délivrée sous forme d’archive PKCS#12 protégée par mot de passe' },
          { label: 'Expiration (v3.12)', text: 'Une approbation vaut pour la durée fixée dans Paramètres › Sécurité (sept jours par défaut). Passé ce délai, la demande est Expirée et la clé n’est plus délivrée, même à un administrateur : ouvrez une nouvelle demande' },
          { label: "Certificat remplacé (v2.251)", text: "Une demande ouvre une seule clé : quand le certificat est renouvelé entre-temps, elle donne toujours la clé pour laquelle elle a été faite. Une restauration avec remplacement annule les demandes ouvertes sur les certificats qu’elle supprime" },
        ]
      },
      {
        title: 'Prérequis',
        items: [
          { label: 'Clé archivée', text: 'La clé privée du certificat doit être stockée dans la base de données, la récupération ne peut pas reconstruire une clé qui n’a jamais été archivée' },
          { label: 'Double contrôle', text: 'Activé par défaut : la demande et l’approbation sont des actions distinctes effectuées par des personnes différentes. Les demandes, approbations, rejets et téléchargements sont consignés dans la piste d’audit, de même qu’une auto-approbation refusée par le double contrôle, un téléchargement refusé parce que l’approbation a expiré et un téléchargement dont l’archive n’a pas pu être construite ; un appel refusé pour une autre raison ne l’est pas' },
        ]
      },
    ],
    tips: [
      'La récupération de clés concerne les clés qui n’ont pas été exportées lors de l’émission du certificat ; elle ne remplace pas la restriction de l’export de clés au moment de l’émission.',
      'Chaque demande, approbation, rejet et téléchargement est enregistré dans la piste d’audit, de même qu’une auto-approbation refusée par le double contrôle, un téléchargement refusé parce que l’approbation a expiré et un téléchargement dont l’archive n’a pas pu être construite ; un appel refusé pour une autre raison ne l’est pas.',
    ],
    warnings: [
      'Un certificat dont la clé privée n’a jamais été archivée ne peut pas être récupéré : il n’y a rien à délivrer.',
    ],
  },
  helpGuides: {
    title: 'Récupération de clés',
    content: `
## Vue d’ensemble

La récupération de clés permet de retrouver la **clé privée archivée** d’un certificat déjà émis via un flux de travail soumis à approbation et entièrement audité. Elle est destinée aux clés qui n’ont **pas été exportées au moment de l’émission** : le préréglage n’autorisait pas l’export, ou celui-ci a simplement été omis, et qui sont nécessaires plus tard, avec une piste d’approbation attachée à la récupération.

La récupération ne fonctionne que si la clé privée a été archivée (stockée dans la base de données) lors de l’émission. Elle ne peut pas reconstruire une clé qui n’a jamais été conservée.

## Flux de travail

### 1. Demande
Un utilisateur ouvre une demande de récupération pour un certificat spécifique et fournit un motif. La demande est enregistrée et passe à l’état en attente.

### 2. Approbation (quatre yeux)
Un administrateur examine la demande et l’approuve. Avec le double contrôle activé (par défaut), le demandeur **ne peut pas approuver sa propre demande** : la demande et l’approbation sont des actions distinctes effectuées par des personnes différentes.

### 3. Téléchargement
Une fois approuvée, la clé archivée est délivrée sous forme d’archive **PKCS#12 protégée par mot de passe**. Le téléchargement est consigné dans la piste d’audit.

Une approbation vaut pour une durée limitée, sept jours par défaut. Passé ce délai, la demande est **Expirée** et la clé n’est plus délivrée, même à un administrateur : ouvrez une nouvelle demande sur le certificat.

Une demande ouvre une seule clé : quand le certificat est renouvelé entre-temps, elle donne toujours la clé pour laquelle elle a été faite.

## La file

La page donne les demandes **à approuver** (avec le double contrôle, **à approuver par un autre administrateur**), puis les clés **à récupérer**, chacune avec la date d’expiration de son approbation ; les demandes closes (récupérées, expirées, rejetées, annulées) sont repliées sous **Traitées récemment**. Une ligne n’offre que ce que le serveur accepterait de vous : **Approuver…** et **Refuser…** avec admin:key_recovery, jamais l’approbation de votre propre demande tant que le double contrôle est actif ; **Récupérer…** pour le demandeur ou un administrateur de la récupération de clés. Plusieurs demandes peuvent être approuvées ou refusées ensemble : chacune est traitée à son tour ; un seul message dit quand toutes sont passées, sinon le bilan les reprend une par une. Un refus demande un motif de cinq caractères au moins, une approbation une note facultative ; l’un et l’autre restent avec la décision. Le nom d’un certificat ouvre la demande dans le panneau de détail, avec ses sections **Demande** et **Journal**.

## Prérequis

- **Clé archivée** : la clé privée du certificat doit être présente dans la base de données. Les certificats dont la clé n’a jamais été archivée ne peuvent pas être récupérés.
- **Double contrôle** : activé par défaut, la demande et l’approbation sont des étapes distinctes effectuées par des utilisateurs différents. Un administrateur peut le désactiver, et approuver alors sa propre demande.
- **Durée de validité d’une approbation (heures)** : dans **Paramètres › Sécurité**, de 1 à 720 heures, 168 par défaut. Un changement vaut pour les approbations suivantes : il ne prolonge ni ne raccourcit celles déjà données.

## Permissions

- **read:key_recovery** : Consulter les demandes
- **write:key_recovery** : Demander une récupération
- **admin** : Approuver ou refuser une demande de récupération en attente
- **read:private_keys** : Requise pour l’export *direct* de clé privée depuis la page Certificats (en contournant ce flux). Parmi les rôles intégrés, seul Admin la détient ; un rôle personnalisé peut l’accorder

## Ce que c’est (et ce que ce n’est pas)

La récupération de clés ajoute une **piste d’approbation** à la récupération d’une clé archivée après l’émission. L’export direct de clé privée est protégé par la portée **read:private_keys** : les rôles qui ne la détiennent pas (y compris le rôle Opérateur intégré) doivent passer par la récupération de clés. Un administrateur, ou un rôle personnalisé disposant de cette portée, exporte la clé directement, sans approbation : l’approbation à quatre yeux ne lie donc que les rôles qui ne la détiennent pas.

> 💡 Chaque demande, approbation et téléchargement est consigné dans la piste d’audit à des fins de conformité.
`
  }
}
