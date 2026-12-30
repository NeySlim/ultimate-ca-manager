export default {
  helpContent: {
    title: 'EST',
    subtitle: 'Enrollment over Secure Transport',
    overview: 'EST (RFC 7030) proporciona inscripción segura de certificados sobre HTTPS con TLS mutuo (mTLS) o autenticación HTTP Basic. Ideal para entornos empresariales modernos que requieren inscripción basada en estándares con seguridad de transporte robusta.',
    sections: [
      {
        title: 'Pestañas',
        items: [
          { label: 'Configuración', text: 'Activar EST, seleccionar CA firmante, configurar credenciales de autenticación y validez del certificado' },
          { label: 'Endpoints EST', text: 'URLs de los endpoints EST para integración y estadísticas de inscripción' },
        ]
      },
      {
        title: 'Autenticación',
        items: [
          { label: 'mTLS (Mutual TLS)', text: 'El cliente presenta un certificado durante el handshake TLS, método de autenticación más seguro' },
          { label: 'HTTP Basic Auth', text: 'Alternativa con usuario/contraseña cuando mTLS no está disponible. Con allow_empty_username activado mediante PATCH /api/v2/est/config, un cliente también puede enviar un usuario vacío con la contraseña (RFC 7030 §3.2.3, v2.252)' },
          { label: 'Certificado presentado', text: 'Para /simpleenroll y /serverkeygen sobre mTLS, un certificado firmado por la CA de EST debe ser uno que esta aún conserve: los certificados revocados, sustituidos o eliminados se rechazan (RFC 7030 §3.3.2). Un certificado que emitió otra CA de este servidor se rechaza si él o una CA superior está revocada, o una vez expirado (v2.252); uno de una autoridad que este servidor no conserva se deja a la capa TLS' },
          { label: 'Nombres que puede solicitar un certificado', text: 'De forma predeterminada, un certificado de cliente solo obtiene los nombres que ya lleva, y ningún uso de clave que no tenga. Elija «Cualquier nombre» para los dispositivos que hacen su primera inscripción con un certificado de fabricante (IDevID): cualquier certificado de dispositivo puede entonces obtener un certificado para cualquier nombre. Una primera inscripción que lleva la contraseña EST puede solicitar cualquier nombre; una reinscripción conserva siempre los nombres de su certificado' },
          { label: 'Vinculación tls-unique', text: 'Un CSR con challengePassword debe llevar el valor tls-unique de su conexión TLS 1.2 con UCM (RFC 7030 §3.5); se rechaza con 400 cuando el valor difiere o no puede verificarse (TLS 1.3, un proxy delante). /csrattrs no lo pide. ignore_challenge_password, activado mediante PATCH /api/v2/est/config, omite la comprobación para un cliente que pone una contraseña ahí (v2.252)' },
          { label: 'Claves comprometidas', text: 'Un CSR cuya clave fue revocada como comprometida (keyCompromise) se rechaza con 400 (v2.252)' },
        ]
      },
      {
        title: 'Endpoints',
        items: [
          { label: '/cacerts', text: 'Obtener la cadena de certificados de la CA (no requiere autenticación)' },
          { label: '/simpleenroll', text: 'Enviar un CSR y recibir un certificado firmado' },
          { label: '/simplereenroll', text: 'Renovar un certificado existente (requiere mTLS; sin certificado de cliente: 403). Un CSR sin SubjectAltName renueva los nombres propios del certificado, o ninguno si no tenía, en lugar de un nombre construido a partir del CN (RFC 7030 §4.2.2, v2.252)' },
          { label: '/csrattrs', text: 'Obtener los atributos de CSR recomendados por el servidor: keyUsage, subjectAltName y extKeyUsage como OID sueltos (RFC 9908 §5.2, v2.252). csrattrs_legacy_encoding, activado mediante PATCH /api/v2/est/config, sirve la forma anterior (los OID dentro de un extensionRequest) para un cliente que la necesite' },
          { label: 'Errores', text: 'Los rechazos de inscripción, incluida la limitación de tasa, llegan como un mensaje de texto plano (text/plain, RFC 8951 §5) que indica el motivo, como un cuerpo que no es base64 o no es un CSR PKCS#10, o las restricciones de nombre de la CA (v2.252)' },
          { label: '/serverkeygen', text: 'El servidor genera un par de claves y devuelve el certificado + clave. La clave toma la fortaleza de la CA emisora, en la familia de la clave de la solicitud si es RSA o EC (su tamaño o curva se ignora), si no la de la CA, llevada al tipo más cercano que permitan las políticas. La clave se entrega como PKCS#8 sin cifrar bajo TLS; una CSR que nombre la clave del certificado mTLS (AsymmetricDecryptKeyIdentifier) la recibe cifrada para ese certificado, mediante transporte de clave para RSA de 2048 bits o más (keyEncipherment) o acuerdo de clave para EC (keyAgreement), con los algoritmos que enumera el SMIMECapabilities de la CSR, en un paquete de claves firmado por un certificado EST key generator que la CA emisora expide para este fin (Ed25519 bajo una CA Ed448, v2.252)' },
        ]
      },
    ],
    tips: [
      'EST es el reemplazo moderno de SCEP: prefiera EST para nuevas implementaciones',
      'Use autenticación mTLS para la máxima seguridad. Basic Auth es una alternativa',
      'El endpoint /simplereenroll requiere que el cliente presente su certificado actual vía mTLS',
      'Copie las URLs de los endpoints desde la pestaña Endpoints EST para configurar sus clientes EST',
    ],
    warnings: [
      'EST requiere HTTPS: el cliente debe confiar en el certificado del servidor UCM o en la CA',
      'La autenticación mTLS requiere una configuración adecuada de terminación TLS (el proxy inverso debe reenviar los certificados del cliente)',
    ],
  },
  helpGuides: {
    title: 'Protocolo EST',
    content: `
## Descripción general

Enrollment over Secure Transport (EST) está definido en **RFC 7030** y proporciona inscripción de certificados, reinscripción y obtención de certificados de CA sobre HTTPS. EST es el reemplazo moderno de SCEP, ofreciendo mayor seguridad a través de la autenticación TLS mutuo (mTLS).

## Configuración

### Pestaña de Configuración

1. **Activar EST**: Activar o desactivar el protocolo EST
2. **CA firmante**: Seleccionar qué Autoridad de Certificación firma los certificados inscritos vía EST
3. **Autenticación**: Configurar credenciales de HTTP Basic Auth (usuario y contraseña)
4. **Validez del certificado**: Período de validez predeterminado para certificados emitidos por EST (en días)

### Guardar configuración

Haga clic en **Guardar** para aplicar los cambios. Los endpoints EST estarán disponibles inmediatamente cuando se active.

## Autenticación

EST soporta dos métodos de autenticación:

### Mutual TLS (mTLS): Recomendado

El cliente presenta un certificado durante el handshake TLS. UCM valida el certificado y autentica al cliente automáticamente.

- **Método más seguro**: identidad criptográfica del cliente
- **Requerido para** \`/simplereenroll\`: el cliente debe presentar su certificado actual
- **Certificado presentado**: para \`/simpleenroll\` y \`/serverkeygen\`, un certificado firmado por la CA de EST debe ser uno que esta aún conserve: los certificados revocados, sustituidos o eliminados se rechazan (RFC 7030 §3.3.2); un certificado de otra autoridad de confianza sigue aceptándose
- **Nombres que puede solicitar un certificado**: de forma predeterminada, un certificado de cliente solo obtiene los nombres que ya lleva, y ningún uso de clave que no tenga. Elija **Cualquier nombre** para los dispositivos que hacen su primera inscripción con un certificado de fabricante (IDevID): cualquier certificado de dispositivo puede entonces obtener un certificado para cualquier nombre. Una primera inscripción que lleva la contraseña EST puede solicitar cualquier nombre; una reinscripción conserva siempre los nombres de su certificado
- **Depende de** la configuración adecuada de terminación TLS (el proxy inverso debe pasar \`SSL_CLIENT_CERT\` a UCM)

### HTTP Basic Auth. Alternativa

Autenticación con usuario y contraseña sobre HTTPS. Se configura en la Configuración de EST.

- **Más fácil de configurar**: no se necesita certificado de cliente
- **Menos seguro**: las credenciales se transmiten por solicitud (protegido por HTTPS)
- **Usar cuando** la infraestructura mTLS no está disponible

## Endpoints EST

Todos los endpoints están bajo \`/.well-known/est/\`:

### GET /cacerts
Obtener la cadena de certificados de la CA. **No requiere autenticación.**

Use esto para establecer confianza: los clientes obtienen el certificado de CA antes de la inscripción.

\`\`\`bash
curl -k https://your-server:8443/.well-known/est/cacerts | \\
  base64 -d | openssl pkcs7 -inform DER -print_certs
\`\`\`

### POST /simpleenroll
Enviar un CSR PKCS#10 y recibir un certificado firmado.

Requiere autenticación (mTLS o Basic Auth).

\`\`\`bash
# Usando curl con Basic Auth
curl -k --user est-user:est-password \\
  -H "Content-Type: application/pkcs10" \\
  --data-binary @csr.pem \\
  https://your-server:8443/.well-known/est/simpleenroll
\`\`\`

### POST /simplereenroll
Renovar un certificado existente. **Requiere mTLS**: el cliente debe presentar el certificado que se está renovando.

\`\`\`bash
curl -k --cert client.pem --key client.key \\
  -H "Content-Type: application/pkcs10" \\
  --data-binary @csr.pem \\
  https://your-server:8443/.well-known/est/simplereenroll
\`\`\`

### GET /csrattrs
Obtener los atributos de CSR (OID) recomendados por el servidor.

### POST /serverkeygen
El servidor genera un par de claves y devuelve el certificado junto con la clave privada. Útil cuando el cliente no puede generar claves localmente.

La clave generada toma la fortaleza de la CA emisora: la familia de la clave de la solicitud cuando es RSA o EC (su tamaño o curva se ignora), si no la de la CA, llevada al tipo más cercano que permitan las políticas.

La clave privada se entrega como PKCS#8 sin cifrar (\`application/pkcs8\`), protegida por TLS. Para recibirla cifrada, autentíquese con mTLS e incluya en la CSR el identificador de clave del certificado de cliente (AsymmetricDecryptKeyIdentifier): la clave llega entonces en un paquete de claves RFC 5958 envuelto para ese certificado, mediante transporte de clave para un certificado RSA de 2048 bits o más que declare keyEncipherment, o mediante acuerdo de clave (ECDH) para un certificado EC que declare keyAgreement, con los algoritmos de transporte o acuerdo de clave y de contenido tomados del SMIMECapabilities de la CSR en el orden del cliente. El paquete está firmado por un certificado "EST key generator" que la CA emisora expide en el primer uso y renueva por sí misma; encadena con la CA que sirve \`/cacerts\` y tiene la familia de claves de la CA, Ed25519 bajo una CA Ed448 (v2.252).

## Pestaña Endpoints EST

La pestaña Endpoints EST muestra:
- **URLs de endpoints**: URLs listas para copiar y pegar para cada operación EST
- **Estadísticas de inscripción**: inscripciones totales, correctas y fallidas

## Ejemplos de integración

### Usando est client (libest)
Use \`estclient\` con credenciales HTTP Basic (\`-u\` y \`-h\`) o un certificado de cliente. Sus opciones TLS-SRP no se aplican: UCM no ofrece TLS-SRP.

### Usando OpenSSL
\`\`\`bash
# Obtener certificados de CA
curl -k https://your-server:8443/.well-known/est/cacerts | \\
  base64 -d > cacerts.p7

# Generar CSR
openssl req -new -newkey rsa:2048 -nodes \\
  -keyout client.key -out client.csr \\
  -subj "/CN=my-device/O=MyOrg"

# Inscribir (Basic Auth)
curl -k --user est-user:est-password \\
  -H "Content-Type: application/pkcs10" \\
  --data-binary @<(openssl req -in client.csr -outform DER | base64) \\
  https://your-server:8443/.well-known/est/simpleenroll | \\
  base64 -d | openssl pkcs7 -inform DER -print_certs -out client.pem
\`\`\`

La respuesta es un PKCS#7 en base64 (solo certificados), no un certificado suelto: léala con \`openssl pkcs7\`, no con \`openssl x509\`.

### Windows
Windows no tiene un cliente EST integrado: \`certutil -enrollmentServerURL\` registra un servicio web de inscripción de certificados (WSTEP), no un servidor EST. Para equipos Windows, use la inscripción automática de Windows (XCEP/WSTEP).

## EST vs SCEP

| Característica | EST | SCEP |
|----------------|-----|------|
| Transporte | HTTPS (TLS) | HTTP o HTTPS |
| Autenticación | mTLS + Basic Auth | Contraseña de desafío |
| Estándar | RFC 7030 (2013) | RFC 8894 (2020, pero heredado) |
| Generación de claves | Opción en servidor | Solo en cliente |
| Renovación | Reinscripción mTLS | Reinscripción |
| Seguridad | Fuerte (basada en TLS) | Más débil (secreto compartido) |
| Recomendación | ✅ Preferido para nuevos | Solo dispositivos heredados |

> 💡 Use EST para nuevas implementaciones. Use SCEP solo para dispositivos de red heredados que no soporten EST.
`
  }
}
