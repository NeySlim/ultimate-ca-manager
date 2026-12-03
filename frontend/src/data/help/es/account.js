export default {
  helpContent: {
    title: 'Mi cuenta',
    subtitle: 'Configuración personal y seguridad',
    overview: 'Gestiona tu perfil, configuración de seguridad y claves API. Activa la autenticación de dos factores y registra claves de seguridad para una protección mejorada de la cuenta.',
    sections: [
      {
        title: 'Perfil',
        items: [
          { label: 'Nombre completo', text: 'Tu nombre para mostrar en toda la aplicación' },
          { label: 'Email', text: 'Utilizado para notificaciones y recuperación de cuenta' },
          { label: 'Info de cuenta', text: 'Fecha de creación, último inicio de sesión, total de inicios de sesión' },
        ]
      },
      {
        title: 'Seguridad',
        items: [
          { label: 'Contraseña', text: 'Cambia tu contraseña actual' },
          { label: '2FA (TOTP)', text: 'Activa contraseñas de un solo uso basadas en tiempo mediante una app de autenticación. Volver a activarla mientras está activa se rechaza: desactívala primero' },
          { label: 'Claves de seguridad', text: 'Registra claves WebAuthn/FIDO2 (YubiKey, huella dactilar, etc.)' },
          { label: 'mTLS', text: 'Gestiona certificados de cliente para autenticación TLS mutua' },
          { label: 'Cambio de contraseña forzado (v2.245)', text: 'Una cuenta a la que se pide una contraseña nueva, como el administrador del primer arranque con changeme123 por defecto, no puede hacer nada más hasta cambiarla, API y WebSocket incluidos; el aviso ofrece Cerrar sesión en lugar de Omitir. Una contraseña definida con INITIAL_ADMIN_PASSWORD no tiene que cambiarse' },
        ]
      },
      {
        title: 'Claves API',
        items: [
          { label: 'Crear clave', text: 'Genera una nueva clave API, con expiración opcional tras un número de días' },
          { label: 'Permisos', text: 'Una clave lleva el alcance elegido al crearla, nunca más que tus propios permisos. Una clave solo puede crear o regenerar una clave cuyos permisos ella misma posee' },
          { label: 'Revocar', text: 'Invalida inmediatamente una clave API' },
          { label: 'Usuarios desactivados', text: 'Las claves API de un usuario desactivado se rechazan aunque la clave en sí siga siendo válida' },
          { label: 'Solo sesión interactiva', text: 'Las claves API, incluso las de acceso completo, no pueden cambiar tu perfil, contraseña, 2FA, claves de seguridad, certificados mTLS ni sesiones, ni alcanzar tu propia cuenta mediante las acciones de administración de usuarios: inicia sesión de forma interactiva' },
        ]
      },
      {
        title: 'Preferencias (sincronizadas en servidor)',
        content: 'Su idioma, familia de tema y modo se persisten en la base de datos y le siguen entre navegadores y dispositivos:',
        items: [
          { label: 'Almacenado', text: 'En users.preferences (JSON). Nuevos endpoints GET/PUT /api/v2/account/preferences' },
          { label: 'Auto-aplicado', text: '/api/v2/auth/verify devuelve sus preferencias y se aplican en cada carga de página' },
          { label: 'Navegador nuevo', text: 'Login desde un nuevo dispositivo o tras limpiar datos del sitio → sus idioma y tema elegidos se restauran' },
        ]
      },

    ],
    tips: [
      'Activa al menos un segundo factor (TOTP o clave de seguridad) para las cuentas de administrador',
      'Las claves API pueden expirar tras un número de días fijado para integraciones de corta duración',
      'Las claves API también pueden crearse sin expiración para automatización a largo plazo',
      'Escanea el código QR con cualquier app TOTP: Google Authenticator, Authy, 1Password, etc.',
      'Las selecciones de filtros en las páginas de lista principales (Certificados, CA, Plantillas, Auditoría, Políticas, Almacén de confianza y otras) se persisten entre recargas; CSR, Aprobaciones, Recuperación de claves, Descubrimiento y Registros del sistema empiezan sin filtrar',
    ],
  },
  helpGuides: {
    title: 'Mi cuenta',
    content: `
## Descripción general

Gestiona tu perfil personal, configuración de seguridad y claves API.

## Perfil

- **Nombre completo**: Tu nombre para mostrar en UCM
- **Email**: Utilizado para notificaciones y recuperación de contraseña
- **Info de cuenta**: Fecha de creación, marca de tiempo del último inicio de sesión, total de inicios de sesión

## Seguridad

### Cambio de contraseña
Cambia tu contraseña actual. Debe cumplir con la política de contraseñas del sistema (longitud mínima, requisitos de complejidad).

Cuando UCM solicita una nueva contraseña al iniciar sesión (la cuenta \`admin\` del primer arranque, por ejemplo), el cambio va antes que cualquier otra cosa: hasta que se realice, el servidor rechaza todas las demás solicitudes de esa sesión, incluida la API.

### Autenticación de dos factores (TOTP)
Añade una contraseña de un solo uso basada en tiempo usando cualquier app de autenticación:

1. Haz clic en **Activar 2FA**
2. Escanea el código QR con tu app de autenticación (Google Authenticator, Authy, 1Password, etc.)
3. Introduce el código de 6 dígitos para confirmar
4. Guarda los **códigos de respaldo**: solo se muestran una vez

> ⚠ Si pierdes el acceso a tu autenticador y a los códigos de respaldo, un administrador deberá desactivar tu 2FA.

Para pasar la 2FA a un nuevo autenticador, desactívala primero: volver a activarla mientras está activa se rechaza.

### Claves de seguridad (WebAuthn/FIDO2)
Registra claves de seguridad de hardware o autenticadores biométricos:
- YubiKey
- Lector de huellas dactilares
- Windows Hello
- Touch ID

1. Haz clic en **Agregar Clave**
2. Introduce un nombre para la clave
3. Sigue la solicitud del navegador para autenticarte
4. La clave aparece en tu lista de credenciales registradas

Con 2FA activada o impuesta, una llave registrada también puede completar el segundo paso de un inicio de sesión con contraseña: elija **Usar llave de seguridad**.

Sin aplicación de autenticación, active **Llave de seguridad como segundo factor** en la sección de autenticación de dos factores: cada inicio de sesión con contraseña pedirá entonces una de sus llaves, y la última llave no puede eliminarse mientras esté activado.

### Certificados mTLS
Gestiona certificados de cliente para autenticación TLS mutua:
- Sube un certificado de cliente
- Descarga tus certificados registrados
- Elimina certificados antiguos

## Claves API

### Crear una clave API
1. Haz clic en **Crear Clave**
2. Introduce un **nombre** (descriptivo, p. ej., "Pipeline CI/CD")
3. Opcionalmente establece una expiración en **días**
4. Haz clic en **Crear**
5. Copia la clave inmediatamente: solo se muestra una vez

### Uso de claves API
Incluye la clave en el encabezado \`X-API-Key\`:

\`\`\`
X-API-Key: <tu-clave-api>
\`\`\`

O envíala como token bearer: \`Authorization: Bearer <tu-clave-api>\`.

### Permisos
Cada clave lleva el alcance elegido al crearla (**Acceso completo**, **Solo lectura**, **Lectura y escritura**, **Solo certificados**) y nunca más acceso que tu cuenta. **Solo certificados** emite certificados X.509 y SSH y lee las CAs, las CAs SSH y las CRL, pero no puede crear ni modificar una CA. Una clave solo puede crear o regenerar una clave cuyos permisos ella misma posee.

Las claves API, incluso las de acceso completo, no pueden cambiar tu perfil, contraseña, 2FA, claves de seguridad, certificados mTLS ni sesiones, ni alcanzar tu propia cuenta mediante las acciones de administración de usuarios: esto requiere una sesión interactiva.

No API key creates a key or regenerates another one, whatever its scope: an interactive session does. A key renames or revokes another key of your account only with **write:apikeys** (**read:apikeys** to list or read one), and always reads, renames, regenerates and revokes itself; a key regenerated by itself keeps its name, scope and expiry, and its old secret stops working at once. A key never deletes a key, it only revokes: the second Delete needs an interactive session. Your profile, preferences, sessions, security keys and mTLS certificates are read in an interactive session only.

### Revocar claves
El primer **Eliminar** revoca una clave API al instante: las solicitudes con ella se rechazan desde ese momento. Un segundo Eliminar sobre la clave revocada la borra.

> 💡 Usa claves API de corta duración para CI/CD y automatización.
`
  }
}
