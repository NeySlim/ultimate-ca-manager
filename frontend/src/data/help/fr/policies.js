export default {
  helpContent: {
    title: 'Politiques de certificat',
    subtitle: 'Règles d’émission et application de la conformité',
    overview: 'Définissez et gérez les politiques de certificat qui contrôlent les règles d’émission, les exigences de clés, les limites de validité et les flux d’approbation. Les politiques sont évaluées par ordre de priorité lors des demandes de certificats.',
    sections: [
      {
        title: 'Opérations',
        items: [
          { label: 'Émission', text: 'Le formulaire d’émission, la signature de CSR et la signature en masse, la création d’une AC intermédiaire, la signature croisée, et les renouvellements effectués par un opérateur' },
          { label: 'Renouvellement', text: 'Renouvellements par un opérateur, un seul ou en masse, et par le planificateur, qui met son renouvellement en file au lieu de l’effectuer' },
          { label: 'Révocation', text: 'Révocations de certificats et d’AC intermédiaires par un opérateur (une AC aussi sous les politiques qui la ciblent) ; un client ACME ne peut pas attendre une décision, sa révocation est donc refusée' },
          { label: 'Plusieurs à la fois', text: 'Une politique peut couvrir plusieurs opérations ; une politique sans aucune (ancien type renouvellement ou révocation, jamais appliqué) ne couvre rien tant que vous n’en choisissez pas' },
        ]
      },
      {
        title: 'Règles',
        items: [
          { label: 'Validité maximale', text: 'Durée de vie maximale du certificat, en secondes, minutes, heures, jours ou années (en jours par défaut)' },
          { label: 'Types de clés autorisés', text: 'Restreindre les algorithmes et tailles de clés pouvant être utilisés, ML-DSA-44, ML-DSA-65 et ML-DSA-87 compris ; le mode FIPS retire ML-DSA quand le module FIPS ne l’approuve pas' },
          { label: 'Schémas de signature (API seulement)', text: 'La règle allowed_signature_schemes, absente du formulaire de politique : PKCS#1 v1.5, RSA-PSS, ECDSA, EdDSA, ML-DSA ou SLH-DSA, comparés à la clé de l’AC signataire. Les algorithmes de hachage de signature autorisés ne contraignent pas une AC ML-DSA, qui signe sans digest séparé' },
          { label: 'Restrictions SAN', text: 'Limiter le nombre de noms DNS (les autres types de SAN ne sont pas comptés) ; un motif DNS par politique (*.company.com, ou company.com pour inclure le domaine lui-même) limite la politique aux noms correspondants' },
          { label: 'Algorithmes de hachage de signature autorisés', text: 'SHA-256, SHA-384 ou SHA-512 ; aucun sélectionné autorise tout. Quand personne n’a choisi le hachage, celui par défaut s’applique s’il est autorisé, sinon le plus faible autorisé. Le formulaire d’émission ne propose que les types de clé autorisés, Créer une AC que les types de clé et hachages autorisés' },
        ]
      },
      {
        title: 'Flux d’approbation',
        items: [
          { label: 'Groupes d’approbation', text: 'Assigner un groupe d’utilisateurs responsable de l’approbation des demandes ; sans groupe, tout utilisateur qui détient la permission d’approuver vote. Les administrateurs peuvent toujours voter. Le groupe ne peut pas être supprimé tant qu’une politique le nomme' },
          { label: 'Approbateurs min', text: 'Nombre d’approbations requises avant l’émission, de 1 à 10, et jamais plus que les utilisateurs qui peuvent approuver ; une politique qui en compte moins affiche Approbation impossible' },
          { label: 'Ne pas exiger d’approbation pour les renouvellements ACME', text: 'Les commandes ACME qui renouvellent un certificat proche de son échéance sont émises aussitôt : même compte, mêmes noms, même sujet, même AC et même profil, certificat précédent valide et non révoqué. Un premier certificat, ou un client qui renouvelle plus tôt, attend toujours. Indisponible sur une politique qui couvre les renouvellements' },
          { label: 'Notifications', text: "E-mail lorsque la politique refuse une opération ou en retient une pour approbation ; envoyé aux adresses listées, sinon à ses approbateurs. Un refus répété n’est signalé qu’une fois par heure" },
        ]
      },
    ],
    tips: [
      'Nombre de priorité plus bas = précédence plus élevée pour l’approbation. Les règles de toutes les politiques concernées s’appliquent ensemble, la plus stricte l’emportant.',
      'Scopez les politiques à des AC spécifiques pour un contrôle granulaire.',
      'Activez les notifications pour détecter tôt les violations de politique.',
      'Une règle envoyée par l’API avec un nom ou un type qu’UCM ne connaît pas est refusée : une politique ne paraît donc jamais plus stricte qu’elle ne l’est.',
    ],
  },
  helpGuides: {
    title: 'Politiques de certificat',
    content: `
## Vue d’ensemble

Les politiques de certificat définissent les règles et contraintes appliquées lors de l’émission, du renouvellement ou de la révocation de certificats. Les politiques sont évaluées par **ordre de priorité** (nombre plus bas = priorité plus élevée) et peuvent être scopées à des AC spécifiques.

## La liste

Les politiques sont listées par priorité, l’ordre où le serveur les applique, et par nom à priorité égale, avec leur portée, leurs opérations, leur priorité, leur approbation et leur état (**Appliquée** ou **Désactivée**) ; les pastilles filtrent par état, la recherche et le filtre d’opération resserrent la liste. Un nom ouvre la politique dans le panneau de détail, avec ses propriétés, ses règles et son approbation ; **Modifier**, **Désactiver** ou **Activer** demandent write:policies, **Supprimer la politique…** demande delete:policies et une confirmation.

## Opérations

Une politique couvre une ou plusieurs opérations : son exigence d’approbation et ses règles s’appliquent à celles-ci.

### Émission
Le formulaire d’émission, la signature de CSR et la signature en masse, ainsi que les renouvellements effectués par un opérateur. C’est le choix le plus courant. Contrôle les types de clés, les périodes de validité, les restrictions SAN et si l’approbation est requise.

### Renouvellement
Renouvellements par un opérateur, un seul ou en masse, et par le planificateur. Sous une politique de renouvellement qui exige une approbation, le planificateur met le renouvellement en file au lieu de l’effectuer, et l’approbation re-signe la clé détenue par le serveur.

### Révocation
Révocations de certificats (un seul, en masse, depuis les certificats utilisateur) et d’AC intermédiaires. Limitée par l’AC émettrice, le modèle et le motif DNS ; la révocation d’une AC est aussi retenue par les politiques limitées à cette AC, puisque tous les certificats qu’elle a émis tombent avec elle. Les autres règles ne s’appliquent pas. Un client ACME ne peut pas attendre une décision : sa révocation est refusée et laissée aux opérateurs. Supprimer une inscription mTLS est refusé tant que son certificat n’est pas révoqué, quel qu’en soit le titulaire ; les administrateurs contournent.

Une politique créée avant l’existence des opérations conserve son comportement : une politique d’émission le reste, et un type renouvellement ou révocation, jamais appliqué, ne couvre rien tant que vous n’en choisissez pas les opérations.

## Configuration des règles

### Validité maximale
Durée de vie maximale du certificat, une quantité et une unité (des secondes aux années, en jours par défaut, 60 secondes au moins). Valeurs courantes :
- **90 jours** : Automatisation de courte durée (style ACME)
- **397 jours** : Baseline CA/Browser Forum pour TLS public
- **730 jours** : PKI interne/privée
- **365 jours** : Signature de code

### Types de clés autorisés
Restreindre les algorithmes et tailles de clés pouvant être utilisés :
- **RSA-2048** : Minimum pour la confiance publique
- **RSA-3072** : La taille de clé par défaut des nouvelles AC
- **RSA-4096** : Sécurité plus élevée, certificats plus volumineux
- **EC-P256** : Moderne, rapide, recommandé
- **EC-P384** : Courbe elliptique à sécurité plus élevée
- **EC-P521** : Sécurité maximale (rarement nécessaire)
- **ML-DSA-44 / ML-DSA-65 / ML-DSA-87** : Post-quantique (FIPS 204), niveaux NIST 2, 3 et 5 ; retirés en mode FIPS quand le module FIPS ne les approuve pas

La règle \`allowed_signature_schemes\`, définie par l’API seulement (le formulaire de politique ne l’affiche pas), restreint la façon dont signe l’AC signataire (PKCS#1 v1.5, RSA-PSS, ECDSA, EdDSA, ML-DSA, SLH-DSA). Les algorithmes de hachage de signature autorisés ne contraignent pas une AC ML-DSA, qui signe sans digest séparé.

**Algorithmes de hachage de signature autorisés** restreint le hachage de signature de la même façon (SHA-256, SHA-384, SHA-512) ; aucun sélectionné autorise tout. Quand personne n’a choisi le hachage, celui par défaut s’applique s’il est autorisé, sinon le plus faible autorisé. Le formulaire d’émission ne propose que les types de clé autorisés, Créer une AC que les types de clé et hachages autorisés.

### Restrictions SAN
- **SANs max** : Limiter le nombre de noms DNS du SAN ; les entrées IP, e-mail et URI ne sont pas comptées. En ACME, un nom DNS porté par le seul CN compte aussi (RFC 8555 §7.4)
- **Motif DNS** : Limite la politique aux requêtes dont un CN ou un SAN DNS correspond (tous les CN comptent quand le sujet en a plusieurs), étiquette par étiquette et sans tenir compte de la casse : \`*.company.com\` couvre les noms sous company.com, \`company.com\` couvre aussi company.com. Un nom générique compte dès qu’il peut désigner un nom couvert : \`*.company.com\` relève aussi du motif \`db.company.com\`. Les autres noms ne sont pas refusés : la politique ne s’applique pas à eux
- **Plusieurs noms** : chaque nom DNS relève de la première politique par priorité qui le couvre, et l’approbation la plus exigeante l’emporte. Avec un vote pour \`*.sandbox.test\` et deux pour \`*.prod.test\`, une demande pour bob.sandbox.test et db.prod.test en exige deux. Une politique sans motif DNS couvre tout nom qu’aucune politique placée avant elle ne couvre
- **Approbations qui ne se combinent pas** (deux groupes d’approbation) : une demande neuve est refusée, avec les noms à séparer. Demandez un certificat séparé pour les noms de chaque politique, ou élargissez le motif : \`*.example.com\` ne couvre pas example.com, le motif \`example.com\` couvre les deux. Un renouvellement sans nom nouveau n’est jamais refusé pour cela : la politique qui demande le plus de votes l’emporte. Une révocation non plus, y compris celle d’une paire hybride, d’une AC ou d’un certificat illisible. EST \`simpleenroll\` est une demande neuve, comme le renouvellement d’un appareil Intune en SCEP
- **Autres noms** (e-mail, UPN, IP, URI, CN en texte libre, ou sans point à côté d’un nom DNS alternatif) : ils relèvent de la première politique sans motif DNS, qui l’emporte quand elle exige davantage mais ne fait jamais refuser la demande pour eux ; l’approbateur voit les noms que la politique ne couvre pas

## Flux d’approbation

Lorsque **Approbation requise** est activé, l’émission de certificat est suspendue jusqu’à ce que le nombre requis d’approbateurs du groupe assigné aient approuvé la demande.

### Configuration
- **Groupe d’approbation** : Sélectionner un groupe d’utilisateurs responsable des approbations. **Toute personne autorisée à approuver (aucun groupe)** fait voter tout utilisateur qui détient la permission d’approuver ; les administrateurs peuvent toujours voter. Le groupe ne peut pas être supprimé tant qu’une politique le nomme
- **Approbateurs min** : Nombre d’approbations requises, de 1 à 10 (par ex. 2 sur 3 membres du groupe). Il ne peut dépasser le nombre d’utilisateurs qui peuvent approuver : les administrateurs actifs, et les utilisateurs actifs qui détiennent write:approvals sur toutes les AC ou sur l’AC de la politique, membres du groupe s’il y en a un. Une politique active qui en exige davantage est refusée à l’enregistrement ; quand ils sont exactement aussi nombreux, elle est enregistrée avec un avertissement, puisque personne n’approuve sa propre demande. Une politique déjà enregistrée qui ne peut plus être approuvée (son groupe vidé depuis, par exemple) affiche **Approbation impossible** dans la liste et le panneau de détail, avec le nombre d’utilisateurs qui peuvent approuver
- **Ne pas exiger d’approbation pour les renouvellements ACME** : pour une politique qui couvre l’émission et non les renouvellements. Une commande ACME est alors émise sans approbation quand elle renouvelle le certificat le plus récent que le même compte ACME a obtenu du serveur ACME d’UCM pour les mêmes noms, la même AC et le même profil, avec le même sujet au nom commun (CN) près, sans usage de clé ajouté ni dates demandées, tant que ce certificat est valide, ni révoqué ni suspendu, et dans le dernier tiers de sa durée de vie ou dans la fenêtre de renouvellement qu’UCM annonce pour lui (ARI, la plus précoce des deux ; environ les 32 derniers jours d’un certificat de 90 jours). Un client qui renouvelle plus tôt est retenu, comme un premier certificat. Chaque certificat dispense une seule commande, toute autre politique applicable qui exige une approbation doit avoir l’option elle aussi, et les règles s’appliquent toujours. Le journal d’audit consigne chaque commande passée ainsi (\`acme.order.approval_waived\`) avec la politique et le certificat précédent. Les demandes déjà en attente le restent
- **Notifications** : e-mail lorsque la politique refuse une opération (règle enfreinte) ou en retient une pour approbation. Il est envoyé aux adresses de notification de la politique, sinon à ses approbateurs (les membres de son groupe d’approbation, ou tous les utilisateurs pouvant approuver). Chaque demande retenue est signalée une fois, avec un lien vers elle ; un même refus répété, par exemple par un client ACME qui réessaie, une fois par heure. SMTP doit être configuré

> 💡 Utilisez les flux d’approbation pour les certificats de haute valeur comme la signature de code et les certificats génériques.

## Système de priorité

Les politiques sont évaluées par ordre de priorité. Les nombres plus bas ont une priorité plus élevée :
- **1-10** : Politiques de sécurité critiques (signature de code, génériques)
- **10-20** : Conformité standard (TLS public, PKI interne)
- **20+** : Valeurs par défaut permissives

Lorsque plusieurs politiques correspondent à une demande de certificat, la politique de priorité la plus élevée (nombre le plus bas) décide de l’approbation ; les règles de toutes les politiques correspondantes s’appliquent ensemble (la validité maximale la plus petite, l’intersection des types de clé autorisés, etc.). Entre des politiques correspondantes de même priorité, le serveur ne suit aucun ordre établi : donnez-leur des priorités différentes.

## Portée

### Toutes les AC
La politique s’applique à chaque AC du système. À utiliser pour les règles à l’échelle de l’organisation.

### AC spécifique
La politique s’applique uniquement aux certificats émis par l’AC sélectionnée. À utiliser pour un contrôle granulaire.

## Politiques par défaut

Une nouvelle installation n’a aucune politique : créez celles dont votre organisation a besoin. Une installation mise à niveau depuis une version plus ancienne peut lister cinq politiques d’exemple (Signature de code, Certificats génériques, TLS serveur web, Automatisation courte durée, PKI interne), toutes désactivées.
`
  }
}
