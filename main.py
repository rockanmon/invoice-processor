# API FastAPI: POST /procesar → ZIP con archivos renombrados.
# Principio de responsabilidad única: cada función hace una sola cosa.

from pathlib import Path
from typing import Annotated, List
import io
import zipfile

from fastapi import FastAPI, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import StreamingResponse

# --- Configuración de la aplicación ---
app = FastAPI(title="Procesador de archivos")

# CORS: permite que el frontend en Vite (localhost:5173) llame a esta API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def custom_openapi():
    """
    Ajusta el esquema OpenAPI para que /docs muestre el selector de archivos.
    Por defecto FastAPI (OpenAPI 3.1) genera array de string y Swagger
    muestra cajas de texto en vez de "Choose File".
    """
    if app.openapi_schema:
        return app.openapi_schema

    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        routes=app.routes,
        openapi_version="3.0.2",
    )

    # Fuerza format:binary en el campo archivos (selector de archivos en Swagger)
    body = openapi_schema.get("components", {}).get("schemas", {}).get(
        "Body_procesar_procesar_post", {}
    )
    archivos = body.get("properties", {}).get("archivos")
    if archivos and "items" in archivos:
        archivos["items"] = {"type": "string", "format": "binary"}

    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi


# ---------------------------------------------------------------------------
# Funciones compartidas (responsabilidad única cada una)
# ---------------------------------------------------------------------------

def nuevo_nombre(nombre_original: str) -> str:
    """Arma el nombre nuevo: base + "1" + extensión (factura.xml → factura1.xml)."""
    ruta = Path(nombre_original)
    return ruta.stem + "1" + ruta.suffix


def crear_zip(archivos: list[tuple[str, bytes]]) -> io.BytesIO:
    """Empaqueta (nombre, contenido) en un ZIP en memoria y lo deja listo para leer."""
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zip_archivo:
        for nombre, contenido in archivos:
            zip_archivo.writestr(nombre, contenido)

    buffer.seek(0)
    return buffer


# ---------------------------------------------------------------------------
# Funciones de la API
# ---------------------------------------------------------------------------

async def preparar_archivos(archivos: List[UploadFile]) -> list[tuple[str, bytes]]:
    """Lee cada UploadFile y devuelve (nombre_nuevo, contenido)."""
    preparados: list[tuple[str, bytes]] = []

    for archivo in archivos:
        nombre = nuevo_nombre(archivo.filename or "archivo")
        contenido = await archivo.read()
        preparados.append((nombre, contenido))

    return preparados


def respuesta_zip(buffer: io.BytesIO) -> StreamingResponse:
    """Devuelve el ZIP como descarga (archivos_procesados.zip)."""
    headers = {
        "Content-Disposition": "attachment; filename=archivos_procesados.zip"
    }
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers=headers,
    )


@app.post("/procesar")
async def procesar(
    archivos: Annotated[List[UploadFile], File(description="Uno o más archivos a procesar")],
):
    """Endpoint: recibe archivos, los renombra y responde con un ZIP."""
    preparados = await preparar_archivos(archivos)
    buffer = crear_zip(preparados)
    return respuesta_zip(buffer)
