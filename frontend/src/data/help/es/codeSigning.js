export default {
  helpContent: {
    title: 'Firma de código',
    subtitle: 'Firmar programas desde una CI',
    overview: 'Una CI firma programas de Windows (EXE, DLL, MSI) con un certificado de UCM. Solo envía el resumen del archivo, y la clave privada permanece en UCM.',
    sections: [
      {
        title: 'Perfiles',
        items: [
          { label: 'Perfil', text: 'Un certificado, lo que se puede firmar con él y las claves de API que acepta' },
          { label: 'Nueva clave', text: 'La clave de API de una CI, mostrada una sola vez con los comandos que pegar. Firma con este perfil y no hace nada más' },
          { label: 'Desactivar', text: 'Efecto inmediato: ninguna clave del perfil vuelve a firmar' },
          { label: 'Eliminar', text: 'Revoca sus claves. La clave privada de su certificado vuelve a ser exportable si ningún otro perfil la usa' },
        ]
      },
      {
        title: 'Firmas',
        items: [
          { label: 'Búsqueda', text: 'Primero por el resumen del archivo; después por perfil, clave, certificado, estado y fecha' },
          { label: 'Archivo', text: 'El nombre que declaró la CI. UCM nunca ve el archivo, así que no lo verifica' },
          { label: 'Quizá firmado', text: 'Puede que se haya creado una firma, pero UCM no la devolvió. No cuenta como firmado' },
        ]
      },
    ],
    tips: [
      'Renueve el certificado existente: el perfil lo sigue',
      'Dé a cada CI su propia clave, limitada a sus direcciones',
    ],
    warnings: [
      'Si una clave se filtra, revóquela y busque lo que firmó',
    ],
    related: ['Certificates', 'TSA', 'My Account']
  },
  helpGuides: {
    title: 'Firma de código',
    content: `
## Descripción general

Una CI firma programas de Windows (EXE, DLL, MSI) con un certificado de UCM. El archivo permanece en la CI y la clave privada permanece en UCM.

## Puesta en marcha

1. Emita un certificado de **firma de código**, RSA 3072 o ECDSA P-256. UCM debe guardar su clave
2. En **Sellado de tiempo**, indique un certificado RSA o ECDSA dedicado y active el servicio
3. En **Firma de código**, cree un perfil con el certificado
4. Abra el perfil y pulse **Nueva clave**. Guarde la clave entre los secretos de la CI: se muestra una sola vez
5. Pegue en la CI los comandos que se muestran con la clave

La CI necesita \`osslsigncode\` 2.17 y \`jq\`. Si una CA privada emitió el certificado HTTPS de UCM, indique esa CA a \`curl\` en \`CURL_CA_BUNDLE\`. Ante un rechazo, los comandos se detienen con el mensaje de UCM y no dejan ningún archivo firmado.

## Perfiles

- **Quién firma**: solo una clave de API creada desde el perfil. Una sesión nunca firma, ni siquiera la de un administrador
- **Clave reservada**: mientras un perfil designe el certificado, ninguna exportación, recuperación ni despliegue entrega su clave privada
- **No puede firmar**: el panel del perfil indica por qué, por ejemplo un certificado caducado
- **Opciones**: los tipos de archivo, los resúmenes, el sello de tiempo y el número de firmas por hora
- **Sello de tiempo**: sin él, una firma deja de ser válida cuando caduca el certificado

## Firmas

Cada firma se registra antes de que UCM la devuelva. El registro nunca se purga.

- Busque primero por el resumen que envió la CI: \`osslsigncode verify\` lo muestra. El resumen del archivo completo no coincide
- El nombre del archivo es el que declaró la CI, **no verificado**
- **Quizá firmado**: puede que se haya creado una firma, pero UCM no la devolvió. Nunca cuenta como firmado

## Si se filtra una clave

1. Revoque la clave o **desactive** el perfil: ambas acciones tienen efecto inmediato
2. Abra **Sus firmas** bajo la clave. La búsqueda usa su referencia, que nunca cambia
3. Si un archivo no debió firmarse, revoque el certificado. El diálogo indica cuántos archivos firmó y desde cuándo
`
  }
}
