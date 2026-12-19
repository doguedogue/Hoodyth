import base64
import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.responses import FileResponse


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
DATABASE = Path(os.getenv("DATABASE_PATH", str(ROOT / "app.db")))
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-this-secret-key-before-deploying").encode()
TOKEN_TTL_HOURS = 24
DRIVER_SHARE = 0.80
DISPATCH_RINGS_METERS = (500, 750, 1000, 1250)
DRIVER_LOCATION_MAX_AGE_SECONDS = 90
OFFER_TIMEOUT_SECONDS = 30
ROUTING_TIMEOUT_SECONDS = 8
MAP_SERVICE_HOSTS = frozenset({"router.project-osrm.org", "photon.komoot.io"})
FARE_DEFAULTS = {
    "fare_base": "2.50",
    "fare_per_km": "0.90",
    "fare_per_minute": "0.12",
    "fare_currency": "MXN",
    "pricing_provisional": "true",
    "theme_palette": "forest",
}
bearer = HTTPBearer(auto_error=False)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect_db():
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_db() -> None:
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with connect_db() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'driver', 'client')),
                phone TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                is_online INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS rides (
                id INTEGER PRIMARY KEY,
                client_id INTEGER NOT NULL REFERENCES users(id),
                driver_id INTEGER REFERENCES users(id),
                status TEXT NOT NULL CHECK (
                    status IN ('requested', 'accepted', 'in_progress', 'completed', 'cancelled')
                ),
                payment_method TEXT NOT NULL DEFAULT 'cash' CHECK (payment_method IN ('cash', 'demo')),
                pickup_lat REAL NOT NULL,
                pickup_lon REAL NOT NULL,
                destination_lat REAL NOT NULL,
                destination_lon REAL NOT NULL,
                estimated_distance_km REAL NOT NULL,
                estimated_duration_min REAL NOT NULL,
                amount REAL NOT NULL,
                pickup_address TEXT NOT NULL DEFAULT '',
                destination_address TEXT NOT NULL DEFAULT '',
                pickup_changes INTEGER NOT NULL DEFAULT 0,
                share_token_hash TEXT,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS driver_locations (
                driver_id INTEGER PRIMARY KEY REFERENCES users(id),
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS ride_offers (
                id INTEGER PRIMARY KEY,
                ride_id INTEGER NOT NULL REFERENCES rides(id),
                driver_id INTEGER NOT NULL REFERENCES users(id),
                ring_m INTEGER NOT NULL CHECK (ring_m IN (500, 750, 1000, 1250)),
                distance_m REAL NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('offered', 'accepted', 'declined', 'cancelled')
                ),
                offered_at TEXT NOT NULL,
                responded_at TEXT,
                UNIQUE (ride_id, driver_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_offer_per_ride
                ON ride_offers (ride_id) WHERE status = 'offered';
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_offer_per_driver
                ON ride_offers (driver_id) WHERE status = 'offered';
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY,
                ride_id INTEGER NOT NULL UNIQUE REFERENCES rides(id),
                amount REAL NOT NULL,
                method TEXT NOT NULL CHECK (method IN ('cash', 'demo')),
                status TEXT NOT NULL CHECK (status IN ('pending', 'paid')),
                created_at TEXT NOT NULL,
                paid_at TEXT
            );
            CREATE TABLE IF NOT EXISTS driver_profiles (
                driver_id INTEGER PRIMARY KEY REFERENCES users(id),
                vehicle_make TEXT NOT NULL DEFAULT '',
                vehicle_model TEXT NOT NULL DEFAULT '',
                vehicle_color TEXT NOT NULL DEFAULT '',
                vehicle_year INTEGER,
                license_plate TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS ride_ratings (
                id INTEGER PRIMARY KEY,
                ride_id INTEGER NOT NULL REFERENCES rides(id),
                rater_id INTEGER NOT NULL REFERENCES users(id),
                rated_id INTEGER NOT NULL REFERENCES users(id),
                score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 5),
                comment TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE (ride_id, rater_id)
            );
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        _ensure_column(db, "users", "is_online", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(db, "users", "theme_mode", "TEXT NOT NULL DEFAULT 'light'")
        for column, definition in (
            ("pickup_address", "TEXT NOT NULL DEFAULT ''"),
            ("destination_address", "TEXT NOT NULL DEFAULT ''"),
            ("pickup_changes", "INTEGER NOT NULL DEFAULT 0"),
            ("share_token_hash", "TEXT"),
        ):
            _ensure_column(db, "rides", column, definition)
        db.executemany(
            "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
            FARE_DEFAULTS.items(),
        )
        seed_accounts = (
            (
                "ADMIN_EMAIL",
                "ADMIN_PASSWORD",
                "Administrador",
                "admin",
                "admin@taxi.local",
                "admin1234!",
            ),
            ("DRIVER_EMAIL", "DRIVER_PASSWORD", "Chofer de prueba", "driver", None, None),
            ("USER_EMAIL", "USER_PASSWORD", "Usuario de prueba", "client", None, None),
        )
        seed_emails = set()
        for account in seed_accounts:
            (
                email_variable,
                password_variable,
                name,
                role,
                default_email,
                default_password,
            ) = account
            email = os.getenv(email_variable, default_email)
            password = os.getenv(password_variable, default_password)
            if email is None and password is None:
                continue
            if not email or not email.strip() or not password:
                raise RuntimeError(f"Configura {email_variable} y {password_variable} juntos")
            email = email.strip().lower()
            if email in seed_emails:
                raise RuntimeError("Las cuentas iniciales deben usar correos distintos")
            seed_emails.add(email)
            exists = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if not exists:
                cursor = db.execute(
                    "INSERT INTO users (name, email, password_hash, role, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (name, email, hash_password(password), role, now()),
                )
                if role == "driver":
                    db.execute(
                        "INSERT INTO driver_profiles (driver_id, updated_at) VALUES (?, ?)",
                        (cursor.lastrowid, now()),
                    )


def _ensure_column(db: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def password_matches(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, digest_hex = stored_hash.split(":", 1)
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def encode_token(user_id: int) -> str:
    payload = json.dumps(
        {"sub": user_id, "exp": int((datetime.now(timezone.utc) + timedelta(hours=TOKEN_TTL_HOURS)).timestamp())},
        separators=(",", ":"),
    ).encode()
    body = base64.urlsafe_b64encode(payload).rstrip(b"=")
    signature = hmac.new(SECRET_KEY, body, hashlib.sha256).digest()
    return f"{body.decode()}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


def decode_token(token: str) -> int:
    try:
        body, signature = token.encode().split(b".", 1)
        supplied = base64.urlsafe_b64decode(signature + b"=" * (-len(signature) % 4))
        expected = hmac.new(SECRET_KEY, body, hashlib.sha256).digest()
        if not hmac.compare_digest(supplied, expected):
            raise ValueError("Invalid signature")
        payload = json.loads(base64.urlsafe_b64decode(body + b"=" * (-len(body) % 4)))
        if payload["exp"] < datetime.now(timezone.utc).timestamp():
            raise ValueError("Expired token")
        return int(payload["sub"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesión inválida o vencida") from exc


def public_user(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "phone": row["phone"],
        "active": bool(row["active"]),
        "is_online": bool(row["is_online"]),
        "theme_mode": row["theme_mode"],
        "created_at": row["created_at"],
    }


class RegisterInput(BaseModel):
    name: Annotated[str, Field(min_length=2, max_length=100)]
    email: Annotated[str, Field(min_length=5, max_length=254)]
    password: Annotated[str, Field(min_length=10, max_length=128)]
    role: Literal["client", "driver"] = "client"
    phone: Annotated[str, Field(max_length=30)] = ""

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if "@" not in value or "." not in value.rsplit("@", 1)[-1]:
            raise ValueError("Ingresa un correo válido")
        return value


class LoginInput(BaseModel):
    email: str
    password: str


class ProfileInput(BaseModel):
    name: Annotated[str, Field(min_length=2, max_length=100)]
    phone: Annotated[str, Field(max_length=30)] = ""
    new_password: Annotated[str, Field(min_length=10, max_length=128)] | None = None


class Coordinates(BaseModel):
    lat: Annotated[float, Field(ge=-90, le=90)]
    lon: Annotated[float, Field(ge=-180, le=180)]


class RideInput(BaseModel):
    pickup_lat: Annotated[float, Field(ge=-90, le=90)]
    pickup_lon: Annotated[float, Field(ge=-180, le=180)]
    destination_lat: Annotated[float, Field(ge=-90, le=90)]
    destination_lon: Annotated[float, Field(ge=-180, le=180)]
    pickup_address: Annotated[str, Field(max_length=250)] = ""
    destination_address: Annotated[str, Field(max_length=250)] = ""
    payment_method: Literal["cash", "demo"] = "cash"


class RideEstimateInput(BaseModel):
    pickup_lat: Annotated[float, Field(ge=-90, le=90)]
    pickup_lon: Annotated[float, Field(ge=-180, le=180)]
    destination_lat: Annotated[float, Field(ge=-90, le=90)]
    destination_lon: Annotated[float, Field(ge=-180, le=180)]


class AdminUserUpdate(BaseModel):
    role: Literal["admin", "driver", "client"]
    active: bool


class AdminSettingsUpdate(BaseModel):
    fare_base: Annotated[float, Field(ge=0, le=100000)]
    fare_per_km: Annotated[float, Field(ge=0, le=100000)]
    fare_per_minute: Annotated[float, Field(ge=0, le=100000)]
    pricing_provisional: bool
    theme_palette: Literal["forest", "ocean", "sunset", "violet"]


class AvailabilityInput(BaseModel):
    is_online: bool


class ThemePreferenceInput(BaseModel):
    mode: Literal["light", "dark"]


class DriverProfileInput(BaseModel):
    vehicle_make: Annotated[str, Field(min_length=1, max_length=80)]
    vehicle_model: Annotated[str, Field(min_length=1, max_length=80)]
    vehicle_color: Annotated[str, Field(min_length=1, max_length=40)]
    vehicle_year: Annotated[int, Field(ge=1980, le=2100)]
    license_plate: Annotated[str, Field(min_length=3, max_length=20)]


class RideRatingInput(BaseModel):
    score: Annotated[int, Field(ge=1, le=5)]
    comment: Annotated[str, Field(max_length=500)] = ""


def distance_km(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    radius = 6371.0
    lat1, lat2 = math.radians(a_lat), math.radians(b_lat)
    delta_lat = math.radians(b_lat - a_lat)
    delta_lon = math.radians(b_lon - a_lon)
    value = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(value))


@lru_cache(maxsize=256)
def route_estimate(
    pickup_lat: float,
    pickup_lon: float,
    destination_lat: float,
    destination_lon: float,
) -> tuple[float, float]:
    path = (
        f"/route/v1/driving/{pickup_lon},{pickup_lat};"
        f"{destination_lon},{destination_lat}?overview=false"
    )
    try:
        payload = https_json_request("router.project-osrm.org", path)
        route = payload.get("routes", [])
        if payload.get("code") != "Ok" or not route:
            raise HTTPException(status_code=422, detail="No se encontró una ruta vial para el trayecto")
        return route[0]["distance"] / 1000, route[0]["duration"] / 60
    except (KeyError, TypeError) as exc:
        raise HTTPException(status_code=503, detail="El servicio de rutas no está disponible") from exc


def https_json_request(host: str, path: str) -> dict:
    if host not in MAP_SERVICE_HOSTS:
        raise HTTPException(status_code=500, detail="Proveedor de mapas no permitido")
    try:
        request = Request(
            f"https://{host}{path}",
            headers={"User-Agent": "Hoodyth/1.0"},
        )
        # Restrict outbound requests to the configured HTTPS providers above.
        with urlopen(  # nosec B310
            request, timeout=ROUTING_TIMEOUT_SECONDS
        ) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        raise HTTPException(status_code=503, detail="El servicio de mapas no está disponible") from exc
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail="El servicio de mapas no está disponible") from exc


def read_settings(db: sqlite3.Connection) -> dict:
    settings = FARE_DEFAULTS.copy()
    settings.update(
        {
            row["key"]: row["value"]
            for row in db.execute("SELECT key, value FROM app_settings")
        }
    )
    settings["fare_base"] = float(settings["fare_base"])
    settings["fare_per_km"] = float(settings["fare_per_km"])
    settings["fare_per_minute"] = float(settings["fare_per_minute"])
    settings["pricing_provisional"] = settings["pricing_provisional"] == "true"
    return settings


def fare_estimate(route_distance_km: float, duration_min: float, settings: dict) -> float:
    return round(
        settings["fare_base"]
        + route_distance_km * settings["fare_per_km"]
        + duration_min * settings["fare_per_minute"],
        2,
    )


def dispatch_next_driver(db: sqlite3.Connection, ride: sqlite3.Row) -> None:
    if ride["status"] != "requested":
        return
    active_offer = db.execute(
        "SELECT id FROM ride_offers WHERE ride_id = ? AND status = 'offered'",
        (ride["id"],),
    ).fetchone()
    if active_offer:
        return

    location_cutoff = (
        datetime.now(timezone.utc) - timedelta(seconds=DRIVER_LOCATION_MAX_AGE_SECONDS)
    ).isoformat()
    drivers = db.execute(
        """
        SELECT u.id, location.lat, location.lon
        FROM users u
        JOIN driver_locations location ON location.driver_id = u.id
        WHERE u.role = 'driver' AND u.active = 1 AND u.is_online = 1
          AND location.updated_at >= ?
          AND NOT EXISTS (
              SELECT 1 FROM rides active_ride
              WHERE active_ride.driver_id = u.id
                AND active_ride.status IN ('accepted', 'in_progress')
          )
          AND NOT EXISTS (
              SELECT 1 FROM ride_offers prior_offer
              WHERE prior_offer.ride_id = ? AND prior_offer.driver_id = u.id
          )
          AND NOT EXISTS (
              SELECT 1 FROM ride_offers pending_offer
              WHERE pending_offer.driver_id = u.id AND pending_offer.status = 'offered'
          )
        """,
        (location_cutoff, ride["id"]),
    ).fetchall()

    candidates = []
    for driver in drivers:
        meters = distance_km(
            ride["pickup_lat"], ride["pickup_lon"], driver["lat"], driver["lon"]
        ) * 1000
        ring = next((limit for limit in DISPATCH_RINGS_METERS if meters <= limit), None)
        if ring is not None:
            candidates.append((meters, driver["id"], ring))

    if not candidates:
        return
    meters, driver_id, ring = min(candidates)
    db.execute(
        """
        INSERT INTO ride_offers (ride_id, driver_id, ring_m, distance_m, status, offered_at)
        VALUES (?, ?, ?, ?, 'offered', ?)
        """,
        (ride["id"], driver_id, ring, round(meters, 1), now()),
    )


def dispatch_waiting_rides(db: sqlite3.Connection) -> None:
    expiration = (datetime.now(timezone.utc) - timedelta(seconds=OFFER_TIMEOUT_SECONDS)).isoformat()
    db.execute(
        """
        UPDATE ride_offers SET status = 'cancelled', responded_at = ?
        WHERE status = 'offered' AND offered_at <= ?
          AND EXISTS (
              SELECT 1 FROM rides
              WHERE rides.id = ride_offers.ride_id AND rides.status = 'requested'
          )
        """,
        (now(), expiration),
    )
    rides = db.execute(
        "SELECT * FROM rides WHERE status = 'requested' ORDER BY created_at, id"
    ).fetchall()
    for ride in rides:
        dispatch_next_driver(db, ride)


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict:
    if not credentials:
        raise HTTPException(status_code=401, detail="Inicia sesión para continuar")
    user_id = decode_token(credentials.credentials)
    with connect_db() as db:
        row = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row or not row["active"]:
        raise HTTPException(status_code=401, detail="La cuenta no está disponible")
    return public_user(row)


def require_role(*roles: str):
    def dependency(user: Annotated[dict, Depends(current_user)]) -> dict:
        if user["role"] not in roles:
            raise HTTPException(status_code=403, detail="No tienes permiso para esta acción")
        return user

    return dependency


def ride_response(db: sqlite3.Connection, row: sqlite3.Row) -> dict:
    result = dict(row)
    result["client"] = db.execute(
        "SELECT name FROM users WHERE id = ?", (row["client_id"],)
    ).fetchone()
    if result["client"]:
        result["client"] = dict(result["client"])
    if row["driver_id"]:
        location = db.execute(
            "SELECT lat, lon, updated_at FROM driver_locations WHERE driver_id = ?",
            (row["driver_id"],),
        ).fetchone()
        result["driver_location"] = dict(location) if location else None
        driver = db.execute(
            "SELECT name FROM users WHERE id = ?", (row["driver_id"],)
        ).fetchone()
        result["driver"] = dict(driver) if driver else None
        result["driver_profile"] = db.execute(
            "SELECT vehicle_make, vehicle_model, vehicle_color, vehicle_year, license_plate "
            "FROM driver_profiles WHERE driver_id = ?",
            (row["driver_id"],),
        ).fetchone()
        if result["driver_profile"]:
            result["driver_profile"] = dict(result["driver_profile"])
        ratings = db.execute(
            "SELECT AVG(score) AS average, COUNT(*) AS count FROM ride_ratings "
            "WHERE rated_id = ?",
            (row["driver_id"],),
        ).fetchone()
        result["driver_rating"] = {
            "average": round(ratings["average"], 1) if ratings["average"] else None,
            "count": ratings["count"],
        }
    else:
        result["driver_location"] = None
        result["driver"] = None
        result["driver_profile"] = None
        result["driver_rating"] = None
    payment = db.execute("SELECT method, status FROM payments WHERE ride_id = ?", (row["id"],)).fetchone()
    result["payment"] = dict(payment) if payment else None
    result["ratings"] = [
        dict(rating)
        for rating in db.execute(
            "SELECT rater_id, score FROM ride_ratings WHERE ride_id = ?",
            (row["id"],),
        )
    ]
    return result


@asynccontextmanager
async def lifespan(_: FastAPI):
    if os.getenv("APP_ENV") == "production" and (
        SECRET_KEY == b"dev-only-change-this-secret-key-before-deploying"
        or os.getenv("ADMIN_PASSWORD") is None
    ):
        raise RuntimeError("Configura SECRET_KEY y ADMIN_PASSWORD antes de producción")
    initialize_db()
    yield


app = FastAPI(title="Hoodyth — Te damos un ray, tu pagas lo justo", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/settings")
def public_settings():
    with connect_db() as db:
        settings = read_settings(db)
    return {
        "currency": settings["fare_currency"],
        "theme_palette": settings["theme_palette"],
    }


@app.post(
    "/api/places/search",
    dependencies=[Depends(require_role("client"))],
)
def search_places(query: Annotated[str, Query(min_length=3, max_length=150)]):
    path = f"/api/?q={quote_plus(query)}&limit=5&lat=19.4326&lon=-99.1332"
    payload = https_json_request("photon.komoot.io", path)
    results = []
    for feature in payload.get("features", []):
        properties = feature.get("properties", {})
        coordinates = feature.get("geometry", {}).get("coordinates", [])
        if len(coordinates) != 2:
            continue
        label = ", ".join(
            part for part in (
                properties.get("name"),
                properties.get("street"),
                properties.get("city"),
                properties.get("state"),
            ) if part
        )
        results.append({"label": label, "lon": coordinates[0], "lat": coordinates[1]})
    return results


@app.post(
    "/api/rides/estimate",
    dependencies=[Depends(require_role("client"))],
)
def estimate_ride(payload: RideEstimateInput):
    distance, duration = route_estimate(
        payload.pickup_lat, payload.pickup_lon,
        payload.destination_lat, payload.destination_lon,
    )
    if distance < 0.1:
        raise HTTPException(status_code=400, detail="El destino debe estar al menos a 100 metros")
    with connect_db() as db:
        settings = read_settings(db)
    return {
        "distance_km": round(distance, 2),
        "duration_min": round(duration),
        "amount": fare_estimate(distance, duration, settings),
        "currency": settings["fare_currency"],
        "pricing_provisional": settings["pricing_provisional"],
    }


@app.post("/api/auth/register", status_code=201)
def register(payload: RegisterInput):
    try:
        with connect_db() as db:
            cursor = db.execute(
                "INSERT INTO users (name, email, password_hash, role, phone, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    payload.name.strip(),
                    payload.email,
                    hash_password(payload.password),
                    payload.role,
                    payload.phone.strip(),
                    now(),
                ),
            )
            if payload.role == "driver":
                db.execute(
                    "INSERT INTO driver_profiles (driver_id, updated_at) VALUES (?, ?)",
                    (cursor.lastrowid, now()),
                )
            user = db.execute("SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)).fetchone()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Ya existe una cuenta con ese correo") from exc
    return {"token": encode_token(user["id"]), "user": public_user(user)}


@app.post("/api/auth/login")
def login(payload: LoginInput):
    with connect_db() as db:
        user = db.execute("SELECT * FROM users WHERE email = ?", (payload.email.strip().lower(),)).fetchone()
    if not user or not user["active"] or not password_matches(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos")
    return {"token": encode_token(user["id"]), "user": public_user(user)}


@app.get("/api/me")
def get_me(user: Annotated[dict, Depends(current_user)]):
    return user


@app.put("/api/me/preferences")
def update_preferences(
    payload: ThemePreferenceInput,
    user: Annotated[dict, Depends(current_user)],
):
    with connect_db() as db:
        db.execute("UPDATE users SET theme_mode = ? WHERE id = ?", (payload.mode, user["id"]))
    return {"theme_mode": payload.mode}


@app.patch("/api/me")
def update_me(payload: ProfileInput, user: Annotated[dict, Depends(current_user)]):
    with connect_db() as db:
        if payload.new_password:
            db.execute(
                "UPDATE users SET name = ?, phone = ?, password_hash = ? WHERE id = ?",
                (payload.name.strip(), payload.phone.strip(), hash_password(payload.new_password), user["id"]),
            )
        else:
            db.execute(
                "UPDATE users SET name = ?, phone = ? WHERE id = ?",
                (payload.name.strip(), payload.phone.strip(), user["id"]),
            )
        updated = db.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
    return public_user(updated)


@app.get("/api/admin/users", dependencies=[Depends(require_role("admin"))])
def admin_users():
    with connect_db() as db:
        users = db.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    return [public_user(row) for row in users]


@app.patch("/api/admin/users/{user_id}")
def admin_update_user(
    user_id: int,
    payload: AdminUserUpdate,
    user: Annotated[dict, Depends(require_role("admin"))],
):
    if user_id == user["id"] and (payload.role != "admin" or not payload.active):
        raise HTTPException(status_code=400, detail="No puedes desactivar ni quitarte tu propio rol de administrador")
    with connect_db() as db:
        result = db.execute(
            "UPDATE users SET role = ?, active = ? WHERE id = ?",
            (payload.role, int(payload.active), user_id),
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Cuenta no encontrada")
        if payload.role != "driver" or not payload.active:
            db.execute(
                "UPDATE ride_offers SET status = 'cancelled', responded_at = ? "
                "WHERE driver_id = ? AND status = 'offered'",
                (now(), user_id),
            )
            db.execute("UPDATE users SET is_online = 0 WHERE id = ?", (user_id,))
        if payload.role == "driver":
            db.execute(
                "INSERT OR IGNORE INTO driver_profiles (driver_id, updated_at) VALUES (?, ?)",
                (user_id, now()),
            )
        dispatch_waiting_rides(db)
        updated = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return public_user(updated)


@app.get("/api/admin/settings")
def admin_settings(user: Annotated[dict, Depends(require_role("admin"))]):
    del user
    with connect_db() as db:
        return read_settings(db)


@app.put("/api/admin/settings")
def update_admin_settings(
    payload: AdminSettingsUpdate,
    user: Annotated[dict, Depends(require_role("admin"))],
):
    del user
    updates = {
        "fare_base": str(payload.fare_base),
        "fare_per_km": str(payload.fare_per_km),
        "fare_per_minute": str(payload.fare_per_minute),
        "pricing_provisional": str(payload.pricing_provisional).lower(),
        "theme_palette": payload.theme_palette,
    }
    with connect_db() as db:
        db.executemany(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            updates.items(),
        )
        return read_settings(db)


@app.get("/api/driver/profile")
def get_driver_profile(user: Annotated[dict, Depends(require_role("driver"))]):
    with connect_db() as db:
        profile = db.execute(
            "SELECT vehicle_make, vehicle_model, vehicle_color, vehicle_year, license_plate "
            "FROM driver_profiles WHERE driver_id = ?",
            (user["id"],),
        ).fetchone()
    return dict(profile) if profile else {}


@app.put("/api/driver/profile")
def update_driver_profile(
    payload: DriverProfileInput,
    user: Annotated[dict, Depends(require_role("driver"))],
):
    with connect_db() as db:
        db.execute(
            """
            INSERT INTO driver_profiles (
                driver_id, vehicle_make, vehicle_model, vehicle_color, vehicle_year, license_plate, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(driver_id) DO UPDATE SET
                vehicle_make = excluded.vehicle_make,
                vehicle_model = excluded.vehicle_model,
                vehicle_color = excluded.vehicle_color,
                vehicle_year = excluded.vehicle_year,
                license_plate = excluded.license_plate,
                updated_at = excluded.updated_at
            """,
            (
                user["id"], payload.vehicle_make.strip(), payload.vehicle_model.strip(),
                payload.vehicle_color.strip(), payload.vehicle_year,
                payload.license_plate.strip().upper(), now(),
            ),
        )
    return payload.model_dump()


@app.put("/api/me/availability")
def update_availability(
    payload: AvailabilityInput,
    user: Annotated[dict, Depends(require_role("driver"))],
):
    with connect_db() as db:
        if not payload.is_online and db.execute(
            "SELECT 1 FROM rides WHERE driver_id = ? AND status IN ('accepted', 'in_progress')",
            (user["id"],),
        ).fetchone():
            raise HTTPException(status_code=409, detail="Completa o cancela el viaje activo antes de desconectarte")
        if payload.is_online and not db.execute(
            "SELECT 1 FROM driver_locations WHERE driver_id = ?",
            (user["id"],),
        ).fetchone():
            raise HTTPException(status_code=409, detail="Comparte tu ubicación antes de conectarte")
        db.execute("UPDATE users SET is_online = ? WHERE id = ?", (int(payload.is_online), user["id"]))
        if not payload.is_online:
            db.execute(
                "UPDATE ride_offers SET status = 'cancelled', responded_at = ? "
                "WHERE driver_id = ? AND status = 'offered'",
                (now(), user["id"]),
            )
        dispatch_waiting_rides(db)
    return {"is_online": payload.is_online}


@app.get("/api/rides/available")
def available_rides(user: Annotated[dict, Depends(require_role("driver"))]):
    with connect_db() as db:
        dispatch_waiting_rides(db)
        rows = db.execute(
            """
            SELECT rides.*, offers.ring_m AS offer_ring_m,
                   offers.distance_m AS driver_distance_m
            FROM ride_offers offers
            JOIN rides ON rides.id = offers.ride_id
            WHERE offers.driver_id = ? AND offers.status = 'offered'
              AND rides.status = 'requested'
            ORDER BY offers.offered_at
            """,
            (user["id"],),
        ).fetchall()
        return [ride_response(db, row) for row in rows]


@app.get("/api/rides")
def list_rides(user: Annotated[dict, Depends(current_user)]):
    with connect_db() as db:
        if user["role"] == "admin":
            rows = db.execute("SELECT * FROM rides ORDER BY created_at DESC").fetchall()
        elif user["role"] == "driver":
            rows = db.execute(
                "SELECT * FROM rides WHERE driver_id = ? ORDER BY created_at DESC", (user["id"],)
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT * FROM rides WHERE client_id = ? ORDER BY created_at DESC", (user["id"],)
            ).fetchall()
        return [ride_response(db, row) for row in rows]


@app.post("/api/rides", status_code=201)
def request_ride(payload: RideInput, user: Annotated[dict, Depends(require_role("client"))]):
    distance, duration = route_estimate(
        payload.pickup_lat, payload.pickup_lon,
        payload.destination_lat, payload.destination_lon,
    )
    if distance < 0.1:
        raise HTTPException(status_code=400, detail="El destino debe estar al menos a 100 metros")
    with connect_db() as db:
        settings = read_settings(db)
        amount = fare_estimate(distance, duration, settings)
        cursor = db.execute(
            """
            INSERT INTO rides (
                client_id, status, payment_method, pickup_lat, pickup_lon, destination_lat, destination_lon,
                estimated_distance_km, estimated_duration_min, amount, pickup_address, destination_address, created_at
            ) VALUES (?, 'requested', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user["id"], payload.payment_method, payload.pickup_lat, payload.pickup_lon, payload.destination_lat,
                payload.destination_lon, round(distance, 2), round(duration), amount,
                payload.pickup_address.strip(), payload.destination_address.strip(), now(),
            ),
        )
        row = db.execute("SELECT * FROM rides WHERE id = ?", (cursor.lastrowid,)).fetchone()
        dispatch_waiting_rides(db)
        return ride_response(db, row)


@app.post("/api/rides/{ride_id}/accept")
def accept_ride(ride_id: int, user: Annotated[dict, Depends(require_role("driver"))]):
    with connect_db() as db:
        dispatch_waiting_rides(db)
        offer = db.execute(
            """
            UPDATE ride_offers SET status = 'accepted', responded_at = ?
            WHERE ride_id = ? AND driver_id = ? AND status = 'offered'
              AND EXISTS (
                  SELECT 1 FROM rides
                  WHERE rides.id = ride_offers.ride_id AND rides.status = 'requested'
              )
            """,
            (now(), ride_id, user["id"]),
        )
        if offer.rowcount == 0:
            raise HTTPException(status_code=409, detail="Este viaje no está asignado a tu cuenta")
        result = db.execute(
            "UPDATE rides SET driver_id = ?, status = 'accepted' "
            "WHERE id = ? AND status = 'requested'",
            (user["id"], ride_id),
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=409, detail="El viaje ya fue tomado o no existe")
        row = db.execute("SELECT * FROM rides WHERE id = ?", (ride_id,)).fetchone()
        dispatch_waiting_rides(db)
        return ride_response(db, row)


@app.post("/api/rides/{ride_id}/decline")
def decline_ride(ride_id: int, user: Annotated[dict, Depends(require_role("driver"))]):
    with connect_db() as db:
        result = db.execute(
            """
            UPDATE ride_offers SET status = 'declined', responded_at = ?
            WHERE ride_id = ? AND driver_id = ? AND status = 'offered'
              AND EXISTS (
                  SELECT 1 FROM rides
                  WHERE rides.id = ride_offers.ride_id AND rides.status = 'requested'
              )
            """,
            (now(), ride_id, user["id"]),
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=409, detail="No tienes una oferta activa para este viaje")
        ride = db.execute("SELECT * FROM rides WHERE id = ?", (ride_id,)).fetchone()
        dispatch_next_driver(db, ride)
        dispatch_waiting_rides(db)
    return {"ride_id": ride_id, "status": "declined"}


@app.post("/api/rides/{ride_id}/start")
def start_ride(ride_id: int, user: Annotated[dict, Depends(require_role("driver"))]):
    with connect_db() as db:
        result = db.execute(
            "UPDATE rides SET status = 'in_progress', started_at = ? "
            "WHERE id = ? AND driver_id = ? AND status = 'accepted'",
            (now(), ride_id, user["id"]),
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=409, detail="No se puede iniciar este viaje")
        return dict(db.execute("SELECT * FROM rides WHERE id = ?", (ride_id,)).fetchone())


@app.post("/api/rides/{ride_id}/complete")
def complete_ride(ride_id: int, user: Annotated[dict, Depends(require_role("driver"))]):
    with connect_db() as db:
        row = db.execute(
            "SELECT * FROM rides WHERE id = ? AND driver_id = ? AND status = 'in_progress'",
            (ride_id, user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=409, detail="No se puede completar este viaje")
        db.execute(
            "UPDATE rides SET status = 'completed', completed_at = ?, share_token_hash = NULL "
            "WHERE id = ?",
            (now(), ride_id),
        )
        db.execute(
            "INSERT INTO payments (ride_id, amount, method, status, created_at) "
            "VALUES (?, ?, ?, 'pending', ?)",
            (ride_id, row["amount"], row["payment_method"], now()),
        )
        dispatch_waiting_rides(db)
        return dict(db.execute("SELECT * FROM rides WHERE id = ?", (ride_id,)).fetchone())


@app.post("/api/rides/{ride_id}/share")
def create_ride_share(
    ride_id: int,
    user: Annotated[dict, Depends(require_role("client"))],
):
    share_token = secrets.token_urlsafe(32)
    token_hash = hmac.new(SECRET_KEY, share_token.encode(), hashlib.sha256).hexdigest()
    with connect_db() as db:
        result = db.execute(
            "UPDATE rides SET share_token_hash = ? "
            "WHERE id = ? AND client_id = ? AND status IN ('accepted', 'in_progress')",
            (token_hash, ride_id, user["id"]),
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="No hay un viaje activo para compartir")
    return {"token": share_token}


@app.get("/api/shared/{share_token}")
def get_shared_ride(share_token: str):
    token_hash = hmac.new(SECRET_KEY, share_token.encode(), hashlib.sha256).hexdigest()
    with connect_db() as db:
        row = db.execute(
            """
            SELECT rides.id, rides.status, rides.pickup_lat, rides.pickup_lon,
                   rides.destination_lat, rides.destination_lon, rides.estimated_distance_km,
                   rides.estimated_duration_min, rides.driver_id, users.name AS driver_name,
                   driver_locations.lat AS driver_lat, driver_locations.lon AS driver_lon,
                   driver_locations.updated_at AS location_updated_at,
                   driver_profiles.vehicle_make, driver_profiles.vehicle_model,
                   driver_profiles.vehicle_color, driver_profiles.license_plate
            FROM rides
            LEFT JOIN users ON users.id = rides.driver_id
            LEFT JOIN driver_locations ON driver_locations.driver_id = rides.driver_id
            LEFT JOIN driver_profiles ON driver_profiles.driver_id = rides.driver_id
            WHERE rides.share_token_hash = ? AND rides.status IN ('accepted', 'in_progress')
            """,
            (token_hash,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="El enlace compartido no es válido")
    result = dict(row)
    location_cutoff = datetime.now(timezone.utc) - timedelta(seconds=DRIVER_LOCATION_MAX_AGE_SECONDS)
    if not result["location_updated_at"] or datetime.fromisoformat(
        result["location_updated_at"]
    ) < location_cutoff:
        result["driver_lat"] = None
        result["driver_lon"] = None
    result.pop("location_updated_at")
    return result


@app.get("/s/{share_token}", include_in_schema=False)
def shared_ride_page(share_token: str):
    del share_token
    return FileResponse(ROOT / "static" / "share.html")


@app.post("/api/rides/{ride_id}/rating", status_code=201)
def rate_ride(
    ride_id: int,
    payload: RideRatingInput,
    user: Annotated[dict, Depends(current_user)],
):
    with connect_db() as db:
        ride = db.execute(
            "SELECT client_id, driver_id, status FROM rides WHERE id = ?",
            (ride_id,),
        ).fetchone()
        if not ride or ride["status"] != "completed" or not ride["driver_id"]:
            raise HTTPException(status_code=409, detail="Solo puedes calificar viajes completados")
        if user["id"] == ride["client_id"]:
            rated_id = ride["driver_id"]
        elif user["id"] == ride["driver_id"]:
            rated_id = ride["client_id"]
        else:
            raise HTTPException(status_code=403, detail="No participaste en este viaje")
        try:
            db.execute(
                """
                INSERT INTO ride_ratings (ride_id, rater_id, rated_id, score, comment, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ride_id, user["id"], rated_id, payload.score, payload.comment.strip(), now()),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Ya calificaste este viaje") from exc
    return {"ride_id": ride_id, "score": payload.score}


@app.post("/api/rides/{ride_id}/payment")
def confirm_payment(ride_id: int, user: Annotated[dict, Depends(require_role("driver"))]):
    with connect_db() as db:
        result = db.execute(
            """
            UPDATE payments SET status = 'paid', paid_at = ?
            WHERE ride_id = ? AND status = 'pending'
              AND EXISTS (
                SELECT 1 FROM rides
                WHERE rides.id = payments.ride_id AND rides.driver_id = ? AND rides.status = 'completed'
              )
            """,
            (now(), ride_id, user["id"]),
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=409, detail="No hay un pago pendiente de este viaje")
        return {"ride_id": ride_id, "status": "paid"}


@app.post("/api/rides/{ride_id}/cancel")
def cancel_ride(ride_id: int, user: Annotated[dict, Depends(require_role("client"))]):
    with connect_db() as db:
        result = db.execute(
            "UPDATE rides SET status = 'cancelled' WHERE id = ? AND client_id = ? AND status = 'requested'",
            (ride_id, user["id"]),
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=409, detail="Solo puedes cancelar solicitudes aún no aceptadas")
        db.execute(
            "UPDATE ride_offers SET status = 'cancelled', responded_at = ? "
            "WHERE ride_id = ? AND status = 'offered'",
            (now(), ride_id),
        )
        dispatch_waiting_rides(db)
    return {"ride_id": ride_id, "status": "cancelled"}


@app.put("/api/me/location")
def update_location(
    payload: Coordinates,
    user: Annotated[dict, Depends(require_role("driver"))],
):
    with connect_db() as db:
        db.execute(
            """
            INSERT INTO driver_locations (driver_id, lat, lon, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(driver_id) DO UPDATE SET lat = excluded.lat, lon = excluded.lon, updated_at = excluded.updated_at
            """,
            (user["id"], payload.lat, payload.lon, now()),
        )
        dispatch_waiting_rides(db)
    return {"status": "updated"}


@app.put("/api/rides/{ride_id}/location")
def update_ride_location(
    ride_id: int,
    payload: Coordinates,
    user: Annotated[dict, Depends(require_role("driver"))],
):
    with connect_db() as db:
        ride = db.execute(
            "SELECT id FROM rides WHERE id = ? AND driver_id = ? AND status = 'in_progress'",
            (ride_id, user["id"]),
        ).fetchone()
        if not ride:
            raise HTTPException(status_code=409, detail="No tienes un viaje en curso con ese identificador")
        db.execute(
            """
            INSERT INTO driver_locations (driver_id, lat, lon, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(driver_id) DO UPDATE SET lat = excluded.lat, lon = excluded.lon, updated_at = excluded.updated_at
            """,
            (user["id"], payload.lat, payload.lon, now()),
        )
        return {"ride_id": ride_id, "status": "updated"}


@app.get("/api/payments")
def list_payments(user: Annotated[dict, Depends(current_user)]):
    query = """
        SELECT p.*, r.client_id, r.driver_id, r.status AS ride_status
        FROM payments p JOIN rides r ON r.id = p.ride_id
    """
    params: tuple = ()
    if user["role"] == "client":
        query += " WHERE r.client_id = ?"
        params = (user["id"],)
    elif user["role"] == "driver":
        query += " WHERE r.driver_id = ?"
        params = (user["id"],)
    query += " ORDER BY p.created_at DESC"
    with connect_db() as db:
        payments = db.execute(query, params).fetchall()
    result = []
    for payment in payments:
        item = dict(payment)
        item["driver_net"] = round(item["amount"] * DRIVER_SHARE, 2)
        result.append(item)
    return result


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="frontend")
