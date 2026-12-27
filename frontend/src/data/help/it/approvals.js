export default {
  helpContent: {
    title: 'Richieste di approvazione',
    subtitle: 'Gestione del flusso di approvazione certificati',
    overview: 'Rivedi e gestisci le richieste di approvazione dei certificati. Quando una politica richiede l\'approvazione, l\'emissione del certificato viene sospesa finché il numero richiesto di approvatori non ha esaminato e approvato la richiesta.',
    sections: [
      {
        title: 'Ciclo di vita della richiesta',
        items: [
          { label: 'In attesa', text: 'In attesa di revisione, il certificato non può ancora essere emesso' },
          { label: 'Approvata', text: 'Tutte le approvazioni richieste sono state ricevute, il certificato può essere emesso' },
          { label: 'Rifiutata', text: 'Qualsiasi rifiuto blocca immediatamente la richiesta' },
          { label: 'Scaduta', text: 'Nessuna decisione entro sette giorni; chiusa come scaduta e mai conteggiata tra quelle in attesa' },
          { label: 'Annullata', text: 'Il richiedente ha eseguito direttamente l\'azione o ne ha approvato un duplicato: nessuno approva la propria richiesta' },
        ]
      },
      {
        title: 'Da dove arrivano le richieste',
        items: [
          { label: 'Modulo di emissione', text: 'Una richiesta di certificato corrispondente a una politica che richiede l\'approvazione' },
          { label: 'Firma CSR e firma massiva', text: 'La firma di una richiesta memorizzata, singola o da Operazioni, viene messa in coda allo stesso modo; l\'approvazione esegue la firma' },
          { label: 'Rinnovo', text: 'Anche il rinnovo di un certificato, singolo o massivo, viene messo in coda; un rinnovo che non potrebbe essere soddisfatto (revocato, chiave non detenuta dal server) viene rifiutato subito' },
          { label: 'Revoca', text: 'La revoca di un certificato (singola, massiva, dai certificati utente) o di una CA intermedia con una politica di revoca viene messa in coda; l\'approvazione revoca con il motivo richiesto' },
          { label: 'Scheduler', text: 'Con una politica di rinnovo lo scheduler mette in coda il rinnovo; l\'approvazione rifirma la chiave detenuta dal server, come avrebbe fatto lo scheduler' },
          { label: 'Amministratori', text: 'Saltano la coda su ogni percorso, come nel modulo di emissione' },
        ]
      },
      {
        title: 'Richieste chiuse al posto tuo',
        items: [
          { label: 'Firmata o rinnovata direttamente', text: 'Una richiesta in coda il cui oggetto è stato nel frattempo firmato o rinnovato da un amministratore viene chiusa come approvata da quell\'azione e collegata al certificato' },
          { label: 'Eliminato o revocato', text: 'Una richiesta il cui oggetto è stato eliminato o revocato viene chiusa come rifiutata; una sospensione del certificato lascia la richiesta di rinnovo in attesa della rimozione della sospensione' },
          { label: 'Già soddisfatta', text: 'Approvare una richiesta già soddisfatta la chiude sul certificato esistente; approvare una di più richieste per lo stesso oggetto chiude le altre come approvate da te' },
          { label: 'Oggetto scomparso', text: 'Approvare una richiesta la cui richiesta memorizzata, certificato o CA non esiste più la chiude come rifiutata' },
          { label: 'Revocato o rinnovato nel frattempo', text: 'Una revoca in coda il cui certificato è stato revocato direttamente viene chiusa come approvata; se il certificato è stato rinnovato nel frattempo, viene chiusa come rifiutata all\'approvazione' },
          { label: 'Termine ultimo', text: 'Una richiesta attende sette giorni; oltre quel termine viene chiusa come scaduta, mai conteggiata tra quelle in attesa, e lo scheduler dei rinnovi riprende per il suo certificato' },
        ]
      },
    ],
    tips: [
      'Un singolo rifiuto blocca immediatamente l\'approvazione: questo è intenzionale per la sicurezza.',
      'Mentre un rinnovo attende l\'approvazione, lo scheduler lascia il certificato a quella decisione, purché possa arrivare prima della scadenza del certificato; con una politica di rinnovo non rinnova mai senza di essa.',
      'Ogni decisione e il suo commento sono conservati nella cronologia delle approvazioni della richiesta; il log di audit registra le approvazioni, non il commento, una richiesta in coda o un rifiuto.',
    ],
  },
  helpGuides: {
    title: 'Richieste di approvazione',
    content: `
## Panoramica

La pagina Approvazioni mostra tutte le richieste di certificato che richiedono l'approvazione manuale prima dell'emissione. I flussi di approvazione sono configurati nelle **Politiche**: quando una politica ha "Richiedi approvazione" abilitato, qualsiasi richiesta di certificato corrispondente crea una richiesta di approvazione qui.

## Ciclo di vita della richiesta

### In attesa
La richiesta è in attesa di revisione. Il certificato non può essere emesso finché il numero richiesto di approvatori non ha dato l'approvazione. Le richieste in attesa appaiono per prime per impostazione predefinita.

### Approvata
Tutte le approvazioni richieste sono state ricevute. Il certificato verrà emesso automaticamente una volta approvato.

### Rifiutata
Un singolo rifiuto blocca immediatamente la richiesta. Il certificato non verrà emesso. Un commento di rifiuto è obbligatorio per spiegare il motivo.

### Scaduta
La richiesta non è stata decisa entro sette giorni. Le richieste scadute devono essere ripresentate.

### Annullata
Il richiedente ha eseguito direttamente l'azione, oppure ha approvato un'altra richiesta per lo stesso oggetto: nessuno approva la propria richiesta, quindi viene chiusa senza voto.

## Da dove arrivano le richieste
Oltre al modulo di emissione, una politica che richiede l'approvazione mette in coda anche:
- **Firma CSR** e **firma massiva** da Operazioni: l'approvazione esegue la firma
- **Rinnova** e **rinnovo massivo**: l'approvazione esegue il rinnovo; un rinnovo che non potrebbe essere soddisfatto (certificato revocato, chiave non detenuta dal server) viene rifiutato subito invece di essere messo in coda
- **Revoca** (un certificato, massiva, un certificato utente, una CA intermedia) con una politica di revoca: l'approvazione revoca con il motivo e la data di invalidità richiesti, dopo un nuovo controllo (un certificato rinnovato dopo la richiesta non viene revocato)
- Lo **scheduler dei rinnovi**, con una politica di rinnovo: mette in coda il rinnovo una sola volta e l'approvazione lo esegue come lo avrebbe eseguito lo scheduler

Gli amministratori saltano la coda su ogni percorso.

## Richieste chiuse al posto tuo
- Una richiesta in coda il cui oggetto è stato nel frattempo **firmato o rinnovato direttamente** da un amministratore viene chiusa come approvata da quell'azione e collegata al certificato
- Una richiesta il cui oggetto è stato **eliminato o revocato** viene chiusa come rifiutata; una sospensione del certificato lascia la richiesta di rinnovo in attesa della rimozione della sospensione
- Approvare una richiesta **già soddisfatta** la chiude sul certificato esistente; approvare una di più richieste per lo stesso oggetto chiude le altre come approvate da te
- Approvare una richiesta la cui richiesta memorizzata, certificato o CA **non esiste più** la chiude come rifiutata
- Una revoca in coda il cui certificato è stato **revocato direttamente** viene chiusa come approvata (annullata se a revocarlo è stato il richiedente); se il certificato è stato **rinnovato** nel frattempo, viene chiusa come rifiutata all'approvazione; durante una sospensione del certificato attende la rimozione della sospensione

Una chiusura come rifiutata notifica i webhook come un rifiuto; una chiusura come approvata non invia alcun webhook.

## Termine ultimo
Una richiesta attende **sette giorni** una decisione. Oltre quel termine viene chiusa come scaduta, non viene mai conteggiata tra quelle in attesa e lo scheduler dei rinnovi riprende per il suo certificato. Mentre un rinnovo attende l'approvazione, lo scheduler lascia il certificato a quella decisione, purché possa arrivare prima della scadenza del certificato; con una politica di rinnovo non rinnova mai senza di essa.

## Cosa verrà emesso
Prima della decisione, il dettaglio e la finestra di decisione descrivono il certificato come lo costruirebbe la sua emissione, con CSR, tipo, modello e opzioni insieme. Una CA intermedia viene indicata per prima, con i suoi livelli e i suoi limiti di nome. La firma delle risposte OCSP, la firma del codice, la marcatura temporale, l'accesso con smart card e «qualsiasi uso» sono evidenziati, come un certificato di cui i client non verificano la revoca. Ciò che UCM aggiunge a ogni certificato (identificatori di chiave, indirizzi e politica della CA) non è elencato.

Un rinnovo dice se è identico al certificato che rinnova o che cosa cambia. Quando un modello, una politica o la sostituzione della CA cambia ciò che una richiesta in attesa emetterebbe, il dettaglio dice che cosa è cambiato, le approvazioni già date non contano più e i loro autori possono approvare di nuovo. UCM firma solo ciò che l'approvatore ha letto, e una richiesta approvata conserva i termini della sua approvazione.

## Approvazione di una richiesta

1. Clicca su una richiesta in attesa per visualizzarne i dettagli
2. Rivedi i dettagli del certificato, il richiedente e la politica associata
3. Clicca **Approva** e facoltativamente aggiungi un commento
4. L'approvazione viene registrata con il tuo nome utente e il timestamp

## Rifiuto di una richiesta

1. Clicca su una richiesta in attesa per visualizzarne i dettagli
2. Clicca **Rifiuta**
3. Inserisci un **motivo del rifiuto** (obbligatorio): viene conservato nella cronologia della richiesta; un rifiuto non scrive alcuna voce nel log di audit
4. La richiesta viene immediatamente bloccata

> ⚠ Un singolo rifiuto blocca l'intera richiesta. Questo è intenzionale: se un revisore identifica un problema, l'emissione non deve procedere.

## Cronologia delle approvazioni

Ogni richiesta mantiene una cronologia completa delle approvazioni che mostra:
- Chi ha approvato o rifiutato (nome utente)
- Quando l'azione è stata eseguita (timestamp)
- Commento fornito (se presente)

Questa cronologia è conservata con la richiesta, non nel log di audit.

## Filtri

Usa la barra dei filtri per stato in alto per mostrare:
- **In attesa**: Richieste in attesa della tua revisione
- **Approvate**: Richieste approvate di recente
- **Rifiutate**: Richieste rifiutate con motivazioni
- **Totale**: Tutte le richieste indipendentemente dallo stato

## Permessi

- **read:approvals**: Visualizza le richieste di approvazione
- **write:approvals**: Approva o rifiuta le richieste

> 💡 Configura le notifiche email nelle politiche in modo che gli approvatori vengano avvisati quando arrivano nuove richieste.
`
  }
}
