export default {
  helpContent: {
    title: 'Configuración',
    subtitle: 'Configuración del sistema',
    overview: 'Configure la instancia de UCM: direcciones, seguridad, inicio de sesión, correo y alertas, registros, copia de seguridad, base de datos y actualizaciones.',
    sections: [
      {
        title: 'Disposición de la página',
        content: 'Una sección por pantalla. El menú de la izquierda las lista en cuatro grupos: Instancia, Seguridad, Alertas y registros, Mantenimiento (en un teléfono, la lista Ir a la sección). El despliegue, la renovación automática y todo lo relativo a Windows tienen sus propias páginas en el grupo Inscripción del menú.',
        items: [
          { label: 'Buscar un ajuste', text: 'El campo de arriba encuentra un ajuste por su nombre, su sección o su clave, y lo abre: una parte plegada se abre en el ajuste encontrado. Las flechas eligen, Intro abre, Escape borra' },
          { label: 'Guardar', text: 'Una barra aparece con el primer cambio, en la cabecera de la página, encima del formulario (al pie de la página en un teléfono): nombra lo que cambió, con Deshacer los cambios y Guardar. Guardar, o Intro en un campo, almacena esta sección. Las partes con una ruta propia (syslog, mTLS, alertas de expiración) se guardan o se rechazan por separado; lo rechazado queda en pantalla con su motivo' },
          { label: 'Salir', text: 'Con cambios pendientes o rechazados, abrir otra sección u otra página, volver atrás o cerrar la pestaña pregunta antes: seguir editando, descartar los cambios, o guardar y salir' },
          { label: 'Valor rechazado', text: 'Un valor fuera de límites (un puerto fuera de 1 a 65535, una duración, un servidor obligatorio, una dirección o una URL mal formada) se marca en su campo con lo que se espera, y no se envía nada hasta corregirlo' },
          { label: 'Acciones propias', text: 'Una prueba, una importación, una generación o una lista (proveedores, webhooks, copias de seguridad) actúa de inmediato, sin la barra. Una prueba lee los valores guardados: guarde primero sus cambios' },
          { label: 'Enlaces', text: '/settings?tab=<sección> abre una sección. Las direcciones de las secciones trasladadas llevan a su nueva página' },
        ]
      },
      {
        title: "Métricas Prometheus",
        content: "Endpoint /metrics opcional que expone contadores (certificados, CA, planificador, webhooks, ACME) en formato Prometheus.",
        items: [
          { label: "Activación", text: "Defina un token de métricas en Configuración › General; sin token, el endpoint devuelve 404 (desactivado)" },
          { label: "Autenticación", text: "Recopile con Authorization: Bearer <token>" },
          { label: "Contadores", text: "ucm_certificates, ucm_certificate_authorities, ucm_scheduler_task_*, ucm_webhook_deliveries, ucm_acme_*" },
        ]
      },
      {
        title: "Vhost ACME público",
        content: "Configuración › General: nombre de host y puerto públicos para las URL del directorio ACME detrás de un reverse proxy.",
        items: [
          { label: "Admin", text: "admin.ucm.example.com, GUI y API (mTLS según política)" },
          { label: "ACME", text: "acme.ucm.example.com, /acme/* y /acme/proxy/* (sin mTLS de cliente)" },
          { label: "TLS wildcard", text: "Use aquí un nombre de host concreto (p. ej. acme.ucm.example.com). Un SAN *.ucm.example.com en el certificado cubre TLS de los vhosts de admin y ACME; no introduzca *.ucm.example.com como vhost" },
          { label: "Antes de guardar", text: "Tenga DNS y TLS funcionando para el vhost ACME primero: los clientes que releen el directorio cambian de URL de inmediato y las renovaciones fallan si el vhost es inalcanzable" },
          { label: "ID del certificado TLS", text: "Metadatos del certificado desplegado en el vhost ACME (p. ej. wildcard)" },
        ]
      },
      {
        title: "Historial de entrega de webhooks",
        content: "Cada endpoint de webhook mantiene un registro de entrega con estado, intentos y reintento manual.",
        items: [
          { label: "Estados", text: "pending / delivered / failed, con el último código HTTP y error" },
          { label: "Reintentar", text: "Volver a encolar manualmente un evento fallido o ya entregado" },
          { label: "Asíncrono", text: "Las entregas se ejecutan desde una cola duradera con retroceso exponencial (hasta 5 intentos)" },
        ]
      },
      {
        title: "Vista del planificador",
        content: "Configuración › Planificador enumera las tareas en segundo plano con su estado y última ejecución.",
        items: [
          { label: "Tareas", text: "Comprobaciones de expiración, actualización de CRL, entrega de webhooks, copias programadas, autorrenovación, etc." },
          { label: "Ejecutar ahora", text: "Desencadenar cualquier tarea bajo demanda" },
          { label: "Visibilidad", text: "Estado en palabras (correcta, fallida, omitida), última ejecución, última duración y número de ejecuciones por tarea; en un teléfono cada tarea es una tarjeta con su botón Ejecutar ahora" },
          { label: "Panel de detalle", text: "Una tarea se abre desde su fila en el panel de detalle, que muestra todas las columnas de la lista, también las que una ventana estrecha pliega, y su botón Ejecutar ahora" },
          { label: 'Proceso del planificador (v2.251)', text: 'Las tareas se ejecutan en un proceso propio del planificador, que arranca con el servicio y se reinicia en pocos segundos tras un fallo o una recarga, de modo que una tarea larga no retrasa ni las solicitudes ni los workers. Ocupa unos 150 MB de memoria' },
          { label: 'Estado obsoleto (v2.251)', text: 'Cuando el proceso del planificador lleva un tiempo sin informar, la pestaña avisa de que el estado mostrado puede estar desactualizado' },
          { label: 'Tareas largas (v2.251)', text: 'Ejecutar ahora espera hasta 30 segundos el resultado. Una tarea que sigue en curso se notifica como iniciada y en ejecución, y su resultado aparece en una actualización posterior' },
        ]
      },
      {
        title: "Copias de seguridad programadas",
        content: "Copias de seguridad automáticas y cifradas de la base de datos, con cadencia configurable y retención.",
        items: [
          { label: "Cadencia", text: "Diaria / semanal / mensual, o Desactivada (no recomendado), que detiene las copias programadas" },
          { label: "Retención", text: "Las copias más antiguas que el número de días fijado (30 por defecto) se eliminan" },
          { label: "Límite de tamaño", text: "Un límite en MB para todos los archivos (0 para ninguno): los más antiguos se eliminan, cada uno auditado, hasta que el total encaje. En un solo nodo, la retención nunca elimina el archivo más reciente que coincide con su registro de validación, hasta 2 archivos sin registro de validación y el mínimo conservado; en HA, el mínimo conservado: el total puede quedar por encima del límite, y se informa de ello. Una copia manual no elimina nada. Configuración > Respaldo muestra el espacio usado" },
          { label: "Cifrado", text: "Las copias se cifran con la contraseña de copia de seguridad configurada. Activar la programación exige una, y Borrar contraseña también desactiva la programación; una programación que quede activa sin contraseña no genera ningún archivo, y la sección lo indica hasta que se defina una" },
          { label: "Alta disponibilidad", text: "En HA los archivos se almacenan en PostgreSQL: cada nodo los lista con el nodo que los escribió y los descarga, y la retención se ejecuta en el líder. Se pierden con la base de datos: descargue fuera del clúster los que conserve y respalde PostgreSQL con sus propias herramientas" },
          { label: "Derivación de clave", text: "Automática (Argon2id si está disponible, PBKDF2 en modo FIPS), PBKDF2-HMAC-SHA256 o Argon2id. Los archivos escritos con Argon2id no se pueden restaurar en una instancia en modo FIPS" },
        ]
      },
      {
        title: "Copia de seguridad manual",
        items: [
          { label: "En segundo plano", text: "Crear respaldo se ejecuta en el servidor: el diálogo muestra qué parte de la base de datos se está exportando y ofrece el archivo para descargar cuando está listo. Una copia hecha en menos de 25 segundos se descarga de inmediato, como antes. Cerrar el diálogo o recargar la página no la detiene: Crear respaldo la vuelve a mostrar" },
          { label: "Cancelar", text: "Cancelar la copia de seguridad la detiene entre dos partes de la exportación: no se conserva ningún archivo y se elimina su archivo temporal" },
          { label: "Una a la vez", text: "Solo se ejecuta una copia manual a la vez en toda la instalación, clúster HA incluido: una segunda se rechaza (409) y nombra la que está en curso. Una copia que encuentra una copia programada o una restauración con el bloqueo de copias espera hasta 15 segundos y luego se rechaza (409)" },
        ]
      },
      {
        title: 'Restauración (v2.251)',
        items: [
          { label: 'Reemplazar o fusionar', text: 'Restaurar desde copia de seguridad reemplaza los datos de aquí por los del archivo y elimina lo que el archivo no contiene; la entrada de auditoría enumera lo eliminado. La API también acepta mode=merge, que añade el archivo a los datos de aquí' },
          { label: 'Informe y tamaño', text: 'El selector acepta los tamaños de archivo que acepta el servidor: lee la cabecera del archivo para aplicar el límite de su formato antes de la subida, deja al servidor un archivo que no reconoce y muestra el avance de la subida. Cuando la restauración termina con algo por hacer, un informe queda abierto hasta cerrarlo: lo que se restauró y luego una lista Pendiente con una línea por aviso (secciones no restauradas, CAs cuya CRL no se pudo firmar, secretos que hay que introducir de nuevo, vinculaciones de despliegue restablecidas a la cadena automática) y el estado del reinicio. Sin nada por hacer, la página se recarga tras dos segundos. Un archivo sin datos no restaura nada, y el informe lo dice. El informe se conserva con el trabajo en segundo plano de la restauración; la restauración misma se registra en el registro de auditoría' },
          { label: 'Bloqueo compartido', text: 'Las copias y las restauraciones comparten un único bloqueo: se rechaza una restauración (409) mientras se ejecuta una copia, y una copia manual espera a que termine una restauración en curso' },
          { label: 'Modo HA', text: 'En modo HA, una restauración desde cualquier nodo hace primero que todos los nodos rechacen las escrituras (503) y salgan de la rotación del balanceador hasta que termine; se rechaza, nombrando el nodo, cuando un nodo no confirma en 30 s. Los nodos se reinician entonces de uno en uno, y cada uno sirve el estado restaurado una vez reiniciado' },
          { label: 'Límite de subida', text: 'Un archivo creado desde la 3.0 se restaura por fragmentos y no tiene límite de tamaño salvo que BACKUP_MAX_ARCHIVE_MB fije uno. Un archivo anterior se acepta hasta BACKUP_MAX_UPLOAD_MB (512 MB por defecto). Ambos se definen en el entorno del servidor y un rechazo nombra su ajuste. Un reverse proxy delante de UCM mantiene su propio límite de cuerpo' },
          { label: 'Qué contiene un archivo', text: 'Los archivos incluyen los pedidos del cliente ACME, las solicitudes de aprobación y las solicitudes de recuperación de claves. Restaurar un archivo escrito antes de esta versión deja esas filas de aquí como están' },
          { label: 'Mismos nombres', text: 'Un proveedor DNS, una cuenta de CA ACME o un webhook cuyo nombre ya tiene otra fila aquí se restaura como «nombre (2)», y el resultado de la restauración que devuelve la API lo enumera' },
          { label: 'Identificadores e historial', text: 'Un reemplazo cuyo registro de auditoría viene del archivo, o que restaura esta misma base, devuelve a cada certificado y a cada CA su identificador del archivo, de modo que las entradas de auditoría que lo nombran son las suyas; un identificador que aquí tiene otra fila da un identificador nuevo, nombrado en la lista Pendiente. Una entrada de auditoría restaurada cuyo identificador no es el de su objeto aquí (de otra instalación, o tras ese identificador nuevo) queda marcada: el historial del objeto que tiene ese identificador aquí la deja fuera, e Inspeccionar el certificado o Ver la autoridad queda desactivado en ella' },
          { label: 'Ajustes que nombran una fila', text: 'Las CA emisoras de SCEP y ACME, los respondedores OCSP y ajustes similares siguen las filas archivadas. Al restaurar un archivo antiguo en otra instalación, quedan vacíos y hay que elegirlos de nuevo' },
          { label: 'Restauración en segundo plano', text: 'La restauración se ejecuta en segundo plano, en el proceso del planificador. Pasados 25 segundos el diálogo muestra su avance y un botón Cancelar la restauración, que no restaura nada hasta que la restauración se confirma. Mientras se ejecuta, toda escritura se rechaza (503), en un solo nodo como en HA, y se sirven lecturas, OCSP y CRL. En un solo nodo con SQLite, mientras la restauración escribe las filas del archivo, su transacción retiene la base de datos: solo responden entonces el avance, el botón Cancelar y las comprobaciones de estado, cualquier otra solicitud responde 503 con Retry-After y OCSP responde tryLater. Termina cerrando todas las sesiones: el diálogo pide volver a iniciar sesión y el informe se muestra tras el inicio de sesión. Un inicio de sesión rechazado entretanto (503; en HA hasta que ese nodo se haya reiniciado) lo reintenta la propia página de inicio de sesión, tras la espera que pide el servidor, y un botón Reintentar ahora lo intenta de inmediato. Un inicio de sesión con llave de seguridad nunca se reintenta solo: Reintentar ahora vuelve a pedir la llave. Nada más se ejecuta junto a una restauración: una copia o una verificación iniciada entretanto se rechaza (409). Una restauración que se confirmó pero no pudo terminar lo dice en un mensaje que permanece hasta cerrarlo: reinicie la aplicación antes de usarla' },
        ]
      },
      {
        title: "Actualizaciones automáticas (v2.215)",
        content: 'Configuración › Actualizaciones: una comprobación diaria en segundo plano de nuevas versiones y una instalación desatendida opcional.',
        items: [
          { label: "Canal", text: "Stable sigue solo las versiones finales; Release candidates acepta además únicamente versiones rcN, nunca alfa/beta" },
          { label: 'Notificación', text: 'Una versión recién disponible dispara el evento webhook/correo system.update_available, una vez por versión' },
          { label: "Versiones principales", text: "Las actualizaciones se mantienen dentro de la versión principal instalada, en ambos canales. La última versión final de la siguiente versión principal (instalada + 1) se muestra aparte con su propio botón Actualizar y una confirmación; las actualizaciones automáticas nunca la instalan, y system.update_available se emite una vez por versión principal ofrecida, con major_upgrade activado" },
          { label: 'Instalación automática', text: 'Desactivada por defecto. Cuando está activada, UCM descarga, verifica e instala la actualización a la hora elegida y luego se reinicia, solo instalaciones DEB/RPM' },
          { label: 'Suma de comprobación', text: 'Una instalación desatendida requiere el SHA256 publicado de la versión para la verificación; una instalación manual también verifica siempre que se publique una suma de comprobación' },
          { label: 'Docker', text: 'Los contenedores no pueden actualizarse a sí mismos, la comprobación y la notificación siguen funcionando; descargue la nueva imagen para actualizar' },
          { label: 'Modo HA', text: 'En modo HA con DEB/RPM, Instalar actualización y la instalación automática actualizan los nodos de uno en uno; el siguiente nodo arranca cuando el anterior ha vuelto con la nueva versión. La pantalla muestra los nodos terminados, el nodo en curso y el nodo donde se detuvo con el motivo; Reanudar continúa desde él. Docker y Kubernetes lo dejan al orquestador' },
          { label: 'Ventana tras actualizar', text: 'Opcional (v2.217): muestra una vez las notas de la versión tras instalar una actualización, por usuario. Desactivado por defecto' },
        ]
      },
      {
        title: "HSTS (Strict Transport Security)",
        content: "Política HSTS configurable por el operador para que las instancias con certificados autofirmados durante la configuración inicial puedan excluirse por completo.",
        items: [
          { label: "Predeterminado", text: "HSTS activado, includeSubDomains, max-age 1 año (compatible con versiones anteriores)" },
          { label: "Desactivar", text: "Desactivar para instancias con certificados autofirmados durante la configuración inicial (evita el bloqueo del navegador)" },
          { label: "Variable de entorno", text: "UCM_HSTS_ENABLED, UCM_HSTS_INCLUDE_SUBDOMAINS, UCM_HSTS_MAX_AGE en /etc/ucm/ucm.env prevalecen sobre el ajuste de la base de datos" },
          { label: "Subdominios", text: "Quitar includeSubDomains cuando los subdominios alojen servicios separados con sus propios certificados" },
        ]
      },
      {
        title: 'Categorías',
        items: [
          { label: 'General', text: 'Dirección pública, fechas y horas, estado del servicio; plegados: las direcciones escritas en los certificados y ACME, las métricas Prometheus y, con read:audit, los últimos guardados de la configuración' },
          { label: 'Apariencia', text: 'Familia y modo del tema, tema de la instancia, modo escritorio' },
          { label: 'Correo y alertas', text: 'Servidor SMTP, credenciales, editor de plantillas de correo y notificaciones de alerta de expiración. Admite OAuth2 (XOAUTH2) para Gmail, Outlook.com y Microsoft 365 además de la autenticación heredada por contraseña. Las alertas de expiración activadas exigen al menos un destinatario; mientras una configuración guardada no tenga ninguno, la sección indica que no se envía ningún correo electrónico, y Comprobar ahora también. Las CA tienen sus propios días de alerta' },
          { label: 'Seguridad', text: 'Inicio de sesión y sesiones (inactividad, duración, bloqueo, 2FA), política de contraseñas, cifrado de claves privadas, anomalías; plegados: lista de acceso de administración, mTLS, HSTS, OCSP y revocación, recuperación de claves, clave de sesión' },
          { label: 'Inicio de sesión único', text: 'Integración de inicio de sesión único con SAML 2.0, OAuth2/OIDC y LDAP' },
          { label: 'Respaldo', text: 'Si existe una copia y de cuándo es la última; después, crear una o restaurar desde un archivo; la programación y los archivos almacenados están debajo' },
          { label: 'Fuera del respaldo', text: 'Las claves guardadas en un HSM, que permanecen en el módulo, y el registro de auditoría. Los archivos se guardan en este servidor y se pierden con él: descargue en otro lugar los que quiera conservar' },
          { label: 'Auditoría y exportación del registro', text: 'Retención de registros, reenvío a syslog y nombre de host enviado' },
          { label: 'Base de datos', text: 'Backend activo (SQLite o PostgreSQL nativo), tamaño, número de tablas, interfaz de migración bidireccional con comprobaciones de seguridad' },
          { label: 'Esquema de PostgreSQL (v2.251)', text: 'Se admite una URL de PostgreSQL cuyo search_path nombra un esquema distinto de public: la verificación de integridad cuenta las tablas de ese esquema y una migración hacia él realinea sus secuencias' },
          { label: 'HTTPS', text: 'Certificado TLS para la interfaz web de UCM. El certificado aplicado se recuerda y se vuelve a aplicar cuando se renueva (v2.217); el certificado vinculado se muestra con un botón para desvincularlo y dejar de seguir las renovaciones (v2.218). Una renovación por protocolo cuya clave UCM no posee deja HTTPS en el certificado anterior y lo indica, hasta que se importe la clave del certificado renovado. Un certificado elegido se compara con los nombres por los que se accede a esta interfaz (la dirección del navegador, la URL base, UCM_FQDN o FQDN): un nombre que su nombre alternativo del sujeto no cubra se indica bajo el selector, y Aplicar certificado seleccionado pide una segunda confirmación, Aplicar de todos modos, que precisa, si HSTS está activado, que los navegadores rechazarán la conexión; no se comprueba nada tras un proxy inverso' },
          { label: 'Actualizaciones', text: 'Buscar nuevas versiones, ver registro de cambios, comprobación diaria programada con instalación desatendida opcional (DEB/RPM)' },
          { label: 'Webhooks', text: 'Webhooks HTTP para eventos de certificados (emisión, revocación, expiración): se permiten URL internas de la LAN; las IP de metadatos de la nube están bloqueadas. Autenticación saliente opcional: Bearer, Basic, API key o encabezado personalizado' },
          { label: 'Contenido personalizado', text: 'Un webhook puede enviar el cuerpo JSON que espera su receptor: una plantilla con el evento, un resumen legible y cualquier campo del evento' },
          { label: 'Filtro de CA', text: 'Un webhook limitado a una CA solo recibe los eventos de esa CA. Los eventos no vinculados a ninguna CA quedan excluidos' },
          { label: 'Nombres de webhook únicos (v2.251)', text: 'Se rechaza (409) un nombre de webhook ya en uso, al crear y al renombrar. La actualización renombró los duplicados anteriores como «nombre (2)», «nombre (3)», empezando por el más antiguo' },
          { label: 'Actualizaciones e información', text: 'Información del sistema, Enlaces y recursos y Apoyar UCM enlazan a Ko-fi (los administradores ven además una tarjeta de Ko-fi descartable una vez por versión de UCM). Con admin:system, Comprobar la preparación para FIPS enumera lo que el modo FIPS rechazaría en esta instancia, con un remedio para cada caso, y no modifica nada' },
          { label: 'Perfiles de cumplimiento', text: 'En Actualizaciones e información, con admin:system: Comprobar el perfil enumera lo que ANSSI, BSI o EU ACM (reglas alineadas con un texto de referencia) rechazaría o desaconsejaría en esta instancia, sin modificar nada. Con admin:settings, Perfil predeterminado para las CA nuevas define el perfil que recibe una CA cuando no se elige ninguno; las CA existentes no se modifican' },
        ]
      },
      {
        title: 'SMTP OAuth2 (XOAUTH2)',
        content: 'Autenticación OAuth2 moderna para el correo saliente, que sustituye los flujos heredados de contraseña de aplicación que Microsoft y Google están dejando de admitir:',
        items: [
          { label: 'Gmail', text: 'Configurar un cliente OAuth2 de Google Cloud con el scope https://mail.google.com/' },
          { label: 'Microsoft 365 / Outlook.com', text: 'Registrar una app de Azure AD con el permiso delegado SMTP.Send' },
          { label: 'Refresh tokens', text: 'UCM almacena el refresh token y renueva los access tokens automáticamente antes de cada envío' },
          { label: 'Alternativa', text: 'La autenticación por contraseña sigue admitida cuando OAuth2 no está configurado' },
        ]
      },
    ],
    tips: [
      'Mire el pie del menú lateral para comprobar que el servicio responde',
      'Pruebe la configuración SMTP antes de confiar en las notificaciones por correo',
      'Personalice la plantilla de correo con su marca mediante el editor HTML/texto integrado',
      'Programe copias de seguridad automáticas en los entornos de producción',
      'El cambio SQLite ↔ PostgreSQL es bidireccional: la interfaz ejecuta comprobaciones de seguridad (controlador cargado, destino alcanzable, destino vacío) antes de migrar',
    ],
    warnings: [
      'Cambiar el certificado HTTPS recarga el listener TLS sin reiniciar, también en un contenedor (HA: reinicio progresivo)',
      'Modificar la configuración de seguridad puede bloquear a los usuarios: verifique el acceso antes de guardar',
    ],
  },
  helpGuides: {
    title: 'Configuración',
    content: `
## Descripción general

Configuración de todo el sistema, una sección por pantalla. Un cambio se almacena con el botón Guardar de su sección; al salir con cambios pendientes se pregunta antes.

## General

- **URL base**: URL HTTPS canónica de la interfaz de administración y la API; los demás nombres de host e IP redirigen a ella. Los correos de restablecimiento de contraseña enlazan a ella, o si no al FQDN del servidor (\`UCM_FQDN\`); con ninguno de los dos, la página de inicio de sesión oculta Olvidé mi contraseña y se rechaza el restablecimiento
- **URL base de protocolo**: URL base escrita en las direcciones CDP y OCSP; use http:// para evitar bucles de verificación TLS, o déjela vacía para usar la URL base
- **Puerto HTTP de protocolo**: Puerto HTTP plano que sirve CDP y OCSP, y SCEP cuando su opción Servir en HTTP plano está activada; 0 lo desactiva, un cambio requiere reinicio
- **Vhost ACME público**: Nombre de host concreto en las URL del directorio ACME (p. ej. \`acme.ucm.example.com\`: no \`*.ucm.example.com\`). Un **SAN de certificado TLS** wildcard \`*.ucm.example.com\` cubre tanto \`admin.ucm.example.com\` como \`acme.ucm.example.com\`. Configure DNS y TLS para el vhost ACME **antes** de guardar: los clientes que relean el directorio cambian de URL al instante.

## Apariencia

- **Tema**: Tema de la instancia, o una de las siete familias (Atelier, Aurore, Sunset, Métal, Verre, Encre, Phosphore), para su cuenta
- **Modo**: Claro, Oscuro o Sistema (sigue la preferencia del SO)
- **Forzar modo escritorio**: Desactivar el diseño responsivo para móviles
- **Tema de la instancia**: La familia y el modo de toda cuenta que no eligió los suyos, y de la página de inicio de sesión: con un tema propio, un servidor de laboratorio se reconoce de un vistazo. Cambiarlo requiere el permiso write:settings

## Correo y alertas

Configure SMTP para notificaciones por correo (alertas de expiración, invitaciones de usuario):
- **Host SMTP** y **Puerto**
- **Nombre de usuario** y **Contraseña**
- **Cifrado**: Ninguno, STARTTLS o SSL/TLS
- **Dirección de remitente**: Dirección de correo del remitente
- **Tipo de contenido**: HTML, texto plano o ambos
- **Destinatarios de alertas**: Una o varias direcciones separadas por comas; una dirección no válida se nombra bajo el campo y no se conserva

Haga clic en **Probar** para enviar un correo de prueba y verificar la configuración.

### Editor de plantillas de correo

Haga clic en **Editar plantilla** para abrir el editor de plantillas, un diálogo amplio con el código fuente junto a su vista previa en vivo (solo en pantalla ancha):
- **HTML**: Edite la plantilla HTML del correo; la vista previa de la derecha la sigue mientras escribe
- **Texto plano**: Edite la versión de texto plano para clientes de correo que no soportan HTML
- Las variables del formato elegido se listan sobre el código fuente: \`{{title}}\`, \`{{content}}\`, \`{{datetime}}\`, \`{{instance_url}}\`, más \`{{logo}}\` y \`{{title_color}}\` en HTML
- **Restablecer a predeterminado**, mostrado para una plantilla personalizada, restaura tras una confirmación la plantilla incorporada con la marca UCM
- **Guardar** conserva ambas versiones; **Cerrar** o Escape sale sin guardar

### Alertas de expiración

Cuando SMTP está configurado, active alertas automáticas de expiración de certificados:
- Active/desactive las alertas
- Seleccione umbrales de advertencia (90d, 60d, 30d, 14d, 7d, 3d, 1d)
- Ejecute **Verificar ahora** para activar un escaneo inmediato
- **Omitir los certificados emitidos por ACME**: deja fuera los certificados emitidos por el servidor ACME de UCM, que sus clientes renuevan; desactivado por defecto
- **Días de alerta de CA antes de la caducidad**: las CA tienen sus propios días, de 365 a 1. Una CA solo se anuncia en los días inferiores a su duración, y las CA que vencen juntas comparten un mensaje
- Una dirección que el servidor de correo rechaza vuelve a avisarse en la siguiente pasada. **Comprobar ahora** la nombra

## Seguridad

### Política de contraseñas
- Longitud mínima (6-32 caracteres)
- Requerir mayúsculas, números, caracteres especiales

### Gestión de sesiones
- Cierre de sesión por inactividad (minutos) y duración de sesión (horas, sea cual sea la actividad). Una duración fuera de límites ya guardada se lee como el valor aceptado más cercano, o como el valor por defecto, y el registro del sistema nombra el ajuste

### Bloqueo de cuenta
- Máximo de intentos de inicio de sesión y duración del bloqueo: bloquean la cuenta, no la dirección IP

### Lista de acceso de administración
Limita la interfaz web y la API de gestión a las direcciones IP y redes CIDR indicadas; los protocolos PKI siguen siendo accesibles desde cualquier lugar. Consulte la guía de Configuración de seguridad.

### Aplicación de 2FA
Requerir que todos los usuarios activen la autenticación de dos factores.

### Cifrado de claves privadas
Cifre todas las claves privadas almacenadas en la base de datos con AES-128 (Fernet, con HMAC-SHA256), protegidas por un archivo de clave maestra. La sección muestra el estado del cifrado y los contadores de claves **cifradas / sin cifrar**. Dos variables de entorno opcionales hacen que la ausencia de claves sea fatal en el arranque: \`UCM_REQUIRE_DB_ENCRYPTION_KEY\` (cifrado de secretos de integración) y \`UCM_REQUIRE_KEY_ENCRYPTION\` (cifrado de claves privadas).
Una instalación nueva crea la clave maestra en su primer arranque (en un contenedor, solo cuando \`/etc/ucm\` es un volumen propio); la sección Seguridad de Configuración muestra el estado del cifrado, y el Resumen muestra un banner mientras no se haya cargado ninguna clave.

> 💡 Las configuraciones sensibles de seguridad (sesión, bloqueo, HSTS, URL pública, servidor y cuenta SMTP, plantilla de correo, política de contraseñas) requieren el permiso **admin:settings**: los campos están bloqueados para los operadores.

> ⚠ Se rechaza una lista que no incluya su propia dirección. Si pierde el acceso de todos modos, defina \`UCM_ADMIN_ALLOWLIST_DISABLE=1\` y reinicie UCM.

## SSO (Single Sign-On)

### SAML 2.0
- Proporcione a su IDP la **URL de metadatos SP**: \`/api/v2/sso/saml/metadata\`
- O configure manualmente: cargue/enlace el XML de metadatos del IDP, configure Entity ID y URL ACS
- Mapee atributos del IDP a campos de usuario de UCM (nombre de usuario, correo, rol)

### OAuth2 / OIDC
- URL de autorización y URL de token
- Client ID y Client Secret
- URL de información del usuario (para obtener atributos)
- Scopes (openid, profile, email)
- Crear usuarios automáticamente en el primer inicio de sesión SSO

### LDAP
- Nombre de host del servidor, puerto (389/636), opción SSL
- Bind DN y contraseña (cuenta de servicio)
- Base DN y filtro de usuario
- Mapeo de atributos (nombre de usuario, correo, nombre completo)

> 💡 Siempre mantenga una cuenta de administrador local como respaldo en caso de que SSO falle.

## Respaldo

### Respaldo manual
Haga clic en **Crear respaldo** para generar una instantánea de la base de datos. Contiene los certificados, las CA, las claves privadas que UCM almacena, los usuarios y la configuración. No contiene las claves guardadas en un HSM, que permanecen en el módulo, ni el registro de auditoría y otras tablas de historial. Su contraseña se escribe dos veces: sin ella, el archivo no se podrá abrir nunca.

Un respaldo manual se ejecuta en el servidor: el diálogo muestra su avance, permite cancelarlo (no se conserva ningún archivo) y ofrece el archivo para descargar cuando está listo; cerrar el diálogo o recargar la página no lo detiene. Solo se ejecuta un respaldo manual a la vez en toda la instalación.

Los archivos se guardan en este servidor y se pierden con él: descargue en otro lugar los que quiera conservar.

### Respaldo programado
Configure copias de seguridad automáticas:
- Frecuencia (diaria, semanal, mensual, o Desactivada, no recomendado, que detiene los respaldos programados)
- Retención en días: los respaldos más antiguos se eliminan (30 por defecto)
- **Derivación de clave**: Automática (Argon2id si está disponible, PBKDF2 en modo FIPS), PBKDF2-HMAC-SHA256 o Argon2id. Los archivos escritos con Argon2id no se pueden restaurar en una instancia en modo FIPS

### Restaurar
**Restaurar desde un archivo** toma un archivo de copia y devuelve UCM a su estado. El informe dice qué se ha recuperado y qué queda por hacer; el resto está plegado.

- Las copias y las restauraciones comparten un único bloqueo: se rechaza una restauración (409) mientras se ejecuta una copia, y una copia manual espera a que termine una restauración en curso
- En modo HA, una restauración desde cualquier nodo hace primero que todos los nodos rechacen las escrituras (503) y salgan de la rotación del balanceador hasta que termine; se rechaza, nombrando el nodo, cuando un nodo no confirma en 30 s. Los nodos se reinician entonces de uno en uno, y cada uno sirve el estado restaurado una vez reiniciado
- Un archivo creado desde la 3.0 se restaura por fragmentos, sin límite de tamaño salvo que \`BACKUP_MAX_ARCHIVE_MB\` fije uno; un archivo anterior se acepta hasta \`BACKUP_MAX_UPLOAD_MB\` (512 MB por defecto). Ambos se definen en el entorno del servidor; un reverse proxy delante de UCM mantiene su propio límite de cuerpo
- La restauración se ejecuta en segundo plano: pasados 25 segundos su diálogo la sigue y puede cancelarla hasta que se confirma; entretanto toda escritura se rechaza (503), también en un solo nodo, y el informe se muestra tras el inicio de sesión que pide su final
- Los archivos incluyen los pedidos del cliente ACME, las solicitudes de aprobación y las solicitudes de recuperación de claves (v2.251)
- Un proveedor DNS, una cuenta de CA ACME o un webhook cuyo nombre ya tiene otra fila aquí se restaura como \`nombre (2)\`
- La API también acepta \`mode=merge\`, que añade el archivo a los datos de aquí en lugar de reemplazarlos

> ⚠ Restaurar un respaldo reemplaza TODOS los datos actuales.

## Auditoría y exportación del registro

- **Retención de registros**: Limpieza automática de registros antiguos tras N días
- **Reenvío a syslog**: Enviar eventos a un servidor syslog remoto por TLS (RFC 5425), TCP o UDP
- **Nombre de host de syslog**: Se envía como HOSTNAME en los mensajes syslog reenviados; vacío, se usa el nombre de host de la máquina
- **Verificación de integridad**: Comprueba la cadena de hashes que enlaza cada entrada de auditoría; la cadena siempre está activa, no hay nada que activar

## Base de datos

UCM admite dos backends de base de datos:

- **SQLite** (predeterminado): basado en archivo, sin configuración, ideal para un solo nodo
- **PostgreSQL 13+**: recomendado para HA, varias instancias, o cuando ya opera un clúster PG gestionado

El backend activo se selecciona con la variable de entorno \`DATABASE_URL\`. Sin definir, UCM usa SQLite en \`DATA_DIR/ucm.db\`.

### Panel de estado
- Backend activo (sqlite / postgresql) y la versión de su motor
- Tamaño de la base de datos y número de tablas

### Probar conexión
Valide una \`DATABASE_URL\` (p. ej. \`postgresql://user:pass@host:5432/ucm\`) antes de cambiar. La prueba abre una conexión real e informa de cualquier error. Se rechazan los servidores PostgreSQL anteriores a la 13: UCM requiere PostgreSQL 13 o posterior.

### Cambiar de backend
Guarda \`DATABASE_URL\` en \`/etc/ucm/ucm.env\` (DEB/RPM) y reinicia UCM. Solo se copian al nuevo backend las tablas de cuentas, roles, SSO y MFA, de modo que aún pueda iniciar sesión; use **Migrar** primero si quiere conservar sus demás datos.

Cambiar y migrar vuelven a pedir su contraseña, o el código de su aplicación de autenticación para una cuenta que inicia sesión solo con su proveedor de identidad; una cuenta así sin aplicación de autenticación debe configurar una primero. Probar, cambiar y migrar requieren una sesión iniciada: una clave de API no puede llamarlas.

### Migrar datos
Copia todas las filas del backend actual al de destino. Funciona en ambos sentidos (SQLite ↔ PostgreSQL):

1. Se hace una copia de la base de datos de origen en \`/opt/ucm/data/backups/db_migration/\`
2. El esquema se crea en el destino mediante SQLAlchemy
3. Las comprobaciones de claves foráneas se desactivan durante la carga masiva
4. Las columnas se asocian por nombre; solo se descartan las columnas heredadas conocidas, y cualquier otra columna que falte en el destino rechaza la migración
5. Las secuencias de PostgreSQL se restablecen tras la carga
6. El servicio se reinicia automáticamente (DEB/RPM): en Docker, defina \`DATABASE_URL\` en su archivo compose y reinicie el contenedor manualmente

**Comprobaciones de seguridad (fallo rápido, origen intacto):**
- El destino debe estar vacío. Si alguna de sus tablas ya contiene filas, la migración se rechaza con HTTP 409 y una indicación de limpieza:
  - PostgreSQL: \`psql ... -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'\`
  - PostgreSQL en un esquema distinto de \`public\` (un \`search_path\` en la URL): la indicación nombra ese esquema, cuyas secuencias realinea la migración (v2.251)
  - SQLite: elimine el archivo \`.db\` de destino
- Si la migración falla a medias, el origen queda intacto y el mensaje de error apunta a la copia del origen. Restablezca el destino antes de reintentar.

> ⚠ Haga siempre una copia de seguridad completa de UCM (Configuración → Respaldo) antes de migrar entre backends.

## HTTPS

Administre el certificado TLS usado por la interfaz web de UCM:
- Ver los detalles del certificado actual
- Importar un certificado nuevo (PEM o PKCS#12)
- Generar un certificado autofirmado
- Cuando el certificado vinculado se renueva mediante un protocolo sin que su clave llegue a UCM, la página lo indica: HTTPS sigue sirviendo el certificado anterior hasta que se importe la clave del renovado, lo que lo aplica

- Aplicar, regenerar o renovar el certificado recarga el listener TLS sin detener el servicio, también en un contenedor (HA: reinicio progresivo de los nodos)
- *Renovado, aún no servido* significa que el listener presenta todavía otro certificado distinto del que está en disco: el registro del servicio dice por qué falló la recarga

## Actualizaciones

- Buscar nuevas versiones de UCM en las versiones de GitHub
- Ver el registro de cambios de las actualizaciones disponibles
- Versión actual e información de compilación
- **Actualización automática**: en instalaciones compatibles (DEB/RPM), haga clic en **Instalar actualización** para descargar e instalar la última versión automáticamente
- **Modo HA**: con DEB/RPM, **Instalar actualización** y la instalación automática actualizan los nodos de uno en uno, y la pantalla sigue la actualización progresiva (nodos terminados, nodo en curso, paquete de cada nodo, nodo donde se detuvo y por qué, **Reanudar**)
- **Canal de actualización**: stable, preliminar (release candidates) o dev

## Webhooks

Los webhooks se muestran en una tabla que se busca por nombre, dirección o evento, se ordena por cualquier columna y se pagina a partir de diez webhooks.

Configure webhooks HTTP para notificar a sistemas externos de eventos:

### Eventos admitidos
- Certificado emitido, revocado, renovado, por expirar, expirado, importado, eliminado
- CA creada, actualizada, eliminada, por expirar, expirada
- Renovación automática fallida, despliegue fallido
- CSR enviada, aprobada, rechazada
- Plantilla creada, actualizada
- Comprobación previa ACME, renovación fallida, revocación fallida
- Actualización disponible, iniciada, instalada, fallida

Las importaciones de certificados y los cambios de plantillas hechos desde la interfaz web no emiten su evento.

### Autenticación

Autenticación saliente opcional (todas se aplican además de la firma HMAC opcional):

- **Ninguna**: Sin cabecera de autenticación (webhooks públicos)
- **Bearer**: Authorization: Bearer {token}
- **Basic**: Authorization: Basic base64(usuario:contraseña)
- **API Key**: Cabecera personalizada (p. ej. X-Api-Key: {token})
- **Personalizada**: Authorization: {esquema} {token} (p. ej. auth-key VALOR)

Los tokens se almacenan cifrados y nunca se devuelven en la interfaz.

### Crear un webhook
1. Haga clic en **Añadir webhook**
2. Introduzca la **URL** (se recomienda HTTPS; se acepta http://)
3. Seleccione los **eventos** a los que suscribirse
4. Elija el **tipo de autenticación** y proporcione las credenciales (opcional)
5. Opcionalmente elija una **CA**: el webhook solo recibe entonces los eventos de esa CA, y los eventos no vinculados a ninguna CA quedan excluidos
6. Opcionalmente defina un **secreto** para la verificación de la firma HMAC
7. Haga clic en **Crear**

### Contenido personalizado
Si el servicio receptor espera sus propios campos, abra **Contenido personalizado** al final del formulario y escriba el cuerpo JSON que necesita. Vacío, se envía el cuerpo de UCM.

\`\`\`json
{"title": "UCM: {{event}}", "desp": "{{summary}}", "tags": ["UCM"]}
\`\`\`

- \`{{event}}\`, \`{{timestamp}}\`, \`{{summary}}\` (una frase legible, en inglés), \`{{data}}\` y cualquier campo del evento por su ruta: \`{{data.certificate.common_name}}\`
- Entre comillas, un valor se escapa y no puede romper el cuerpo; \`{{data|json}}\`, sin comillas, escribe un valor JSON completo
- Un campo que el evento no lleva queda vacío, o \`null\` con \`|json\`
- Una plantilla que no diera un JSON válido se rechaza al guardar; la prueba y los reintentos usan la plantilla, y la firma cubre el cuerpo enviado

### Pruebas
Haga clic en **Probar** para enviar un evento de ejemplo a la URL del webhook y verificar que es alcanzable.

## Métricas Prometheus

Endpoint **\`/metrics\`** opcional, protegido por token.

- Se activa definiendo un token de métricas (Configuración › General); sin token → 404
- Recopile con la cabecera \`Authorization: Bearer <token>\`
- Expone \`ucm_certificates\`, \`ucm_certificate_authorities\`, \`ucm_scheduler_task_*\`, \`ucm_webhook_deliveries\`, \`ucm_acme_*\`

## Historial de entrega de webhooks

**Ver las entregas**, en el menú de un webhook, muestra sus entregas.

- Estados **pending / delivered / failed** con el último código HTTP y error
- **Reintentar** una entrega manualmente
- Cola duradera con retroceso exponencial (hasta 5 intentos)

## Vista del planificador

Configuración › Planificador muestra las tareas en segundo plano.

- Lista de tareas con **estado**, **última ejecución**, **duración** y **fallos**
- **Ejecutar ahora** en cualquier tarea: espera hasta 30 segundos, y una tarea que sigue en curso se notifica como iniciada, y su resultado aparece en una actualización posterior
- Cubre expiración, CRL, entrega de webhooks, respaldos, autorrenovación…
- **Proceso del planificador** (v2.251): las tareas se ejecutan en un proceso propio, que arranca con el servicio y se reinicia en pocos segundos tras un fallo o una recarga, de modo que una tarea larga no retrasa ni las solicitudes ni los workers. Se muestra un aviso cuando lleva un tiempo sin informar

## Copias de seguridad programadas

Configuración › Respaldo activa las copias de seguridad automáticas.

- Cadencia **diaria / semanal / mensual**
- **Retención**: los respaldos más antiguos que el número de días fijado se eliminan
- **Límite de tamaño**: un límite en MB para todos los archivos (0 para ninguno); los más antiguos se eliminan, cada uno auditado, hasta que el total encaje. En un solo nodo, la retención nunca elimina el archivo más reciente que coincide con su registro de validación, hasta 2 archivos sin registro de validación y el mínimo conservado; en HA, el mínimo conservado; por ello el total puede quedar por encima del límite, y se informa de ello
- Los respaldos se **cifran** con la contraseña de respaldo
- **Alta disponibilidad**: los archivos se almacenan en PostgreSQL, así que cada nodo los lista, con el nodo que los escribió, y los descarga; la retención se ejecuta en el líder. Se pierden con la base de datos: descargue fuera del clúster los que conserve y respalde PostgreSQL con sus propias herramientas

## Actualizaciones e información

- **Información del sistema**, **Enlaces y recursos** y el enlace **Apoyar UCM** a Ko-fi. Los administradores ven además una tarjeta de Ko-fi descartable una vez por versión de UCM
- **Comprobar la preparación para FIPS** (admin:system): lista lo que el modo FIPS rechazaría en esta instancia (hashes de contraseña scrypt, autoridades Ed25519 en un módulo sin EdDSA, respaldos Argon2id, PostgreSQL sin TLS, secretos HMAC de menos de 14 bytes...), con un remedio para cada caso. No se cambia nada. En modo FIPS, sus bloqueos también se escriben en el registro en cada arranque, una línea de error por cada uno con su remedio, y el estado del servicio los lleva; UCM arranca igualmente y rechaza cada operación afectada cuando se usa
`
  }
}
