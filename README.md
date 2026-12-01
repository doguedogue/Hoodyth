# Ruta — plataforma de movilidad

Aplicación web MVP para solicitar y atender viajes, con API FastAPI, SQLite y mapas/rutas gratuitos.

## Ejecutar en local

Requiere Python 3.10 o superior.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:ADMIN_EMAIL = "admin@ruta.local"
$env:ADMIN_PASSWORD = "cambia-esta-clave-por-una-segura"
$env:SECRET_KEY = "reemplaza-por-un-secreto-aleatorio-largo"
uvicorn main:app --reload
```

Abre <http://127.0.0.1:8000>. La base SQLite se crea como `app.db` al iniciar. El primer inicio crea el administrador configurado en `ADMIN_EMAIL` y `ADMIN_PASSWORD`; cambiar esas variables después no modifica la cuenta ya creada. El valor de desarrollo de la clave de firma no debe usarse en producción. Con `APP_ENV=production`, el servidor exige `SECRET_KEY` y `ADMIN_PASSWORD`.

Si omites esas variables en desarrollo local, el acceso inicial es `admin@taxi.local` / `admin1234!`. Cambia la contraseña desde el perfil o define las variables antes del primer inicio; estas credenciales de demostración no son adecuadas para producción.

El panel `http://127.0.0.1:8000/docs` muestra la documentación interactiva de la API.

Para instalar las herramientas de desarrollo y ejecutar las pruebas, cobertura y análisis estático:

```powershell
pip install -r requirements-dev.txt
py -m pytest --cov=main --cov-report=term-missing
py -m bandit -q main.py
py -m pylint main.py tests\test_workflow.py
```

## Funcionalidades

- Registro e inicio de sesión para clientes y choferes, contraseñas con hash scrypt y token firmado.
- Clientes: editar perfil y contraseña, escoger puntos de recogida/destino en el mapa, revisar tarifa estimada, solicitar o cancelar solicitudes no aceptadas y consultar sus viajes.
- Choferes: compartir ubicación con permiso del navegador, ver solicitudes disponibles, aceptar viajes, navegar primero hacia la recogida y luego compartir el avance de la ruta mientras conduce. El cliente ve la ubicación y el progreso actualizados cada 3 segundos. El chofer puede cerrar el viaje desde la app.
- Asignación: se ofrece cada solicitud a un chofer disponible por vez, priorizando la menor distancia y los anillos de 500, 750, 1,000 y 1,250 m. El siguiente chofer solo recibe la oferta si el anterior la rechaza; ubicaciones con más de 90 segundos no cuentan para nuevas asignaciones. Si no hay candidatos, la solicitud queda pendiente hasta que un chofer elegible comparta ubicación.
- Administradores: listar cuentas, cambiar roles y activar/desactivar accesos; revisar todos los pagos.
- Tarifas: estimación ilustrativa con tarifa base de $2.50, $0.90/km y $0.12/minuto, sobre distancia vial aproximada (distancia geográfica × 1.25 y velocidad promedio de 25 km/h). La cantidad se fija al solicitar el viaje.
- Liquidación informativa al chofer: 80% del importe marcado como pagado. No se conecta a una pasarela ni liquida dinero.

## Mapas y pagos

El mapa usa Leaflet y teselas de OpenStreetMap; el cálculo de rutas usa la instancia pública de OSRM. No requieren clave API para desarrollo, pero son servicios comunitarios con políticas y límites de uso: para despliegues con tráfico real, revisa las condiciones vigentes y configura proveedores o infraestructura propios. Si OSRM no está disponible, se informa en pantalla y se conserva el mapa.

La pasarela de pago queda fuera de esta fase: no se realizan cargos. Al cerrar el viaje solo se registra el importe pendiente para una futura integración. Antes de operar comercialmente se deben integrar una pasarela, validación de identidad/licencias, políticas de privacidad, seguridad reforzada y reglas locales de transporte y liquidación.
