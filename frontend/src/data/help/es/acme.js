export default {
  helpContent: {
    title: 'Servidor ACME',
    subtitle: 'Certificados para los clientes ACME',
    overview: 'UCM es el servidor ACME (RFC 8555) de su red: los clientes ACME obtienen certificados firmados por sus CA, con una CA por dominio si hace falta. Los certificados de una autoridad externa están en Certificados públicos.',
    sections: [
      {
        title: 'Pestañas',
        items: [
          { label: 'Pestañas', text: 'La línea de estado bajo el título dice si el servidor responde, la CA que firma, la URL del directorio para copiar y la última operación. Las pestañas dan acceso a las cuentas, los pedidos, los dominios, las credenciales EAB, los dispositivos, los certificados emitidos y, al final, la configuración. La dirección conserva la vista (?tab=)' },
          { label: 'Cuentas', text: 'La página se abre en las cuentas del servidor: indicadores por estado, Contacto, Creada, Estado y Pedidos. Una cuenta abre su detalle en Cuenta, Pedidos y Desafíos, con Deshabilitar la cuenta… (definitivo, RFC 8555 §7.3.6) y Eliminar' },
        ]
      },
      {
        title: "Renewal Information (ARI, RFC 9773)",
        content: "El servidor ACME local publica un recurso renewalInfo para que los clientes conozcan el momento ideal para renovar cada certificado.",
        items: [
          { label: "Ventana sugerida", text: "Devuelve una ventana inicio/fin centrada antes de la expiración, para distribuir las renovaciones" },
          { label: "Revocación", text: "Un certificado revocado devuelve una ventana en el pasado, de modo que los clientes conformes renuevan de inmediato" },
          { label: "Sin autenticación", text: "renewalInfo es un simple GET, no requiere cuenta ni JWS (RFC 9773)" },
          { label: "Proxy ACME (v2.252)", text: "Para un certificado emitido a través del proxy, la ventana de la CA upstream se retransmite con su Retry-After, conservada hasta una hora. La ventana se calcula localmente cuando la CA no anuncia renewalInfo o no da una respuesta utilizable, o cuando el certificado está revocado en UCM" },
        ]
      },
      {
        title: 'Servidor ACME local',
        items: [
          { label: 'Configuración', text: 'Activa/desactiva el servidor ACME integrado, selecciona la CA predeterminada' },
          { label: 'Dominios locales', text: 'Mapea dominios internos a CAs específicas para emisión multi-CA' },
          { label: 'Cuentas', text: 'Visualiza y gestiona las cuentas de clientes ACME registradas' },
          { label: 'Correo de la cuenta (v2.218)', text: 'El correo de contacto de una cuenta local puede editarse desde su panel de detalle. Según la RFC 8555 el contacto pertenece al cliente ACME, por lo que su próxima actualización de cuenta puede sobrescribir el valor' },
          { label: 'Historial', text: 'Rastrea todos los pedidos de emisión de certificados ACME' },
          { label: 'Pedidos locales (v2.217)', text: 'La vista Pedidos lista los pedidos del servidor integrado con filtro de estado, borrado unitario y purga; los pedidos caducados no emitidos se purgan automáticamente cada 6 horas, y un digest de firma por defecto se aplica a los pedidos sin perfil. Desde la v2.218 la purga elimina también los desafíos hermanos pendientes que quedan en autorizaciones ya validadas, y desde la v2.252 los nonces expirados y usados' },
          { label: 'Perfiles y plantillas (v2.221)', text: 'Los perfiles de certificado (draft-ietf-acme-profiles) se publican en el directorio y el cliente elige uno por pedido. Cada perfil fija validez y digest y puede vincular una plantilla de certificado, cuyos KU/EKU gobiernan entonces el certificado emitido' },
          { label: 'Perfil predeterminado', text: 'La mayoría de los clientes no solicita ningún perfil. El perfil predeterminado, elegido bajo los perfiles, se aplica a sus pedidos; sin él reciben 90 días y el digest predeterminado' },
          { label: 'Revocación (v2.248)', text: 'El certificado que envía un cliente para revocar debe coincidir byte a byte con el almacenado. Solo una clave de certificado RSA o EC P-256, P-384 o P-521 puede firmar la propia solicitud: revoque un certificado ML-DSA, EdDSA o Brainpool con la cuenta que lo pidió' },
          { label: 'Revocación por autorizaciones (v2.252)', text: 'Una cuenta que posee autorizaciones válidas y no expiradas para cada nombre y dirección IP de un certificado emitido por este servidor ACME puede revocarlo, aunque lo haya pedido otra cuenta (RFC 8555 §7.6). Las autorizaciones concedidas por aprobación automática no cuentan' },
          { label: 'Dominios aprobados automáticamente', text: 'Una autorización concedida por aprobación automática solo sirve mientras su dominio se apruebe automáticamente. Desmarque la opción o elimine el dominio y el cliente tendrá que responder de nuevo a un desafío' },
          { label: 'Fechas solicitadas (v2.252)', text: 'Un pedido puede pedir notBefore y notAfter (duration de cert-manager, --not-after de lego): el certificado lleva exactamente esas fechas. Una ventana más larga que la validez del perfil, fuera de la de la CA emisora, prohibida por una política o ya pasada se rechaza en lugar de emitirse con otras fechas' },
          { label: 'Expiración (v2.252)', text: 'Un pedido pasado su expiración, o cuya autorización válida ha expirado, ya no puede finalizarse: pasa a inválido y el cliente hace un pedido nuevo. Una autorización válida expirada se lee como expired' },
          { label: 'Desafíos (v2.252)', text: 'Leer un desafío con una carga vacía nunca inicia su validación: el cliente envía {} para eso. Un certificado tls-alpn-01 debe llevar exactamente el nombre o la dirección IP validados como nombre alternativo del sujeto' },
          { label: 'Identidades CAA (v2.252)', text: 'El directorio anuncia los identificadores CAA configurados como caaIdentities, o si no el host ACME público, la misma lista con la que finalize comprueba los registros CAA' },
        ]
      },
      {
        title: 'Credenciales EAB (lado servidor)',
        content: 'Cuando UCM actúa como servidor ACME, External Account Binding (RFC 8555 §7.3.4) permite exigir credenciales pre-emitidas antes de que los clientes registren cuentas:',
        items: [
          { label: 'Emitir', text: 'Generar un nuevo par kid + clave HMAC desde ACME → Credenciales EAB' },
          { label: 'Distribuir', text: 'Entregar el kid + HMAC al cliente (cert-manager, certbot, acme.sh)' },
          { label: 'Vincular', text: 'El cliente firma un JWS sobre la clave MAC en newAccount para vincular su cuenta ACME' },
          { label: 'Revocar', text: 'Revocar un kid en cualquier momento, las cuentas existentes siguen funcionando, los nuevos vínculos se rechazan. Para rotar, cree un kid nuevo y revoque el antiguo' },
          { label: 'Auditoría', text: 'Emisión, rotación y revocación se auditan bajo el operador que las realizó' },
          { label: 'Restricciones de dominio', text: 'Limite una credencial a los dominios que puede solicitar: * (cualquiera), *.example.com (todos los subdominios) o una lista explícita, una lista vacía bloquea por completo la emisión. Se aplica en new-order/new-authz, servidor y proxy; solo tiene sentido cuando EAB es obligatorio' },
          { label: 'Tipos de validación, perfiles y límites', text: 'Limite una credencial a tipos de validación (DV, OV, IV, EV, o Sin tipo: ninguna política del CA/Browser Forum), leídos de la plantilla del perfil ACME, si no del modo CA/Browser Forum de la CA, si no de la política propia de la CA con su CPS cuando es un OID reservado, y a perfiles ACME; añada límites de emisión, por ejemplo 10 certificados cada 10 minutos, para todos los tipos o uno. Un tipo o perfil excluido rechaza new-order (unauthorized); un límite alcanzado rechaza new-order y finalize (rateLimited, con Retry-After). Solo el servidor ACME integrado' },
        ]
      },
      {
        title: 'Dispositivos (atestación de Apple)',
        content: 'Un dispositivo Apple obtiene un certificado para una clave protegida por su hardware: Apple atestigua qué dispositivo posee la clave, y UCM solo emite para los dispositivos de la lista. El servicio está desactivado hasta que se activa en ACME → Dispositivos.',
        items: [
          { label: 'Ajustes', text: 'La CA emisora (nunca una en modo CA/Browser Forum), el perfil ACME que fija la validez y la plantilla, y si el número de serie o el UDID va en el certificado (no por defecto)' },
          { label: 'Lista', text: 'Una entrada por dispositivo: su número de serie o UDID exactamente como lo muestra, con sus mayúsculas y minúsculas, y el nombre y las direcciones que llevan sus certificados. Añádalos uno a uno o importe un CSV' },
          { label: 'Perfil del dispositivo', text: 'La carga útil de Apple usa la URL del directorio de dispositivos que muestra la pestaña, con una clave ligada al hardware y una atestación (HardwareBound y Attest en true). Ese directorio no pide vinculación de cuenta externa y solo pide certificados de dispositivo' },
          { label: 'Qué se emite', text: 'El certificado lleva la clave atestiguada y los nombres de la entrada. No se toma nada más de la solicitud; un nombre solicitado que no esté en la entrada hace que se rechace' },
          { label: 'Quitar o desactivar', text: 'Se rechazan los pedidos nuevos y abiertos. Los certificados ya emitidos siguen siendo válidos: al quitar el dispositivo se listan y se ofrece revocarlos' },
          { label: 'Privacidad', text: 'De una atestación, UCM solo conserva la huella de la clave y el formato. El número de serie o el UDID pedido queda también en el pedido y su autorización (eliminados unos 7 días después si no se emitió nada; si no, conservados hasta que se elimine el pedido o su cuenta), en su solicitud de aprobación si la hay, y en el registro de auditoría durante la retención de ese registro (sin límite por defecto), incluso una vez quitado el dispositivo' },
        ]
      },
      {
        title: 'ACME en IP internas / privadas',
        content: 'La validación HTTP-01 y TLS-ALPN-01 funciona de forma nativa para destinos RFC1918, loopback, .lan / .local / .corp, el modelo de despliegue principal de UCM.',
        items: [
          { label: 'Conmutador', text: 'Configuración → Permitir direcciones privadas e internas (predeterminado: activado)' },
          { label: 'Conmutador', text: 'Certificados públicos, Configuración → Permitir CA ACME en loopback, para una CA alojada en 127.0.0.1 (predeterminado: desactivado); también rige la prueba de conexión, la creación y el registro de una cuenta de CA, y las URL de directorio y de origen del proxy de los ajustes' },
          { label: 'Siempre bloqueado', text: 'Las IP de metadatos cloud (169.254.169.254, fd00:ec2::254, etc.) se bloquean incondicionalmente' },
        ]
      },
      {
        title: 'Resolución multi-CA',
        content: 'Cuando un cliente ACME solicita un certificado, UCM resuelve la CA firmante en este orden:',
        items: [
          '1. Mapeo de dominio local: coincidencia exacta de dominio, luego dominio padre',
          '2. Mapeo de dominio DNS: verifica la CA emisora configurada para el proveedor DNS',
          '3. Predeterminado global: la CA establecida en la configuración del servidor ACME',
          '4. Solo si ningún paso anterior eligió una CA: la primera CA intermedia capaz de firmar (clave privada, en línea, válida, no revocada), ofrecida para la emisión y sin límites (modo CA/Browser Forum, restricciones de nombres, uso extendido de clave sin autenticación de servidor); en su defecto, la primera CA capaz de firmar, raíz incluida',
          'Una CA elegida (mapeo de dominio o predeterminada) que no puede firmar (eliminada, sin clave privada, sin conexión o revocada) hace rechazar el pedido: ninguna otra CA firma en su lugar',
        ]
      },
      {
        title: 'Certificados de dirección IP (RFC 8738)',
        content: 'El servidor ACME local puede emitir certificados para direcciones IPv4 e IPv6, no solo nombres DNS. Use el tipo de identificador "ip" en el pedido.',
        items: [
          { label: 'Identificador', text: 'Pedido con { "type": "ip", "value": "192.0.2.10" } (IPv4) o un literal IPv6 como 2001:db8::1' },
          { label: 'Desafíos', text: 'Solo se ofrecen HTTP-01 y TLS-ALPN-01, DNS-01 está prohibido para identificadores IP según RFC 8738' },
          { label: 'SNI TLS-ALPN-01', text: 'La validación usa la forma reverse-DNS (in-addr.arpa / ip6.arpa) como nombre de host SNI' },
          { label: 'SAN emitido', text: 'El certificado lleva un SAN iPAddress; se admiten pedidos mixtos DNS + IP' },
          { label: 'IP internas', text: 'Las direcciones RFC1918 y loopback se validan de forma nativa, el modelo de despliegue principal de UCM' },
        ]
      },
      {
        title: 'Validación DNS persistente (dns-persist-01)',
        content: 'El servidor ACME local puede validar dominios mediante un registro TXT persistente vinculado a la cuenta ACME (draft-ietf-acme-dns-persist): las renovaciones no escriben registros DNS. Opcional, desactivado por defecto.',
        items: [
          { label: 'Registro', text: 'Cree _validation-persist.<dominio> TXT "<dominio-emisor>; accounturi=<URL de la cuenta>", el objeto challenge anuncia ambos valores esperados' },
          { label: 'Activación', text: 'Configuración → Validación DNS persistente (dns-persist-01)' },
          { label: 'Wildcard / subdominios', text: 'Añada policy=wildcard para autorizar también certificados wildcard y subdominios del nombre validado' },
          { label: 'persistUntil', text: 'persistUntil=<timestamp unix> opcional: bloquea nuevas validaciones después de esa fecha' },
          { label: 'Seguridad', text: 'El registro otorga a la clave de la cuenta capacidad de emisión mientras exista, elimine el TXT para revocarla' },
        ]
      },
    ],
    tips: [
      'URL del directorio ACME: https://tu-servidor:puerto/acme/directory',
      'Cuando UCM es el servidor ACME, emita sus propias credenciales EAB en ACME → Credenciales EAB',
      'Para Kubernetes/cert-manager: vea los manifiestos de referencia en examples/kubernetes/cert-manager/',
      'Use dominios locales para asignar diferentes CA a diferentes dominios internos',
      'La CA emisora debe poder firmar: con su clave privada, en línea y no revocada',
      'Los dominios comodín (*.example.com) requieren validación DNS-01',
    ],
    warnings: [
      'La validación de dominio es obligatoria: su servidor debe ser accesible o el DNS debe estar configurado',
    ],
  },
  helpGuides: {
    title: 'Servidor ACME',
    content: `
## Descripción general

UCM incluye un servidor ACME (Automated Certificate Management Environment, RFC 8555): los clientes ACME de su red obtienen certificados firmados por sus CA. Los certificados que UCM obtiene de una autoridad externa están en el capítulo **Certificados públicos**.

## Servidor ACME local

### Configuración
- **Activar/Desactivar**: Activa o desactiva el servidor ACME integrado
- **CA emisora predeterminada**: Selecciona qué CA firma los certificados por defecto
- **Términos de Servicio**: título y texto Markdown opcionales, servidos por UCM y enlazados desde el directorio

### URL del directorio ACME
\`\`\`
https://your-server:8443/acme/directory
\`\`\`

Clientes como certbot, acme.sh o Caddy usan esta URL para descubrir los endpoints ACME.

### Dominios locales (multi-CA)
Mapee dominios internos a CA específicas. Esto permite que diferentes dominios sean firmados por diferentes CA.

1. Haga clic en **Agregar dominio**
2. Introduzca el dominio (p. ej., \`internal.corp\` o \`*.dev.local\`)
3. Seleccione la **CA emisora**
4. Active/desactive **Auto-aprobar**
5. Haga clic en **Guardar**

### Orden de resolución de CA
Cuando un cliente ACME solicita un certificado, UCM determina la CA firmante en este orden:
1. **Mapeo de dominio local**: Coincidencia exacta, luego coincidencia de dominio padre
2. **Mapeo de dominio DNS**: La CA configurada para el proveedor DNS
3. **Predeterminado global**: La CA establecida en la configuración del servidor ACME
4. **Primera disponible**: solo si ningún paso anterior eligió una CA, la primera CA intermedia capaz de firmar (clave privada, en línea, válida, no revocada), ofrecida para la emisión y sin límites (modo CA/Browser Forum, restricciones de nombres, uso extendido de clave sin autenticación de servidor); en su defecto, la primera CA capaz de firmar, raíz incluida

Una CA elegida por un mapeo de dominio o como predeterminada que no puede firmar (eliminada, sin clave privada, sin conexión o revocada) hace rechazar el pedido: ninguna otra CA firma en su lugar.

### Credenciales EAB (lado servidor)
Cuando UCM es el servidor ACME (o el proxy), puede exigir **External Account Binding**: los clientes deben presentar un kid + clave HMAC pre-emitidos para registrar una cuenta. Emita y revoque credenciales desde **ACME → Credenciales EAB**.

Cada credencial puede restringirse a los **dominios para los que puede solicitar certificados**:
- \`*\`: cualquier dominio (predeterminado para credenciales nuevas y preexistentes)
- \`*.example.com\`: el dominio y todos sus subdominios
- Una lista explícita de dominios
- Una **lista vacía bloquea por completo la emisión** para esa credencial

Las restricciones se aplican en new-order y new-authz, tanto en el servidor ACME integrado como en el proxy. Solo tienen sentido cuando **EAB es obligatorio**: de lo contrario, los clientes pueden simplemente registrarse sin credencial.

Cada credencial también puede limitarse a **tipos de validación** (DV, OV, IV, EV, o *Sin tipo* para un certificado sin política del CA/Browser Forum), leídos de la plantilla vinculada al perfil ACME, si no del modo CA/Browser Forum de la CA, si no de la política propia de la CA con su CPS cuando es un OID reservado, y a **perfiles ACME**. Los **límites de emisión** cuentan los certificados emitidos para las cuentas vinculadas a la credencial en una ventana deslizante, de 1 segundo a 10 años, para todos los tipos o uno (por ejemplo 10 DV cada 10 minutos y 5 OV cada 5 horas); se aplican todos los límites. Un tipo o perfil excluido rechaza new-order con \`unauthorized\`; un límite alcanzado rechaza new-order y finalize con \`rateLimited\` y un Retry-After que indica cuándo podrá prosperar el pedido. La lista muestra cada límite con su uso (\`3 / 10 en 10 minutos\`). Estos límites solo se aplican al servidor ACME integrado.

### Dispositivos (atestación de Apple)
**ACME → Dispositivos** permite que los dispositivos Apple de la lista obtengan un certificado para una clave protegida por su hardware (borrador IETF *device-attest-01*). Desactivado por defecto.

1. Elija la CA emisora, y un perfil ACME si 90 días de autenticación de cliente no convienen, y active el servicio
2. Añada los dispositivos: número de serie o UDID exactamente como lo muestra el dispositivo, con sus mayúsculas y minúsculas, y el nombre que llevan sus certificados
3. Ponga la URL del directorio de dispositivos en la carga útil de certificado ACME de su MDM, con los valores de **Valores del perfil de Apple** (**Configuración**), y la CA raíz del certificado TLS de UCM en el mismo perfil

- Un dispositivo inscrito por User Enrollment, cuya atestación no contiene ni número de serie ni UDID, no puede identificarse y se rechaza
- Un dispositivo ausente de la lista solo lo sabe cuando su atestación se ha verificado; el rechazo y su número quedan en el registro de auditoría
- Dos certificados de un mismo dispositivo conviven: ninguno revoca al otro
- Quitar o desactivar un dispositivo rechaza sus pedidos nuevos y abiertos y no revoca nada por sí mismo

### Cuentas
Visualice las cuentas de clientes ACME registradas:
- ID de cuenta y email de contacto
- Fecha de registro
- Número de pedidos

### Historial
Consulte los certificados emitidos mediante ACME:
- Nombre común
- Estado
- Emisor
- Fecha de expiración
- Origen

### Fechas solicitadas
Un pedido puede llevar \`notBefore\` y \`notAfter\` (cert-manager con una \`duration\`, lego \`--not-after\`). El certificado se emite con exactamente esas fechas, o la solicitud se rechaza como \`malformed\`: una ventana más larga que la validez del perfil (salvo 15 minutos de desfase de reloj), fuera de la validez de la CA emisora, o ya pasada. Una ventana más larga que la validez máxima de una política se rechaza en finalize como \`malformed\` y el pedido pasa a inválido; una que termina más allá del horizonte de un tipo de clave se rechaza como \`badCSR\` y el pedido sigue listo para una CSR con otra clave. Sin ellas se aplica la validez del perfil.

### Revocación
Un cliente revoca con la clave de su cuenta o con la propia clave del certificado, y el certificado que envía debe coincidir byte a byte con el almacenado: un número de serie solo nunca basta. Una cuenta que posee autorizaciones válidas y no expiradas para cada nombre y dirección IP de un certificado emitido por este servidor ACME también puede revocarlo, quienquiera que lo haya pedido; las autorizaciones concedidas por aprobación automática no cuentan. Solo una clave RSA o EC P-256, P-384 o P-521 puede firmar una solicitud ACME, por lo que un certificado ML-DSA, EdDSA o Brainpool se revoca con la cuenta que lo pidió; UCM lo indica en el rechazo. Una autorización concedida por aprobación automática solo sirve mientras su dominio se apruebe automáticamente: desmarque la opción o elimine el dominio y los pedidos aún no finalizados pasan a ser inválidos. Una autorización demostrada mediante un desafío sigue siendo válida hasta que expira. Cuando un certificado espera aprobación, la solicitud indica los nombres cuyo control no se ha demostrado.

## Certificados de dirección IP (RFC 8738)

El servidor ACME local puede emitir certificados para **direcciones IP** (IPv4 e IPv6), no solo nombres DNS. Útil para servicios internos, dispositivos y hosts direccionados directamente por IP.

### Pedir un certificado IP
Use el tipo de identificador \`ip\` en el pedido ACME:
\`\`\`json
{
  "identifiers": [
    { "type": "ip", "value": "192.0.2.10" },
    { "type": "ip", "value": "2001:db8::1" }
  ]
}
\`\`\`
También se admiten pedidos mixtos DNS + IP.

### Validación
- **HTTP-01** y **TLS-ALPN-01** son los únicos desafíos ofrecidos para identificadores IP. **DNS-01 está prohibido** para IP por la RFC 8738.
- **HTTP-01** se conecta directamente a la IP (los literales IPv6 van entre corchetes, p. ej. \`http://[2001:db8::1]/...\`).
- **TLS-ALPN-01** usa la forma reverse-DNS de la IP (\`in-addr.arpa\` / \`ip6.arpa\`) como nombre de host SNI.

- **TLS-ALPN-01** exige que el SubjectAltName del certificado de validación contenga exactamente el nombre o la IP validados, nada más.

### Certificado emitido
El certificado firmado contiene una entrada SubjectAltName **iPAddress** por cada IP validada. La CSR también puede poner una de las direcciones IP del pedido en su nombre común.

> 💡 Las direcciones internas (RFC1918, loopback) se validan de forma nativa: el modelo de despliegue principal de UCM. Las IP de metadatos cloud siguen bloqueadas.

## Validación DNS persistente (dns-persist-01)

El servidor ACME local admite **dns-persist-01** (draft-ietf-acme-dns-persist): validación mediante un registro TXT **persistente** vinculado a la cuenta ACME, las renovaciones no requieren escrituras DNS.

### Configuración
1. Actívelo en **Configuración → Validación DNS persistente** (desactivado por defecto).
2. Cree el registro una sola vez:
\`\`\`
_validation-persist.app.example.com. IN TXT "ca.example.com; accounturi=https://ca.example.com/acme/acct/<id>"
\`\`\`
El objeto challenge anuncia los valores esperados \`accounturi\` e \`issuer-domain-names\`.

### Opciones
- \`policy=wildcard\`: autoriza también certificados wildcard y subdominios del nombre validado (un registro en un dominio padre cubre a sus hijos)
- \`persistUntil=<timestamp-unix>\`: bloquea nuevas validaciones después de esa fecha

> ⚠️ El registro otorga capacidad de emisión a la clave de la cuenta ACME mientras exista: elimine el TXT para revocarla.

## Uso de certbot

\`\`\`
# Registrar cuenta (Let's Encrypt: predeterminado)
certbot register --agree-tos --email admin@example.com

# Registrar con CA ACME personalizada + EAB
certbot register \\
  --server 'https://acme.zerossl.com/v2/DV90' \\
  --eab-kid 'your-key-id' \\
  --eab-hmac-key 'your-hmac-key' \\
  --agree-tos --email admin@example.com

# Solicitar certificado con clave ECDSA
certbot certonly --server https://your-server:8443/acme/directory \\
  --standalone -d myserver.internal.corp \\
  --key-type ecdsa --elliptic-curve secp256r1

# Renovar
certbot renew --server https://your-server:8443/acme/directory
\`\`\`

## Uso de acme.sh

\`\`\`
# Predeterminado (Let's Encrypt)
acme.sh --issue -d example.com --standalone

# CA ACME personalizada con EAB y ECDSA
acme.sh --issue \\
  --server 'https://acme-v02.harica.gr/acme/TOKEN/directory' \\
  --eab-kid 'your-key-id' \\
  --eab-hmac-key 'your-hmac-key' \\
  --keylength ec-256 \\
  -d example.com --standalone
\`\`\`

> ⚠ Para ACME interno, los clientes deben confiar en la CA de UCM. Instale el certificado de la CA raíz en el almacén de confianza del cliente.

## Renewal Information (ARI, RFC 9773)

El servidor ACME local anuncia \`renewalInfo\` en su directorio y sirve una **ventana de renovación sugerida** por certificado.

- Ventana centrada antes de la expiración → renovaciones distribuidas
- Certificado revocado → ventana en el pasado (renovar ya)
- GET sin autenticación en \`/acme/renewalInfo/<certID>\`
- Proxy ACME: la ventana de la CA upstream se retransmite con su Retry-After para un certificado emitido a través del proxy; se calcula localmente cuando la CA no tiene ninguna o no responde
`
  }
}
