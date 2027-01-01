export default {
  helpContent: {
    title: 'Signature de code',
    subtitle: 'Signer des programmes depuis une CI',
    overview: 'Une CI signe des programmes Windows (EXE, DLL, MSI) avec un certificat d’UCM. Elle n’envoie que l’empreinte du fichier, et la clé privée reste dans UCM.',
    sections: [
      {
        title: 'Profils',
        items: [
          { label: 'Profil', text: 'Un certificat, ce qu’il peut signer et les clés d’API qu’il accepte' },
          { label: 'Nouvelle clé', text: 'La clé d’API d’une CI, affichée une fois avec les commandes à coller. Elle signe avec ce profil et ne fait rien d’autre' },
          { label: 'Désactiver', text: 'Effet immédiat : plus aucune clé du profil ne signe' },
          { label: 'Supprimer', text: 'Révoque ses clés. La clé privée de son certificat redevient exportable si aucun autre profil ne l’utilise' },
        ]
      },
      {
        title: 'Signatures',
        items: [
          { label: 'Recherche', text: 'Par l’empreinte du fichier d’abord, puis par profil, clé, certificat, état et date' },
          { label: 'Fichier', text: 'Le nom déclaré par la CI : UCM ne voit jamais le fichier, il ne le vérifie donc pas' },
          { label: 'Peut-être signé', text: 'Une signature a pu être faite, et UCM ne l’a pas rendue : elle n’est pas comptée comme signée' },
        ]
      },
    ],
    tips: [
      'Renouvelez le certificat sur place : le profil le suit',
      'Donnez à chaque CI sa propre clé, limitée à ses adresses',
    ],
    warnings: [
      'Si une clé fuit : révoquez-la, cherchez ce qu’elle a signé, et révoquez le certificat si un fichier n’aurait pas dû être signé',
    ],
    related: ['Certificats', 'TSA', 'Mon compte']
  },
  helpGuides: {
    title: 'Signature de code',
    content: `
## Vue d’ensemble

Une CI signe des programmes Windows (EXE, DLL, MSI) avec un certificat d’UCM. Le fichier reste sur la CI et la clé privée reste dans UCM.

## Mise en place

1. Émettez un certificat de **signature de code**, RSA 3072 ou ECDSA P-256. UCM doit détenir sa clé
2. Dans **Horodatage**, choisissez un certificat dédié RSA ou ECDSA et activez le service
3. Dans **Signature de code**, créez un profil avec ce certificat
4. Ouvrez le profil, puis **Nouvelle clé**. Rangez la clé parmi les secrets de la CI : elle n’est affichée qu’une fois
5. Collez dans la CI les commandes affichées avec la clé

La CI a besoin d’\`osslsigncode\` 2.17 et de \`jq\`.

## Profils

- **Qui signe** : seulement une clé d’API créée depuis le profil. Une session ne signe pas, même celle d’un administrateur
- **Clé réservée** : tant qu’un profil désigne le certificat, aucun export, recouvrement ni déploiement ne donne sa clé privée
- **Ne peut pas signer** : le panneau du profil dit pourquoi, par exemple un certificat expiré
- **Options** : les types de fichiers, les empreintes, l’horodatage et le nombre de signatures par heure
- **Horodatage** : sans lui, une signature cesse d’être valable à l’expiration du certificat

## Signatures

Chaque signature est consignée avant qu’UCM ne la rende. Le journal n’est jamais purgé.

- Cherchez d’abord par l’empreinte envoyée par la CI : \`osslsigncode verify\` l’affiche, ce n’est pas celle du fichier entier
- Le nom du fichier est celui que la CI a déclaré, **non vérifié**
- **Peut-être signé** : une signature a pu être faite et n’a pas été rendue. Elle n’est jamais comptée comme signée

## Si une clé fuit

1. Révoquez la clé, ou **désactivez** le profil : l’effet est immédiat
2. Dans **Signatures**, filtrez sur la clé et les dates
3. Si un fichier n’aurait pas dû être signé, révoquez le certificat : la fenêtre dit combien de fichiers il a signés, et depuis quand
`
  }
}
