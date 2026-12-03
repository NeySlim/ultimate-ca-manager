export default {
  helpContent: {
    title: 'Il mio account',
    subtitle: 'Impostazioni personali e sicurezza',
    overview: 'Gestisci il tuo profilo, le impostazioni di sicurezza e le chiavi API. Abilita l\'autenticazione a due fattori e registra chiavi di sicurezza per una protezione avanzata dell\'account.',
    sections: [
      {
        title: 'Profilo',
        items: [
          { label: 'Nome completo', text: 'Il tuo nome visualizzato nell\'applicazione' },
          { label: 'Email', text: 'Utilizzata per le notifiche e il recupero dell\'account' },
          { label: 'Info account', text: 'Data di creazione, ultimo accesso, conteggio totale degli accessi' },
        ]
      },
      {
        title: 'Sicurezza',
        items: [
          { label: 'Password', text: 'Modifica la tua password attuale' },
          { label: '2FA (TOTP)', text: 'Abilita le password monouso basate sul tempo tramite app di autenticazione. Riabilitarlo mentre è attivo viene rifiutato: disabilitalo prima' },
          { label: 'Chiavi di sicurezza', text: 'Registra chiavi WebAuthn/FIDO2 (YubiKey, impronta digitale, ecc.)' },
          { label: 'mTLS', text: 'Gestisci i certificati client per l\'autenticazione TLS reciproca' },
          { label: 'Cambio password forzato (v2.245)', text: 'Un account a cui è stata richiesta una nuova password, come l\'admin del primo avvio con la password predefinita changeme123, non può fare altro finché non la cambia, API e WebSocket compresi; la richiesta offre Esci al posto di Salta. Una password impostata tramite INITIAL_ADMIN_PASSWORD non deve essere cambiata' },
        ]
      },
      {
        title: 'Chiavi API',
        items: [
          { label: 'Crea chiave', text: 'Genera una nuova chiave API, con scadenza opzionale dopo un numero di giorni' },
          { label: 'Permessi', text: 'Una chiave porta l\'ambito scelto alla creazione, mai più dei tuoi permessi. Una chiave non crea mai una chiave né ne rigenera un\'altra: lo fa una sessione interattiva' },
          { label: 'Revoca', text: 'Invalida immediatamente una chiave API' },
          { label: 'Utenti disattivati', text: 'Le chiavi API appartenenti a un utente disattivato vengono rifiutate anche se la chiave stessa è ancora valida' },
          { label: 'Solo sessione interattiva', text: 'Le chiavi API, anche quelle ad accesso completo, non possono modificare il tuo profilo, la password, il 2FA, le chiavi di sicurezza, i certificati mTLS o le sessioni, né raggiungere il tuo account tramite le azioni di amministrazione utenti: accedi in modo interattivo' },
        ]
      },
      {
        title: 'Preferenze (sincronizzate lato server)',
        content: 'Lingua, famiglia di tema e modalità sono persistite nel database e ti seguono attraverso browser e dispositivi:',
        items: [
          { label: 'Memorizzato', text: 'In users.preferences (JSON). Nuovi endpoint GET/PUT /api/v2/account/preferences' },
          { label: 'Auto-applicato', text: '/api/v2/auth/verify restituisce le tue preferenze, applicate a ogni caricamento di pagina' },
          { label: 'Browser nuovo', text: 'Login da un nuovo dispositivo o dopo aver pulito i dati del sito → lingua e tema scelti vengono ripristinati' },
        ]
      },

    ],
    tips: [
      'Abilita almeno un secondo fattore (TOTP o chiave di sicurezza) per gli account amministratore',
      'Le chiavi API possono scadere dopo un numero stabilito di giorni per integrazioni a breve termine',
      'Scansiona il codice QR con qualsiasi app TOTP: Google Authenticator, Authy, 1Password, ecc.',
      'Le chiavi API possono anche essere create senza scadenza per l\'automazione a lungo termine',
      'Le selezioni di filtro nelle principali pagine elenco (Certificati, CA, Template, Audit, Policy, Trust Store e altre) sono persistite attraverso i ricaricamenti; CSR, Approvazioni, Recupero chiavi, Discovery e Log di sistema partono senza filtri',
    ],
  },
  helpGuides: {
    title: 'Il mio account',
    content: `
## Panoramica

Gestisci il tuo profilo personale, le impostazioni di sicurezza e le chiavi API.

## Profilo

- **Nome completo**: Il tuo nome visualizzato in UCM
- **Email**: Utilizzata per notifiche e recupero password
- **Info account**: Data di creazione, timestamp dell'ultimo accesso, conteggio totale degli accessi

## Sicurezza

### Cambio password
Modifica la tua password attuale. Deve rispettare la politica password del sistema (lunghezza minima, requisiti di complessità).

Quando UCM richiede una nuova password all'accesso (ad esempio per l'account \`admin\` del primo avvio), la modifica ha la precedenza su tutto: finché non è stata effettuata, il server rifiuta ogni altra richiesta di quella sessione, API comprese.

### Autenticazione a due fattori (TOTP)
Aggiungi una password monouso basata sul tempo utilizzando qualsiasi app di autenticazione:

1. Clicca **Abilita 2FA**
2. Scansiona il codice QR con la tua app di autenticazione (Google Authenticator, Authy, 1Password, ecc.)
3. Inserisci il codice a 6 cifre per confermare
4. Salva i **codici di backup**: vengono mostrati solo una volta

> ⚠ Se perdi l'accesso all'autenticatore e ai codici di backup, un amministratore dovrà disabilitare il tuo 2FA.

Per spostare il 2FA su un nuovo autenticatore, disabilitalo prima: riabilitarlo mentre è attivo viene rifiutato.

### Chiavi di sicurezza (WebAuthn/FIDO2)
Registra chiavi di sicurezza hardware o autenticatori biometrici:
- YubiKey
- Lettore di impronte digitali
- Windows Hello
- Touch ID

1. Clicca **Aggiungi chiave**
2. Inserisci un nome per la chiave
3. Segui la richiesta del browser per l'autenticazione
4. La chiave appare nell'elenco delle credenziali registrate

Con il 2FA attivo o imposto, una chiave registrata può anche completare il secondo passaggio di un accesso con password: scegli **Usa chiave di sicurezza**.

Senza un'app di autenticazione, attiva **Chiave di sicurezza come secondo fattore** nella sezione Autenticazione a due fattori: ogni accesso con password richiede allora una delle tue chiavi, e l'ultima chiave non può essere rimossa finché l'opzione è attiva.

### Certificati mTLS
Gestisci i certificati client per l'autenticazione TLS reciproca:
- Carica un certificato client
- Scarica i tuoi certificati registrati
- Elimina i vecchi certificati

## Chiavi API

### Creazione di una chiave API
1. Clicca **Crea chiave**
2. Inserisci un **nome** (descrittivo, es. "Pipeline CI/CD")
3. Facoltativamente imposta una scadenza in **giorni**
4. Clicca **Crea**
5. Copia immediatamente la chiave: viene mostrata solo una volta

### Utilizzo delle chiavi API
Includi la chiave nell'header \`X-API-Key\`:

\`\`\`
X-API-Key: <la-tua-chiave-api>
\`\`\`

Oppure inviala come token bearer: \`Authorization: Bearer <la-tua-chiave-api>\`.

### Permessi
Ogni chiave porta l'ambito scelto alla creazione (**Accesso completo**, **Solo lettura**, **Lettura e scrittura**, **Solo certificati**) e mai più accesso del tuo account. **Solo certificati** emette certificati X.509 e SSH e legge le CA, le CA SSH e le CRL, ma non può creare né modificare una CA.

Le chiavi API, anche quelle ad accesso completo, non possono modificare il tuo profilo, la password, il 2FA, le chiavi di sicurezza, i certificati mTLS o le sessioni, né raggiungere il tuo account tramite le azioni di amministrazione utenti: questi richiedono una sessione interattiva.

Nessuna chiave API crea una chiave né ne rigenera un'altra, qualunque sia il suo ambito: lo fa una sessione interattiva. Una chiave rinomina o revoca un'altra chiave del tuo account solo con **write:apikeys** (**read:apikeys** per elencarle o leggerne una), e legge, rinomina, rigenera e revoca sempre sé stessa; una chiave rigenerata da sé stessa conserva nome, ambito e scadenza, e il suo vecchio segreto smette subito di funzionare. Una chiave non elimina mai una chiave, la revoca soltanto: il secondo Elimina richiede una sessione interattiva. Il tuo profilo, le preferenze, le sessioni, le chiavi di sicurezza e i certificati mTLS si leggono solo in una sessione interattiva.

### Revoca delle chiavi
Il primo **Elimina** revoca subito una chiave API: le richieste con essa vengono rifiutate da quel momento. Un secondo Elimina sulla chiave revocata la rimuove.

> 💡 Usa chiavi API a breve scadenza per CI/CD e automazione.
`
  }
}
