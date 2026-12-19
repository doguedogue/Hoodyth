# Hoodyth — Te damos un ray, tu pagas lo justo

Aplicación web MVP para solicitar y atender viajes, construida con FastAPI, SQLite, Leaflet y servicios comunitarios de mapas.

## Ejecutar en local

Requiere Python 3.10 o superior.
`requirements.txt` instala `fastapi[standard]`, que incluye las dependencias de la CLI `fastapi` usada por el despliegue.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env-aux .env
uvicorn main:app --reload
```

Abre <http://127.0.0.1:8000>. La base SQLite se crea como `app.db` al iniciar.

La documentación interactiva de la API está disponible en <http://127.0.0.1:8000/docs>.

Para instalar las herramientas de desarrollo y ejecutar las pruebas, cobertura y análisis estático:

```powershell
pip install -r requirements-dev.txt
py -m pytest --cov=main --cov-report=term-missing
py -m bandit -q main.py
py -m pylint main.py tests\test_workflow.py
```

## Test Playwright

Las pruebas de interfaz usan Playwright para Node.js:

```powershell
npm ci
npx playwright install chromium
npm test
npx playwright test --ui
npm run test:production
```

`npm test` inicia sesión una vez con cada cuenta local de admin, chofer y cliente, y reutiliza los estados guardados para comprobar las vistas de cada rol. Esos estados se guardan temporalmente y se eliminan al terminar la ejecución.
El servidor de pruebas usa respuestas deterministas para rutas y mapas, sin depender de servicios externos.

Los flujos funcionales están en el proyecto `workflows`, separado de `auth`, y sus nombres indican el rol:

- `CLIENTE | busca puntos, calcula tarifa, solicita y cancela un viaje`
- `CHOFER | se conecta, recibe y rechaza una oferta`
- `CHOFER | guarda y vuelve a cargar los datos del vehículo`
- `CLIENTE | actualiza perfil, contraseña y apariencia y restaura los valores`
- `VIAJE INTEGRAL | cliente solicita, chofer completa y cobra, ambos califican y admin consulta`
- `ADMIN | cambia rol y desactiva el acceso de una cuenta`
- `ADMIN | actualiza tarifas y tema global y restaura la configuración`

Las pruebas de producción registran un cliente y un chofer de prueba, que quedarán en la base de producción después de ejecutarlas.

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
