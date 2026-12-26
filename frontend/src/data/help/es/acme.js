export default {
  helpContent: {
    title: 'ACME',
    subtitle: 'Gestión automatizada de certificados',
    overview: 'UCM soporta dos modos ACME: cliente ACME para certificados públicos de cualquier CA compatible con RFC 8555 (Let\'s Encrypt, ZeroSSL, HARICA, etc.), y servidor ACME local para automatización PKI interna con mapeo de dominios multi-CA.',
    sections: [
      {
        title: 'Pestañas',
        items: [
          { label: 'Cuentas', text: 'La página se abre en las cuentas del servidor: indicadores por estado, Contacto, Creada, Estado y Pedidos. Una cuenta abre su detalle en Cuenta, Pedidos y Desafíos, con Deshabilitar la cuenta… (definitivo, RFC 8555 §7.3.6) y Eliminar' },
          { label: 'Copiar la URL del directorio', text: 'En la cabecera de la página: la URL del directorio a la que apuntan los clientes ACME' },
          { label: 'Pestañas', text: 'Las pestañas bajo la cabecera de la página dan acceso a las vistas, en tres grupos separados: el servidor ACME local (cuentas, pedidos, dominios, credenciales EAB, dispositivos, ajustes), el cliente (ajustes, pedidos, CA de origen, proveedores DNS, dominios) y los certificados emitidos. Una pestaña cuenta lo que lista su vista; las teclas de flecha pasan de una pestaña a otra, y la paleta de comandos encuentra cada vista por su nombre. Las pestañas que no caben pasan a Más, al final de la fila, con sus recuentos; la vista mostrada siempre permanece en la fila. La dirección conserva la vista (?tab=)' },
          { label: 'Ajustes del cliente', text: 'Un formulario guardado en una sola solicitud, con los límites comprobados primero por el servidor (renovación de 1 a 60 días, esperas DNS, puerto TLS-ALPN)' },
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
        title: 'Cliente ACME',
        items: [
          { label: 'Cliente', text: 'Solicita certificados de cualquier CA ACME, Let\'s Encrypt, ZeroSSL, HARICA o personalizada' },
          { label: 'Pedidos del cliente', text: 'Los pedidos del cliente tienen su propia vista, con indicadores por estado, los fallos de renovación en la fila y su detalle con las acciones que permite su estado' },
          { label: 'Autoridades de certificación (CA)', text: 'Una o varias cuentas por CA, varias cuentas pueden compartir la misma URL de directorio (p. ej. dos cuentas de Let\'s Encrypt para separación administrativa); una URL de directorio vacía equivale a Let\'s Encrypt Production' },
          { label: 'Servidor personalizado', text: 'Establece una URL de directorio ACME personalizada para usar cualquier CA compatible con RFC 8555' },
          { label: 'EAB', text: 'Soporte de External Account Binding para CAs que requieren pre-registro (ZeroSSL, HARICA, etc.)' },
          { label: 'Tipos de clave', text: 'RSA-2048, RSA-4096, ECDSA P-256, ECDSA P-384, Brainpool P-256 o P-384, ML-DSA-44, ML-DSA-65 o ML-DSA-87 para claves de certificado; ML-DSA no se ofrece en una compilación que no lo incluya ni en modo FIPS cuando el módulo FIPS no lo aprueba. Un valor predeterminado configurado que esta instancia no puede generar hace fallar el pedido en lugar de recurrir a RSA-2048 (v2.248)' },
          { label: 'Clave reutilizada en modo FIPS', text: 'Reutilizar la clave de un certificado de origen se rechaza cuando el modo FIPS no aprueba esa clave, ML-DSA incluido (v2.248)' },
          { label: 'Claves de cuenta', text: 'Algoritmos ES256 (P-256), ES384 (P-384) o RS256 para claves de cuenta ACME' },
          { label: 'Proveedores DNS', text: 'Configura proveedores de desafío DNS-01 (Cloudflare, Route53, Tencent DNSPod, Plesk, etc.). Plesk usa su API XML; se puede desactivar Verify TLS Certificate para un panel autofirmado y añadir un retardo de propagación DNS' },
          { label: 'Custom Command', text: 'Tipo de proveedor DNS que ejecuta un hook instalado por el administrador del host en /etc/ucm/dns-hooks para crear/eliminar registros TXT, los detalles del registro se pasan mediante las variables de entorno DOMAIN, RECORD_NAME, RECORD_VALUE, TTL, ACTION. El comando nombra el archivo del hook (sin ruta) y luego sus argumentos; sin shell, tiempo límite configurable' },
          { label: 'Dominios', text: 'Mapea dominios a proveedores DNS para validación automática' },
          { label: 'HTTP-01', text: 'UCM sirve el archivo de desafío de sus pedidos pendientes en /.well-known/acme-challenge/ en el puerto del protocolo HTTP (8080 por defecto): redirija esa ruta desde el puerto 80 del dominio hacia UCM. Verificar comprueba primero el archivo, y los pedidos HTTP-01 se renuevan automáticamente' },
          { label: 'Renovación in situ (v2.251)', text: 'Una renovación conserva el id y el refid del certificado, de modo que la vinculación HTTPS, las vinculaciones de despliegue y los webhooks lo siguen. Los certificados que renovaciones anteriores importaron como filas nuevas permanecen en el inventario: archívelos o elimínelos a mano' },
          { label: 'Pedidos interrumpidos (v2.251)', text: 'Un pedido que un reinicio dejó en procesamiento vuelve a pendiente con un mensaje, listo para Verificar desafío, en unos 15 minutos. Un certificado que la CA emitió antes de un reinicio o de una importación fallida se recupera con Verificar estado, la finalización o la siguiente renovación' },
          { label: 'Pedidos pendientes obsoletos (v2.251)', text: 'La tarea de renovación elimina los pedidos pendientes desde hace más de 7 días cuyo pedido en la CA ha expirado, o cuya expiración se desconoce, junto con sus registros TXT, y audita cada eliminación. Los registros TXT de un pedido cuya validación falló se eliminan cuando pasa a inválido' },
          { label: 'Lista de pedidos (v2.251)', text: 'La pestaña de pedidos de Let\'s Encrypt carga todos los pedidos, hasta 5000, de cuatro en cuatro páginas, y reintenta una página rechazada con 429 tras su Retry-After. Si aún falta una página, se muestran los pedidos obtenidos con un aviso de que la lista es parcial' },
          { label: 'Fallos de renovación (v2.251)', text: 'Un pedido muestra su número de renovaciones fallidas, con el último error y su fecha. Tras 5 renovaciones programadas fallidas se reintenta una vez al día, y cada fallo, también los manuales, emite el evento acme_order.renewal_failed' },
          { label: 'Renovación automática por pedido (v2.251)', text: 'Un pedido seleccionado muestra un interruptor de Renovación automática que detiene o reanuda su renovación. Eliminar un certificado después de revocarlo desactiva la renovación de su pedido, con un mensaje' },
          { label: 'Proveedor DNS por pedido (#495)', text: 'Un pedido DNS-01 seleccionado ofrece elegir el proveedor DNS (el manual incluido), y los pedidos marcados en la lista pasan juntos a otro con Cambiar el proveedor DNS, cada pedido evaluado por separado. La próxima renovación usa el nuevo proveedor; un pedido de proxy, la renovación de otro pedido, un pedido HTTP-01 y un pedido en curso se rechazan' },
          { label: 'Una renovación a la vez (v2.251)', text: 'Una renovación o finalización bloquea su pedido: una segunda iniciada mientras tanto recibe un 409 y el planificador omite el pedido' },
          { label: 'Cuenta o proveedor ausente (v2.251)', text: 'Un pedido cuya cuenta de CA se eliminó, cuyo proveedor DNS está desactivado o que reutiliza la clave de un certificado eliminado se detiene antes de llegar a la CA con un mensaje que indica qué hacer. Se rechaza (409) eliminar o desactivar una cuenta de CA mientras pedidos emitidos se renueven a través de ella' },
          { label: 'Claves comprometidas (v2.251)', text: 'Una clave revocada como comprometida, sea cual sea la CA que emitió su certificado, se rechaza (409) en la solicitud y antes de que una renovación abra un pedido, incluso después de eliminar ese certificado. Una renovación configurada para reutilizar esa clave genera una nueva' },
          { label: 'Revocación en la CA', text: 'Revocar un certificado obtenido por ACME (por el cliente, o por el proxy bajo una cuenta upstream que UCM posee) lo revoca también en esa CA, ya sea que se revoque solo, en bloque, por una solicitud aprobada, como certificado de usuario, junto con la inscripción o el usuario al que pertenece, como miembro relacionado de un par, o por su clave en el propio servidor ACME de UCM. Si la CA no lo confirma, la revocación queda pendiente y la tarea de renovación la reenvía; una suspensión permanece en UCM, pues ACME no la tiene. Si ninguna cuenta de UCM puede hablar en su nombre, permanece local y un aviso indica revocarlo directamente con la CA. El motivo se envía cuando es keyCompromise, affiliationChanged, superseded, cessationOfOperation o privilegeWithdrawn' },
          { label: 'Revocar al renovar (v2.251)', text: 'Con Revocar certificado antiguo tras renovación activado (ACME Local › Política de renovación), la CA recibe el motivo local cuando es keyCompromise, affiliationChanged, superseded o cessationOfOperation, y ninguno en los demás casos. La tarea de renovación reintenta una revocación fallida hasta que el certificado expira, y emite acme_order.revocation_failed' },
          { label: 'Umbral de renovación (v2.249)', text: 'Días antes del vencimiento se aplica cuando la CA no sugiere ninguna ventana de renovación (ARI). Un certificado cuya vigencia es inferior a 1,5 veces ese umbral se renueva en su último tercio' },
          { label: 'Nombres largos (v2.249)', text: 'Un primer nombre de más de 64 caracteres va solo en el nombre alternativo del sujeto, marcado como crítico, en lugar de hacer fallar la finalización' },
          { label: 'Dominio y comodín (v2.252)', text: 'Un pedido de un dominio y su comodín recibe un valor TXT por autorización bajo el nombre compartido, y los proveedores DNS añaden cada valor junto a los demás. DuckDNS, Hurricane Electric y FreeDNS guardan un valor por nombre, por lo que un pedido así se rechaza antes de consultar a la CA, igual que un pedido DuckDNS que nombre dos hosts bajo un mismo subdominio: solicítelos en pedidos separados, uno tras otro' },
          { label: 'Limpieza de TXT (v2.252)', text: 'La limpieza elimina solo el valor TXT de su pedido, de modo que otro pedido, o el comodín y el apex que comparten el nombre, conservan los suyos. DuckDNS, Hurricane Electric y FreeDNS guardan un valor por nombre: solo lo borran cuando ningún otro pedido en curso usa el nombre' },
          { label: 'Nombres únicos (v2.251)', text: 'Se rechaza (409) el nombre de un proveedor DNS o de una cuenta de CA externa ya en uso, al crear y al renombrar. La actualización renombró los duplicados anteriores como «nombre (2)», «nombre (3)», empezando por el más antiguo' },
          { label: 'Equipo de Vercel (v2.251)', text: 'El proveedor Vercel admite un Team ID opcional para los dominios que pertenecen a un equipo' },
          { label: 'Proveedor RFC 2136 (v2.252)', text: 'El servidor DNS puede ser un nombre de host. Una Zona rellenada se usa para los nombres que contiene; para otros nombres, o cuando está vacía, la zona se lee del SOA que devuelve el servidor configurado y después del resolvedor del sistema' },
          { label: 'Hora de renovación ARI (v2.252)', text: 'Cuando la CA sugiere una ventana de renovación, cada certificado se renueva en la última pasada de 6 horas anterior a un momento aleatorio sorteado una vez dentro de ella. La ventana se vuelve a comprobar tras el Retry-After de la CA, limitado entre un minuto y un día, y nunca una vez expirado el certificado (RFC 9773)' },
          { label: 'Errores de la CA (v2.252)', text: 'Una página de error de la CA que no es un problema ACME (un 503 HTML) se notifica con su estado HTTP y Retry-After' },
          { label: 'Token de RcodeZero (v2.251)', text: 'RcodeZero necesita un token de API con acceso de lectura y escritura a la zona, no uno limitado al permiso ACME' },
          { label: 'Checkdomain (v2.251)', text: 'Checkdomain elimina un valor reescribiendo los registros de la zona sin él, como documenta su API, tras leer todas las páginas. El SOA, el NS del apex y las copias www generadas quedan fuera de esa reescritura' },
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
          { label: 'Fechas solicitadas (v2.252)', text: 'Un pedido puede pedir notBefore y notAfter (duration de cert-manager, --not-after de lego): el certificado lleva exactamente esas fechas. Una ventana más larga que la validez del perfil, fuera de la de la CA emisora, prohibida por una política o ya pasada se rechaza en lugar de emitirse con otras fechas' },
          { label: 'Expiración (v2.252)', text: 'Un pedido pasado su expiración, o cuya autorización válida ha expirado, ya no puede finalizarse: pasa a inválido y el cliente hace un pedido nuevo. Una autorización válida expirada se lee como expired' },
          { label: 'Desafíos (v2.252)', text: 'Leer un desafío con una carga vacía nunca inicia su validación: el cliente envía {} para eso. Un certificado tls-alpn-01 debe llevar exactamente el nombre o la dirección IP validados como nombre alternativo del sujeto' },
          { label: 'Identidades CAA (v2.252)', text: 'El directorio anuncia los identificadores CAA configurados como caaIdentities, o si no el host ACME público, la misma lista con la que finalize comprueba los registros CAA' },
        ]
      },
      {
        title: 'Proxy ACME',
        items: [
          { label: 'Configurar el proxy', text: 'Configurar el proxy (en cualquier vista del cliente ACME) lo hace en cuatro pasos: un proveedor DNS (creado y luego probado), sus zonas (cada una probada y luego añadida), una cuenta de CA de origen (existente, o creada desde un preajuste: Let\'s Encrypt por defecto, ZeroSSL, Google Trust Services, HARICA, otra CA; probada, creada, registrada y luego puesta en /acme/proxy/directory o en su propia ruta), y por último la URL del proxy y las configuraciones de certbot, acme.sh y Traefik para copiar. El botón de cada paso dice lo que guarda: cerrar conserva lo guardado y la siguiente apertura lo retoma' },
          { label: 'Cuenta de CA de origen', text: 'Seleccione una de las cuentas de Autoridades de certificación (CA): su URL de directorio (Let\'s Encrypt, ZeroSSL, cualquier CA RFC 8555) y las credenciales EAB se definen en esa cuenta' },
          { label: 'Estado de cuenta', text: 'Muestra si UCM está registrado con la CA upstream. Las cuentas se registran automáticamente en la primera solicitud proxy' },
          { label: 'Probar conexión', text: 'Verifique la conectividad con la CA upstream y compruebe si se requieren credenciales EAB' },
          { label: 'Restablecer cuenta', text: 'Borre el registro upstream de la cuenta CA seleccionada para forzar un nuevo registro' },
          { label: 'Credenciales EAB', text: 'Credenciales External Account Binding para CAs que las requieren (p. ej. ZeroSSL, Google Trust), introducidas en la cuenta CA en Autoridades de certificación (CA)' },
          { label: 'Desafíos DNS', text: 'UCM gestiona los desafíos DNS-01 en nombre de los clientes usando los proveedores DNS configurados' },
          { label: 'Eliminar certificados reemplazados', text: 'Opción opcional: cuando un pedido proxy finaliza, se eliminan los certificados importados previamente por pedidos proxy para exactamente el mismo conjunto de dominios. Los certificados revocados siempre se conservan; los certificados ajenos al proxy nunca se tocan. Desactivado por defecto' },
          { label: 'Pre-checks de clientes (v2.217)', text: 'El proxy también publica los valores TXT dns-01 calculados con la clave de cuenta de cada cliente: los pre-checks de propagación de lego/Traefik/Caddy pasan sin desactivarse, salvo en DuckDNS, Hurricane Electric y FreeDNS, que guardan un solo valor: desactive allí el pre-check del cliente; un new-order reintentado devuelve el pedido aún pendiente de la cuenta' },
          { label: 'Compatibilidad de clientes (v2.246)', text: 'Con EAB obligatorio, una consulta onlyReturnExisting y un new-account con una clave registrada devuelven la cuenta existente (cert-manager). La URL de la cuenta responde a lecturas, actualizaciones de contacto y desactivación, se acepta la desactivación de autorizaciones (lego) y las respuestas de desafío llevan Link rel="up"' },
          { label: 'Errores upstream (v2.252)', text: 'Un error de la CA upstream llega al cliente con su tipo (rateLimited, badCSR, rejectedIdentifier, alreadyRevoked...), estado, subproblems y Retry-After. Los errores sobre la propia cuenta upstream del proxy siguen siendo serverInternal' },
          { label: 'Perfiles y validez (v2.252)', text: 'El directorio lista los perfiles de la CA upstream. Un perfil, notBefore y notAfter pedidos por el cliente se pasan upstream, un new-order reintentado reutiliza un pedido pendiente solo si los lleva, y un perfil que la CA upstream no ofrece se rechaza con invalidProfile' },
          { label: 'Registro TXT rechazado (v2.252)', text: 'Cuando el proveedor DNS rechaza el registro TXT, el desafío no se envía upstream: el pedido, sus autorizaciones y desafíos pasan a inválidos, ninguno de sus otros desafíos se envía, y el mensaje del proveedor se registra y se conserva en el pedido. Los registros TXT de un pedido inválido o desactivado se eliminan' },
          { label: 'Envío de desafío fallido (v2.252)', text: 'Cuando la CA upstream rechaza la respuesta al desafío (un nonce rechazado más de tres veces, un límite de tasa), o responde con un 5xx o con nada y la autorización no muestra el desafío como tomado, el pedido pasa a inválido con el error upstream y sigue inválido aunque la CA lo valide más tarde. Sus registros TXT se eliminan (dos minutos después mientras la CA aún pueda leer uno, o en la pasada de mantenimiento de pedidos de 15 minutos cuando un reinicio interrumpió ese plazo); el siguiente pedido del cliente sobre los mismos nombres se valida de nuevo, o queda listo de inmediato cuando la CA ya los validó' },
          { label: 'Comprobaciones del CSR (v2.252)', text: 'En la finalización el CSR debe nombrar exactamente los identificadores del pedido, en su CN o SAN (RFC 8555 §7.4): de lo contrario se rechaza con badCSR antes de que nada llegue a la CA upstream' },
          { label: 'Autorización desactivada (v2.252)', text: 'Un pedido cuya autorización el cliente desactivó permanece inválido y no recibe certificado, aunque se emita el pedido de otra cuenta sobre el mismo pedido upstream (RFC 8555 §7.5.2)' },
          { label: 'URL desconocidas (v2.252)', text: 'Una URL o un método que ninguna ruta sirve bajo /acme o /acme/proxy recibe un documento de problema malformed que enlaza el directorio, como 405 con Allow cuando se sirve otro método, por ejemplo un GET sobre un recurso solo POST (RFC 8555 §6.3)' },
          { label: 'Lecturas de desafíos (v2.252)', text: 'El proxy lee un desafío a través de su autorización, nunca con un POST-as-GET sobre el desafío, que en algunas CA inicia la validación antes de que exista el registro TXT. El directorio del proxy no ofrece key rollover' },
        ]
      },
      {
        title: 'DNS UPDATE (RFC 2136) para el proxy ACME',
        items: [
          { label: 'Qué es', text: 'Los clientes usan su solucionador rfc2136 estándar (certbot, lego, cert-manager, acme.sh, win-acme, Posh-ACME) y lo dirigen a UCM. UCM sigue creando el registro TXT con su propio proveedor DNS' },
          { label: 'Claves', text: 'Cree claves para cada cuenta proxy en Autoridades de certificación (CA). Una clave puede vincularse a una credencial EAB: entonces solo funciona para los pedidos de la cuenta ACME registrada con esa credencial. UCM muestra el secreto una sola vez' },
          { label: 'Cambios aceptados', text: 'UCM acepta solo un registro TXT bajo _acme-challenge con el valor que espera para el pedido. Rechaza los demás cambios. Siempre responde NOERROR a una eliminación' },
          { label: 'Puerto y red', text: 'Defina el puerto del listener en la sección Proxy ACME (0 lo desactiva, de 1024 a 65535, requiere reinicio). Úselo solo en la red interna. Para usar el puerto 53, redirija ese puerto en Docker o Kubernetes, o con el cortafuegos' },
          { label: 'Algoritmos', text: 'hmac-sha256, hmac-sha384 y hmac-sha512. UCM rechaza md5 y sha1, los valores por defecto de muchos clientes: defina el algoritmo en cada cliente. cert-manager no admite sha384, y win-acme lo calcula de forma incorrecta' },
          { label: 'Descubrimiento de zona (SOA)', text: 'Los clientes piden el registro SOA para encontrar la zona, y UCM lo responde. win-acme envía en su lugar actualizaciones de prueba, y siempre usa el puerto 53' },
          { label: 'Comprobaciones DNS del cliente', text: 'Algunos clientes comprueban el registro TXT en el DNS público antes de continuar (lego, cert-manager, acme.sh). Necesitan un resolutor que vea la zona pública, o un tiempo de espera: --dns.propagation-wait (lego), --dnssleep (acme.sh), --dns01-recursive-nameservers (cert-manager)' },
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
        title: 'Resolutores DNS personalizados (DNS-01)',
        items: [
          { label: 'Modo', text: 'ACME → Let\'s Encrypt → Resolvers DNS-01: Automático (los indicados, autoritativos, públicos, luego el del sistema), Solo el resolver del sistema o Solo los resolvers indicados. Los modos restringidos nunca consultan resolutores públicos, para redes que los bloquean' },
          { label: 'Split-horizon', text: 'Útil cuando su servidor autoritativo es interno pero la vista pública se cachea en otro lugar' },
          { label: 'Registros obsoletos', text: 'Evita el caching de resolutores públicos durante renovaciones automáticas rápidas' },
          { label: 'Entradas host:port', text: 'IP separadas por comas con un puerto opcional (127.0.0.1:5353, [2001:db8::53]:5300), cada resolutor conserva su propio puerto: p. ej. un BIND solo en loopback o un dnsmasq en un puerto alternativo' },
        ]
      },
      {
        title: 'ACME en IP internas / privadas',
        content: 'La validación HTTP-01 y TLS-ALPN-01 funciona de forma nativa para destinos RFC1918, loopback, .lan / .local / .corp, el modelo de despliegue principal de UCM.',
        items: [
          { label: 'Conmutador', text: 'ACME → ACME Local → Permitir direcciones privadas e internas (predeterminado: activado)' },
          { label: 'Conmutador', text: 'Ajustes del cliente → Permitir CA ACME en loopback, para una CA alojada en 127.0.0.1 (predeterminado: desactivado); también rige la prueba de conexión, la creación y el registro de una cuenta de CA, y las URL de directorio y de origen del proxy de los ajustes' },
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
          '4. Solo si ningún paso anterior eligió una CA: la primera CA capaz de firmar (clave privada, en línea, no revocada)',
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
          { label: 'Activación', text: 'ACME → ACME Local → Validación DNS persistente (dns-persist-01)' },
          { label: 'Wildcard / subdominios', text: 'Añada policy=wildcard para autorizar también certificados wildcard y subdominios del nombre validado' },
          { label: 'persistUntil', text: 'persistUntil=<timestamp unix> opcional: bloquea nuevas validaciones después de esa fecha' },
          { label: 'Seguridad', text: 'El registro otorga a la clave de la cuenta capacidad de emisión mientras exista, elimine el TXT para revocarla' },
        ]
      },
    ],
    tips: [
      'URL del directorio ACME: https://tu-servidor:puerto/acme/directory',
      'Use una URL de directorio personalizada para conectar con ZeroSSL, HARICA o cualquier CA RFC 8555',
      'Las credenciales EAB (Key ID + clave HMAC) las proporciona su CA al registrarse',
      'Cuando UCM es el servidor ACME, emita sus propias credenciales EAB en ACME → Credenciales EAB',
      'Para Kubernetes/cert-manager: vea los manifiestos de referencia en examples/kubernetes/cert-manager/',
      'Las claves ECDSA P-256 ofrecen seguridad equivalente a RSA-2048 con un tamaño mucho menor',
      'Use dominios locales para asignar diferentes CA a diferentes dominios internos',
      'La CA emisora debe poder firmar: con su clave privada, en línea y no revocada',
      'Los dominios comodín (*.example.com) requieren validación DNS-01',
      'Cada cuenta CA conserva su propio registro upstream: al cambiar el proxy a otra cuenta se usa el de esa cuenta',
      'Use la URL del proxy con certbot: certbot certonly --server https://tu-servidor:puerto/acme/proxy/directory',
    ],
    warnings: [
      'La validación de dominio es obligatoria: su servidor debe ser accesible o el DNS debe estar configurado',
      'Cambiar el tipo de clave de cuenta requiere volver a registrar su cuenta ACME',
    ],
  },
  helpGuides: {
    title: 'ACME',
    content: `
## Descripción general

UCM soporta ACME (Automated Certificate Management Environment) en dos modos:

- **Cliente ACME**: Obtenga certificados de cualquier CA compatible con RFC 8555 (Let's Encrypt, ZeroSSL, HARICA o personalizada)
- **Servidor ACME local**: Servidor ACME integrado para automatización PKI interna con soporte multi-CA

## Cliente ACME

### Ajustes del cliente
Gestione la configuración de su cliente ACME:
- **Entorno**: Staging (pruebas) o Producción (certificados reales)
- **Email de contacto**: Requerido para el registro de cuenta
- **Renovación automática**: Renueva automáticamente los certificados antes de su expiración
- **Tipo de clave de certificado**: RSA-2048, RSA-4096, ECDSA P-256, ECDSA P-384, Brainpool P-256 o P-384, ML-DSA-44, ML-DSA-65 o ML-DSA-87. ML-DSA no se ofrece en una compilación que no lo incluya ni en modo FIPS cuando el módulo FIPS no lo aprueba. Un tipo configurado que esta instancia no puede generar hace fallar el pedido en lugar de recurrir a RSA-2048
- **Algoritmo de clave de cuenta**: ES256, ES384 o RS256 para la firma de cuenta ACME
- **Renovación in situ** (v2.251): una renovación conserva el id y el refid del certificado, de modo que su vinculación HTTPS, sus vinculaciones de despliegue y sus webhooks lo siguen
- **Renovaciones fallidas** (v2.251): la lista de pedidos muestra el número de fallos y el último error; tras 5 renovaciones programadas fallidas, un pedido se reintenta una vez al día. El interruptor **Renovación automática** de un pedido seleccionado detiene o reanuda su renovación
- **Lista de pedidos** (v2.251): se cargan todos los pedidos, de cuatro en cuatro páginas; si aún falta una página tras sus reintentos, se muestra un aviso de que la lista es parcial
- **Claves comprometidas** (v2.251): una clave revocada como comprometida se rechaza (409) en la solicitud y antes de que cualquier renovación abra un pedido
- **Revocación en la CA**: Un certificado obtenido por ACME (por el cliente ACME, o por el proxy bajo una cuenta upstream que UCM posee) se revoca también en esa CA, ya sea que se revoque solo, en bloque, por una solicitud aprobada, como certificado de usuario, junto con la inscripción o el usuario al que pertenece, como miembro relacionado de un par, o por su clave en el propio servidor ACME de UCM. Si la CA no lo confirma, la revocación queda pendiente y la tarea de renovación la reenvía hasta que la CA lo confirme o el certificado expire; una suspensión permanece en UCM, pues ACME no la tiene. Si ninguna cuenta de UCM puede hablar en su nombre, la revocación permanece local y un aviso indica revocarlo directamente con la CA. El motivo se envía cuando es keyCompromise, affiliationChanged, superseded, cessationOfOperation o privilegeWithdrawn.

### Servidor ACME personalizado
Use cualquier CA compatible con RFC 8555, no solo Let's Encrypt:

| Proveedor CA | URL del directorio |
|---|---|
| **Let's Encrypt** | *(predeterminado, dejar vacío)* |
| **ZeroSSL** | \`https://acme.zerossl.com/v2/DV90\` |
| **HARICA** | \`https://acme-v02.harica.gr/acme/<token>/directory\` |
| **Google Trust** | \`https://dv.acme-v02.api.pki.goog/directory\` |

Establezca la URL del directorio de su CA como **URL del directorio ACME** de su cuenta en **Autoridades de certificación (CA)**.

### Autoridades de certificación (CA)
Gestione todas las cuentas de CA externas con las que UCM se registra:

- **Varias cuentas por CA permitidas**: varias cuentas pueden compartir la misma URL de directorio (p. ej. dos cuentas de Let's Encrypt con correos de contacto distintos para separación administrativa, útil con dns-persist-01). La fila de la cuenta, no la URL, es la identidad.
- **URL de directorio vacía**: equivale por defecto a Let's Encrypt Production.
- **Cuenta predeterminada**: se usa cuando una solicitud no selecciona ninguna cuenta de CA; las búsquedas por URL resuelven a la predeterminada.
- **Importar**: importe la clave privada de una cuenta existente al crearla: se aceptan los envoltorios PKCS#8, SEC1/X9.62 (\`BEGIN EC PRIVATE KEY\`) y PKCS#1 (\`BEGIN RSA PRIVATE KEY\`); el algoritmo se deriva automáticamente.
- **Endpoint proxy dedicado**: cada cuenta puede exponer \`/acme/proxy/<slug>/directory\` con su propio slug.

### External Account Binding (EAB)
Algunas CA requieren credenciales EAB para vincular su cuenta ACME con una cuenta existente en la CA:

1. Regístrese en el portal de su CA para obtener el **ID de clave EAB** y la **clave HMAC**
2. Introduzca ambos valores (**ID de clave EAB**, **Clave HMAC EAB**) en la cuenta de CA en **Autoridades de certificación (CA)**
3. La clave HMAC está codificada en base64url (proporcionada por la CA)

> 💡 EAB es requerido por ZeroSSL, HARICA, Google Trust Services y la mayoría de las CA empresariales.

### ECDSA vs RSA

| Tipo de clave | Tamaño | Seguridad | Rendimiento |
|---|---|---|---|
| **RSA-2048** | 2048 bit | Estándar | Base |
| **RSA-4096** | 4096 bit | Superior | Más lento |
| **ECDSA P-256** | 256 bit | ≈ RSA-3072 | Mucho más rápido |
| **ECDSA P-384** | 384 bit | ≈ RSA-7680 | Más rápido |

Las claves ECDSA se recomiendan para despliegues modernos: más pequeñas, más rápidas e igualmente seguras.

### Origen de la clave
Al solicitar un certificado, elija de dónde proviene la clave privada:

- **Generar clave nueva** *(predeterminado)*: UCM crea un par de claves nuevo para cada pedido
- **Reutilizar clave en renovación**: conserva la misma clave privada entre renovaciones (necesario para DANE/TLSA y key pinning); la primera emisión genera la clave, las renovaciones la recargan
- **Proporcionar CSR externa**: pegue una CSR PEM generada externamente; UCM la envía en el finalize y la clave privada nunca entra en UCM. Los dominios de la CSR deben coincidir exactamente con los identificadores del pedido

En modo FIPS, reutilizar la clave de un certificado de origen se rechaza cuando FIPS no aprueba esa clave (ML-DSA incluido).

### Preflight (prueba en seco)
**Ejecutar preflight** en el formulario de solicitud valida toda la petición contra el directorio **staging** de Let's Encrypt, sin consumir límites de producción:

- Comprueba sintaxis de dominios, email de contacto, cuenta ACME / EAB y conectividad con la CA
- El modo **Completo** crea un pedido staging y previsualiza los registros TXT \`_acme-challenge\` exactos a publicar
- **Solo validación** comprueba configuración y conectividad sin crear pedido
- Opcionalmente verifica la propagación DNS de los TXT tras añadir los registros

> 💡 Las CA personalizadas no tienen endpoint staging: el preflight solo valida configuración y conectividad.

### Proveedores DNS
Configure proveedores de desafío DNS-01 para la validación de dominio. Los proveedores soportados incluyen:
- Cloudflare
- AWS Route 53
- Azure DNS
- Google Cloud DNS
- DigitalOcean
- OVH
- Tencent Cloud DNSPod
- Plesk (API XML): se puede desactivar **Verify TLS Certificate** para un panel autofirmado y añadir un retardo de propagación DNS
- Y más

Cada proveedor requiere credenciales API específicas del servicio DNS.

La limpieza elimina solo el valor TXT de su pedido, de modo que otro pedido, o el comodín y el apex que comparten el nombre, conservan los suyos; DuckDNS, Hurricane Electric y FreeDNS guardan un valor por nombre, por lo que solo lo borran cuando ningún otro pedido en curso lo usa y rechazan un pedido de un dominio y su comodín (v2.252). Vercel admite un **Team ID** opcional para los dominios que pertenecen a un equipo, y RcodeZero necesita un token con acceso de lectura y escritura a la zona. Se rechaza el nombre de un proveedor ya en uso (v2.251). El proveedor RFC 2136 acepta un nombre de host como servidor DNS y usa una **Zone** rellenada para los nombres que contiene; si no, la zona se lee del SOA que devuelve el servidor configurado (v2.252).

#### Proveedor Custom Command
Para servicios DNS sin driver nativo, el proveedor **Custom Command** ejecuta un hook instalado por el administrador del host para crear o eliminar el registro TXT. Los detalles del registro se pasan como variables de entorno:

- \`DOMAIN\`: dominio base que se está validando
- \`RECORD_NAME\`: nombre completo del registro TXT (\`_acme-challenge.example.com\`)
- \`RECORD_VALUE\`: contenido del TXT (digest del desafío)
- \`TTL\`: TTL del registro en segundos
- \`ACTION\`: \`create\` o \`delete\`

El comando empieza por el **nombre de un hook** de \`/etc/ucm/dns-hooks\` (un nombre de archivo, sin ruta), seguido de sus argumentos. El directorio y el hook deben pertenecer a root y nadie más debe poder modificarlos; un enlace que sale del directorio se rechaza, de modo que el permiso ACME nunca elige lo que se ejecuta. El hook se ejecuta sin shell (sin pipes ni expansión) y se termina tras un tiempo límite configurable (5-300 s, 60 por defecto). Use un pequeño script wrapper para integrar cualquier herramienta DNS externa. El **Working directory**, libre para quien edita el proveedor, pasa a ser el directorio actual del hook: un hook que ejecuta una ruta relativa o \`python3 -m\` carga código de ese directorio, así que use rutas absolutas en el hook. En HA un order puede ejecutarse en cualquier nodo: instale el hook en cada nodo.

### Resolutores DNS personalizados
**Resolvers DNS-01** define dónde busca UCM los registros TXT \`_acme-challenge\`: **Automático** (los resolvers indicados, luego los servidores autoritativos de la zona, luego los resolvers públicos y por último el del sistema), **Solo el resolver del sistema** o **Solo los resolvers indicados**. Los modos restringidos nunca consultan resolvers públicos, para redes que los bloquean. Las entradas son IP separadas por comas con un puerto opcional, p. ej. \`127.0.0.1:5353\` o \`[2001:db8::53]:5300\`.

### Desafíos HTTP-01
UCM sirve el archivo de desafío de sus pedidos pendientes en \`/.well-known/acme-challenge/<token>\`, en el puerto del protocolo HTTP (8080 por defecto). La CA lo solicita en el puerto 80 del dominio, así que redirija esa ruta hacia UCM desde su proxy inverso, o enlace UCM al puerto 80. **Verificar desafío** comprueba primero el archivo y no envía si no se sirve; **Forzar verificación** envía de todos modos. Los pedidos HTTP-01 se renuevan automáticamente.

### Dominios
Mapee sus dominios a proveedores DNS. Al solicitar un certificado para un dominio, UCM usa el proveedor mapeado para crear los registros de desafío DNS-01.

1. Haga clic en **Agregar dominio**
2. Introduzca el nombre del dominio (p. ej., \`example.com\` o \`*.example.com\`)
3. Seleccione el proveedor DNS
4. Haga clic en **Guardar**

> 💡 Los certificados comodín (\`*.example.com\`) requieren validación DNS-01.

## Modo Proxy ACME

El proxy ACME permite a los clientes internos solicitar certificados de una CA pública (Let's Encrypt, ZeroSSL, etc.) a través de UCM, sin acceso directo a Internet. UCM actúa como intermediario, gestionando los desafíos DNS-01 y reenviando las solicitudes a la CA upstream.

### Cuándo usar el modo proxy
- Servidores internos sin acceso directo a Internet
- Gestión centralizada de desafíos DNS-01 a través de los proveedores DNS configurados en UCM
- Auditoría y seguimiento de todas las emisiones de certificados públicos

### Diálogo de configuración
**Configurar el proxy**, en cualquier vista del cliente ACME, configura el proxy en cuatro pasos; el botón de cada uno dice lo que guarda, así que cerrar conserva lo guardado:
1. **Proveedor DNS**: un proveedor existente, o uno nuevo, creado y luego probado
2. **Dominios**: cada zona nueva se prueba con ese proveedor y luego se añade
3. **Cuenta de la CA de origen**: una cuenta existente, o una nueva desde un preajuste (Let's Encrypt, ZeroSSL, Google Trust Services, HARICA u otra CA), probada, registrada en la CA y puesta en el proxy
4. **Clientes**: la URL del directorio del proxy y configuraciones para copiar de certbot, acme.sh y Traefik

### Configuración
1. Abra **ACME**, vista **Ajustes del cliente**
2. Desplácese hasta la sección **Proxy ACME**
3. Seleccione una **Cuenta CA de origen** de **Autoridades de certificación (CA)** (Let's Encrypt, Actalis, ZeroSSL, URL de directorio personalizada, EAB)
4. Haga clic en **Probar conexión** para verificar la conectividad con la CA upstream
5. Registre la cuenta upstream si es necesario (email + **Registrar cuenta**)
6. UCM registra automáticamente una cuenta en la primera solicitud proxy si aún no lo está

### Rutas proxy dedicadas (multi-CA)
Cada cuenta de CA externa puede exponer su propio endpoint proxy ACME:

1. Abra la vista **CA de origen**
2. Edite o cree una cuenta de CA
3. Active **Exponer vía proxy ACME**
4. Defina una **Ruta del proxy (slug)** única: p. ej. \`actalis-production\`, \`letsencrypt-staging\`
5. Guarde: la URL aparece en la sección proxy y en la ficha de la cuenta

Los clientes usan:
\`\`\`
https://your-ucm-server:8443/acme/proxy/<slug>/directory
\`\`\`

La ruta predeterminada heredada sigue disponible para la cuenta seleccionada en los ajustes del proxy:
\`\`\`
https://your-ucm-server:8443/acme/proxy/directory
\`\`\`

Slugs reservados (no se pueden usar): \`directory\`, \`new-order\`, \`challenge\`, \`acct\`, etc.

### Gestión de cuentas
- La **insignia de estado de cuenta** muestra si UCM está registrado con la CA upstream
- Cada cuenta de CA conserva su propio registro upstream: al cambiar de cuenta upstream se usa el de esa cuenta, registrado en la primera solicitud proxy si hace falta
- Use el botón **Restablecer cuenta** para borrar credenciales manualmente si es necesario
- **Probar conexión** verifica si el directorio upstream es accesible y si se requiere EAB

### Purga de certificados reemplazados
Cada renovación vía proxy importa un certificado nuevo en el inventario, por lo que los reemplazados se acumulan con el tiempo. El conmutador **Eliminar certificados reemplazados** (ajustes del proxy) limpia automáticamente: cuando un pedido proxy finaliza, se eliminan los certificados importados previamente por pedidos proxy para **exactamente el mismo conjunto de dominios**.

- **Los certificados revocados siempre se conservan**: el registro de revocación permanece intacto
- Los certificados no emitidos a través del proxy nunca se tocan
- Desactivado por defecto

### Uso del proxy
Dirija sus clientes ACME internos al directorio proxy de la CA objetivo.

**URL por slug** (recomendado con varias CA expuestas):
\`\`\`
https://your-ucm-server:8443/acme/proxy/<slug>/directory
\`\`\`

**URL predeterminada** (usa la cuenta seleccionada en los ajustes del proxy):
\`\`\`
https://your-ucm-server:8443/acme/proxy/directory
\`\`\`

Ejemplo con certbot (reemplace \`<slug>\` por el slug de su CA):
\`\`\`
certbot certonly \\
  --server https://your-ucm-server:8443/acme/proxy/<slug>/directory \\
  --preferred-challenges dns-01 \\
  --authenticator manual \\
  --manual-auth-hook /bin/true \\
  --manual-cleanup-hook /bin/true \\
  --non-interactive --agree-tos -m you@example.com \\
  -d subdomain.example.com
\`\`\`

> 💡 Las credenciales EAB de la cuenta de CA upstream son distintas de las del cliente: autentican UCM ante la CA upstream, no sus clientes ante UCM. Defínalas en esa cuenta en **Autoridades de certificación (CA)**.

> ⚠ Requisito: el dominio (o un dominio padre que cubra los subdominios) debe estar configurado en los Dominios de ACME con un proveedor DNS. El proxy solo admite dns-01.

> ⚠ Evite solicitudes simultáneas para el mismo FQDN (Certbot + interfaz de UCM): el segundo registro TXT puede sobrescribir el primero.

Los errores de la CA upstream llegan al cliente con su tipo ACME, estado y Retry-After (un límite de tasa es un 429 \`rateLimited\`, no un fallo del proxy). Un perfil, \`notBefore\` y \`notAfter\` se pasan upstream; un perfil que la CA upstream no lista se rechaza con \`invalidProfile\`. Cuando el proveedor DNS rechaza el registro TXT, el desafío no se envía upstream y el pedido pasa a inválido, con el mensaje del proveedor en los registros. Cuando la CA upstream rechaza la respuesta al desafío, o responde con un 5xx o con nada y la autorización no muestra el desafío como tomado, el pedido también pasa a inválido de forma definitiva con el error upstream y sus registros TXT se eliminan, de modo que el siguiente pedido del cliente se valida de nuevo. Una CSR que no nombra exactamente los identificadores del pedido se rechaza con \`badCSR\` antes de llegar a la CA upstream (v2.252).

> ℹ️ En despliegues de laboratorio / autofirmados, añada \`--no-verify-ssl\` a Certbot.

### DNS UPDATE (RFC 2136)
Los clientes que solo pueden usar un solucionador rfc2136 estándar también pueden usar el proxy ACME. Envían la actualización DNS a UCM, y UCM crea el registro TXT con su propio proveedor DNS.

#### Configuración
1. Active **Exponer vía proxy ACME** en la cuenta de CA y defina una ruta de proxy (vea arriba)
2. En la sección **Proxy ACME**, defina el **Puerto del listener DNS UPDATE** (0 lo desactiva, de 1024 a 65535). Reinicie UCM para aplicarlo
3. Haga que el puerto sea accesible solo desde la red interna. Para el puerto 53, redirija ese puerto al listener en Docker o Kubernetes, o con el cortafuegos
4. En la tarjeta de la cuenta de CA, haga clic en **Claves DNS UPDATE (RFC 2136)** y después en **Nueva clave**
5. Elija un algoritmo (hmac-sha256 por defecto) y, si hace falta, una credencial EAB
6. Copie el secreto y el fragmento de configuración para su cliente. UCM muestra el secreto una sola vez

#### Qué acepta UCM
- Solo registros TXT bajo \`_acme-challenge\` con el valor que UCM espera para el pedido
- UCM siempre responde NOERROR a una eliminación
- Una clave funciona para la cuenta proxy a la que pertenece. Con un vínculo EAB, solo funciona para los pedidos de la cuenta ACME registrada con esa credencial
- Revoque una clave para detenerla de inmediato. Elimine una clave revocada para quitarla

#### Notas sobre los clientes
- **Algoritmo**: UCM rechaza los valores por defecto de muchos clientes (HMAC-MD5, hmac-sha1). Defina hmac-sha256 (o sha512) en cada cliente
- **certbot**: \`dns_rfc2136_server\` debe ser una dirección IP. Defina \`dns_rfc2136_algorithm = HMAC-SHA256\`
- **lego**: defina \`DNSUPDATE_TSIG_ALGORITHM\`. El valor por defecto es hmac-sha1. Use \`--dns.propagation-wait\` si lego no ve la zona pública
- **cert-manager**: admite solo HMACSHA256 y HMACSHA512, no sha384. Encuentra la zona con sus resolutores recursivos: defina \`--dns01-recursive-nameservers\` con un resolutor que vea la zona pública
- **acme.sh**: use \`dns_nsupdate\` con \`NSUPDATE_KEY\` apuntando al archivo de clave BIND. Use \`--dnssleep\` si fallan las comprobaciones del DNS público
- **win-acme**: siempre envía la actualización al puerto 53 (\`--serverport\` se usa como tiempo de espera), así que redirija el puerto 53 al listener de UCM. Calcula hmac-sha384 de forma incorrecta: use sha256
- **Posh-ACME**: \`DDNSNameserver\` es obligatorio. Sin él, nsupdate envía la actualización al MNAME de la zona en el puerto 53

Ejemplo (acme.sh):
\`\`\`
export NSUPDATE_SERVER="ucm.example.com"
export NSUPDATE_SERVER_PORT="8053"
export NSUPDATE_KEY="/etc/ucm-tsig.key"
acme.sh --issue --dns dns_nsupdate --server https://ucm.example.com/acme/proxy/<slug>/directory -d www.example.com --dnssleep 30
\`\`\`

> ⚠ Use el listener solo en la red interna. No lo publique en Internet.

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
4. **Primera disponible**: solo si ningún paso anterior eligió una CA, la primera CA capaz de firmar (clave privada, en línea, no revocada)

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
Un cliente revoca con la clave de su cuenta o con la propia clave del certificado, y el certificado que envía debe coincidir byte a byte con el almacenado: un número de serie solo nunca basta. Una cuenta que posee autorizaciones válidas y no expiradas para cada nombre y dirección IP de un certificado emitido por este servidor ACME también puede revocarlo, quienquiera que lo haya pedido; las autorizaciones concedidas por aprobación automática no cuentan. Solo una clave RSA o EC P-256, P-384 o P-521 puede firmar una solicitud ACME, por lo que un certificado ML-DSA, EdDSA o Brainpool se revoca con la cuenta que lo pidió; UCM lo indica en el rechazo.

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
1. Actívelo en **ACME → ACME Local → Validación DNS persistente** (desactivado por defecto).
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
