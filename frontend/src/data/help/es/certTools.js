export default {
  helpContent: {
    title: 'Herramientas de certificados',
    subtitle: 'Decodificar, convertir y verificar certificados',
    overview: 'Un conjunto de herramientas para trabajar con certificados, CSR y claves. Decodifique certificados para inspeccionar su contenido, convierta entre formatos, verifique puntos de conexión SSL remotos y compruebe la correspondencia de claves.',
    sections: [
      {
        title: 'Disposición de la página',
        content: 'El índice de la izquierda lista las cinco herramientas; la herramienta elegida se muestra en su marco. Su botón la ejecuta en la línea situada bajo los campos, que indica entonces el resultado; el detalle sigue debajo. Un archivo se lee con Elegir un archivo… bajo cada campo PEM.',
        items: [
          { label: 'Cambiar de herramienta', text: 'Elegir otra herramienta borra el resultado de la anterior' },
          { label: 'Enlaces', text: 'Un enlace a /tools?tab=<herramienta> (ssl-checker, csr-decoder, cert-decoder, key-matcher, converter) abre esa herramienta' },
        ],
      },
      {
        title: 'Herramientas disponibles',
        items: [
          { label: 'Verificador SSL', text: 'Conectar a un host remoto, o a una lista de hosts, 4 a la vez, e inspeccionar el certificado que presenta cada uno y la cadena que envía; guardar el certificado (PEM o DER, la cadena en PEM) o importarlo en UCM, de un host o de toda la lista a la vez. Requiere admin:system, como el descubrimiento de red' },
          { label: 'Decodificador CSR', text: 'Pegar una CSR en formato PEM para ver su sujeto, SAN e información de clave' },
          { label: 'Decodificador', text: 'Pegar un certificado o una cadena completa para inspeccionar su sujeto, emisor, validez, clave, SAN, usos de clave y huellas, con los certificados que lo acompañan debajo; guardarlo o importarlo como en el verificador SSL. CDP, AIA y políticas no se muestran' },
          { label: 'Comparador de claves', text: 'Verificar que un certificado, una CSR y una clave privada se corresponden' },
          { label: 'Convertidor', text: 'Convertir entre los formatos PEM, DER, PKCS#12 y PKCS#7' },
        ]
      },
      {
        title: 'Detalles del convertidor',
        items: [
          'Conversión PEM ↔ DER',
          'PEM → PKCS#12 con contraseña y cadena completa',
          'PKCS#12 → extracción PEM',
          'PEM → PKCS#7 (P7B) agrupación de la cadena',
        ]
      },
    ],
    tips: [
      'El Verificador SSL admite puertos personalizados: úselo para comprobar cualquier servicio TLS',
      'El campo Protocolo abre STARTTLS antes de leer el certificado de un servidor de correo, de directorio o de archivos: Automático lo hace en los puertos 25 y 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) y 21 (FTP); elija el protocolo para un servicio así en otro puerto',
      'El Comparador de claves compara las claves públicas, ML-DSA incluida: una clave privada ML-DSA debe incluir su semilla, y un archivo de clave que solo contiene la forma expandida se rechaza',
      'El Convertidor conserva la cadena completa de certificados al crear un PKCS#12',
      'Los decodificadores nombran una clave poscuántica con su nivel de seguridad NIST, p. ej. ML-DSA-65 (nivel 3), sin tamaño en bits',
      'UCM aún no puede escribir una clave ML-DSA en un PKCS#12 ni en un JKS: expórtela en PEM con la clave privada',
    ],
  },
  helpGuides: {
    title: 'Herramientas de certificados',
    content: `
## Descripción general

Un conjunto de herramientas para inspeccionar, convertir y verificar certificados sin salir de UCM.

## Verificador SSL

Inspeccionar el certificado SSL/TLS de un servidor remoto. El verificador abre una conexión hacia cualquier host y puerto, por lo que solo se ofrece con el permiso **admin:system**, como el descubrimiento de red; se rechazan las direcciones de bucle local y de metadatos de la nube.

1. Introduzca un **host** por línea (por ejemplo, \`google.com\`): un host, \`host:puerto\`, \`[IPv6]:puerto\` o una URL https, tantos como sea necesario; bajo el campo, su número y la duración máxima de la verificación si ninguno responde (15 segundos por host, 4 hosts a la vez)
2. Opcionalmente cambie el **puerto** (por defecto: 443), usado para una línea que no indica ninguno
3. Haga clic en **Verificar SSL**; una lista que alcanza el límite de solicitudes de UCM espera el tiempo que da el servidor, todas sus verificaciones juntas, y luego vuelve a intentar el host; un host de una lista que el servidor, demasiado ocupado, no verificó se vuelve a intentar, hasta que el servidor lleve un minuto sin responder a ningún host. Estas esperas se suman al tiempo mostrado, y **Detener** les pone fin

**Protocolo** indica lo que se intercambia antes de TLS, para cada host de la lista: **Automático** abre STARTTLS en los puertos 25 y 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) y 21 (FTP) y usa TLS directo en cualquier otro puerto; **TLS directo**, SMTP, IMAP, POP3, LDAP o FTP impone uno. STARTTLS no envía credenciales y cuenta en los 15 segundos por host; un servidor que no lo ofrece, o lo rechaza, se indica con su protocolo. El resultado muestra el protocolo usado.

Los resultados incluyen:
- Sujeto y emisor del certificado
- Fechas de validez
- SAN (nombres alternativos del sujeto)
- Tipo y tamaño de clave
- Versión del protocolo TLS

A continuación se muestra la cadena que presentó el servidor, desde su certificado, cada uno seguido de su emisor sea cual sea el orden de envío; se muestra tal como se presentó, sin verificarla.

**Guardar el certificado** conserva lo leído, sin volver a conectarse:
- **Descargar**: PEM o DER del certificado del servidor; con **Incluir la cadena**, el PEM contiene también los certificados de CA de su ruta de emisión, en ese orden, sin la raíz autofirmada (el otro extremo ya tiene sus anclas de confianza, RFC 8446 §4.4.2)
- **Importar en UCM** (permiso **write:certificates**): el certificado del servidor va a Certificados mediante la importación habitual, que nunca reemplaza uno ya guardado; con **Incluir la cadena**, los certificados de CA de esa ruta, raíz incluida, van al almacén de confianza (permiso **write:truststore**). Los demás certificados que envió el servidor no se guardan ni se importan. Un rechazo (duplicado, permiso) se muestra junto a su certificado

Con varios hosts, se verifican 4 al mismo tiempo, en el orden de la lista, cada uno por la misma ruta y con los mismos controles de dirección que un host solo; mientras se verifican, el progreso indica el tiempo máximo restante, y **Detener** deja terminar las verificaciones en curso y no verifica los siguientes. Una tabla los resume (host, estado, caducidad, emisor, error) y cada fila verificada se abre sobre su resultado completo, con sus propios **Descargar** e **Importar en UCM**. Una línea que no se puede verificar (URL http, puerto fuera de 1 a 65535) se señala antes de cualquier verificación; un host indicado dos veces se verifica una sola vez. Un host solo muestra su resultado como antes.

Una vez terminada o detenida la lista, **Guardar los certificados de la lista** se aplica a cada host que devolvió un certificado, con su propio **Incluir la cadena**. **Descargar ssl-certificates.zip** construye en el navegador un ZIP con un PEM por host (\`host_puerto.pem\`, o \`host_puerto-fullchain.pem\` con la cadena; un nombre que ya usa otro archivo, sin distinguir mayúsculas, recibe \`-2\`). **Importar en UCM** abre primero una confirmación: cuántos certificados se importarán, cuáles van a las Autoridades de certificación y cuáles no se envían sin **write:cas**, y, con la cadena y **write:truststore**, cada CA distinta destinada al almacén de confianza (nombre, raíz autofirmada o no, huella SHA-256, número de hosts que la presentan). La cadena se establece por nombres, sin verificar ninguna firma, y una raíz añadida al almacén de confianza se convierte en ancla de confianza: compare esas huellas con una fuente de confianza. Nada se envía antes de esa confirmación; después cada certificado se envía una vez, uno tras otro, por las rutas de la importación individual (un certificado o una CA que comparten dos hosts se envía una vez, y cada host conserva su fila en el informe), se espera el límite de solicitudes, y **Detener**, o salir de la página, ya no envía nada. El informe da para cada elemento su host, destino, resultado y el motivo del servidor; «Ya guardado» se cuenta aparte y no es un fallo, así que importar de nuevo una lista termina sin error. No se inicia ninguna verificación durante la importación.

**Conservar los resultados actuales**, ofrecido en cuanto se muestra una lista y desmarcado por defecto, añade la verificación siguiente a esa lista en lugar de sustituirla: un host nuevo se añade al final, un host ya presente (mismo nombre sin importar mayúsculas ni un punto final, mismo puerto) se vuelve a verificar en su propia fila, que recibe un panel de guardado nuevo. Una fila presente que **Detener** deja sin volver a verificar conserva su resultado anterior; el progreso cuenta los hosts de esta verificación, la línea de resultado toda la lista.

## Decodificador CSR

Analizar y mostrar el contenido de una CSR:

1. Pegue una CSR en formato PEM
2. Haga clic en **Decodificar**

Muestra: sujeto, SAN, algoritmo de clave, tamaño de clave, algoritmo de firma.

## Decodificador de certificados

Analizar y mostrar los detalles de un certificado:

1. Pegue un certificado, una cadena completa o un paquete PKCS#7 en formato PEM, o elija un archivo (DER, PKCS#7, PKCS#12 sin contraseña)
2. Haga clic en **Decodificar**

Muestra: sujeto, emisor, SAN, validez, número de serie, uso de clave, identificador de clave de la autoridad (con el emisor y el número de serie del certificado de la CA cuando los lleva), huellas digitales.

Se leen todos los certificados indicados, 32 como máximo. El certificado decodificado es el que no emite ninguno de los demás; los demás se listan debajo, primero su ruta de emisión (el emisor de cada uno por su nombre, un certificado de CA preferido a otro del mismo nombre), luego el resto en el orden indicado. La lista no se verifica.

**Guardar el certificado** funciona como en el verificador SSL; **Incluir la cadena** solo se ofrece cuando se indicó más de un certificado. Antes de importar, la página dice adónde va el certificado: un certificado de CA va a las Autoridades de certificación, sin clave privada salvo si completa una solicitud que lo espera en UCM, cuya clave toma entonces (la página lo indica), y requiere el permiso **write:cas**; cualquier otro va a Certificados. De un PKCS#12 solo se importa el certificado, nunca su clave privada.

## Comparador de claves

Verificar que un certificado, una CSR y una clave privada se corresponden:

1. Pegue el PEM del **certificado**
2. Pegue el PEM de la **clave privada** (opcionalmente cifrada: indique la contraseña)
3. Opcionalmente pegue el PEM de la **CSR**
4. Haga clic en **Comparar claves**

UCM compara las claves públicas (RSA, EC, EdDSA, ML-DSA). Una coincidencia confirma que forman un par válido. Una clave privada ML-DSA debe incluir su semilla: un archivo de clave que solo contiene la forma expandida se rechaza.

## Claves poscuánticas

Los decodificadores y el Verificador SSL nombran una clave **ML-DSA** o **SLH-DSA** con su nivel de seguridad NIST, p. ej. *ML-DSA-65 (nivel 3)*. Estas claves no tienen tamaño en bits. UCM aún no puede escribir una clave ML-DSA en un PKCS#12 ni en un JKS, por lo que el diálogo de exportación las desactiva: exporte en PEM con la clave privada.

## Convertidor

Convertir entre formatos de certificados y claves:

### PEM → DER
Convierte un PEM codificado en Base64 a formato binario DER.

### PEM → PKCS#12
Crea un archivo P12/PFX protegido con contraseña a partir de:
- PEM del certificado
- PEM de la clave privada
- Certificados de cadena opcionales
- Contraseña para el archivo P12

### PKCS#12 → PEM
Extrae el certificado, la clave y la cadena de un archivo P12:
- Suba el archivo P12
- Introduzca la contraseña
- Descargue los componentes PEM extraídos

### PEM → PKCS#7
Agrupa varios certificados en un solo archivo P7B (sin claves).

> 💡 El convertidor conserva la cadena completa de certificados al crear archivos PKCS#12.
`
  }
}
