export default {
  helpContent: {
    title: 'Control de acceso basado en roles',
    subtitle: 'Gestión de permisos granular',
    overview: 'Defina roles personalizados con permisos granulares. Los roles del sistema (Admin, Operator, Auditor, Viewer, Sin acceso) están integrados. Los roles personalizados le permiten controlar exactamente qué operaciones puede realizar cada usuario, y sobre qué CA.',
    sections: [
      {
        title: 'Roles del sistema',
        definitions: [
          { term: 'Admin', description: 'Acceso completo a todas las funciones y configuraciones' },
          { term: 'Operator', description: 'Puede gestionar certificados, CA, CSR, ACME, SSH y los ajustes que un administrador no reserva; plantillas y grupos de solo lectura, sin acceso a usuarios ni RBAC' },
          { term: 'Auditor', description: 'Acceso de solo lectura a todos los datos operativos para cumplimiento y auditoría' },
          { term: 'Viewer', description: 'Acceso básico de solo lectura a certificados, CA y plantillas' },
          { term: 'Sin acceso', description: 'Sin permisos propios: la cuenta posee lo que le dan su rol personalizado y sus grupos. Es el rol integrado de una cuenta cuya lectura está limitada a algunas CA, ya que todos los demás leen todas las CA' },
        ]
      },
      {
        title: 'Roles personalizados',
        items: [
          { label: 'Crear rol', text: 'Definir un nuevo rol con nombre y descripción' },
          { label: 'Hereda de', text: 'El rol elegido al crear da también sus permisos: un rol personalizado, o uno de los roles integrados Operator, Auditor o Viewer. Los de un rol integrado siguen las versiones de UCM; la cuadrícula muestra los permisos heredados marcados y de solo lectura' },
          { label: 'Matriz de permisos', text: 'La pestaña Permisos de un rol personalizado muestra cada recurso con casillas bajo Lectura, Escritura y Eliminación; la casilla de la columna Todos las concede o las quita todas, y Guardar cambios registra el rol' },
          { label: 'Cobertura', text: 'La pestaña Vista general indica el recuento n/N de los permisos concedidos al rol' },
          { label: 'Cantidad de usuarios', text: 'La columna Usuarios indica las cuentas que tienen cada rol; los indicadores Sistema y Personalizado sobre la lista la restringen' },
          { label: 'Permisos de roles del sistema', text: 'Un rol del sistema muestra los permisos que UCM le aplica; Admin muestra todos los permisos de la matriz' },
          { label: 'Permisos de CA SSH (v2.248)', text: 'read:ssh_cas, write:ssh_cas y delete:ssh_cas gobiernan las CA SSH, de modo que write:ssh ya no las crea ni las edita. Los roles, grupos y claves API con un permiso SSH recibieron el correspondiente al actualizar' },
        ]
      },
      {
        title: 'Alcance: CA',
        content: 'Un rol personalizado puede limitar los permisos sobre certificados, CSR, claves privadas, CA, aprobaciones y recuperación de claves a CA elegidas. Todos los demás permisos se aplican a todas las CA.',
        items: [
          { label: 'Limitar un permiso', text: 'En la sección Permisos, marque el permiso y pulse el botón CA junto a él: su título pasa de Todas las CA a CA seleccionadas. Guardar cambios registra el rol' },
          { label: 'Elegir las CA', text: 'La sección Alcance: CA lista las CA por jerarquía, cada raíz seguida de las CA que hay bajo ella. Una CA no cubre sus CA hijas, y una CA creada después no entra en ningún alcance: Añadir sus CA hijas marca las que existen bajo una. Sin ninguna CA marcada, los permisos limitados no conceden nada' },
          { label: 'Unión', text: 'Una cuenta posee lo que su rol integrado, su rol personalizado (con los roles de los que hereda, cada uno sobre sus propias CA) y sus grupos le dan juntos. Un permiso concedido sobre todas las CA por uno de ellos se posee sobre todas las CA; en caso contrario, sobre las CA de todas las fuentes que lo limitan' },
          { label: 'Lectura limitada', text: 'Dé a la cuenta el rol integrado Sin acceso: todos los demás leen los certificados y las CA de todas las CA. Conceda read:cas sobre las mismas CA que los permisos de certificados, ya que los selectores de CA solo listan las CA que la cuenta lee. Una cuenta que tiene write:cas lee todas las CA, sean cuales sean las CA de su read:cas. En los editores de roles y grupos, read:cas aparece entonces marcado y desactivado, incluido en write:cas, y un límite de read:cas guardado junto a él se almacena sobre todas las CA' },
          { label: 'Lo que ve la cuenta', text: 'Las listas, las búsquedas, los recuentos, la vista general, los informes y las exportaciones contienen solo sus CA; un certificado, CSR, CA o solicitud de otra CA no existe para ella. Las claves API tienen el alcance de su propietario, leído de nuevo en cada solicitud' },
          { label: 'Sin limitar', text: 'La administración de CA, las plantillas, las políticas, el registro de auditoría (read:audit lee todas las CA), los protocolos (ACME, SCEP, EST, inscripción de Windows, OCSP, CRL, TSA) y los ajustes siguen siendo globales. Los certificados cuyo emisor no es una CA de UCM, el descubrimiento, las conexiones a CA de Microsoft y la importación inteligente son para las cuentas que poseen el permiso sobre todas las CA' },
        ]
      },
    ],
    tips: [
      'Siga el principio de mínimo privilegio: otorgue solo los permisos necesarios',
      'Los roles del sistema no se pueden modificar ni eliminar',
      'Active/desactive categorías completas para configurar roles rápidamente',
    ],
  },
  helpGuides: {
    title: 'Control de acceso basado en roles',
    content: `
## Descripción general

RBAC proporciona una gestión de permisos granular. Defina roles personalizados con permisos específicos y asígnelos a usuarios; un grupo otorga su propio conjunto de permisos a sus miembros.

## Roles del sistema

Cinco roles integrados que no se pueden modificar ni eliminar. La página RBAC muestra cada uno con los permisos que UCM le aplica:

- **Admin**: Acceso completo a todo
- **Operator**: Gestiona certificados, CA, CSR, ACME, SSH y configuración del sistema; plantillas y grupos de solo lectura. Sin acceso a usuarios ni RBAC
- **Auditor**: Acceso de solo lectura a todos los datos operativos (certificados, CA, ACME, SCEP, HSM, registros de auditoría, políticas, grupos) pero no a configuración ni gestión de usuarios
- **Viewer**: Acceso básico de solo lectura a certificados, CA, CSR, plantillas y almacén de confianza
- **Sin acceso**: Ningún permiso: la cuenta posee lo que le dan su rol personalizado y sus grupos. Una cuenta cuya lectura está limitada a algunas CA toma este rol, ya que todos los demás leen todas las CA

## Roles personalizados

### Crear un rol personalizado
1. Haga clic en **Crear rol**
2. Introduzca un **nombre** y una descripción opcional
3. Configure los permisos usando la **matriz de permisos**
4. Haga clic en **Crear**

### Matriz de permisos
Los permisos están organizados por categoría:
- **CA**: Crear, leer, actualizar, eliminar, importar, exportar (solo el certificado: véase Claves privadas)
- **Certificados**: Emitir, leer, revocar, renovar, eliminar, exportar (solo el certificado: véase Claves privadas)
- **Claves privadas**: Exportación directa de la clave privada de un certificado o de una CA (\`read:private_keys\`). Ningún rol integrado salvo Admin la posee; un rol personalizado puede concederla. Los roles sin ella pasan por la recuperación de claves
- **CSR**: Crear, leer, firmar, eliminar
- **Plantillas**: Crear, leer, actualizar, eliminar
- **Usuarios**: Leer (la gestión de cuentas está reservada a los administradores)
- **Grupos**: Leer (crear, editar y eliminar grupos está reservado a los administradores)
- **Configuración**: Leer, actualizar
- **Auditoría**: Leer, exportar (la limpieza está reservada a los administradores)
- **ACME**: Configurar, gestionar cuentas
- **SCEP**: Configurar, aprobar solicitudes
- **Almacén de confianza**: Gestionar certificados de confianza
- **HSM**: Ver, eliminar (añadir o modificar proveedores está reservado a los administradores)
- **SSH**: Gestionar CA SSH y certificados SSH
- **Políticas**: Ver políticas de certificados
- **Aprobaciones**: Ver y decidir solicitudes de aprobación
- **Recuperación de claves**: Solicitar recuperaciones y ver solicitudes (la aprobación es solo para administradores)

Un rol personalizado puede conceder cualquier permiso que UCM comprueba, salvo los reservados a los administradores: acceso completo y comodines, toda acción de administración (aprobación de recuperaciones de claves, administración del sistema y de usuarios), gestión de cuentas, SSO, despliegues, cambios del conector AD y de los proveedores HSM, eventos del sistema y borrado del registro de auditoría. Un permiso guardado que el rol no puede conceder se muestra como ignorado y se conserva tal cual.

### Heredar de un rol
**Hereda de**, definido al crear el rol, añade lo que da otro rol: un rol personalizado, o uno de los roles integrados **Operator**, **Auditor** o **Viewer**. Los permisos de un rol integrado se leen cuando se usan, por lo que siguen las versiones de UCM: un permiso que una actualización añade a Operator llega a los roles que heredan de él. Admin y Sin acceso no pueden ser padres.

### Alternar categorías
Haga clic en el encabezado de una categoría para activar/desactivar todos los permisos de esa categoría de una vez.

### Indicador de cobertura
Una barra y un recuento n/N muestran cuánto del conjunto total de permisos cubre el rol.

## Asignación de roles

Los roles se asignan:
- **Directamente**: En la página de Usuarios, edite un usuario y seleccione un rol integrado y, opcionalmente, un rol personalizado que se le suma. Los cambios se aplican desde la siguiente solicitud del usuario
- **Mediante grupos**: Un grupo otorga un conjunto de permisos; cada miembro lo recibe además de su propio rol

## Permisos efectivos

Los permisos efectivos de un usuario se calculan como la unión de:
1. Los permisos de su rol integrado
2. Los permisos de su rol personalizado, incluidos los de los roles de los que hereda
3. Los permisos otorgados por los grupos a los que pertenece

La regla más permisiva prevalece (modelo aditivo, sin reglas de denegación). Un permiso concedido sobre todas las CA por una fuente se posee sobre todas las CA; uno limitado por todas las fuentes que lo conceden se posee sobre la unión de sus CA.

## Limitar los permisos a algunas CA

Un rol personalizado, y un grupo, pueden conceder estos permisos solo sobre CA elegidas: certificados (\`read\`, \`write\`, \`delete\`), claves privadas, CSR, CA (\`read:cas\`), aprobaciones y recuperación de claves. Todos los demás permisos se aplican a todas las CA, incluso en un rol que limita algunos.

### Definir el alcance
1. Abra el rol personalizado, sección **Permisos**, y marque el permiso
2. Pulse el botón **CA** junto a él: su título pasa de **Todas las CA** a **CA seleccionadas**
3. Abra la sección **Alcance: CA** y marque las CA, listadas por jerarquía, cada raíz seguida de las CA que hay bajo ella
4. Haga clic en **Guardar cambios**

Un rol del que se hereda conserva sus propias CA: heredar un rol limitado a algunas CA da sus permisos sobre esas CA, no sobre más. Sin ninguna CA marcada, los permisos limitados no conceden nada, y la sección lo indica. En la cuadrícula de un rol hijo, un permiso que el padre concede sobre todas las CA aparece marcado y de solo lectura; uno que el padre limita conserva el estado propio del hijo, modificable, con **Heredado:** y las CA de los roles por encima de él al lado, ya que el hijo aún puede concederlo sobre todas las CA o sobre sus propias CA.

### CA hijas
Una CA no cubre sus CA hijas, y una CA creada después no entra en ningún alcance hasta que se añade. **Añadir sus CA hijas** marca todas las CA que existen bajo una en el momento de pulsarlo.

### Una cuenta limitada a algunas CA
Dele el rol integrado **Sin acceso** y el rol personalizado (o los grupos): todos los demás roles integrados leen los certificados y las CA de todas las CA. Conceda \`read:cas\` sobre las mismas CA que los permisos de certificados, ya que los selectores de CA de la consola solo listan las CA que la cuenta lee. Una cuenta que tiene \`write:cas\` lee todas las CA, sean cuales sean las CA de su \`read:cas\`. En los editores de roles y grupos, \`read:cas\` aparece entonces marcado y desactivado, incluido en \`write:cas\`, y un límite de \`read:cas\` guardado junto a él se almacena sobre todas las CA.

La cuenta ve entonces solo sus CA: las listas, las búsquedas, los recuentos, la vista general, los informes y las exportaciones contienen solo esas, y un certificado, CSR, CA, aprobación o solicitud de recuperación de claves de otra CA responde como uno que no existe. Una acción que sus permisos no dan sobre la CA de un certificado se rechaza con *Insufficient permissions for this CA*. Sus CSR pendientes, que aún no tienen CA, son los que creó. Sus claves API tienen su alcance, leído de nuevo en cada solicitud.

### Lo que no se limita
- La administración de CA (crear, modificar o eliminar una CA, CRL, OCSP), las plantillas, las políticas y los ajustes
- El registro de auditoría: \`read:audit\` lee las entradas de todas las CA
- Los protocolos (ACME, SCEP, EST, inscripción de Windows, OCSP, CRL, TSA), que no inician sesión con una cuenta de UCM
- Los certificados cuyo emisor no es una CA de UCM, el descubrimiento, las conexiones a CA de Microsoft, la importación de OPNsense y la importación inteligente: para las cuentas que poseen el permiso sobre todas las CA

> ⚠ Los roles del sistema no se pueden editar ni eliminar. Cree roles personalizados para necesidades específicas.
`
  }
}
