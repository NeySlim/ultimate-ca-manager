export default {
  helpContent: {
    title: 'SCEP',
    subtitle: 'Simple Certificate Enrollment Protocol',
    overview: 'SCEP permite que los dispositivos de red (routers, switches, firewalls) y las soluciones MDM soliciten y obtengan certificados automáticamente. Los dispositivos se autentican mediante una contraseña de desafío.',
    sections: [
      {
        title: 'Pestañas',
        items: [
          { label: 'Perfiles', text: 'La página se abre en los perfiles, bajo una línea que dice si SCEP responde, la CA y la dirección del perfil predeterminado y la última operación. Un nombre abre su detalle con Habilitar o Deshabilitar, Regenerar la contraseña… (el nuevo valor se muestra una sola vez, hay que copiarlo antes de cerrar), Editar y Eliminar. Mientras no hay nada configurado, la página propone el asistente SCEP en lugar de una lista vacía' },
          { label: 'Perfil predeterminado', text: 'La dirección sin nombre de perfil, /scep/pkiclient.exe, atendida por la CA elegida en la configuración. Su detalle contiene la contraseña de desafío de esa CA: Mostrar, Copiar, Regenerar, y el ejemplo de Cisco IOS' },
          { label: 'Solicitudes', text: 'Solicitudes de inscripción SCEP pendientes, aprobadas y rechazadas, filtradas por los chips de estado, buscadas y paginadas por el servidor; una solicitud abre su detalle con Aprobar y Rechazar' },
          { label: 'Registros de aplicación de Intune', text: 'Registros de aplicación en Entra (ID de inquilino, ID de cliente, secreto de cliente) compartidos por los perfiles que validan desafíos de Intune; un secreto vacío al editar conserva el actual, Probar conexión solicita un token y descubre el servicio sin consumir ningún desafío, y una app aún usada por un perfil no puede eliminarse' },
          { label: 'Configuración', text: 'Ajustes del servidor SCEP en un formulario con su barra de guardado: selección de CA, aprobación automática, validez del desafío (un valor fuera del rango del servidor se rechaza antes de guardar)' },
        ]
      },
      {
        title: 'Configuración',
        items: [
          { label: 'CA firmante', text: 'Seleccionar qué CA firma los certificados inscritos por SCEP. Los dispositivos cifran su solicitud para esta CA, por lo que debe tener una clave RSA en software: las CA EC, con HSM, sin clave, sin conexión y revocadas no aparecen en la lista (v2.248)' },
          { label: 'Auto-aprobar solicitudes', text: 'Aprobar automáticamente solicitudes con contraseñas de desafío válidas, o renovaciones firmadas por un certificado que emitió el mismo endpoint. La aprobación automática requiere una contraseña de desafío, o la validación de Intune en un perfil: sin ella se rechaza toda inscripción nueva, por lo que no se guarda; un perfil o un ajuste guardado así antes muestra Inscripción rechazada' },
          { label: 'Servir también en HTTP sin cifrar', text: 'Desactivado por defecto. Responde también a SCEP en el puerto del protocolo HTTP (8080 por defecto), en http://su-servidor:8080/scep/pkiclient.exe y las URL de perfil, para clientes como sscep que no pueden usar HTTPS. RFC 8894 §7.10: los mensajes SCEP ya están protegidos, el sobre CMS mantiene privada la contraseña de desafío' },
          { label: 'Contraseña de desafío', text: 'Secreto compartido que los dispositivos usan para autenticar la inscripción. Una renovación (RenewalReq) firmada por un certificado que emitió el mismo endpoint (perfil o global) se autentica con ese certificado, por lo que su desafío no se comprueba y rotar el secreto no impide renovar a los dispositivos inscritos (RFC 8894 §2.4). Cualquier otro certificado sigue necesitando el desafío del endpoint' },
          { label: 'Claves del dispositivo (v2.248)', text: 'Un dispositivo firma su solicitud con una clave RSA, ECDSA, Ed25519 o ML-DSA; una firma ML-DSA sigue la RFC 9882 (resumen SHA-512). Ed448 se rechaza, y ML-DSA también en modo FIPS cuando el módulo FIPS no lo aprueba' },
          { label: 'Nombres de la solicitud', text: 'Una solicitud cuyo sujeto o nombres DNS incumplen la RFC 5280 (un CN de más de 64 caracteres, un nombre DNS con espacio, apóstrofo o guion bajo, como el nombre de un dispositivo iOS) se rechaza indicando el motivo, una vez comprobado su desafío y antes de ponerla en cola, y se informa del rechazo a Intune; una renovación conserva los nombres que lleva su certificado. Construya un SAN DNS de Intune a partir de un valor seguro para DNS' },
        ]
      },
      {
        title: 'Perfiles',
        items: [
          { label: 'Segmento de URL', text: 'Cada perfil se sirve en /scep/<segment>/pkiclient.exe, apunte cada flota de dispositivos o perfil MDM a su propia URL' },
          { label: 'Plantilla de certificado', text: 'Cuando se vincula una plantilla, sus usos de clave (KU/EKU) y su validez gobiernan cada certificado emitido por el perfil' },
          { label: 'Resumen de firma (v2.251)', text: 'Los certificados emitidos mediante un perfil se firman con el resumen de su plantilla, elevado al que corresponde a la clave de la CA, como preferencia que las políticas pueden anular. Sin plantilla, se aplica el resumen de la clave de la CA' },
          { label: 'Desafío por perfil', text: 'Cada perfil tiene su propia contraseña de desafío, almacenada cifrada, con la misma ventana de expiración que el desafío global' },
          { label: 'Endpoint por defecto', text: 'El endpoint /scep/pkiclient.exe sin segmento sigue sirviendo la configuración global' },
          { label: 'Validación de Microsoft Intune', text: 'Un perfil puede validarse contra el desafío SCEP propio de Intune por dispositivo en lugar de una contraseña estática: elija un registro de aplicación en la pestaña Registros de aplicación de Intune (permisos SCEP challenge validation + Application.Read.All), la aprobación automática sigue siendo obligatoria; al actualizar, cada perfil existente obtiene una app con su nombre, deduplicada por inquilino y cliente' },
          { label: 'Aprobación manual', text: 'Una solicitud que llegó a través de un perfil se aprueba con la plantilla de ese perfil (validez, usos de clave), exactamente como la emitiría la aprobación automática. Antes de aprobar, el detalle muestra todo lo que se emitirá; UCM no firma otra cosa' },
          { label: 'Propósitos que ningún inscrito puede tener', text: 'Una plantilla vinculada a un perfil no puede llevar firma OCSP, sellado de tiempo, cualquier uso ni Smartcard Logon, y una renovación SCEP nunca los traslada; Smartcard Logon se permite cuando el perfil valida contra Intune, que avala la identidad' },
          { label: 'Certificado RA', text: 'Desactivado por defecto. Activado, el perfil tiene su propio certificado de autoridad de registro, emitido por su CA al guardar el perfil: RSA-3072, digitalSignature y keyEncipherment, el EKU Certificate Request Agent, 365 días, sustituido con una clave nueva 30 días antes de su fin. GetCACert lo sirve con la cadena de CA hasta la raíz, los clientes cifran sus solicitudes para él y firma las respuestas. Windows lo necesita cuando el perfil de Intune indica la CA raíz; los dispositivos Apple aún no se han probado con él. Renovar certificado RA lo sustituye en el acto, y el anterior sigue descifrando hasta que caduca; una segunda renovación revoca el de antes. Su clave privada nunca se exporta ni se usa para otra función. En alta disponibilidad, se activa cuando todos los nodos ejecutan 3.7' },
          { label: 'Asistente SCEP', text: 'El asistente SCEP (en la cabecera de los perfiles) conecta Microsoft Intune, otro MDM o un dispositivo de red por pasos: el registro de aplicación de Entra para Intune (creado y luego probado), el perfil (su CA, su plantilla y su contraseña de desafío, generada o escrita) y luego los valores a trasladar: la URL de cada plataforma (Windows sin /pkiclient.exe), el Root Certificate con su huella SHA-1, los usos de clave y la validez de la plantilla, los certificados de confianza para descargar en .cer y el fragmento Cisco IOS para un dispositivo. El botón de cada paso dice lo que guarda: cerrar conserva lo guardado y la siguiente apertura lo retoma mientras la página siga abierta. Valores a trasladar, en el detalle de un perfil, los vuelve a mostrar' },
        ]
      },
    ],
    tips: [
      'Use contraseñas de desafío únicas por CA para una mejor auditoría de seguridad',
      'La aprobación automática es conveniente, pero revise las solicitudes manualmente en entornos de alta seguridad',
      'URL SCEP: https://su-servidor:8443/scep/pkiclient.exe para la CA configurada, https://su-servidor:8443/scep/<profile>/pkiclient.exe para un perfil',
      'Los perfiles de Intune necesitan la aprobación automática activada: la inscripción en Intune es un ciclo síncrono de validación y emisión, sin cola de aprobación en su lado',
    ],
    warnings: [
      'La contraseña de desafío va en la CSR, que viaja dentro del sobre CMS cifrado para la CA (RFC 8894 §2.4), por lo que HTTP plano no la expone; un cliente que la envía como atributo firmado fuera del sobre sí la expone, por HTTP y a todo lo que registre la solicitud',
    ],
  },
  helpGuides: {
    title: 'Servidor SCEP',
    content: `
## Descripción general

El Simple Certificate Enrollment Protocol (SCEP) permite que los dispositivos de red: routers, switches, firewalls, endpoints gestionados por MDM, soliciten y obtengan certificados automáticamente.

## Pestañas

### Solicitudes
Ver todas las solicitudes de inscripción SCEP:
- **Pendientes**: a la espera de aprobación manual (si la aprobación automática está desactivada)
- **Aprobadas**: emitidas correctamente
- **Rechazadas**: denegadas por un administrador

El detalle de una solicitud enumera todos los nombres que pide y, mientras una política la retiene, esa política y los nombres que cubre.

### Configuración
Configurar el servidor SCEP:
- **Activar/Desactivar**: habilitar o deshabilitar el servicio SCEP
- **CA firmante**: seleccionar qué CA firma los certificados inscritos por SCEP. Los dispositivos cifran su solicitud para esta CA, por lo que debe tener una clave RSA en software: las CA EC, con HSM, sin clave, sin conexión y revocadas no aparecen en la lista (v2.248)
- **Auto-aprobar solicitudes**: aprobar automáticamente solicitudes con contraseñas de desafío válidas, o renovaciones firmadas por un certificado que emitió el mismo endpoint. La aprobación automática requiere una contraseña de desafío, o la validación de Intune en un perfil: sin ella se rechaza toda inscripción nueva, por lo que no se guarda; un perfil o un ajuste guardado así antes muestra Inscripción rechazada
- **Servir también en HTTP sin cifrar**: desactivado por defecto. Responde también a SCEP en el puerto del protocolo HTTP (8080 por defecto) para clientes que no pueden usar HTTPS, como sscep. RFC 8894 §7.10: los mensajes SCEP ya están protegidos, por lo que TLS no es obligatorio; el sobre CMS mantiene privada la contraseña de desafío

### Perfiles
Endpoints de inscripción con nombre, cada uno servido en su propia URL:

\`\`\`
https://your-server:8443/scep/<profile>/pkiclient.exe
\`\`\`

Cada perfil está vinculado a:
- **Su propia CA**: distintas flotas de dispositivos pueden inscribirse en CA diferentes
- **Una plantilla de certificado opcional**: cuando se vincula, los usos de clave (KU/EKU) y la validez de la plantilla gobiernan cada certificado emitido por el perfil
- **Propósitos que ningún inscrito puede tener**: una plantilla vinculada a un perfil no puede llevar firma OCSP, sellado de tiempo, cualquier uso ni Smartcard Logon, y una renovación SCEP nunca los traslada; Smartcard Logon se permite cuando el perfil valida contra Intune, que avala la identidad
- **Una contraseña de desafío por perfil**: almacenada cifrada, con la misma ventana de expiración que el desafío global (o la validación de Microsoft Intune, ver más abajo)
- **Una política de aprobación**: aprobación automática o revisión manual por perfil

Apunte cada flota de dispositivos, perfil MDM o inquilino a su propia URL de perfil. El endpoint \`/scep/pkiclient.exe\` sin segmento sigue sirviendo la configuración global sin cambios.

### Certificado RA
Desactivado por defecto. Activado, el perfil recibe su propio certificado de autoridad de registro (RA), emitido por su CA al guardar el perfil: una clave RSA-3072, digitalSignature y keyEncipherment, el EKU Certificate Request Agent (1.3.6.1.4.1.311.20.2.1), 365 días. GetCACert devuelve entonces el certificado RA con la cadena de CA hasta la raíz, los clientes cifran sus solicitudes para el RA y el RA firma las respuestas.

- **Cuándo activarlo**: Windows, cuando el perfil SCEP de Intune indica la CA raíz como Root Certificate. Los dispositivos Apple aún no se han probado con él: manténgalos en un perfil sin RA
- **Renovación**: se sustituye con una clave nueva 30 días antes de su fin, cuando cambia el certificado de la CA o cuando se revoca; **Renovar certificado RA** en el detalle del perfil lo sustituye en el acto. El RA anterior sigue descifrando hasta que caduca, así que una solicitud pendiente o un cliente que leyó GetCACert justo antes se inscribe igualmente. Una segunda renovación antes de que caduque el RA anterior lo revoca en el acto (superseded): solo descifran el RA actual y el anterior. Renovar deja que el RA anterior siga descifrando: si sospecha de su clave, revoque también el certificado RA anterior (keyCompromise), que ya no descifra nada
- **Su clave se queda en UCM**: la exportación con la clave, la recuperación de claves, el despliegue de la clave, HTTPS, el vhost público de ACME, el certificado SP de SAML, el inicio de sesión mTLS y un pedido del cliente ACME que reutiliza la clave la rechazan; no se ofrece como respondedor OCSP ni como firmante TSA, y se renueva desde el perfil, nunca en el sitio. El certificado solo puede exportarse
- **Alta disponibilidad**: se activa cuando todos los nodos ejecutan 3.7
- **Modo CA/Browser Forum**: el certificado RA no es un perfil de certificado de los Baseline Requirements (BR 7.1.2), por lo que no se activa en un perfil cuya CA está en el modo, y la comprobación previa nombra un perfil que ya lo tiene; SCEP sin RA sigue sirviendo

### Contraseñas de desafío
La contraseña de desafío de un perfil está en su detalle; la del perfil predeterminado, propia de cada CA, está en el detalle de **Perfil predeterminado** y bajo su CA en la **Configuración**. Los dispositivos deben incluir una contraseña de desafío válida en su solicitud de inscripción para autenticarse.

- **Ver la contraseña**: mostrar el desafío actual del perfil predeterminado
- **Regenerar**: crear una nueva contraseña de desafío (invalida la anterior para las nuevas inscripciones)

Una renovación (RenewalReq) firmada por un certificado que emitió el mismo endpoint (perfil o global) se autentica con ese certificado: su contraseña de desafío no se comprueba, por lo que un secreto regenerado no impide renovar a los dispositivos inscritos (RFC 8894 §2.4). Un certificado emitido en otro lugar, por otro perfil, ACME, EST o la interfaz, sigue necesitando el desafío del endpoint. Un dispositivo EC envía igualmente una contraseña, que sirve de clave para cifrar su respuesta.

## Flujo de inscripción SCEP

1. El dispositivo envía una solicitud **GetCACert** para obtener el certificado de la CA
2. El dispositivo genera un par de claves y crea una CSR
3. El dispositivo envuelve la CSR con la **contraseña de desafío** y envía un **PKCSReq**
4. UCM valida la contraseña de desafío
5. Si la aprobación automática está activada, UCM firma y devuelve el certificado
6. Si la aprobación automática está desactivada, un administrador revisa y aprueba o rechaza

### Claves del dispositivo
El dispositivo firma su PKCSReq con su propia clave: RSA, ECDSA, Ed25519 o ML-DSA. Una firma ML-DSA se comprueba según la RFC 9882 (resumen SHA-512, el identificador de algoritmo propio de la clave, sin parámetros). Las firmas Ed448 se rechazan, y las ML-DSA también en modo FIPS cuando el módulo FIPS no aprueba ML-DSA. La solicitud sigue cifrándose para la CA firmante RSA.

## URL SCEP

\`\`\`
https://your-server:8443/scep/pkiclient.exe            (CA configurada)
https://your-server:8443/scep/<profile>/pkiclient.exe  (endpoint por perfil)
https://your-server:8443/cgi-bin/pkiclient.exe         (CA configurada, ruta heredada)
http://your-server:8080/scep/pkiclient.exe             (con Servir también en HTTP sin cifrar)
\`\`\`

Los dispositivos necesitan la URL para inscribirse; \`/scep\` solo es la interfaz web, no un endpoint SCEP. Use la URL de un perfil para apuntar a la CA, la plantilla y la contraseña de desafío de ese perfil.

### Cambio de CA (GetNextCACert)
GetNextCACert sirve la sucesora de la CA del endpoint, firmada por la CA actual: otra CA con el mismo padre y el mismo DN de sujeto, no revocada, no sin conexión, con una clave RSA en software y que caduque más tarde. Una CA que solo comparte el nombre visible nunca se sirve; sin sucesora, la respuesta es 404.

## Aprobar o rechazar solicitudes

Para las solicitudes pendientes (aprobación automática desactivada):
1. Revisar los detalles de la solicitud (sujeto, ID de transacción, estado, CSR)
2. Hacer clic en **Aprobar** para firmar y emitir el certificado
3. O hacer clic en **Rechazar** indicando un motivo

Una solicitud que llegó a través de un perfil se emite con la plantilla de ese perfil (validez, usos de clave), exactamente como lo haría la aprobación automática.

> La contraseña de desafío va en la CSR, que viaja dentro del sobre CMS cifrado para la CA (RFC 8894 §2.4), por lo que HTTP plano no la expone. Un cliente que la envía como atributo firmado fuera del sobre sí la expone: mantenga esos clientes en HTTPS.

## Integración de dispositivos

### Cisco IOS
\`\`\`
crypto pki trustpoint UCM
  enrollment url https://your-server:8443/scep/pkiclient.exe
  password <challenge-password>
\`\`\`

### JAMF
Configurar el perfil SCEP con:
- URL del servidor: \`https://your-server:8443/scep/pkiclient.exe\`, o la \`/scep/<profile>/pkiclient.exe\` de un perfil
- Desafío: la contraseña de UCM

### Microsoft Intune
Intune no admite una contraseña de desafío estática: emite su propio desafío cifrado por dispositivo, que solo la API de Intune puede validar. En un **perfil** SCEP (no en el endpoint global), active **Validación de desafío SCEP de Microsoft Intune** y proporcione el ID de inquilino, el ID de cliente y el secreto de cliente de un registro de aplicación de Entra:

1. En Microsoft Entra ID, registre una aplicación y concédale los permisos de aplicación **Intune API → SCEP challenge validation** (\`scep_challenge_provider\`) y **Microsoft Graph → Application.Read.All**, ambos con consentimiento de administrador
2. En **Registros de aplicación de Intune**, añada el registro una sola vez (nombre, ID de inquilino, ID de cliente, secreto de cliente) y pulse **Probar conexión** para confirmar que UCM alcanza Intune; luego elíjalo en el selector **Registro de aplicación** del perfil. Los perfiles del mismo inquilino lo comparten, por lo que el secreto se rota en un solo lugar
3. En Intune, apunte la URL del servidor del perfil SCEP del dispositivo al endpoint \`/scep/<segment>/pkiclient.exe\` de este perfil

Los perfiles con Intune activado deben tener la **aprobación automática** activada: el flujo de inscripción de Intune es un ciclo síncrono de validación y emisión, sin cola en el lado de Intune para que una persona revise.

### Asistente SCEP
El **asistente SCEP**, en la cabecera de los perfiles, hace esto en una sola ventana: el cliente (Intune para Windows o iOS/iPadOS, otro MDM, un dispositivo de red), el registro de aplicación de Entra para Intune, creado y luego probado por su identificador, el perfil con su CA, su plantilla y su contraseña de desafío, y luego una ficha de los valores a trasladar. Intune recibe la URL del servidor SCEP de cada plataforma (Windows sin \`/pkiclient.exe\`, que su cliente añade), el Root Certificate y su huella SHA-1, los usos de clave y la validez de la plantilla y los certificados de confianza que desplegar primero, cada uno descargable como \`.cer\` DER; un MDM o un dispositivo recibe la URL, la contraseña de desafío, las huellas de la CA y, para un dispositivo, el fragmento Cisco IOS. La dirección pública de la ficha no se guarda. **Valores a trasladar**, en el detalle de un perfil, abre la ficha de un perfil existente.
`
  }
}
