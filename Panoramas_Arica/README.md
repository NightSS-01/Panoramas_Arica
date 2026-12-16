# Panoramas Arica

Plataforma web para descubrir y reservar actividades turísticas y recreativas de Arica. Los proveedores publican sus actividades, las personas reservan cupos y un administrador gestiona las cuentas y atiende consultas.

> Prototipo académico. Los pagos usan el ambiente de integración (pruebas) de Webpay Plus: no se realizan cobros reales.

## Funcionalidades

**Usuario**
- Registro e inicio de sesión con correo o con Google.
- Búsqueda por texto, modalidad y cantidad de participantes.
- Reserva de hasta 6 cupos por salida, con los datos de cada asistente.
- Pago de prueba con Webpay Plus; los cupos se retienen 10 minutos.
- "Mis reservas" y cancelación hasta 48 horas antes de la actividad.

**Proveedor**
- Crear, editar, ocultar y eliminar actividades.
- Hasta 4 imágenes por actividad (JPG o PNG, máximo 2 MB cada una).
- Fechas, horas y cupos por salida.
- Ver reservas y asistentes, y cancelar reservas.

**Administrador**
- Resumen general.
- Crear, editar, desactivar y reactivar proveedores.
- Responder consultas.
- Ver reservas y marcar devoluciones como realizadas.

## Tecnologías

- Python 3.12 o superior
- Django 6.1.3
- SQLite
- Templates de Django, HTML, CSS, Bootstrap y JavaScript
- django-crispy-forms y crispy-bootstrap5
- Transbank SDK y google-auth

## Estructura

| Carpeta | Responsabilidad |
| --- | --- |
| `core/` | Inicio, buscador, detalle y diseño base |
| `cuentas/` | Usuarios, roles, login, panel del administrador y consultas |
| `actividades/` | Panel del proveedor, actividades, fechas, cupos e imágenes |
| `reservas/` | Reservas, asistentes, pagos y cancelaciones |
| `Panoramas_Arica/` | Configuración del proyecto |

## Instalación

### 1. Clonar el repositorio

```bash
git clone https://github.com/NightSS-01/Panoramas_Arica.git
cd Panoramas_Arica
```

### 2. Crear y activar el entorno virtual

Windows (PowerShell):

```powershell
py -m venv venv
venv\Scripts\Activate.ps1
```

Linux o macOS:

```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Instalar las dependencias

```bash
pip install -r requirements.txt
```

### 4. Configurar las variables de entorno

Crear un archivo `.env` junto a `manage.py`:

```env
SECRET_KEY=escribe-una-clave-larga-y-secreta
DEBUG=True
ALLOWED_HOSTS=127.0.0.1,localhost
GOOGLE_CLIENT_ID=
```

Para generar una `SECRET_KEY`:

```bash
python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
```

`GOOGLE_CLIENT_ID` solo es necesario para el inicio de sesión con Google. El archivo `.env` no debe subirse al repositorio.

### 5. Preparar la base de datos

```bash
python manage.py migrate
python manage.py loaddata categorias
```

Las migraciones crean los tres roles: usuario, proveedor y administrador.

### 6. Iniciar el servidor

```bash
python manage.py runserver
```

Abrir <http://127.0.0.1:8000/>.

## Crear el primer administrador

```bash
python manage.py createsuperuser

```
Luego, desde el panel de administrador, se crean las cuentas de los proveedores.

## Accesos

| Ruta | Para quién |
| --- | --- |
| `/cuentas/login/` | Usuarios |
| `/cuentas/proveedores/login/` | Proveedores |
| `/cuentas/administradores/login/` | Administradores |
| `/admin/` | Superusuario (administrador de Django) |

## Pagos de prueba

El pago usa las credenciales de integración incluidas en el SDK de Transbank y requiere conexión a internet. Las tarjetas de prueba están en la documentación de [Transbank Developers](https://www.transbankdevelopers.cl/).

## Limitaciones actuales

- No hay cobros reales ni devoluciones automáticas.
- No se envían correos.
- El usuario todavía no puede ver en la plataforma la respuesta a sus consultas.
- No hay filtro por fecha ni por categoría en el buscador.
