export default {
  helpContent: {
    title: 'Navigation',
    subtitle: 'Le menu latéral et la barre du haut',
    overview: 'Le menu de gauche donne les pages que vous pouvez ouvrir, en groupes titrés ; la page courante est marquée. La barre du haut porte la recherche, les notifications, l’aide et votre compte.',
    sections: [
      {
        title: 'Menu latéral',
        items: [
          { label: 'Compteurs', text: 'Approbations compte les demandes que vous pouvez décider, Certificats ceux à renouveler à la main ; un compteur baisse quand le travail est fait, pas quand vous le regardez' },
          { label: 'Onglets', text: 'Les pages qui vont ensemble partagent une entrée et sont des onglets sous leur titre : Certificats et Certificats utilisateur, Approbations et Récupération de clés, Activité et Journaux système, Utilisateurs, Groupes et Rôles, les trois pages SSH' },
          { label: 'Replier', text: 'Le bouton en haut du menu le réduit à ses icônes, chacune nommée au survol et au focus ; le choix suit votre compte. Sous 1200 px de large il se replie de lui-même, et le bouton l’ouvre en entier par-dessus la page' },
          { label: 'Largeur téléphone', text: 'Le bouton de menu de la barre du haut ouvre le menu par-dessus la page ; une page choisie, Échap ou un appui à côté le ferme' },
        ]
      },
      {
        title: 'Panneau de détail',
        items: [
          { label: 'Place', text: 'Une ligne ouvre son détail à côté de la liste, ou par-dessus quand la liste y perdrait ses colonnes principales ; une autre ligne prend sa place. Tirez son bord, ou utilisez les flèches dessus, pour régler sa largeur' },
          { label: 'Options du panneau', text: 'Son menu ⋯ place le panneau sous la liste ; pour un certificat ou une demande il le détache aussi dans une fenêtre, et un certificat peut rester ouvert en onglet à côté du suivant. La place et la taille suivent votre compte' },
          { label: 'Fermer', text: 'La croix, Échap ou Précédent du navigateur le ferme ; la ligne, les filtres et le focus sont comme vous les aviez laissés' },
        ]
      },
      {
        title: 'Recherche et raccourcis',
        items: [
          { label: 'Recherche', text: 'Appuyez sur Ctrl K (Cmd K sur macOS) ou sélectionnez le champ de recherche pour aller à toute page du menu que vous pouvez ouvrir (sous son nom de menu, son groupe en indication), lancer une action (Émettre un certificat ouvre son formulaire), ouvrir un onglet des pages ACME, SCEP, EST et TSA en tapant son nom (ACME : Fournisseurs DNS) ou trouver un certificat, une AC, un utilisateur, un modèle, un compte ACME ou un profil SCEP. Flèche bas passe du champ aux résultats, Flèche haut ramène du premier résultat au champ, et Entrée dans le champ ouvre le premier résultat. Un objet trouvé s’ouvre dans le détail de sa page ; un certificat révoqué ou expiré porte la pastille de son état, comme dans la liste des certificats' },
          { label: 'Adresse', text: 'L’objet ouvert dans le panneau de détail d’une page et sa section font partie de l’adresse : un rechargement ou un lien partagé les rouvre, et Précédent du navigateur referme le panneau' },
          { label: 'Aide', text: 'Appuyez sur ? hors d’un champ de texte, ou sélectionnez le bouton d’aide de la barre, pour ouvrir l’aide de la page courante' },
          { label: 'Largeur des colonnes', text: 'Dans une liste, faites glisser le trait entre deux en-têtes de colonnes, saisi d’un côté ou de l’autre, ou atteignez-le avec Tab et utilisez les flèches Gauche et Droite (Maj pour un grand pas, Échap pour annuler), pour régler la largeur d’une colonne ; un double-clic ou Suppr la remet à sa largeur automatique, la largeur est gardée dans ce navigateur pour chaque liste, et Réinitialiser les colonnes, dans le pied de la liste ou dans le dialogue Colonnes des certificats, les efface toutes' },
          { label: 'Guide', text: 'Ouvrir dans un nouvel onglet, en haut de l’aide, ouvre tout le guide sur le chapitre de la page, à côté de la console ; Guide dans la recherche fait de même. Le guide liste tous les chapitres à gauche et les sections du chapitre lu sous Sur cette page, cherche dans l’ensemble, et imprime un chapitre ou tout le guide' },
        ]
      },
      {
        title: 'Menu du compte',
        items: [
          { label: 'Compte', text: 'Vos initiales à côté de votre nom, votre rôle et votre identifiant, puis ce que le serveur sait de votre session, relu à chaque ouverture du menu : e-mail, méthode de connexion (avec le fournisseur SSO ou LDAP), double authentification active ou non et ses méthodes, verrouillage après inactivité et fin de la session ; puis Mon compte, Paramètres (pour qui peut les ouvrir) et, à part, Verrouiller et Se déconnecter La langue, le thème et son mode s’y choisissent aussi, comme sur la page de connexion ; Paramètres est aussi dans le menu latéral et dans la recherche' },
        ]
      },
      {
        title: 'Session',
        items: [
          { label: 'Avertissement', text: 'Cinq minutes avant la fin du délai d’inactivité, un bandeau affiche le temps restant ; Prolonger garde la session et dit pour combien de temps, toute autre activité ne la prolonge plus' },
          { label: 'Verrouillage', text: 'À la fin, la session se verrouille : le serveur la garde pour votre seul compte et ne sert plus rien, et rien de la console ne reste ouvert derrière l’écran' },
          { label: 'Verrouiller maintenant', text: 'Verrouiller, dans le menu du compte, ou Alt+Maj+L (Option+Maj+L sur Mac) hors d’un champ de texte, verrouille aussitôt la session et l’écran, qui dit que la session a été verrouillée et non qu’elle a expiré ; tous les onglets du navigateur se verrouillent avec lui' },
          { label: 'Déverrouiller', text: 'L’écran verrouillé propose ensemble les moyens de votre compte : son mot de passe (puis son second facteur, comme à la connexion), Déverrouiller avec le certificat s’il a un certificat client, Déverrouiller avec une passkey s’il en a une. Rien d’autre ne rouvre la session : ni un certificat client présenté de lui-même par le navigateur, ni une connexion SSO. Avec un certificat client, le verrou ne protège que si le certificat est lui-même protégé, puisque le même certificat déverrouille : gardez-le sur une carte à puce avec PIN, ou dans un magasin de certificats qui demande confirmation avant de s’en servir' },
          { label: 'Retour', text: 'Le déverrouillage ramène à la page où vous étiez ; Se connecter avec un autre compte déconnecte d’abord et repart de zéro. Une session terminée entre-temps demande de se reconnecter avec le même compte' },
        ]
      },
      {
        title: 'Thème et mode',
        items: [
          { label: 'Choisir', text: 'Le menu du compte porte deux listes choisies à part : le thème, Thème de l’instance ou l’une des sept familles (Atelier, Aurore, Sunset, Métal, Verre, Encre, Phosphore), et le mode, Système, Sombre ou Clair ; Système suit votre appareil dans tous les thèmes' },
          { label: 'Thème de l’instance', text: 'Suit le thème qu’un administrateur a fixé pour ce serveur, que la page de connexion montre aussi : un serveur de laboratoire se reconnaît d’un coup d’œil. Une famille ou un mode que vous choisissez vous-même l’emporte toujours. Les administrateurs le fixent dans Paramètres, Apparence et langue, Thème de l’instance' },
          { label: 'Enregistré', text: 'Le choix est celui de Paramètres, Apparence, et vous suit dans tous les navigateurs' },
        ]
      },
      {
        title: 'Notifications',
        items: [
          { label: 'Cloche', text: 'Le compteur est le nombre d’éléments non lus du panneau : éléments critiques et approbations (chacune avec son objet et son demandeur) de la file de la vue d’ensemble, et sauvegardes planifiées échouées, restaurations échouées ou sessions révoquées du journal d’audit' },
          { label: 'Ordre', text: 'Le panneau groupe les éléments par jour, du plus récent au plus ancien : aujourd’hui, hier, puis la date' },
          { label: 'Actions', text: 'Un renouvellement ACME échoué propose Relancer et une CRL à publier propose Publier, pour qui peut le faire ; les autres éléments ouvrent seulement leur page' },
          { label: 'Droits', text: 'Vous ne voyez que les éléments des sources que vous pouvez lire ; une source sur laquelle vous n’avez aucun droit n’affiche rien' },
          { label: 'Lu', text: 'Marquez un élément ou tous comme lus ; les marques sont enregistrées avec vos préférences, et un élément résolu quitte le panneau' },
          { label: 'Clavier', text: 'Échap ferme le panneau où que soit le focus et revient à la cloche ; un clic à l’extérieur ou un autre menu de la barre le ferme aussi. Un seul menu ou panneau de la barre est ouvert à la fois : en ouvrir un autre, l’aide ou la recherche ferme celui qui l’était. Après Marquer lu, le focus reste sur la ligne, après Tout marquer lu il va au titre' },
          { label: 'Ouvrir', text: 'Ouvrir mène à la page de l’élément et le marque lu ; les approbations se décident sur leur propre page' },
          { label: 'E-mail', text: 'Pour qui peut lire les paramètres, le pied du panneau dit si les notifications partent vraiment par e-mail : activées seulement si le serveur d’envoi est configuré aussi ; il mène à leurs réglages' },
        ]
      },
      {
        title: 'Haute disponibilité',
        items: [
          { label: 'Nœuds', text: 'En mode haute disponibilité, le pied du menu latéral affiche les nœuds, ou combien ne donnent plus de battement, et le nœud sur lequel vous êtes ; sélectionnez-le pour lister les nœuds' },
          { label: 'Dégradée', text: 'Quand un nœud ne donne plus de battement, un bandeau le dit avec ce qui fonctionne encore : lecture et émission sur les nœuds qui répondent, tâches planifiées sur le nœud leader' },
          { label: 'Maintenance', text: 'Pendant une maintenance de la grappe, une restauration par exemple, le serveur refuse toute écriture : le bandeau dit jusqu’à quand, et les boutons d’écriture de toutes les pages sont désactivés avec ce motif' },
          { label: 'Hors ligne', text: 'Quand le réseau est perdu, un bandeau le dit : la consultation continue avec les données déjà chargées, les boutons d’écriture de toutes les pages sont désactivés, et ils reviennent d’eux-mêmes avec le réseau' },
          { label: 'Connexion en direct', text: 'Quand la connexion en direct au serveur est perdue, une icône le dit après l’état du service, au pied du menu latéral ; sélectionnez-la pour vous reconnecter' },
        ]
      },
      {
        title: 'Fenêtres détachées',
        items: [
          { label: 'Service', text: 'Le pied du menu latéral dit si le service répond, sa version, et une sauvegarde, une restauration ou une vérification du journal en cours ; chacune mène à sa page' },
          { label: 'Détacher', text: 'Détacher dans une fenêtre, parmi les outils ou dans les options du détail d’un certificat, d’une autorité ou d’une demande, l’ouvre dans une fenêtre au-dessus de la page. Plusieurs fenêtres restent ouvertes à la fois, d’une page à l’autre, jusqu’à ce que vous les fermiez ou vous déconnectiez ; aucune ne s’ouvre au téléphone' },
          { label: 'Déplacer et redimensionner', text: 'Faites glisser la barre de titre pour déplacer une fenêtre, et un bord ou un coin pour la redimensionner. Au clavier, atteignez le bouton de déplacement au début de la barre de titre : les flèches déplacent la fenêtre, Maj et les flèches la redimensionnent. Une fenêtre reste dans la fenêtre du navigateur, et garde sa place et sa taille pendant la session' },
          { label: 'Agrandir', text: 'Le bouton Agrandir de la barre de titre, ou un double-clic sur la barre, étend la fenêtre sur la page, à côté du menu et sous la barre du haut ; agrandie, elle ne se déplace ni ne se redimensionne. Le même bouton, ou un nouveau double-clic, lui rend sa place et sa taille. Chaque fenêtre garde son état pendant la session, la fenêtre de comparaison aussi' },
          { label: 'Premier plan et fermeture', text: 'La fenêtre que vous cliquez ou dans laquelle vous déplacez le focus passe devant ; la liste des fenêtres au pied du menu latéral en ramène une devant. La croix, ou Échap quand le focus est dans la fenêtre, la ferme' },
        ]
      },
      {
        title: 'Premier lancement',
        items: [
          { label: 'Configuration initiale', text: 'Sur une instance sans AC ni certificat, les administrateurs voient l’assistant Configuration initiale sur la vue d’ensemble et sur la liste des certificats : une racine, une AC émettrice, un protocole. Tant que ses étapes restent à faire, la liste des certificats vide et la page Autorités vide proposent Ouvrir l’assistant de configuration' },
          { label: 'Étapes', text: 'Chaque étape ouvre l’écran qui la réalise, et se coche dès que ce qu’elle crée existe' },
          { label: 'Plus tard et Masquer', text: 'Plus tard replie la carte en une ligne et Reprendre la rouvre ; Masquer ferme une configuration terminée, qui n’est plus montrée' },
        ]
      },
    ],
    tips: [
      'Vos épingles vous suivent dans tous les navigateurs et appareils depuis lesquels vous vous connectez',
      'Une page épinglée que vous n’avez plus le droit d’ouvrir est masquée, et revient si le droit est rétabli avant que vous ne changiez vos épingles',
    ],
  },
}
