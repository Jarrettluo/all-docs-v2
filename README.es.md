<div align="center">

# All Docs v2

**Biblioteca de documentos autoalojada: ingesta multiformato · búsqueda de texto completo a nivel de página · lectura inmersiva · colecciones · multiusuario · uso compartido público**

FastAPI · PostgreSQL (tsvector + pg_trgm) · HTML/CSS/JS puro (sin paso de compilación, sin empaquetador)

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![No Build Step](https://img.shields.io/badge/frontend-no%20build%20step-brightgreen)]()

**Idiomas:** [English](README.md) · [简体中文](README.zh-CN.md) · [Français](README.fr.md) · Español · [Русский](README.ru.md) · [العربية](README.ar.md)

</div>

![Estantería](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/02-shelf.png)

---

## Descripción general

Una biblioteca de documentos autoalojada. PDF, Word, PPT, Excel, Markdown, HTML e imágenes entran por
una misma tubería de ingesta, se organizan en colecciones, se pueden buscar en chino e inglés con
resultados que apuntan a una página concreta, y se abren directamente en el lector en esa página.

- **Ingesta** — análisis multiformato, deduplicación SHA-256, agrupación automática, extracción de metadatos, CLI de importación masiva
- **Búsqueda** — segmentación jieba + índice de texto completo de PostgreSQL + recuperación difusa pg_trgm; resultados agrupados por colección / lote / tipo / año
- **Lectura** — modos reflow / original / presentación a pantalla completa; Word, PPT y Excel tienen su propio camino de renderizado
- **Organización** — colecciones (entidades de primer nivel), listas transversales, lotes, etiquetas
- **Multiusuario** — tres roles + seis permisos de capacidad con anulaciones por usuario; registro, inicio de sesión, gestión de usuarios
- **Uso compartido** — enlaces públicos para un documento o una colección completa, con contraseña, caducidad y límite de descargas opcionales; lectura archivo por archivo más descarga zip
- **Gobernanza** — papelera (30 días), historial de versiones, registro de auditoría, estadísticas
- **Agentes** — puntos finales REST + tokens de acceso personal para que los agentes de IA puedan buscar y subir

Código: unas 10 000 líneas de Python y 13 000 de frontend (JS/CSS/HTML). Sin npm, sin empaquetador.

---

## Funciones

### 📚 Estantería e ingesta

| Capacidad | Detalles |
|---|---|
| **Formatos** | PDF, Word (doc/docx/wps/rtf), PPT (ppt/pptx/dps), Excel (xls/xlsx/csv/et), TXT / Markdown / HTML, imágenes (OCR) |
| **Validación** | Lista blanca de extensiones + verificación de bytes mágicos; 200 MB por archivo por defecto (`MAX_UPLOAD_MB`) |
| **Deduplicación** | Huella SHA-256; los duplicados se omiten |
| **Agrupación automática** | Nombres de serie (`第01讲/第02讲`), de norma (`GB/T 35273-2020`) y de patente se detectan en el nombre del archivo y se adjuntan a una **colección existente** con ese nombre; si no, el documento queda sin clasificar |
| **Metadatos** | Número de norma, de patente y año se detectan automáticamente; colección, lote, etiquetas, editorial y notas son editables |
| **Acciones masivas** | Seleccionar varios documentos para fijar colección, lote, etiquetas, añadir a una lista, comprimirlos en zip o enviarlos a la papelera |
| **Descarga zip** | Hasta 200 documentos por archivo |
| **Listas** | Listas personalizadas transversales, conservadas en orden de inserción |
| **Lotes** | Una etiqueta de texto libre compartida por documentos ingeridos juntos; agrupar, filtrar y editar en bloque |
| **CLI de importación** | `import.py` recorre un árbol de directorios; cada subdirectorio se convierte en una colección |

### 🗂 Colecciones

Una colección es una entidad (tabla `families`). Los documentos le pertenecen a través de `family_id`; un documento pertenece a exactamente una colección.

- **Tipos** — curso / seminario / serie / proyecto / otro
- **Atributos** — nombre, descripción, ponente, portada, visibilidad (interna / solo administradores), compartición con miembros, estado (activa / archivada)
- **Orden** — manual o temporal; las colecciones de series temporales (boletines diarios) se agrupan por mes en la página de inicio
- **Páginas** — la estantería agrupa los documentos por colección (6 por colección por defecto, ampliable); un índice de colecciones las lista todas; cada página de colección lista sus documentos
- **Listas** — los documentos sin clasificar forman su propio grupo; las colecciones vacías heredadas se pueden archivar o eliminar (eliminar solo desvincula documentos, nunca los borra)

### 🔍 Búsqueda de texto completo

- **Segmentación china + recuperación dual por bigramas** — tanto términos cortos (`检索`) como frases largas (`个人信息安全规范`) coinciden, sin Elasticsearch ni complemento de búsqueda
- **Dos modos** — `exact` (Y de términos, ordenado por `ts_rank_cd`) y `fuzzy` (similitud `pg_trgm`, tolerante a erratas); un resultado exacto vacío pasa automáticamente a difuso
- **Sintaxis** — `"数据 仓房"` entre comillas = frase; `-废弃` excluye un término
- **Clasificación ponderada** — coincidencia en título > frase exacta > términos dispersos
- **Ubicación** — número de coincidencias, páginas, fragmentos resaltados
- **Resultados agrupados** — por colección / lote / tipo / año
- **Abrir en la coincidencia** — el lector salta a la página y la resalta

![Búsqueda](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/03-search.png)

### 📖 Lectura

Tres modos de renderizado, elegidos automáticamente según el tipo de documento.

**① Reflow (documentos de texto)** — el cuerpo se recompone

- Tamaño de letra 13–24 px, interlineado 1,4–2,3, tres anchos de columna (estrecho / medio / ancho)
- Temas blanco papel / crema / nocturno
- Índice generado a partir de los niveles de título, sección actual resaltada al desplazar
- Texto seleccionable; ←/→ para pasar página

![Lectura reflow](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/04-reader-reflow.png)

**② Diseño original (PDF / Office)** — la página original se conserva, renderizada página a página con pdf.js

- pdf.js 6.5, peticiones por rango bajo demanda, los archivos grandes cargan solo la página actual
- Zoom, selección de texto alineada a los glifos reales (`TextLayer`); las páginas escaneadas ofrecen un botón «ver texto» para el resultado de OCR
- Índice por páginas; la página encontrada se marca en rojo

![Diseño original](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/05-reader-original.png)

**③ Presentación a pantalla completa** — solo queda la página

- Teclado (←/→/espacio/Inicio/Fin), rueda del ratón, deslizamiento táctil
- Salir con Esc o el botón de la esquina superior izquierda
- Los documentos HTML se muestran como páginas web reales (sus estilos y scripts siguen funcionando)

![Presentación](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/10-present.png)

También: el progreso de lectura se guarda por usuario («continuar leyendo» retoma en un clic); anterior/siguiente de la misma colección al final del documento; los originales HTML se renderizan en un iframe aislado.

![Tipografía](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/06-reader-typography.png)

### 📄 Fidelidad por formato

**Word / PPT** — convertidos a PDF con LibreOffice y luego entregados a pdf.js, compartiendo zoom, selección de texto, paginación bajo demanda y presentación con los PDF.
El repositorio incluye `deploy/fonts/69-office-cn-fonts.conf`, que asigna los nombres de fuente chinos declarados en los documentos («SimSun», «Microsoft YaHei», …) a Noto CJK para que los glifos, anchos y alturas de línea sigan siendo correctos.

![Word](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/07-word.png)

**Excel** — sin conversión a PDF; x-spreadsheet renderiza la hoja en sí: anchos de columna, celdas combinadas, colores de tema, formatos numéricos, fórmulas, varias hojas.

![Excel](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/08-excel.png)

**PPT** — mismo camino que Word (conversión a PDF y luego renderizado página a página).

![PPT](https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/09-ppt.png)

**HTML** — renderizado en un iframe `sandbox` sin `allow-same-origin`. La página conserva sus estilos y scripts, pero no puede acceder a las cookies ni al localStorage del sitio.

### 📤 Uso compartido

Los enlaces públicos viven en `/s/{token}` y no requieren cuenta.

| Aspecto | Comportamiento |
|---|---|
| **Alcance** | Un solo documento o una colección completa |
| **Compartir colección** | Un manifiesto de todos los miembros: cada uno se puede leer y descargar por separado, o descargar toda la colección en zip |
| **Contraseña** | Opcional; una verificación correcta coloca una cookie de acceso de 12 horas |
| **Caducidad** | 1 día / 7 días / 30 días / nunca |
| **Límite de descargas** | Opcional. Las descargas por archivo y de todo el archivo zip cuentan; agotado, solo lectura |
| **Lectura anónima** | Los visitantes leen los documentos autorizados en el lector, en solo lectura |
| **Registro de accesos** | IP, agente de usuario, hora y acción (ver / descargar), agregados por compartición |
| **Página de destino** | Un mismo diseño para documentos y colecciones: apodo del que comparte y fecha arriba, enlace al sitio abajo |

El uso compartido de colecciones mantiene semántica de archivo: cada miembro listado es accesible y
todo lo que quede fuera del alcance devuelve 404 sea cual sea el parámetro `doc`. Mover un documento
compartido a la papelera invalida sus comparticiones de inmediato.

### 🗑 Papelera e historial de versiones

- **Papelera** — el borrado es suave, se conserva 30 días (`TRASH_KEEP_DAYS`), restaurable; también se admite el borrado permanente
- **Versiones** — reemplazar el contenido archiva el archivo anterior; se conservan las últimas 10 (`VERSION_KEEP`) y se pueden restaurar

### 🧾 Auditoría y estadísticas

- **Registro de auditoría** — registra inicio / cierre de sesión / registro, subida, descarga, visualización, edición de metadatos, reanálisis, borrado, creación y revocación de comparticiones, visitas a comparticiones, creación / modificación / borrado de usuarios y tokens, y acciones masivas. Filtrable por acción, usuario y fecha; las entradas de más de 180 días se pueden purgar
- **Estadísticas** — número de documentos, distribución por tipo, número de colecciones / lotes, páginas y caracteres, documentos populares (vistas / descargas), fallos de análisis

### 🤖 Acceso de agentes

Puntos finales REST más un prompt copiable (panel «Conectar IA» de la aplicación):

| Punto final | Propósito |
|---|---|
| `POST /api/agent/search` | Búsqueda (reordenada, devuelve páginas y fragmentos) |
| `GET /api/agent/doc/{id}` | Texto completo (paginado) |
| `GET /api/agent/doc/{id}/download` | Descargar el original |
| `POST /api/agent/upload` | Subir un documento |

- Autenticación: `Authorization: Bearer <token>`
- Los tokens se emiten por usuario, valen 90 días por defecto, se guardan solo como hash; se pueden desactivar, revocar o rotar. Cada usuario tiene un «token predeterminado» que se copia junto al prompt
- Las claves globales heredadas siguen aceptándose (`AGENT_API_KEY` o `data/agent_key.txt`)
- Cada llamada se registra en `agent_calls` y se ve en «Registro de llamadas»

### 👥 Usuarios y permisos

**Tres roles**, cada uno con permisos predeterminados; a cada usuario se le puede dar su propia lista:

| Rol | Ver | Descargar | Subir | Compartir | Eliminar | Gestionar usuarios |
|---|:--:|:--:|:--:|:--:|:--:|:--:|
| **Admin** `admin` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Usuario** `user` | ✅ | ✅ | ✅ | ✅ | — | — |
| **Lector** `viewer` | ✅ | ✅ | — | — | — | — |

Seis permisos de capacidad:

| Permiso | Significado |
|---|---|
| `view` | Navegar la estantería, buscar, abrir el lector |
| `download` | Descargar archivos originales |
| `upload` | Subir, editar metadatos, reanalizar |
| `share` | Crear y revocar comparticiones públicas |
| `delete` | Eliminar documentos |
| `manage` | Gestionar usuarios, colecciones y ajustes del sistema |

**Regla de anulación** — el rol solo fija valores predeterminados; en cuanto un usuario tiene una lista explícita, manda esa lista.

**Registro y cuentas**

- Registro abierto por defecto (`ALLOW_REGISTER=1`, `0` para cerrarlo); las cuentas nuevas son usuarios normales
- Sin ningún usuario en la base, la primera cuenta registrada pasa a ser admin
- Las cuentas son números móviles de 11 dígitos o direcciones de correo; las contraseñas tienen al menos 6 caracteres
- Contraseñas PBKDF2-SHA256 / 210k rondas, solo hash
- Sesiones: cookies sin estado firmadas con HMAC (`httponly`, `samesite=lax`, 30 días)
- Cada petición relee la fila del usuario: desactivar una cuenta o cambiar permisos surte efecto de inmediato
- Límites: 10 inicios de sesión fallidos por IP / 5 minutos; 6 registros fallidos por IP / 5 minutos
- El usuario puede cambiar su propia contraseña (se pide la anterior)

**Protecciones de borde**

- El último admin no puede ser degradado, desactivado ni eliminado
- No se puede eliminar o desactivar a uno mismo
- Eliminar un usuario no elimina sus documentos; la propiedad se borra (pasan a ser públicos)
- Propiedad: uno gestiona sus propios documentos; los de otros requieren `manage` o la capacidad correspondiente

**Dónde se aplican los controles**

Todo se aplica en `_required_perm()` de `app/main.py`, que asigna ruta + método HTTP a una capacidad,
evaluada en un middleware único; las acciones masivas se vuelven a comprobar en el manejador. El
frontend oculta las entradas según el permiso, pero el servidor es el punto real de aplicación.

### 📱 Móvil y PWA

- Cuatro pestañas abajo: estantería / búsqueda / subir / perfil; la barra lateral pasa a ser un cajón
- En escritorio la barra lateral se pliega en un raíl de iconos; el estado plegado sobrevive a la recarga
- Panel de subida: selector de varios archivos, progreso de subida, estado del análisis
- Los detalles del documento son una página completa en móvil
- Lector: toque para mostrar la barra de herramientas, modo inmersivo; el modo original admite deslizamiento y un botón de salida en presentación
- PWA: `manifest.webmanifest` + service worker (network-first para páginas, stale-while-revalidate para recursos estáticos, `/api/` nunca en caché) + página sin conexión

<table>
  <tr>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/11-mobile-shelf.png" width="240" alt="Estantería móvil"></td>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/12-mobile-reader.png" width="240" alt="Lector reflow móvil"></td>
    <td><img src="https://gcore.jsdelivr.net/gh/Jarrettluo/all-docs-v2@main/docs/screenshots/13-mobile-original.png" width="240" alt="Lector original móvil"></td>
  </tr>
</table>

---

## Inicio rápido

| Vía | Para quién | Tiempo |
|---|---|---|
| **Docker Compose** (recomendado) | Despliegue en un solo equipo | ~5 minutos (primera descarga de imagen) |
| Bare metal + systemd | PostgreSQL / almacenamiento compatible con S3 ya existente | ~15 minutos |
| Solo la aplicación | Base de datos y almacenamiento de objetos gestionados | ~10 minutos |

**Recursos:** los tres contenedores ocupan unos 400 MB de RAM. Dé al equipo al menos 2 GB de memoria
disponible (LibreOffice consume brevemente unos cientos de MB más al convertir Word / PPT). El disco es
sobre todo la imagen (~1 GB) más sus documentos.

---

## 🐳 Despliegue con Docker Compose (recomendado)

Un comando levanta PostgreSQL + MinIO + la aplicación. La base, las tablas y el cubo se crean al primer arranque.

### 1. Configuración

```bash
git clone https://github.com/Jarrettluo/all-docs-v2.git
cd all-docs-v2

cp .env.example .env
vi .env
```

Obligatorio en `.env`:

```bash
SESSION_SECRET=***                       # clave de firma de sesión, openssl rand -hex 32
POSTGRES_PASSWORD=***                    # contraseña de PostgreSQL
MINIO_ROOT_USER=alldocs
MINIO_ROOT_PASSWORD=***                  # contraseña de MinIO (8+ caracteres)
STORAGE_PUBLIC_ENDPOINT=http://su-host:9000
```

`STORAGE_PUBLIC_ENDPOINT` es la dirección que usan los navegadores para los enlaces de descarga: las
descargas van por URL prefirmadas, así que el navegador habla directamente con MinIO. Ponga una
dirección alcanzable (IP pública o dominio), nunca el `minio:9000` interno del contenedor. Si está mal,
la navegación funciona pero las descargas fallan con `SignatureDoesNotMatch`.

### 2. Arranque

```bash
docker compose up -d
docker compose ps          # espere a que app esté healthy
docker compose logs -f app
```

El primer arranque tarda 30–60 segundos (creación del esquema). La línea `[users] 尚无任何用户…` significa que está listo.

### 3. Crear el admin

Abra <http://localhost:7020> y haga clic en «Registrarse». La primera cuenta pasa a ser admin automáticamente.

Use un número móvil de 11 dígitos o una dirección de correo (p. ej. `admin@example.com`), con una
contraseña de al menos 6 caracteres. Los nombres de usuario simples se rechazan.

### 4. Puertos

| Puerto | Servicio | Nota |
|---|---|---|
| `7020` | Aplicación | Punto de entrada principal |
| `9000` | API S3 de MinIO | Debe ser alcanzable; lo usan los enlaces de descarga |
| `9001` | Consola de MinIO | Opcional |

### 5. Volúmenes

| Volumen | Contenido | Si se elimina |
|---|---|---|
| `db-data` | Datos de PostgreSQL (metadatos, índice de texto completo, usuarios) | No eliminar |
| `minio-data` | Archivos originales, miniaturas | No eliminar |
| `cache-data` | Conversiones Office→PDF, caché de análisis | Se puede eliminar; se reconstruye solo |

```bash
# Ejemplo de copia de seguridad
docker compose exec db pg_dump -U alldocs -Fc alldocs > backup-$(date +%F).dump
docker run --rm -v all-docs-v2_minio-data:/d -v $PWD:/b alpine \
  tar czf /b/minio-$(date +%F).tar.gz -C /d .
```

### 6. Actualización

```bash
git pull
docker compose build app
docker compose up -d app
```

Los cambios de esquema se aplican solos al arrancar (`CREATE TABLE IF NOT EXISTS` y
`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`).

---

## 🖥 Despliegue bare metal (systemd)

### Dependencias

```bash
sudo apt-get install -y postgresql-client libreoffice-writer libreoffice-impress \
                        libreoffice-draw tesseract-ocr tesseract-ocr-chi-sim \
                        tesseract-ocr-chi-tra catdoc fonts-noto-cjk

python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

- `libreoffice-writer` maneja doc/docx, `libreoffice-impress` maneja ppt/pptx, `libreoffice-draw` los objetos gráficos; solo `libreoffice-core` falla con `source file could not be loaded`
- Sin `fonts-noto-cjk`, los nombres de fuente chinos declarados en Word caen a DejaVu; copie `deploy/fonts/69-office-cn-fonts.conf` en `/etc/fonts/conf.d/` y ejecute `fc-cache -f`
- Los `.doc/.xls/.ppt` heredados pasan por `catdoc` como respaldo

### Configuración

```bash
cat > .env <<'EOF'
DATABASE_URL=postgresql://alldocs:***@127.0.0.1:5432/alldocs

STORAGE_BACKEND=minio          # minio | obs (Huawei Cloud)
STORAGE_BUCKET=all-docs
S3_ENDPOINT=http://127.0.0.1:9000
S3_REGION=us-east-1
S3_ACCESS_KEY=***
S3_SECRET_KEY=***
S3_PATH_STYLE=true
STORAGE_PUBLIC_ENDPOINT=http://127.0.0.1:9000

SESSION_SECRET=***             # openssl rand -hex 32
ALLOW_REGISTER=1

VAULT_CACHE=/var/lib/all-docs/cache
EOF
chmod 600 .env
```

La base necesita dos extensiones; las tablas se crean solas al arrancar:

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
```

### Variables de entorno

| Variable | Valor por defecto | Propósito |
|---|---|---|
| `DATABASE_URL` | — | Cadena de conexión a PostgreSQL (obligatoria) |
| `SESSION_SECRET` | — | Clave de firma de sesiones y tokens (obligatoria) |
| `STORAGE_BACKEND` | `minio` | `minio` (cualquier almacenamiento compatible con S3) u `obs` |
| `STORAGE_BUCKET` | `all-docs` | Nombre del cubo |
| `S3_ENDPOINT` / `S3_REGION` / `S3_ACCESS_KEY` / `S3_SECRET_KEY` / `S3_PATH_STYLE` | — | Conexión al almacenamiento de objetos |
| `STORAGE_PUBLIC_ENDPOINT` | — | Dirección de los enlaces prefirmados para el navegador |
| `VAULT_CACHE` | `/home/ubuntu/all-docs-v2/cache` | Directorio de caché de análisis |
| `VAULT_PREFIX` | vacío | Prefijo de subruta (normalmente vía `X-Forwarded-Prefix`) |
| `MAX_UPLOAD_MB` | `200` | Límite por archivo |
| `TRASH_KEEP_DAYS` | `30` | Retención de la papelera |
| `VERSION_KEEP` | `10` | Versiones conservadas por documento |
| `ALLOW_REGISTER` | `1` | Registro libre |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH` | — | Arranque del primer admin con la base vacía |
| `PUBLIC_HOST` | `alldocs.tech` | Host externo de los prompts tras un proxy |
| `APP_TZ` | `Asia/Shanghai` | Zona horaria de visualización |
| `AGENT_API_KEY` / `AGENT_KEY_PATH` | — | Clave global de agente heredada |

### Arrancar

```bash
./run.sh                      # 127.0.0.1:7020 por defecto
HOST=0.0.0.0 PORT=8080 ./run.sh
```

Abra <http://127.0.0.1:7020/> y registre la primera cuenta (admin automáticamente).

### systemd

```bash
sudo cp deploy/alldocs-v2.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now alldocs-v2
```

### Importación masiva

```bash
python3 import.py ~/cursos/                            # los subdirectorios se vuelven colecciones
python3 import.py ~/normas/ --family "Normas" --batch "2026"
python3 import.py ~/cursos/ --dry-run                  # listar lo que se importaría
```

### Tareas programadas

```bash
sudo cp deploy/alldocs-{backup,health,cachegc}.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now alldocs-backup.timer alldocs-health.timer alldocs-cachegc.timer
```

| Unidad | Frecuencia | Qué hace |
|---|---|---|
| `alldocs-backup` | diario a las 03:50 | `pg_dump -Fc` más un inventario de objetos, conservado 14 días |
| `alldocs-health` | cada 5 minutos | acceso a dependencias, estado de unidades, disco, frescura de copias, tamaño de caché |
| `alldocs-cachegc` | domingos a las 04:30 | poda cachés huérfanas; recorta `preview` por tamaño (2 GB) o antigüedad (30 días) |

- El script de copia valida con `pg_restore --list` tras `pg_dump` y comprueba que existan las secciones de datos de `docs/pages/chunks/users/collections/shares`
- Solo bases de datos; los archivos originales no se archivan, pero se exporta un inventario `objects-*.txt` para verificar los registros frente al almacenamiento de objetos
- El chequeo de salud incluye «¿se creó una copia en las últimas 26 horas», lo que detecta un temporizador que falla en silencio
- La poda de caché cubre tres zonas: `preview/` (reconstruible, recortado por tamaño/edad), `thumbs/` (solo huérfanos), `files/` (solo huérfanos)

---

## 🔧 Proxy inverso (nginx)

Montado bajo `/docs/` (`deploy/nginx/alldocs-443.conf` es el ejemplo completo):

```nginx
location = /docs { return 301 /docs/$is_args$args; }
location /docs/ {
    proxy_pass http://127.0.0.1:7020/;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /docs;
    client_max_body_size 320m;
    proxy_read_timeout 300s;
}
```

El servidor y el cliente leen `X-Forwarded-Prefix`, así que los despliegues en la raíz y en subruta comparten un mismo código.

Los enlaces prefirmados del almacenamiento de objetos necesitan una dirección alcanzable por el
cliente y el Host original, así que se sirven por un puerto separado (`deploy/nginx/alldocs-storage.conf`, solo GET/HEAD).

---

## 📦 Imagen de contenedor

### Contenido

```dockerfile
FROM python:3.11-slim-bookworm
```

| Componente | Propósito |
|---|---|
| `libreoffice-writer` / `impress` / `draw` | Word / PPT → PDF |
| `tesseract-ocr` + `chi_sim` / `chi_tra` | OCR de páginas escaneadas |
| `fonts-noto-cjk` + mapeo de fuentes | Fuentes chinas |
| `catdoc` | Respaldo para .doc / .xls heredados |
| `tini` | PID 1, recoge procesos hijos de LibreOffice |

La imagen pesa unos 1,1–1,4 GB, sobre todo por LibreOffice. Para despliegues solo de PDF se pueden quitar
los tres paquetes `libreoffice-*`: la imagen baja a ~400 MB, la búsqueda de texto sigue funcionando y
solo se pierde la vista previa con diseño original de los archivos Office.

### Construcción

```bash
docker compose build app
docker build -t registry.example.com/alldocs-v2:2.0 .
```

### Convenciones de ejecución

| Elemento | Valor | Nota |
|---|---|---|
| Escucha | `0.0.0.0:7020` | Fijado por `ENV HOST/PORT` de la imagen |
| Usuario | `alldocs` (uid 10001) | No root |
| Volumen escribible | `/data/cache` | Caché de análisis |
| Chequeo de salud | `GET /healthz` | Configurado en imagen y compose |

### Notas para Kubernetes

- **replicas a 1**: la ingesta es una cola dentro del proceso; con varias réplicas se analizaría el mismo archivo dos veces
- `VAULT_CACHE` puede ser un `emptyDir`
- Base de datos y almacenamiento de objetos como servicios externos
- `livenessProbe` / `readinessProbe` en `GET /healthz` con `initialDelaySeconds: 40`

---

## Arquitectura

```
all-docs-v2/
├── app/
│   ├── main.py      Rutas de FastAPI: páginas / API / streaming de archivos / agentes
│   ├── db.py        Esquema y acceso (índices tsvector + pg_trgm)
│   ├── parse.py     Analizadores por formato → texto paginado + bloques + miniaturas
│   ├── search.py    Búsqueda: tokenizado / doble recuperación / ponderación / agrupación / resaltado
│   ├── service.py   Tubería de ingesta: almacenar → dedupe → analizar → trocear → indexar → inferir
│   ├── store.py     Almacenamiento de objetos (boto3; MinIO / OBS / S3)
│   ├── auth.py      Cookies de sesión, hash de contraseñas, límites de inicio de sesión
│   ├── users.py     Usuarios, roles, permisos
│   ├── families.py  Colecciones
│   ├── share.py     Enlaces compartidos: token / contraseña / caducidad / límite
│   ├── tokens.py    Tokens de agente (token por defecto / rotación)
│   ├── agent.py     Autenticación de agentes y registro de llamadas
│   ├── audit.py     Registro de auditoría
│   ├── ratelimit.py Limitación de peticiones
│   ├── cachegc.py   Poda de caché (punto de entrada de tareas programadas)
│   ├── timeutil.py  Zona horaria y formato
│   └── __init__.py
├── static/
│   ├── index.html   Estantería / búsqueda / colecciones / perfil
│   ├── reader.html  Lector
│   ├── share.html   Página de destino de la compartición
│   ├── admin.html   Administración
│   ├── login.html · register.html · offline.html
│   ├── app.css · reader.css · admin.css
│   ├── js/          boot.js · app.js · reader.js · admin.js · share.js · login.js · register.js · pwa.js
│   ├── sw.js · manifest.webmanifest · favicon.ico · icon-192.png · icon-512.png
│   └── vendor/      pdf.js 6.5 · x-spreadsheet · yue.css (archivos locales, sin CDN)
├── deploy/          systemd · nginx · mapeo de fuentes CJK · initdb
├── docs/            Notas de producto · capturas
├── scripts/         Scripts de copia de seguridad y supervisión
├── tests/           Pruebas de API y UI
├── import.py        CLI de importación masiva
├── migrate_sqlite.py / migrate_v1_mongo.py
└── run.sh
```

Quince tablas: `docs`, `pages`, `chunks`, `collections`, `collection_docs`, `progress`, `jobs`,
`users`, `doc_versions`, `shares`, `share_visits`, `families`, `agent_tokens`, `agent_calls`,
`audit_logs`.

### Implementación de la búsqueda

```
ingesta: fuente ──► segmentación jieba (modo búsqueda) ──► tokens (separados por espacios)
                                          └────► tsvector('simple', tokens)  índice GIN
          └───► texto bruto ──────► índice GIN pg_trgm (recuperación difusa)

consulta: "个人信息安全规范"
             ├─ exacto: tokens jieba → tsquery AND → orden ts_rank_cd
             └─ difuso: bigramas → similitud trgm OR
        ↓
     ponderación: título + frase exacta + términos dispersos
        ↓
     agrupación: colección / lote / tipo / año
        ↓
     resultado: páginas encontradas + fragmentos resaltados
```

La segmentación china ocurre al escribir; las consultas construyen `tsquery` con las mismas reglas,
así ambos lados concuerdan.

### Estrategia de análisis

| Formato | Enfoque |
|---|---|
| PDF | Extracción de texto con PyMuPDF; las páginas con demasiado poco texto pasan por OCR de tesseract |
| Word | python-docx recorre estilos de párrafo para recuperar niveles de título; las tablas pasan a HTML |
| PPT | python-pptx extrae los marcos de texto y notas por diapositiva |
| Excel | openpyxl lee estilos / combinaciones / formatos / fórmulas; x-spreadsheet renderiza en el navegador |
| Imágenes | OCR de tesseract (chi_sim + eng) |
| doc / xls / ppt heredados | respaldo `catdoc`, o conversión al formato nuevo |
| Markdown / HTML | se analizan directamente en bloques; HTML conserva su renderizado original |

- Si un paquete OOXML de Office usa barras invertidas como separador de ruta (p. ej. `ppt\slideMasters/`), `repair_office_zip()` en `parse.py` normaliza los nombres de entrada antes de convertir
- Los PDF escaneados se aplican OCR en las 30 primeras páginas por defecto (`parse_pdf(ocr_limit=30)`), para que un archivo grande no bloquee la cola de subida

---

## API

### Páginas

| Ruta | Descripción |
|---|---|
| `GET /` | Estantería (alberga también búsqueda, colecciones, perfil) |
| `GET /login` · `GET /register` | Inicio de sesión / registro |
| `GET /r/{doc_id}` | Lector |
| `GET /me` · `GET /me/{sub}` | Perfil y subpáginas (docs / shares / reading / collections / account) |
| `GET /admin` | Administración |
| `GET /s/{token}` · `GET /s/{token}/view` | Destino de compartición / lectura compartida |
| `GET /offline` · `GET /sw.js` · `GET /manifest.webmanifest` | PWA |

### Documentos

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/home` | Agregado de inicio (estadísticas, recientes, seguir leyendo, grupos de colecciones) |
| GET | `/api/docs` | Lista de documentos (kind / family / batch / year / sort / limit / offset) |
| GET | `/api/doc-status` | Progreso de análisis para un lote de ids |
| GET | `/api/doc/{id}` | Detalle del documento (bloques, hermanos, progreso de lectura) |
| DELETE | `/api/doc/{id}` | Mover a la papelera |
| POST | `/api/doc/{id}/update` | Editar metadatos |
| POST | `/api/doc/{id}/reparse` | Reanalizar |
| POST | `/api/doc/{id}/replace` | Sustituir contenido (versión anterior archivada) |
| GET | `/api/doc/{id}/versions` · POST `/api/doc/{id}/versions/{vid}/restore` | Versiones / restaurar |
| GET | `/api/doc/{id}/page/{n}` · `/api/doc/{id}/text` | Texto de la página n / texto completo |
| GET | `/api/doc/{id}/raw` | Bytes crudos del PDF (soporta rangos) |
| GET | `/api/doc/{id}/raw-html` | Original HTML (firma de corta vida) |
| GET | `/api/doc/{id}/file` · `/api/doc/{id}/download` | Enlaces prefirmados (en línea / adjunto) |
| GET | `/api/doc/{id}/thumb` · `/api/doc/{id}/render/{page}` | Miniatura / imagen de la página n |
| POST | `/api/doc/{id}/progress` · GET `/api/progress` | Guardar / leer progreso de lectura |
| POST | `/api/upload` | Subida masiva (multipart, campo `files`) |
| POST | `/api/bulk` | Lote: colección / lote / etiquetas / lista / borrar |
| POST | `/api/download-zip` | Zip de varios documentos |

### Búsqueda y facetas

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/search` | Búsqueda de texto completo (q / kind / family / batch / tag / year / group / mode) |
| GET | `/api/facets` | Agregados de la barra lateral (tipo / colección / lote / año / etiqueta) |
| GET | `/api/stats` | Estadísticas de la biblioteca |

### Listas y colecciones

| Método | Ruta | Descripción |
|---|---|---|
| GET / POST | `/api/collections` | Listar / crear una lista |
| POST | `/api/collections/{cid}/docs` · DELETE `/api/collections/{cid}/docs/{doc_id}` | Añadir / quitar un documento |
| DELETE | `/api/collections/{cid}` | Borrar una lista |
| GET / POST | `/api/families` | Listar / crear una colección |
| GET | `/api/families/{fid}` | Detalle de colección con documentos paginados |
| POST | `/api/families/{fid}/update` · DELETE `/api/families/{fid}` | Modificar / borrar (desvincula por defecto) |
| POST | `/api/families/{fid}/bind` · `/reorder` | Añadir documentos / orden manual |

### Papelera

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/trash` | Lista de la papelera |
| POST | `/api/trash/{doc_id}/restore` | Restaurar |
| DELETE | `/api/trash/{doc_id}` | Borrado permanente (solo documentos en papelera) |

### Compartición

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/doc/{id}/share` | Crear una compartición (`scope=doc|family`) |
| GET | `/api/doc/{id}/shares` · `/api/shares` | Comparticiones de un documento / las que creé |
| GET | `/api/shares/{sid}/visits` | Registro de accesos |
| DELETE | `/api/shares/{sid}` | Revocar |
| GET | `/api/s/{token}` | Info de la compartición (documento o manifiesto de miembros) |
| POST | `/api/s/{token}/verify` | Comprobar contraseña, devolver el punto de descarga y colocar cookie de acceso |
| GET | `/api/s/{token}/download?doc=` | Descarga por archivo (contada) |
| GET | `/api/s/{token}/zip` | Zip de toda la colección (contado) |

### Cuentas, usuarios y permisos

| Método | Ruta | Permiso | Descripción |
|---|---|---|---|
| POST | `/api/register` | público | Registro (la primera cuenta es admin) |
| GET | `/api/register_state` | público | Registro abierto / primera ejecución |
| POST | `/api/login` · `/api/logout` | público | Iniciar / cerrar sesión |
| GET | `/api/auth/state` | público | Sesión y permisos actuales |
| GET | `/api/me` · `/api/me/overview` | con sesión | Perfil / estadísticas |
| GET | `/api/me/docs` · `/api/me/reading` · `/api/me/shares` | con sesión | Mis subidas / mis lecturas / mis comparticiones |
| POST | `/api/me/password` | con sesión | Cambiar contraseña |
| POST | `/api/me/claim-orphans` | `manage` | Reclamar documentos sin propietario |
| GET | `/api/users/meta` | `manage` | Permisos y preajustes de rol |
| GET / POST | `/api/users` | `manage` | Listar / crear usuarios |
| POST | `/api/users/{id}/update` · DELETE `/api/users/{id}` | `manage` | Modificar (rol / permisos / activo / contraseña) / borrar |

### Administración

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/admin/docs` | Todos los documentos (propietario, estado, causa de fallo) |
| POST | `/api/admin/doc/{id}/patch` | Cambiar atributos / transferir propiedad / reiniciar estado |
| GET | `/api/admin/doc/{id}/history` | Historial de operaciones de un documento |
| GET | `/api/admin/audit` · `/api/admin/audit/stats` · POST `/api/admin/audit/purge` | Consulta / estadísticas / purga de auditoría |
| GET | `/api/admin/tags` · POST `/rename` · DELETE | Gestión de etiquetas |
| GET | `/api/admin/popular` | Documentos populares (vistas / descargas) |
| GET | `/api/admin/stats` | Estadísticas del sistema |

### Agente

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/agent/ping` | Sonda de conectividad (sin autenticación) |
| GET | `/api/agent/info` · `/api/agent/key` · `/api/agent/prompt` | Notas de API / clave heredada / prompt |
| POST | `/api/agent/search` | Búsqueda |
| GET | `/api/agent/doc/{id}` · `/download` | Texto completo / archivo original |
| POST | `/api/agent/upload` | Subir |
| GET / DELETE | `/api/agent/calls` | Registro de llamadas / vaciar |
| GET / POST | `/api/agent/tokens` | Lista / emisión de tokens |
| DELETE | `/api/agent/tokens/{tid}` · POST `/toggle` | Revocar / activar o desactivar |
| POST | `/api/agent/tokens/rotate` | Rotar el token por defecto |

También: `GET /healthz`, `GET /api/_swagger` (banco de pruebas de API).

---

## Seguridad

- **Sesiones** — cookies sin estado firmadas con HMAC-SHA256 (`httponly`, `samesite=lax`); rotar `SESSION_SECRET` cierra la sesión a todos
- **Revocación inmediata** — cada petición relee la fila del usuario; desactivar o cambiar permisos surte efecto al instante
- **Contraseñas** — PBKDF2-SHA256 / 210k rondas, solo hash
- **Permisos** — centralizados en `_required_perm()`, que asigna ruta y método; acciones masivas revalidadas por acción
- **Protección de admin** — el último admin no se puede degradar, desactivar ni eliminar; nadie puede borrarse a sí mismo
- **Límites** — inicio de sesión 10 / 5 min / IP; registro 6 / 5 min / IP; lecturas 600 / min; escrituras 120 / min; contraseñas de compartición 20 / min
- **CSP** — `script-src 'self'` por defecto, sin scripts en línea; el HTML subido corre en un iframe aislado sin `allow-same-origin`
- **Validación de subidas** — lista blanca de extensiones, bytes mágicos, límite de tamaño, dedupe SHA-256
- **Almacenamiento de objetos** — el proxy público solo permite GET / HEAD; las escrituras quedan internas
- **Comparticiones** — las credenciales de contraseña son cookies firmadas con HMAC ligadas a un token (12 h); los límites se cumplen en el servidor; las comparticiones de colección validan la pertenencia por `family_id`
- **Tokens de agente** — por usuario, solo hash, desactivar / revocar / rotar
- **Cabeceras** — `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`

---

## Pruebas

`tests/` contiene dos suites. Ambas corren sobre una instancia aislada (base, cubo y puerto propios),
nunca contra datos de producción:

```bash
bash tests/lab.sh               # arrancar entorno aislado → pruebas de API + UI → limpiar
KEEP=1 bash tests/lab.sh        # conservar el entorno para depurar
SKIP_UI=1 bash tests/lab.sh     # solo pruebas de API
```

- **Pruebas de API** `tests/run_all.py`: 401 comprobaciones — autenticación y permisos, documentos y análisis, búsqueda, compartición, colecciones, papelera y versiones, administración y agentes
- **Pruebas de UI** `tests/ui/run_ui.js`: 165 comprobaciones en Chrome real — inicio de sesión y registro, estantería, subida, búsqueda, lector, administración, página de compartición y móvil

---

## Comparación con v1

| | v1 | v2 (este repositorio) |
|---|---|---|
| Backend | Spring Boot (Maven multimódulo) | FastAPI (17 módulos Python) |
| Middleware | MySQL + Redis + Elasticsearch + MinIO | PostgreSQL + almacenamiento de objetos |
| Búsqueda china | complemento de analizador IK | jieba + pg_trgm |
| Frontend | Vue2 + webpack | HTML/CSS/JS puro, sin build |
| Móvil | diseño de escritorio | adaptación dedicada (pestañas, cajón, una columna, deslizamiento) |
| Vista previa | componente de terceros | pdf.js 6.5 + x-spreadsheet + motor de reflow |
| Despliegue | Docker Compose de cuatro contenedores | un proceso + una base + un cubo |
| Usuarios | usuario único | multiusuario, roles y permisos, registro y gestión |

---

## Limitaciones conocidas

- **Proceso único** — la ingesta es una cola interna (2 hilos); no se admiten réplicas; escalar requiere una cola de tareas externa
- **PostgreSQL es dependencia dura** — el texto completo y la recuperación difusa dependen de `tsvector` y `pg_trgm`; `migrate_sqlite.py` migra datos SQLite antiguos
- **.doc / .ppt / .xls heredados** — los maneja `catdoc` o LibreOffice; los diseños complejos se pueden perder
- **OCR** — la calidad depende de la nitidez del escaneo; los PDF escaneados se limitan a las 30 primeras páginas por defecto
- **Archivos grandes** — 200 MB por archivo por defecto; conversión y OCR son asíncronos tras la subida
- **Navegadores** — requieren soporte de módulos ES (Chrome 90+ / Safari 15+)

---

## Licencia

[MIT](LICENSE)

Componentes de terceros:

- [pdf.js](https://github.com/mozilla/pdf.js) — Apache-2.0
- [x-spreadsheet](https://github.com/myliang/x-spreadsheet) — MIT
- [yue.css](https://github.com/sofish/yue.css) — MIT
