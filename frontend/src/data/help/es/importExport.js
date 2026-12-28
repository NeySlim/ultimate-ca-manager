export default {
  helpContent: {
    title: 'Importar y Exportar',
    subtitle: 'Migración de datos y copias de seguridad',
    overview: 'Importe certificados de fuentes externas y exporte sus datos PKI. La importación inteligente detecta automáticamente los tipos de archivo. La integración con OPNsense importa bajo demanda los certificados y CAs de un firewall.',
    sections: [
      {
        title: 'Importar',
        items: [
          { label: 'Importación inteligente', text: 'Suba cualquier archivo de certificado, UCM detecta automáticamente el formato (PEM, DER, P12, P7B), o un ZIP, TAR o TAR.GZ con esos archivos' },
          { label: 'Importación OPNsense', text: 'Conéctese a un firewall OPNsense e importe sus certificados y CAs, una vez por ejecución (sin sincronización continua)' },
        ]
      },
      {
        title: 'Exportar',
        items: [
          { label: 'Exportar certificados', text: 'Descarga masiva de certificados como paquete PEM o PKCS#7' },
          { label: 'Exportar CAs', text: 'Descarga masiva de certificados de CA y cadenas' },
        ]
      },
      {
        title: 'Integración OPNsense',
        items: [
          { label: 'Conexión', text: 'Indicar el host y el puerto de OPNsense, la clave API y el secreto API' },
          { label: 'Probar conexión', text: 'Verificar la conectividad antes de importar' },
          { label: 'Seleccionar elementos', text: 'Elegir qué certificados y CAs importar' },
        ]
      },
    ],
    tips: [
      'La importación inteligente maneja paquetes PEM con múltiples certificados en un solo archivo',
      'Pruebe la conexión de OPNsense antes de ejecutar una importación completa',
      'Los archivos PKCS#12 requieren la contraseña correcta para importar claves privadas',
      'Los certificados poscuánticos (ML-DSA, SLH-DSA) y las claves ML-DSA se importan en PEM o DER, y los certificados llevan una insignia Poscuántico; UCM aún no puede leer una clave ML-DSA de un archivo PKCS#12',
    ],
  },
  helpGuides: {
    title: 'Importar y Exportar',
    content: `
## Descripción general

Importe certificados de fuentes externas y exporte sus datos PKI para copias de seguridad o migración.

## Importación inteligente

El asistente de importación inteligente detecta automáticamente los tipos de archivo y los procesa:

### Formatos compatibles
- **PEM**: Certificados individuales o en paquete, CAs y claves; el texto antes o después de los bloques (como lo escribe \`openssl x509 -text\`) y una marca de orden de bytes se ignoran
- **DER**: Certificado, clave o CSR en formato binario
- **PKCS#12 (P12/PFX)**: Certificado + clave + cadena (requiere contraseña)
- **PKCS#7 (P7B)**: Cadena de certificados sin claves
- **ZIP, TAR, TAR.GZ**: Archivo comprimido con los archivos anteriores, en cualquier carpeta

Un archivo se rechaza al añadirlo si no contiene un bloque PEM, un valor DER (se ignoran los espacios, saltos de línea o bytes nulos que lo siguen) ni ese valor en base64 sin línea de encabezado, y no es un archivo comprimido. Cada importación admite hasta 1000 archivos y textos pegados, incluidos los de los archivos comprimidos, y 5 MB una vez descomprimidos. Un archivo o un bloque que no da nada se muestra como un error que nombra el archivo, o la posición del bloque en el texto pegado, y su motivo cuando se conoce (un PKCS#12 enviado sin su contraseña, por ejemplo).

### Archivos comprimidos
Cada archivo contenido se lee como si se hubiera añadido solo, y lleva el nombre del archivo comprimido y de su carpeta. La contraseña de un archivo comprimido abre las claves cifradas y los archivos PKCS#12 que contiene, no el propio archivo comprimido: si está cifrado, extráigalo antes. Un archivo comprimido dentro de otro se rechaza; los enlaces y los archivos que la importación no lee se nombran en una advertencia y se omiten. Los archivos comprimidos enviados también están limitados a 5 MB, y un archivo binario (DER, PKCS#12) cuenta por su tamaño en base64, un tercio más que en el disco.

### Cómo funciona
1. Haga clic en **Importar** o arrastre archivos a la zona de carga
2. UCM analiza cada archivo e identifica su contenido
3. Revise los elementos detectados (CAs, certificados, claves)
4. Haga clic en **Importar** para agregarlos a UCM

> 💡 La importación inteligente maneja paquetes PEM con múltiples certificados en un solo archivo. Distingue automáticamente las CAs de los certificados de entidad final.

### Certificados poscuánticos
Los certificados **ML-DSA** (FIPS 204) y **SLH-DSA** (FIPS 205) se importan en PEM o DER, al igual que las claves privadas ML-DSA. Se muestran con su nivel de seguridad, p. ej. *ML-DSA-65 (nivel 3)*, y una insignia **Poscuántico**. UCM aún no puede leer una clave ML-DSA de un archivo PKCS#12: importe el certificado y la clave en PEM.

## Integración OPNsense

Importe certificados y CAs desde un firewall OPNsense, bajo demanda (UCM no los mantiene sincronizados):

### Configuración
1. En OPNsense, cree una clave API (Sistema → Acceso → Usuarios → Claves API)
2. En UCM, introduzca el host y el puerto de OPNsense, la clave API y el secreto API
3. Haga clic en **Probar conexión**: verifica la conexión y lista los certificados y CAs disponibles

### Importar
1. Seleccione los elementos que desea importar
2. Haga clic en **Importar N seleccionados** (N cuenta los elementos seleccionados)

UCM importa los certificados con sus claves privadas (si están disponibles) y preserva la jerarquía de CAs.

## Exportar certificados

Exportación masiva de todos los certificados:
- **PEM**: Todos los certificados en un único paquete PEM
- **Paquete P7B**: Todos los certificados en un solo archivo PKCS#7

## Exportar CAs

Exportación masiva de todas las autoridades de certificación:
- **PEM**: Cadena de certificados en formato PEM
- **Cadena completa**: Raíz → Intermedia → Sub-CA

## Migración entre instancias UCM

Para migrar de una instancia UCM a otra:
1. Cree una **copia de seguridad** en el origen (Configuración → Copia de seguridad)
2. Instale UCM en el destino
3. **Restaure** la copia de seguridad en el destino

Los certificados, las CA, las claves privadas que UCM almacena, los usuarios y la configuración se trasladan con el archivo. Esto no:
- **Las claves guardadas en un HSM**: conecte el mismo módulo al destino
- **El registro de auditoría** y los demás historiales: el destino empieza los suyos. Exporte el registro que deba conservar antes de retirar el origen (**Actividad**, **Exportar el registro**)
- **La CRL de una CA cuya clave UCM no conserva**: vuelva a subirla
`
  }
}
