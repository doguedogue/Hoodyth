# Hoodyth — Te damos un ray, tu pagas lo justo

Aplicación web MVP para solicitar y atender viajes, construida con FastAPI, SQLite, Leaflet y servicios comunitarios de mapas.

## Ejecutar en local

Requiere Python 3.10 o superior.
`requirements.txt` instala `fastapi[standard]`, que incluye las dependencias de la CLI `fastapi` usada por el despliegue. Las variables de entorno configuran la aplicación, pero no instalan dependencias.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:ADMIN_EMAIL = "admin@hoodyth.local"
$env:ADMIN_PASSWORD = "cambia-esta-clave-por-una-segura"
$env:SECRET_KEY = "reemplaza-por-un-secreto-aleatorio-largo"
uvicorn main:app --reload
```

Abre <http://127.0.0.1:8000>. La base SQLite se crea como `app.db` al iniciar. El primer inicio crea el administrador configurado con `ADMIN_EMAIL` y `ADMIN_PASSWORD`; cambiar esas variables después no modifica la cuenta ya creada. El valor de desarrollo de la clave de firma no debe usarse en producción. Con `APP_ENV=production`, el servidor exige `SECRET_KEY` y `ADMIN_PASSWORD`.

Si omites esas variables en desarrollo local, el acceso inicial es `admin@taxi.local` / `admin1234!`. Cambia la contraseña desde el perfil o define las variables antes del primer inicio; estas credenciales de demostración no son adecuadas para producción.

La documentación interactiva de la API está disponible en <http://127.0.0.1:8000/docs>.

Para instalar las herramientas de desarrollo y ejecutar las pruebas, cobertura y análisis estático:

```powershell
pip install -r requirements-dev.txt
py -m pytest --cov=main --cov-report=term-missing
py -m bandit -q main.py
py -m pylint main.py tests\test_workflow.py
```

GitHub Actions ejecuta estas validaciones en cada `push` y también permite iniciarlas manualmente desde la pestaña **Actions**.

## Funcionalidades

- Registro e inicio de sesión para clientes y choferes, administración de cuentas, contraseñas con hash scrypt y token firmado.
- Clientes: editar perfil y contraseña, buscar direcciones, elegir puntos desde el mapa, ver la ruta vial y su tarifa antes de solicitar, cancelar solicitudes no aceptadas y consultar sus viajes.
- Choferes: conectarse/desconectarse, compartir ubicación con permiso del navegador, registrar datos del vehículo, recibir ofertas por cercanía, aceptar/rechazar, navegar hacia la recogida y actualizar el avance durante el viaje.
- Despacho: una oferta por vez, primero al chofer elegible más cercano dentro de los anillos de 500, 750, 1,000 y 1,250 m. Una oferta sin respuesta vence en 30 segundos y pasa al siguiente candidato. Ubicaciones con más de 90 segundos no se usan; si no hay candidatos, la solicitud permanece pendiente.
- Seguimiento compartido mediante enlace no autenticado, con datos limitados al trayecto, vehículo y ubicación reciente del chofer. El enlace deja de funcionar al terminar el viaje. Cliente y chofer pueden calificarse después de completarlo; la interfaz incluye acceso telefónico a emergencias.
- Administradores: administrar cuentas, definir tarifas de demostración y seleccionar la paleta global (bosque, océano, atardecer o violeta). Cada usuario puede alternar entre modo claro y oscuro.
- Tarifas: los valores iniciales son provisionales y editables por administración: base MXN $2.50, MXN $0.90/km y MXN $0.12/minuto. Se estiman usando distancia y duración de la ruta vial de OSRM; la tarifa queda fija al solicitar el viaje.
- Cobros: el MVP registra efectivo o pago de demostración y permite marcar un cobro como recibido. Ingresos netos informativos al chofer: 80%. No hay pasarela, cargo ni liquidación real.

## Mapas y límites de la demo

El mapa usa Leaflet y teselas de OpenStreetMap; la búsqueda utiliza Photon y las rutas/estimaciones utilizan la instancia pública de OSRM. No requieren clave API para desarrollo, pero son servicios comunitarios sujetos a disponibilidad y políticas de uso justo. Para tráfico real, revisa las condiciones vigentes e instala/configura infraestructura o proveedores apropiados. La tarifa y el reparto son demostrativos y no representan tarifas oficiales de Uber ni replican su algoritmo privado de despacho.

Antes de operar comercialmente se deben integrar una pasarela, validación de identidad y licencias, políticas de privacidad, seguridad reforzada y cumplimiento de las reglas locales de transporte y liquidación.
