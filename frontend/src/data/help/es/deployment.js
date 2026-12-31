export default {
  helpContent: {
    title: 'Despliegue',
    subtitle: 'Destinos, historial, renovación automática',
    overview: 'Envíe los certificados y las CRL a los servidores que los usan, y renuévelos antes de que caduquen.',
    sections: [
      {
        title: 'Pestañas',
        items: [
          { label: 'Destinos', text: 'Los servidores y equipos a los que UCM puede llegar. Desplegar un certificado abre el asistente' },
          { label: 'Historial', text: 'Las últimas 200 entregas de todos los destinos, las fallidas con su causa y Reintentar' },
          { label: 'Renovación automática', text: 'Cuándo y para qué certificados renueva el servidor por sí mismo, y a quién se avisa' },
        ]
      },
      {
        title: 'Hooks de despliegue (v2.215)',
        content: 'Inscripción › Despliegue (solo administradores): conexiones SSH/SFTP reutilizables, o solicitudes a una API HTTP, para los despliegues de certificados y de CRL. Las rutas y el comando de recarga opcional se configuran en cada despliegue SSH.',
        items: [
          { label: 'Destino', text: 'Host, puerto, usuario SSH. UCM genera una clave ed25519 (instale la clave pública mostrada en el destino) o acepta una clave privada importada, almacenada cifrada' },
          { label: 'Destino de API HTTP (v2.252)', text: "URL, método (POST, PUT, PATCH), cabeceras de la solicitud almacenadas cifradas y que no se vuelven a mostrar, y una plantilla de cuerpo con {{cert_pem}}, {{fullchain_pem}}, {{cn}}, {{serial}}... más los filtros |json, |jsonstr, |b64 y |urlencode. Un cuerpo JSON se valida al guardar. La clave privada ({{key_pem}}) solo sale con la aceptación explícita del destino y una URL https; el certificado TLS siempre se verifica, contra un ancla de confianza pegada si el equipo es autofirmado. Se rechazan las redirecciones y se bloquean las direcciones de metadatos de la nube y de loopback. Solo certificados: las CRL permanecen en destinos SSH" },
          { label: 'Clave de host', text: 'Se fija en la primera conexión exitosa (trust-on-first-use); cualquier cambio posterior hace fallar la conexión. Cambiar el host vuelve a fijarla' },
          { label: 'Comando de recarga', text: 'Un comando opcional, configurado en cada vinculación de certificado o de CRL y ejecutado tras un envío exitoso (p. ej. systemctl reload nginx): exit 0 = éxito, sin plantillas. Un envío dispone de 150 segundos en total: inicie un servicio lento en segundo plano, p. ej. systemctl --no-block restart tomcat' },
          { label: 'Vinculaciones', text: 'Los certificados se asocian desde la vista de detalle del certificado; las CRL, desde CRL y OCSP. Cada vinculación tiene sus propias rutas, opciones de archivo y comando de recarga' },
          { label: 'Entrega', text: 'Los envíos se ejecutan de forma asíncrona mediante una cola duradera con reintentos y backoff; estado por entrega, despliegue manual inmediato y reintento, traza de auditoría completa' },
          { label: 'Privilegio mínimo', text: 'Use una cuenta SSH dedicada en cada destino: acceso de escritura a las rutas de los certificados y permiso para recargar el servicio, nada más' },
          { label: "Asistente", text: "Desplegar un certificado abre aquí el mismo asistente de cuatro pasos; su tercer paso pide el certificado. Lo que cada paso guardó se conserva si se cierra la ventana, y al volver a abrirla continúa donde se quedó mientras permanezca en esta pestaña; una vez que salga de la pestaña (también hacia otra pestaña de esta página), el asistente vuelve a empezar en el paso 1" },
        ]
      },
      {
        title: 'Autorrenovación',
        items: [
          { label: 'Fuentes', text: 'El planificador renueva los certificados cuya clave privada posee el servidor: por defecto los emitidos desde el formulario o desde una solicitud firmada («manual»), y las inscripciones SCEP, ACME y EST con clave generada por el servidor. Los dispositivos que poseen su propia clave se renuevan a través de su protocolo. Los certificados emitidos por una solicitud aprobada («approval») se renuevan una vez marcada esa fuente; el planificador solo pide una nueva aprobación bajo una política que rige las renovaciones' },
          { label: 'En espera de aprobación', text: 'Un certificado cuya renovación está en cola de aprobación se deja a esa decisión, siempre que pueda llegar antes de que expire el certificado' },
          { label: 'Renovado entretanto', text: 'Un certificado que un operador renovó durante el lote no se renueva una segunda vez; uno eliminado durante el lote se omite' },
          { label: 'Fallo', text: 'Un correo electrónico por fallo, a las direcciones indicadas aquí o, si no, a los destinatarios de las alertas de caducidad. El certificado permanece en Por tramitar hasta que se renueve, sustituya, archive o revoque' },
          { label: 'Versión anterior', text: 'El certificado que sustituye una renovación queda revocado una hora después de que todos los despliegues hayan enviado el nuevo y su comando de recarga haya tenido éxito. Un destino HTTP, o un despliegue sin comando de recarga, no demuestra nada: la versión anterior sigue siendo válida hasta que finalice. Un despliegue en pausa retiene la revocación hasta que se active y se entregue, o se quite' },
          { label: 'Certificados de corta duración', text: 'La renovación nunca empieza antes del último tercio de la vigencia de un certificado: uno de 27 días se renueva cuando le quedan 9, no desde su emisión' },
          { label: 'Ejecutar ahora', text: 'Ejecuta una pasada de renovación de inmediato e informa de los certificados por expirar que dejó sin tocar, contados por motivo: aún no en el último tercio de su vigencia, clave privada no en poder del servidor, fuente no seleccionada' },
          { label: 'Resumen de firma (v2.251)', text: 'Una renovación conserva el resumen del certificado original mientras sea al menos el que corresponde a la clave de la CA y las políticas lo permitan; si no, sigue la regla de emisión: bajo una CA P-384 o P-521, un original SHA-256 se renueva con SHA-384 o SHA-512' },
        ]
      },
    ],
    tips: [],
    warnings: [],
  },
  helpGuides: {
    title: 'Despliegue',
    content: `
## Descripción general

Envíe los certificados y las CRL a los servidores que los usan, y renuévelos antes de que caduquen.

## Destinos

- **SSH/SFTP**: UCM escribe el certificado, su cadena y su clave en las rutas de cada despliegue y ejecuta su comando de recarga
- **API HTTP**: UCM envía una solicitud cuyo cuerpo escribe usted; la clave privada solo sale si el destino lo permite, por https
- **Probar conexión** comprueba un destino sin enviar nada. Las demás acciones (editar, clave pública, eliminar) están en el menú al final de su fila
- **Desplegar un certificado** abre el asistente: certificado, destino, rutas, primera entrega

## Historial

Cada entrega con su destino, su fecha y su resultado. Una entrega fallida indica su causa; **Reintentar** la envía de nuevo. Las pendientes se reintentan solas, cada vez más tarde.

## Autorrenovación
Los ajustes de autorrenovación gobiernan el planificador de renovaciones.
- **Fuentes**: el planificador renueva los certificados cuya clave privada posee el servidor: por defecto los emitidos desde el formulario o desde una solicitud firmada («manual»), y las inscripciones SCEP, ACME y EST con clave generada por el servidor. Los dispositivos que poseen su propia clave se renuevan a través de su protocolo. Los certificados emitidos por una solicitud aprobada («approval») se renuevan una vez marcada esa fuente; el planificador solo pide una nueva aprobación bajo una política que rige las renovaciones
- **En espera de aprobación**: un certificado cuya renovación está en cola de aprobación se deja a esa decisión, siempre que pueda llegar antes de que expire el certificado
- **Renovado entretanto**: un certificado que un operador renovó durante el lote no se renueva una segunda vez; uno eliminado durante el lote se omite
- **Fallo**: un correo electrónico por fallo, a las direcciones indicadas aquí o, si no, a los destinatarios de las alertas de caducidad. El certificado permanece en **Por tramitar** hasta que se renueve, sustituya, archive o revoque
- **Versión anterior**: qué ocurre con el certificado que sustituye una renovación. Por defecto queda revocado una hora después de que todos los despliegues hayan enviado el nuevo y su comando de recarga haya tenido éxito. Un destino HTTP, o un despliegue sin comando de recarga, no demuestra nada: la versión anterior sigue siendo válida hasta que finalice. Un despliegue en pausa retiene la revocación hasta que se active y se entregue, o se quite
- **Ejecutar ahora**: ejecuta una pasada de renovación de inmediato e informa de los certificados por expirar que dejó sin tocar, contados por motivo: aún no en el último tercio de su vigencia, clave privada no en poder del servidor, fuente no seleccionada
`
  }
}
