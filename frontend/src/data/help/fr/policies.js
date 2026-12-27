export default {
  helpContent: {
    title: 'Politiques de certificat',
    subtitle: 'Règles d\'émission et application de la conformité',
    overview: 'Définissez et gérez les politiques de certificat qui contrôlent les règles d\'émission, les exigences de clés, les limites de validité et les flux d\'approbation. Les politiques sont évaluées par ordre de priorité lors des demandes de certificats.',
    sections: [
      {
        title: 'Opérations',
        items: [
          { label: 'Émission', text: 'Le formulaire d\'émission, la signature de CSR et la signature en masse, ainsi que les renouvellements effectués par un opérateur' },
          { label: 'Renouvellement', text: 'Renouvellements par un opérateur, un seul ou en masse, et par le planificateur, qui met son renouvellement en file au lieu de l\'effectuer' },
          { label: 'Révocation', text: 'Révocations de certificats et de CA intermédiaires par un opérateur (une CA aussi sous les politiques qui la ciblent) ; un client ACME ne peut pas attendre une décision, sa révocation est donc refusée' },
          { label: 'Plusieurs à la fois', text: 'Une politique peut couvrir plusieurs opérations ; une politique sans aucune (ancien type renouvellement ou révocation, jamais appliqué) ne couvre rien tant que vous n\'en choisissez pas' },
        ]
      },
      {
        title: 'Règles',
        items: [
          { label: 'Validité maximale', text: 'Durée de vie maximale du certificat en jours' },
          { label: 'Types de clés autorisés', text: 'Restreindre les algorithmes et tailles de clés pouvant être utilisés, ML-DSA-44, ML-DSA-65 et ML-DSA-87 compris ; le mode FIPS retire ML-DSA' },
          { label: 'Schémas de signature autorisés', text: 'PKCS#1 v1.5, RSA-PSS, ECDSA, EdDSA, ML-DSA ou SLH-DSA, comparés à la clé de la CA signataire. Les algorithmes de hachage de signature autorisés ne contraignent pas une CA ML-DSA, qui signe sans digest séparé' },
          { label: 'Restrictions SAN', text: 'Limiter le nombre de noms DNS (les autres types de SAN ne sont pas comptés) et imposer des motifs de noms DNS' },
          { label: 'Algorithmes de hachage de signature autorisés', text: 'SHA-256, SHA-384 ou SHA-512 ; aucun sélectionné autorise tout. Quand personne n\'a choisi le hachage, celui par défaut s\'applique s\'il est autorisé, sinon le plus faible autorisé. Le formulaire d\'émission ne propose que les types de clé autorisés, Créer une CA que les types de clé et hachages autorisés' },
        ]
      },
      {
        title: 'Flux d\'approbation',
        items: [
          { label: 'Groupes d\'approbation', text: 'Assigner un groupe d\'utilisateurs responsable de l\'approbation des demandes' },
          { label: 'Approbateurs min', text: 'Nombre d\'approbations requises avant l\'émission' },
          { label: 'Notifications', text: "E-mail lorsque la politique refuse une opération ou en retient une pour approbation ; envoyé aux adresses listées, sinon à ses approbateurs. Un refus répété n'est signalé qu'une fois par heure" },
        ]
      },
    ],
    tips: [
      'Chaque nom relève de la première politique qui le couvre (plus petit nombre de priorité d\'abord), et l\'approbation la plus exigeante l\'emporte. Les règles de toutes les politiques concernées s\'appliquent ensemble, la plus stricte l\'emportant.',
      'Scopez les politiques à des CA spécifiques pour un contrôle granulaire.',
      'Activez les notifications pour détecter tôt les violations de politique.',
    ],
  },
  helpGuides: {
    title: 'Politiques de certificat',
    content: `
## Vue d'ensemble

Les politiques de certificat définissent les règles et contraintes appliquées lors de l'émission, du renouvellement ou de la révocation de certificats. Les politiques sont évaluées par **ordre de priorité** (nombre plus bas = priorité plus élevée) et peuvent être scopées à des CA spécifiques.

## Opérations

Une politique couvre une ou plusieurs opérations : son exigence d'approbation et ses règles s'appliquent à celles-ci.

### Émission
Le formulaire d'émission, la signature de CSR et la signature en masse, ainsi que les renouvellements effectués par un opérateur. C'est le choix le plus courant. Contrôle les types de clés, les périodes de validité, les restrictions SAN et si l'approbation est requise.

### Renouvellement
Renouvellements par un opérateur, un seul ou en masse, et par le planificateur. Sous une politique de renouvellement qui exige une approbation, le planificateur met le renouvellement en file au lieu de l'effectuer, et l'approbation re-signe la clé détenue par le serveur.

### Révocation
Révocations de certificats (un seul, en masse, depuis les certificats utilisateur) et de CA intermédiaires. Limitée par la CA émettrice, le modèle et le motif DNS ; la révocation d'une CA est aussi retenue par les politiques limitées à cette CA, puisque tous les certificats qu'elle a émis tombent avec elle. Les autres règles ne s'appliquent pas. Un client ACME ne peut pas attendre une décision : sa révocation est refusée et laissée aux opérateurs. Supprimer une inscription mTLS est refusé tant que son certificat n'est pas révoqué, quel qu'en soit le titulaire ; les administrateurs contournent.

Une politique créée avant l'existence des opérations conserve son comportement : une politique d'émission le reste, et un type renouvellement ou révocation, jamais appliqué, ne couvre rien tant que vous n'en choisissez pas les opérations.

## Configuration des règles

### Validité maximale
Durée de vie maximale du certificat en jours. Valeurs courantes :
- **90 jours** : Automatisation de courte durée (style ACME)
- **397 jours** : Baseline CA/Browser Forum pour TLS public
- **730 jours** : PKI interne/privée
- **365 jours** : Signature de code

### Types de clés autorisés
Restreindre les algorithmes et tailles de clés pouvant être utilisés :
- **RSA-2048** : Minimum pour la confiance publique
- **RSA-3072** : La taille de clé par défaut des nouvelles CA
- **RSA-4096** : Sécurité plus élevée, certificats plus volumineux
- **EC-P256** : Moderne, rapide, recommandé
- **EC-P384** : Courbe elliptique à sécurité plus élevée
- **EC-P521** : Sécurité maximale (rarement nécessaire)
- **ML-DSA-44 / ML-DSA-65 / ML-DSA-87** : Post-quantique (FIPS 204), niveaux NIST 2, 3 et 5 ; retirés en mode FIPS

**Schémas de signature autorisés** restreint la façon dont signe la CA signataire (PKCS#1 v1.5, RSA-PSS, ECDSA, EdDSA, ML-DSA, SLH-DSA). Les algorithmes de hachage de signature autorisés ne contraignent pas une CA ML-DSA, qui signe sans digest séparé.

**Algorithmes de hachage de signature autorisés** restreint le hachage de signature de la même façon (SHA-256, SHA-384, SHA-512) ; aucun sélectionné autorise tout. Quand personne n'a choisi le hachage, celui par défaut s'applique s'il est autorisé, sinon le plus faible autorisé. Le formulaire d'émission ne propose que les types de clé autorisés, Créer une CA que les types de clé et hachages autorisés.

### Restrictions SAN
- **Noms DNS max** : Limiter le nombre de noms DNS du SAN ; les entrées IP, e-mail et URI ne sont pas comptées. En ACME, un nom DNS porté par le seul CN compte aussi (RFC 8555 §7.4)
- **Motif DNS** : Restreindre à des motifs de domaine spécifiques (par ex. \`*.entreprise.com\`)

## Flux d'approbation

Lorsque **Approbation requise** est activé, l'émission de certificat est suspendue jusqu'à ce que le nombre requis d'approbateurs du groupe assigné aient approuvé la demande.

### Configuration
- **Groupe d'approbation** : Sélectionner un groupe d'utilisateurs responsable des approbations
- **Approbateurs min** : Nombre d'approbations requises (par ex. 2 sur 3 membres du groupe)
- **Notifications** : e-mail lorsque la politique refuse une opération (règle enfreinte) ou en retient une pour approbation. Il est envoyé aux adresses de notification de la politique, sinon à ses approbateurs (les membres de son groupe d'approbation, ou tous les utilisateurs pouvant approuver). Chaque demande retenue est signalée une fois, avec un lien vers elle ; un même refus répété, par exemple par un client ACME qui réessaie, une fois par heure. SMTP doit être configuré

> 💡 Utilisez les flux d'approbation pour les certificats de haute valeur comme la signature de code et les certificats génériques.

## Système de priorité

Les politiques sont évaluées par ordre de priorité. Les nombres plus bas ont une priorité plus élevée :
- **1-10** : Politiques de sécurité critiques (signature de code, génériques)
- **10-20** : Conformité standard (TLS public, PKI interne)
- **20+** : Valeurs par défaut permissives

Chaque nom d'une demande relève de la première politique, par priorité (plus petit nombre d'abord), qui le couvre, et l'approbation la plus exigeante l'emporte : le plus de votes, du même groupe. Une nouvelle demande dont les approbations ne se combinent pas est refusée, et ses noms doivent être demandés séparément. Les règles de toutes les politiques correspondantes s'appliquent ensemble (la validité maximale la plus petite, l'intersection des types de clé autorisés, etc.).

## Portée

### Toutes les CA
La politique s'applique à chaque CA du système. À utiliser pour les règles à l'échelle de l'organisation.

### CA spécifique
La politique s'applique uniquement aux certificats émis par la CA sélectionnée. À utiliser pour un contrôle granulaire.

## Politiques par défaut

Une nouvelle installation n'a aucune politique : créez celles dont votre organisation a besoin. Une installation mise à niveau depuis une version plus ancienne peut lister cinq politiques d'exemple (Signature de code, Certificats génériques, TLS serveur web, Automatisation courte durée, PKI interne), toutes désactivées.
`
  }
}
