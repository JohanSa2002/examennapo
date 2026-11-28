# Chiriquí, S.A. — Sitio web de turismo

Proyecto final de **Ingeniería Web** (Universidad Tecnológica de Panamá).
Aplicación en **Python + Flask** para administrar clientes, promociones, proveedores,
giras, reservas y pagos, con replicación en tiempo real hacia PostgreSQL/Supabase y MongoDB.

![Portada](static/img/hero-volcan-baru.jpg)

## Puesta en marcha (Windows, PowerShell)

Requiere Python 3.11 o superior.

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
```

```powershell
Copy-Item .env.example .env
```

```powershell
.\.venv\Scripts\flask --app run seed
```

```powershell
.\.venv\Scripts\python run.py
```

Abra <http://127.0.0.1:5000>. En Linux use `.venv/bin/` en lugar de `.\.venv\Scripts\`
y `cp` en lugar de `Copy-Item`.

### Acceso

| Rol | Usuario | Contraseña |
|---|---|---|
| Administrador | `admin` | `admin2026` (pedida en el enunciado) |
| Cliente | Se crea en **Crear cuenta**, o lo crea el administrador | — |

El administrador se crea solo la primera vez. Como la contraseña es pública, cámbiela en
**Mi cuenta** si publica el sitio.

## Qué cubre (I Parte del examen)

| Requisito | Dónde |
|---|---|
| CRUD de clientes (nuevos y frecuentes) | Administración → Clientes |
| CRUD de promociones (descuentos y eventos) | Administración → Promociones |
| CRUD de proveedores (insumos, logística) | Administración → Proveedores |
| CRUD de servicios / giras | Administración → Servicios |
| Reserva de giras con duración | Giras → Reservar; Administración → Reservas |
| Itinerario cotidiano | Plantilla en cada gira; ajustable en cada reserva |
| Ingreso protegido administrador / cliente | `/ingresar` |
| El cliente organiza, agenda, compra y paga | Mis viajes |
| Pago con Yappy (simulado) | Reserva → Pagar con Yappy |
| Archivo JSON automático | `instance/transactions/TX-….json` y botón **Descargar JSON** |
| Correo al cliente y a la empresa | Administración → Correos |
| Captura JPG/PNG para validación | El cliente la sube; el administrador aprueba o rechaza |
| Base de origen + réplica relacional + réplica no relacional | Administración → Replicación |

## Replicación en tiempo real

```
                         ┌──> PostgreSQL / Supabase   (relacional)
SQLite (origen) ── hilo ─┤
                         └──> MongoDB                 (no relacional)
```

1. Cada cambio se anota en la tabla `replication_log` **dentro de la misma transacción**.
2. Un hilo en segundo plano lo copia a las réplicas apenas se confirma.
3. Si una réplica se cae, la otra sigue; la caída se pone al día cuando regresa.
4. Una réplica nueva, vaciada o cambiada por otra (por ejemplo, de Docker a la nube) se
   llena sola con todos los datos. Use una base distinta para cada instalación del sitio:
   la réplica queda igual a su origen y se borra lo demás.
5. Las contraseñas (ni siquiera cifradas) **no se replican**.
6. Las réplicas no tienen llaves foráneas: son copias, la validación ocurre en el origen.

### Opción A: réplicas locales con Docker

Abra Docker Desktop y ejecute:

```powershell
docker compose up -d
```

Ponga en `.env`:

```
SUPABASE_DB_URL=postgresql://chiriqui:chiriqui_local@127.0.0.1:5433/chiriqui
MONGO_URI=mongodb://127.0.0.1:27018
```

### Opción B: nube (Supabase + MongoDB Atlas)

- `SUPABASE_DB_URL`: en Supabase, **Connect → Session pooler**. Si la contraseña tiene
  símbolos, codifíquelos en la URL (por ejemplo `@` → `%40`). Las tablas se crean en el
  esquema `chiriqui`; no lo agregue a los esquemas expuestos por la API.
- `MONGO_URI`: la cadena `mongodb+srv://…` de Atlas.

Reinicie el servidor. Para copiar todo de nuevo use **Resincronizar todo** o:

```powershell
.\.venv\Scripts\flask --app run replicar --todo
```

Demostración sugerida: abra **Replicación** en una ventana, cree un proveedor en otra y
observe cómo cambian los contadores. Detenga MongoDB (`docker compose stop mongo`), haga un
cambio y vuelva a iniciarlo (`docker compose start mongo`) para ver cómo se recupera.

## Correo

Sin `SMTP_HOST`, cada correo se guarda como archivo `.eml` en `instance/mail` (se abre con
Outlook o Thunderbird) y figura como **simulado**. Para enviarlos complete `SMTP_*` en
`.env`, apuntando a su proveedor o al servidor de correo interno de la red LAN.

## Publicar en la red LAN o en el servidor

En `.env` ponga `HOST=0.0.0.0`, reinicie y entre desde otro equipo con
`http://IP-DEL-SERVIDOR:5000` (permita el puerto en el firewall). `run.py` usa el servidor
Waitress; ejecute **una sola instancia**, porque el hilo de replicación vive dentro de ella.
Con HTTPS active además `SESSION_COOKIE_SECURE=1`.

## Seguridad

Útil para la prueba de defensa/ataque:

- Contraseñas con hash; bloqueo de 5 minutos tras 5 intentos fallidos.
- Protección CSRF en todos los formularios y cabeceras `Content-Security-Policy`,
  `X-Frame-Options` y `nosniff`.
- Cada cliente solo ve sus reservas, pagos y archivos.
- Consultas parametrizadas (ORM) y plantillas con escape automático.
- Capturas verificadas como imagen real, regeneradas sin metadatos y guardadas fuera de la
  carpeta pública.

Limitaciones: el tráfico va sin cifrar si no se configura HTTPS, y el límite de intentos se
reinicia con el servidor.

## Pruebas

```powershell
.\.venv\Scripts\python -m pytest
```

Usan una base temporal, una réplica relacional SQLite y MongoDB en memoria (`mongomock`);
no necesitan servidores externos.

## Estructura

```
chiriqui/            aplicación Flask
  models.py          base de datos de origen
  routes/            público, ingreso, cliente, administración
  services/          reservas, pagos/JSON/correo, replicación
templates/  static/  interfaz (paleta y tipografías de examennapo.md)
scripts/             generador de ilustraciones e iconos
tests/               pruebas automáticas
docker-compose.yml   PostgreSQL y MongoDB locales
```

## Notas

- **Yappy es una simulación**: no se conecta con el banco ni mueve dinero.
- Las imágenes son ilustraciones generadas por `scripts/generate_assets.py`. Puede
  reemplazarlas por fotografías (con los textos de `examennapo.md`) usando los mismos nombres.
- Los datos de ejemplo son ficticios.
- La II Parte (red LAN) y la III Parte (servidores Linux, túnel SSH, FTP) del examen se
  realizan aparte y no están en este repositorio.

## Crear el .ZIP de entrega

```powershell
git archive --format=zip -o chiriqui-entrega.zip HEAD
```
