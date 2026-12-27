export default {
  helpContent: {
    title: 'Políticas de certificados',
    subtitle: 'Reglas de emisión y cumplimiento normativo',
    overview: 'Defina y gestione políticas de certificados que controlan las reglas de emisión, requisitos de clave, límites de validez y flujos de aprobación. Las políticas se evalúan en orden de prioridad cuando se solicitan certificados.',
    sections: [
      {
        title: 'Operaciones',
        items: [
          { label: 'Emisión', text: 'El formulario de emisión, la firma de CSR y la firma masiva, y las renovaciones que realiza un operador' },
          { label: 'Renovación', text: 'Renovaciones por un operador, una o masivas, y por el planificador, que encola su renovación en lugar de realizarla' },
          { label: 'Revocación', text: 'Revocaciones de certificados y de CA intermedias por un operador (una CA también bajo las políticas limitadas a ella); un cliente ACME no puede esperar una decisión, por lo que su revocación se rechaza' },
          { label: 'Varias a la vez', text: 'Una política puede regir varias operaciones; una sin ninguna (un antiguo tipo de renovación o revocación, nunca aplicado) no rige nada hasta que elijas' },
        ]
      },
      {
        title: 'Reglas',
        items: [
          { label: 'Validez máxima', text: 'Duración máxima del certificado en días' },
          { label: 'Tipos de clave permitidos', text: 'Restringir qué algoritmos y tamaños de clave se pueden utilizar, incluidos ML-DSA-44, ML-DSA-65 y ML-DSA-87; el modo FIPS elimina ML-DSA' },
          { label: 'Esquemas de firma permitidos', text: 'PKCS#1 v1.5, RSA-PSS, ECDSA, EdDSA, ML-DSA o SLH-DSA, comparados con la clave de la CA firmante. Los hashes de firma permitidos no restringen a una CA ML-DSA, que firma sin un hash aparte' },
          { label: 'Restricciones de SAN', text: 'Limitar el número de nombres DNS (los demás tipos de SAN no se cuentan); un patrón DNS por política (*.company.com, o company.com para incluir también el dominio) limita la política a los nombres que coinciden' },
          { label: 'Hashes de firma permitidos', text: 'SHA-256, SHA-384 o SHA-512; si no se selecciona ninguno, se permite cualquiera. Cuando nadie ha elegido el hash, se aplica el predeterminado si está permitido y, si no, el más débil de los permitidos. El formulario de emisión ofrece solo los tipos de clave permitidos, y Crear CA solo los tipos de clave y hashes permitidos' },
        ]
      },
      {
        title: 'Flujos de aprobación',
        items: [
          { label: 'Grupos de aprobación', text: 'Asignar un grupo de usuarios responsable de aprobar solicitudes' },
          { label: 'Aprobadores mínimos', text: 'Número de aprobaciones requeridas antes de la emisión' },
          { label: 'Notificaciones', text: 'Correo cuando la política rechaza una operación o la retiene para aprobación; a las direcciones indicadas o, si no hay, a sus aprobadores. Un rechazo repetido se notifica una vez por hora' },
        ]
      },
    ],
    tips: [
      'Cada nombre corresponde a la primera política que lo cubre (número de prioridad más bajo primero), y rige la aprobación más estricta. Las reglas de todas las políticas en alcance se aplican juntas, y gana la más estricta.',
      'Aplique políticas a CA específicas para un control granular.',
      'Active las notificaciones para detectar infracciones de políticas a tiempo.',
    ],
  },
  helpGuides: {
    title: 'Políticas de certificados',
    content: `
## Descripción general

Las políticas de certificados definen las reglas y restricciones aplicadas cuando se emiten, renuevan o revocan certificados. Las políticas se evalúan en **orden de prioridad** (número menor = mayor precedencia) y pueden aplicarse a CA específicas.

## Operaciones

Una política rige una o varias operaciones: su requisito de aprobación y sus reglas se aplican a ellas.

### Emisión
El formulario de emisión, la firma de CSR y la firma masiva, y las renovaciones que realiza un operador. Es la opción más común. Controla tipos de clave, períodos de validez, restricciones de SAN y si se requiere aprobación.

### Renovación
Renovaciones por un operador, una o masivas, y por el planificador. Con una política de renovación que requiere aprobación, el planificador encola la renovación en lugar de realizarla, y la aprobación vuelve a firmar la clave que conserva el servidor.

### Revocación
Revocaciones de certificados (uno, masivas, desde los certificados de usuario) y de CA intermedias. Se limita por la CA emisora, la plantilla y el patrón DNS; la revocación de una CA la retienen también las políticas limitadas a esa CA, ya que todos los certificados que emitió caen con ella. Las demás reglas no se aplican. Un cliente ACME no puede esperar una decisión: su revocación se rechaza y se deja a los operadores. Eliminar un registro mTLS se rechaza hasta que se revoque su certificado, sea quien sea su titular; los administradores lo omiten.

Una política creada antes de que existieran las operaciones conserva lo que hacía: una política de emisión sigue siéndolo, y un tipo de renovación o revocación, nunca aplicado, no rige nada hasta que elijas sus operaciones.

## Configuración de reglas

### Validez máxima
Duración máxima del certificado en días. Valores comunes:
- **90 días**: Automatización de corta duración (estilo ACME)
- **397 días**: Línea base del CA/Browser Forum para TLS público
- **730 días**: PKI interna/privada
- **365 días**: Firma de código

### Tipos de clave permitidos
Restringir qué algoritmos y tamaños de clave se pueden utilizar:
- **RSA-2048**: Mínimo para confianza pública
- **RSA-3072**: El tamaño de clave predeterminado para las CAs nuevas
- **RSA-4096**: Mayor seguridad, certificados más grandes
- **EC-P256**: Moderno, rápido, recomendado
- **EC-P384**: Curva elíptica de mayor seguridad
- **EC-P521**: Máxima seguridad (raramente necesario)
- **ML-DSA-44 / ML-DSA-65 / ML-DSA-87**: Poscuántico (FIPS 204), niveles NIST 2, 3 y 5; eliminados en modo FIPS

**Esquemas de firma permitidos** restringe cómo firma la CA firmante (PKCS#1 v1.5, RSA-PSS, ECDSA, EdDSA, ML-DSA, SLH-DSA). Los hashes de firma permitidos no restringen a una CA ML-DSA, que firma sin un hash aparte.

**Hashes de firma permitidos** restringe el hash de firma del mismo modo (SHA-256, SHA-384, SHA-512); si no se selecciona ninguno, se permite cualquiera. Cuando nadie ha elegido el hash, se aplica el predeterminado si está permitido y, si no, el más débil de los permitidos. El formulario de emisión ofrece solo los tipos de clave permitidos, y Crear CA solo los tipos de clave y hashes permitidos.

### Restricciones de SAN
- **Máximo de nombres DNS**: Limitar el número de nombres DNS en el SAN; las entradas IP, correo y URI no se cuentan. En ACME, un nombre DNS que solo lleva el CN también cuenta (RFC 8555 §7.4)
- **Patrón DNS**: Limita la política a las solicitudes cuyo CN o SAN DNS coinciden, etiqueta por etiqueta y sin distinguir mayúsculas: \`*.company.com\` cubre los nombres bajo company.com, \`company.com\` cubre también company.com. Los demás nombres no se rechazan: la política no se les aplica

## Flujos de aprobación

Cuando se activa **Requerir aprobación**, la emisión del certificado se pausa hasta que el número requerido de aprobadores del grupo asignado hayan aprobado la solicitud.

### Configuración
- **Grupo de aprobación**: Seleccionar un grupo de usuarios responsable de las aprobaciones
- **Aprobadores mínimos**: Número de aprobaciones requeridas (p. ej. 2 de 3 miembros del grupo)
- **Notificaciones**: correo cuando la política rechaza una operación (una regla incumplida) o la retiene para aprobación. Se envía a las direcciones de notificación de la política o, si no hay, a sus aprobadores (los miembros de su grupo de aprobación, o todo usuario que pueda aprobar). Cada solicitud retenida se notifica una vez, con un enlace a ella; el mismo rechazo repetido, por ejemplo por un cliente ACME que reintenta, una vez por hora. Debe haber SMTP configurado

> 💡 Use flujos de aprobación para certificados de alto valor como firma de código y certificados comodín.

## Sistema de prioridad

Las políticas se evalúan en orden de prioridad. Los números más bajos tienen mayor precedencia:
- **1–10**: Políticas de seguridad críticas (firma de código, comodín)
- **10–20**: Cumplimiento estándar (TLS público, PKI interna)
- **20+**: Valores predeterminados permisivos

Cada nombre de una solicitud corresponde a la primera política, por prioridad (número más bajo primero), que lo cubre, y rige la aprobación más estricta: la que pide más votos, del mismo grupo. Una solicitud nueva cuyas aprobaciones no se combinan se rechaza, y sus nombres deben solicitarse por separado. Las reglas de todas las políticas coincidentes se aplican juntas (la validez máxima más pequeña, la intersección de los tipos de clave permitidos, etc.).

## Alcance

### Todas las CA
La política se aplica a todas las CA del sistema. Úsela para reglas a nivel de organización.

### CA específica
La política se aplica solo a certificados emitidos por la CA seleccionada. Úsela para un control granular.

## Políticas predeterminadas

Una instalación nueva no tiene ninguna política: cree las que necesite su organización. Una instalación actualizada desde una versión anterior puede listar cinco políticas de ejemplo (Firma de código, Certificados comodín, TLS para servidor web, Automatización de corta duración, PKI interna), todas desactivadas.
`
  }
}
