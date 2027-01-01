export default {
  helpContent: {
    title: 'Certificados públicos',
    subtitle: 'Certificados de autoridades externas',
    overview: 'UCM solicita y renueva certificados de cualquier autoridad RFC 8555 (Let\'s Encrypt, ZeroSSL, HARICA…), y su proxy los obtiene para sus propios clientes ACME. Los certificados que firman sus CA por ACME están en Servidor ACME.',
    sections: [
      {
        title: 'Pestañas',
        items: [
          { label: 'Pestañas', text: 'La línea de estado bajo el título dice si la renovación está activa, la cuenta de CA predeterminada, la dirección del proxy cuando una cuenta lo atiende y la última operación. Las pestañas dan acceso a los pedidos, las cuentas de CA, los proveedores DNS, los dominios, el proxy, los certificados obtenidos y, al final, la configuración. La dirección conserva la vista (?tab=)' },
          { label: 'Primer uso', text: 'Mientras no hay nada configurado, la página propone Configurar el proxy y Solicitar certificado en lugar de listas vacías' },
          { label: 'Configuración', text: 'La renovación, el tipo de clave y los resolvers DNS-01 forman un solo formulario guardado en una sola solicitud; el proxy tiene el suyo en Proxy ACME' },
        ]
      },
      {
        title: 'Cliente ACME',
        items: [
          { label: 'Cliente', text: 'Solicita certificados de cualquier CA ACME, Let\'s Encrypt, ZeroSSL, HARICA o personalizada' },
          { label: 'Pedidos del cliente', text: 'Los pedidos del cliente tienen su propia vista, con indicadores por estado, los fallos de renovación en la fila y su detalle con las acciones que permite su estado' },
          { label: 'Cuentas de CA', text: 'Una o varias cuentas por CA, varias cuentas pueden compartir la misma URL de directorio (p. ej. dos cuentas de Let\'s Encrypt para separación administrativa); una URL de directorio vacía equivale a Let\'s Encrypt Production' },
          { label: 'Servidor personalizado', text: 'Establece una URL de directorio ACME personalizada para usar cualquier CA compatible con RFC 8555' },
          { label: 'EAB', text: 'Soporte de External Account Binding para CAs que requieren pre-registro (ZeroSSL, HARICA, etc.)' },
          { label: 'Tipos de clave', text: 'RSA-2048, RSA-4096, ECDSA P-256, ECDSA P-384, Brainpool P-256 o P-384, ML-DSA-44, ML-DSA-65 o ML-DSA-87 para claves de certificado; ML-DSA no se ofrece en una compilación que no lo incluya ni en modo FIPS cuando el módulo FIPS no lo aprueba. Un valor predeterminado configurado que esta instancia no puede generar hace fallar el pedido en lugar de recurrir a RSA-2048 (v2.248)' },
          { label: 'Clave reutilizada en modo FIPS', text: 'Reutilizar la clave de un certificado de origen se rechaza cuando el modo FIPS no aprueba esa clave, ML-DSA incluido (v2.248)' },
          { label: 'Claves de cuenta', text: 'Algoritmos ES256 (P-256), ES384 (P-384), RS256 o poscuánticos ML-DSA-44, 65 y 87 para claves de cuenta ACME. De las claves ML-DSA, Let\'s Encrypt solo acepta ML-DSA-44. Cambiar la clave, en el menú ⋯ de una cuenta registrada, la reemplaza en la CA sin abrir otra cuenta' },
          { label: 'Proveedores DNS', text: 'Configura proveedores de desafío DNS-01 (Cloudflare, Route53, Tencent DNSPod, Plesk, etc.). Plesk usa su API XML; se puede desactivar Verify TLS Certificate para un panel autofirmado y añadir un retardo de propagación DNS' },
          { label: 'Custom Command', text: 'Tipo de proveedor DNS que ejecuta un hook instalado por el administrador del host en /etc/ucm/dns-hooks para crear/eliminar registros TXT, los detalles del registro se pasan mediante las variables de entorno DOMAIN, RECORD_NAME, RECORD_VALUE, TTL, ACTION. El comando nombra el archivo del hook (sin ruta) y luego sus argumentos; sin shell, tiempo límite configurable' },
          { label: 'Dominios', text: 'Mapea dominios a proveedores DNS para validación automática' },
          { label: 'DNS manual', text: 'El pedido muestra el registro TXT que hay que crear y espera, mientras la CA mantenga abierto el pedido. Haga clic en He añadido el registro cuando esté creado: UCM lo comprueba y lleva el pedido hasta su certificado' },
          { label: 'HTTP-01', text: 'UCM sirve el archivo de desafío de sus pedidos pendientes en /.well-known/acme-challenge/ en el puerto del protocolo HTTP (8080 por defecto): redirija esa ruta desde el puerto 80 del dominio hacia UCM. Verificar comprueba primero el archivo, y los pedidos HTTP-01 se renuevan automáticamente' },
          { label: 'Renovación in situ (v2.251)', text: 'Una renovación conserva el id y el refid del certificado, de modo que la vinculación HTTPS, las vinculaciones de despliegue y los webhooks lo siguen. Los certificados que renovaciones anteriores importaron como filas nuevas permanecen en el inventario: archívelos o elimínelos a mano' },
          { label: 'Pedidos interrumpidos (v2.251)', text: 'Un pedido que un reinicio dejó en procesamiento vuelve a pendiente con un mensaje, listo para Verificar desafío, en unos 15 minutos. Un certificado que la CA emitió antes de un reinicio o de una importación fallida se recupera con Verificar estado, la finalización o la siguiente renovación' },
          { label: 'Pedidos pendientes obsoletos (v2.251)', text: 'La tarea de renovación elimina los pedidos pendientes desde hace más de 7 días cuyo pedido en la CA ha expirado, o cuya expiración se desconoce, junto con sus registros TXT, y audita cada eliminación. Los registros TXT de un pedido cuya validación falló se eliminan cuando pasa a inválido' },
          { label: 'Lista de pedidos (v2.251)', text: 'La pestaña de pedidos de Let\'s Encrypt carga todos los pedidos, hasta 5000, de cuatro en cuatro páginas, y reintenta una página rechazada con 429 tras su Retry-After. Si aún falta una página, se muestran los pedidos obtenidos con un aviso de que la lista es parcial' },
          { label: 'Fallos de renovación (v2.251)', text: 'Un pedido muestra su número de renovaciones fallidas, con el último error y su fecha. Tras 5 renovaciones programadas fallidas se reintenta una vez al día, y cada fallo, también los manuales, emite el evento acme_order.renewal_failed' },
          { label: 'Renovación automática por pedido (v2.251)', text: 'Un pedido seleccionado muestra un interruptor de Renovación automática que detiene o reanuda su renovación. Eliminar un certificado después de revocarlo desactiva la renovación de su pedido, con un mensaje' },
          { label: 'Proveedor DNS por pedido (#495)', text: 'Un pedido DNS-01 seleccionado ofrece elegir el proveedor DNS (el manual incluido), y los pedidos marcados en la lista pasan juntos a otro con Cambiar el proveedor DNS, cada pedido evaluado por separado. La próxima renovación usa el nuevo proveedor; un pedido de proxy, la renovación de otro pedido, un pedido HTTP-01 y un pedido en curso se rechazan' },
          { label: 'Solicitud rechazada por la CA (#534)', text: 'Cuando la CA rechaza la solicitud de certificado, el pedido muestra Solicitud rechazada con la respuesta de la CA y el tipo de clave enviado. Si la causa es la clave, Elegir otra clave termina el mismo pedido, o su renovación, sin volver a validar los dominios. UCM nunca cambia la clave por su cuenta. Cuando la respuesta puede tener otra causa distinta de la clave, Volver a enviar la misma solicitud conserva la clave. Las CA públicas suelen rechazar las claves Brainpool y ML-DSA' },
          { label: 'Solicitud de certificado (#534)', text: 'El detalle de un pedido muestra su clave y la CSR enviada a la CA, para copiarla o descargarla en PEM o DER' },
          { label: 'Certificado y clave (#534)', text: 'Una vez emitido, el pedido muestra su certificado en PEM, para copiarlo; la cadena está en el archivo descargado. Copiar clave pone la clave privada en el portapapeles sin mostrarla, solo por HTTPS; Descargar con clave la guarda con el certificado. Ambas requieren el derecho a exportar claves privadas (read:private_keys), quedan en el registro de actividad y no aparecen si UCM no tiene la clave' },
          { label: 'Una renovación a la vez (v2.251)', text: 'Una renovación o finalización bloquea su pedido: una segunda iniciada mientras tanto recibe un 409 y el planificador omite el pedido' },
          { label: 'Cuenta o proveedor ausente (v2.251)', text: 'Un pedido cuya cuenta de CA se eliminó, cuyo proveedor DNS está desactivado o que reutiliza la clave de un certificado eliminado se detiene antes de llegar a la CA con un mensaje que indica qué hacer. Se rechaza (409) eliminar o desactivar una cuenta de CA mientras pedidos emitidos se renueven a través de ella' },
          { label: 'Claves comprometidas (v2.251)', text: 'Una clave revocada como comprometida, sea cual sea la CA que emitió su certificado, se rechaza (409) en la solicitud y antes de que una renovación abra un pedido, incluso después de eliminar ese certificado. Un certificado aún válido con esa clave no se renueva: emita otro, despliéguelo y revóquelo después' },
          { label: 'Revocación en la CA', text: 'Revocar un certificado obtenido por ACME (por el cliente, o por el proxy bajo una cuenta upstream que UCM posee) lo revoca también en esa CA, ya sea que se revoque solo, en bloque, por una solicitud aprobada, como certificado de usuario, junto con la inscripción o el usuario al que pertenece, como miembro relacionado de un par, o por su clave en el propio servidor ACME de UCM. Si la CA no lo confirma, la revocación queda pendiente y la tarea de renovación la reenvía; una suspensión permanece en UCM, pues ACME no la tiene. Si ninguna cuenta de UCM puede hablar en su nombre, permanece local y un aviso indica revocarlo directamente con la CA. El motivo se envía cuando es keyCompromise, affiliationChanged, superseded, cessationOfOperation o privilegeWithdrawn' },
          { label: 'Revocar al renovar (v2.251)', text: 'Con Revocar certificado antiguo tras renovación activado (Servidor ACME, Configuración › Política de renovación), la versión anterior se revoca, allí y aquí, cuando sus despliegues usan la nueva, o de inmediato cuando ningún despliegue puede demostrarlo. Desactivado, se conserva hasta que finalice. La CA recibe el motivo local cuando es keyCompromise, affiliationChanged, superseded o cessationOfOperation, y ninguno en los demás casos. La tarea de renovación reintenta una revocación fallida hasta que el certificado expira, y emite acme_order.revocation_failed' },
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
        title: 'Proxy ACME',
        items: [
          { label: 'Configurar el proxy', text: 'Configurar el proxy lo hace en cuatro pasos: un proveedor DNS (creado y luego probado), sus zonas (cada una probada y luego añadida), una cuenta de CA de origen (existente, o creada desde un preajuste: Let\'s Encrypt por defecto, ZeroSSL, Google Trust Services, HARICA, otra CA; probada, creada, registrada y luego puesta en /acme/proxy/directory o en su propia ruta), y por último la URL del proxy y las configuraciones de certbot, acme.sh y Traefik para copiar. El botón de cada paso dice lo que guarda: cerrar conserva lo guardado y la siguiente apertura lo retoma' },
          { label: 'Cuenta de CA de origen', text: 'Seleccione una de las cuentas de Cuentas de CA: su URL de directorio (Let\'s Encrypt, ZeroSSL, cualquier CA RFC 8555) y las credenciales EAB se definen en esa cuenta' },
          { label: 'Estado de cuenta', text: 'Muestra si UCM está registrado con la CA upstream. Las cuentas se registran automáticamente en la primera solicitud proxy' },
          { label: 'Probar conexión', text: 'Verifique la conectividad con la CA upstream y compruebe si se requieren credenciales EAB' },
          { label: 'Restablecer cuenta', text: 'Borre el registro upstream de la cuenta CA seleccionada para forzar un nuevo registro' },
          { label: 'Credenciales EAB', text: 'Credenciales External Account Binding para CAs que las requieren (p. ej. ZeroSSL, Google Trust), introducidas en la cuenta CA en Cuentas de CA' },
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
          { label: 'Claves', text: 'Cree claves para cada cuenta proxy en Cuentas de CA. Una clave puede vincularse a una credencial EAB: entonces solo funciona para los pedidos de la cuenta ACME registrada con esa credencial. UCM muestra el secreto una sola vez' },
          { label: 'Cambios aceptados', text: 'UCM acepta solo un registro TXT bajo _acme-challenge con el valor que espera para el pedido. Rechaza los demás cambios. Siempre responde NOERROR a una eliminación' },
          { label: 'Puerto y red', text: 'Defina el puerto del listener en la sección Proxy ACME (0 lo desactiva, de 1024 a 65535, requiere reinicio). Úselo solo en la red interna. Para usar el puerto 53, redirija ese puerto en Docker o Kubernetes, o con el cortafuegos' },
          { label: 'Algoritmos', text: 'hmac-sha256, hmac-sha384 y hmac-sha512. UCM rechaza md5 y sha1, los valores por defecto de muchos clientes: defina el algoritmo en cada cliente. cert-manager no admite sha384, y win-acme lo calcula de forma incorrecta' },
          { label: 'Descubrimiento de zona (SOA)', text: 'Los clientes piden el registro SOA para encontrar la zona, y UCM lo responde. win-acme envía en su lugar actualizaciones de prueba, y siempre usa el puerto 53' },
          { label: 'Comprobaciones DNS del cliente', text: 'Algunos clientes comprueban el registro TXT en el DNS público antes de continuar (lego, cert-manager, acme.sh). Necesitan un resolutor que vea la zona pública, o un tiempo de espera: --dns.propagation-wait (lego), --dnssleep (acme.sh), --dns01-recursive-nameservers (cert-manager)' },
        ]
      },
      {
        title: 'Resolutores DNS personalizados (DNS-01)',
        items: [
          { label: 'Modo', text: 'Configuración → Resolvers DNS-01: Automático (los indicados, autoritativos, públicos, luego el del sistema), Solo el resolver del sistema o Solo los resolvers indicados. Los modos restringidos nunca consultan resolutores públicos, para redes que los bloquean' },
          { label: 'Split-horizon', text: 'Útil cuando su servidor autoritativo es interno pero la vista pública se cachea en otro lugar' },
          { label: 'Registros obsoletos', text: 'Evita el caching de resolutores públicos durante renovaciones automáticas rápidas' },
          { label: 'Entradas host:port', text: 'IP separadas por comas con un puerto opcional (127.0.0.1:5353, [2001:db8::53]:5300), cada resolutor conserva su propio puerto: p. ej. un BIND solo en loopback o un dnsmasq en un puerto alternativo' },
        ]
      },
    ],
    tips: [
      'Use una URL de directorio personalizada para conectar con ZeroSSL, HARICA o cualquier CA RFC 8555',
      'Las credenciales EAB (Key ID + clave HMAC) las proporciona su CA al registrarse',
      'Las claves ECDSA P-256 ofrecen seguridad equivalente a RSA-2048 con un tamaño mucho menor',
      'Los dominios comodín (*.example.com) requieren validación DNS-01',
      'Cada cuenta CA conserva su propio registro upstream: al cambiar el proxy a otra cuenta se usa el de esa cuenta',
      'Use la URL del proxy con certbot: certbot certonly --server https://tu-servidor:puerto/acme/proxy/directory',
    ],
    warnings: [
      'La validación de dominio es obligatoria: su servidor debe ser accesible o el DNS debe estar configurado',
      'La clave de una cuenta solo se reemplaza si ninguno de sus pedidos espera una validación: los desafíos de un pedido dependen de la clave',
    ],
  },
  helpGuides: {
    title: 'Certificados públicos',
    content: `
## Descripción general

UCM es también un cliente ACME: obtiene y renueva certificados de cualquier CA compatible con RFC 8555 (Let's Encrypt, ZeroSSL, HARICA o personalizada), y su proxy los obtiene para sus propios clientes. Los certificados que firman sus CA por ACME están en el capítulo **Servidor ACME**.

## Cliente ACME

### Ajustes del cliente
Gestione la configuración de su cliente ACME:
- **Entorno**: Staging (pruebas) o Producción (certificados reales)
- **Email de contacto**: Requerido para el registro de cuenta
- **Renovación automática**: Renueva automáticamente los certificados antes de su expiración
- **Tipo de clave de certificado**: RSA-2048, RSA-4096, ECDSA P-256, ECDSA P-384, Brainpool P-256 o P-384, ML-DSA-44, ML-DSA-65 o ML-DSA-87. ML-DSA no se ofrece en una compilación que no lo incluya ni en modo FIPS cuando el módulo FIPS no lo aprueba. Un tipo configurado que esta instancia no puede generar hace fallar el pedido en lugar de recurrir a RSA-2048
- **Algoritmo de clave de cuenta**: ES256, ES384, RS256 o poscuántico ML-DSA-44, 65 y 87 para la firma de cuenta ACME. De las claves ML-DSA, Let's Encrypt solo acepta ML-DSA-44
- **Renovación in situ** (v2.251): una renovación conserva el id y el refid del certificado, de modo que su vinculación HTTPS, sus vinculaciones de despliegue y sus webhooks lo siguen
- **Renovaciones fallidas** (v2.251): la lista de pedidos muestra el número de fallos y el último error; tras 5 renovaciones programadas fallidas, un pedido se reintenta una vez al día. El interruptor **Renovación automática** de un pedido seleccionado detiene o reanuda su renovación
- **Lista de pedidos** (v2.251): se cargan todos los pedidos, de cuatro en cuatro páginas; si aún falta una página tras sus reintentos, se muestra un aviso de que la lista es parcial
- **Claves comprometidas** (v2.251): una clave revocada como comprometida se rechaza (409) en la solicitud y antes de que cualquier renovación abra un pedido
- **DNS manual**: el pedido muestra el registro TXT que hay que crear y espera, mientras la CA mantenga abierto el pedido. **Copiar los registros** los da todos a la vez, como líneas de zona BIND para importar en su DNS. Haga clic en **He añadido el registro** cuando esté creado: UCM lo comprueba y lleva el pedido hasta su certificado
- **Solicitud rechazada por la CA**: cuando la CA rechaza la solicitud de certificado, el pedido muestra **Solicitud rechazada** con la respuesta de la CA y el tipo de clave enviado. Si la causa es la clave, **Elegir otra clave** termina el mismo pedido, o su renovación, sin volver a validar los dominios. UCM nunca cambia la clave por su cuenta. Cuando la respuesta puede tener otra causa distinta de la clave, **Volver a enviar la misma solicitud** conserva la clave
- **Revocación en la CA**: Un certificado obtenido por ACME (por el cliente ACME, o por el proxy bajo una cuenta upstream que UCM posee) se revoca también en esa CA, ya sea que se revoque solo, en bloque, por una solicitud aprobada, como certificado de usuario, junto con la inscripción o el usuario al que pertenece, como miembro relacionado de un par, o por su clave en el propio servidor ACME de UCM. Si la CA no lo confirma, la revocación queda pendiente y la tarea de renovación la reenvía hasta que la CA lo confirme o el certificado expire; una suspensión permanece en UCM, pues ACME no la tiene. Si ninguna cuenta de UCM puede hablar en su nombre, la revocación permanece local y un aviso indica revocarlo directamente con la CA. El motivo se envía cuando es keyCompromise, affiliationChanged, superseded, cessationOfOperation o privilegeWithdrawn.

### Servidor ACME personalizado
Use cualquier CA compatible con RFC 8555, no solo Let's Encrypt:

| Proveedor CA | URL del directorio |
|---|---|
| **Let's Encrypt** | *(predeterminado, dejar vacío)* |
| **ZeroSSL** | \`https://acme.zerossl.com/v2/DV90\` |
| **HARICA** | \`https://acme-v02.harica.gr/acme/<token>/directory\` |
| **Google Trust** | \`https://dv.acme-v02.api.pki.goog/directory\` |

Establezca la URL del directorio de su CA como **URL del directorio ACME** de su cuenta en **Cuentas de CA**.

### Cuentas de CA
Gestione todas las cuentas de CA externas con las que UCM se registra:

- **Varias cuentas por CA permitidas**: varias cuentas pueden compartir la misma URL de directorio (p. ej. dos cuentas de Let's Encrypt con correos de contacto distintos para separación administrativa, útil con dns-persist-01). La fila de la cuenta, no la URL, es la identidad.
- **URL de directorio vacía**: equivale por defecto a Let's Encrypt Production.
- **Cuenta predeterminada**: se usa cuando una solicitud no selecciona ninguna cuenta de CA; las búsquedas por URL resuelven a la predeterminada.
- **Importar**: importe la clave privada de una cuenta existente al crearla: se aceptan los envoltorios PKCS#8, SEC1/X9.62 (\`BEGIN EC PRIVATE KEY\`) y PKCS#1 (\`BEGIN RSA PRIVATE KEY\`); el algoritmo se deriva automáticamente.
- **Cambiar la clave**: en el menú ⋯ de una cuenta registrada, reemplaza su clave en la CA (RFC 8555 §7.3.5), con el tipo de clave que elija; la cuenta, sus pedidos y sus certificados se conservan. Se rechaza mientras un pedido de la cuenta espera una validación, y si la CA no lo ofrece. Si se corta la conexión, UCM averigua qué clave tiene la CA y termina el cambio por sí mismo.
- **Endpoint proxy dedicado**: cada cuenta puede exponer \`/acme/proxy/<slug>/directory\` con su propio slug.

### External Account Binding (EAB)
Algunas CA requieren credenciales EAB para vincular su cuenta ACME con una cuenta existente en la CA:

1. Regístrese en el portal de su CA para obtener el **ID de clave EAB** y la **clave HMAC**
2. Introduzca ambos valores (**ID de clave EAB**, **Clave HMAC EAB**) en la cuenta de CA en **Cuentas de CA**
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
**Configurar el proxy** lo hace en cuatro pasos; el botón de cada uno dice lo que guarda, así que cerrar conserva lo guardado:
1. **Proveedor DNS**: un proveedor existente, o uno nuevo, creado y luego probado
2. **Dominios**: cada zona nueva se prueba con ese proveedor y luego se añade
3. **Cuenta de la CA de origen**: una cuenta existente, o una nueva desde un preajuste (Let's Encrypt, ZeroSSL, Google Trust Services, HARICA u otra CA), probada, registrada en la CA y puesta en el proxy
4. **Clientes**: la URL del directorio del proxy y configuraciones para copiar de certbot, acme.sh y Traefik

### Configuración
1. Abra **Certificados públicos**, vista **Proxy ACME**
2. Seleccione una **Cuenta CA de origen** de **Cuentas de CA** (Let's Encrypt, Actalis, ZeroSSL, URL de directorio personalizada, EAB)
3. Haga clic en **Probar conexión** para verificar la conectividad con la CA upstream
4. Registre la cuenta upstream si es necesario (email + **Registrar cuenta**)
5. UCM registra automáticamente una cuenta en la primera solicitud proxy si aún no lo está

### Rutas proxy dedicadas (multi-CA)
Cada cuenta de CA externa puede exponer su propio endpoint proxy ACME:

1. Abra la vista **Cuentas de CA**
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

> 💡 Las credenciales EAB de la cuenta de CA upstream son distintas de las del cliente: autentican UCM ante la CA upstream, no sus clientes ante UCM. Defínalas en esa cuenta en **Cuentas de CA**.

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

`
  }
}
