# FastAPI API: POST /procesar → ZIP with renamed files.
# Single responsibility: each function does one thing.

from pathlib import Path
from typing import Annotated, List
import io
import re
import unicodedata
import zipfile

from fastapi import FastAPI, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import StreamingResponse
from lxml import etree

# --- App configuration ---
app = FastAPI(title="File processor")

# CORS: allows the Vite frontend (localhost:5173) to call this API.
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

    # Force format:binary on the files field (file picker in Swagger)
    body = openapi_schema.get("components", {}).get("schemas", {}).get(
        "Body_process_procesar_post", {}
    )
    files = body.get("properties", {}).get("files")
    if files and "items" in files:
        files["items"] = {"type": "string", "format": "binary"}

    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi


# ---------------------------------------------------------------------------
# Shared helpers (single responsibility each)
# ---------------------------------------------------------------------------

def parse_cfdi(content: bytes) -> dict[str, str | None]:
    """Extrae emisor, fecha e importe Total del XML CFDI."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    root = etree.fromstring(content, parser=parser)

    def attribute(xpath: str) -> str | None:
        result = root.xpath(xpath)
        if not result:
            return None
        value = str(result[0]).strip()
        return value or None

    return {
        "issuer_name": attribute("//*[local-name()='Emisor']/@Nombre"),
        "date": attribute("/*[local-name()='Comprobante']/@Fecha"),
        "amount": attribute("/*[local-name()='Comprobante']/@Total"),
    }


def format_date(iso_date: str | None) -> str:
    """Convierte '2024-05-11T14:04:33' a '11-05-2024'."""
    if not iso_date or "T" not in iso_date:
        return "SIN_FECHA"
    try:
        year, month, day = iso_date.split("T", 1)[0].split("-")
        if len(year) != 4 or len(month) != 2 or len(day) != 2:
            return "SIN_FECHA"
        return f"{day}-{month}-{year}"
    except ValueError:
        return "SIN_FECHA"


def sanitize(text: str) -> str:
    """Quita acentos y deja solo letras, números, punto y guion."""
    normalized = unicodedata.normalize("NFD", text)
    without_accents = "".join(
        c for c in normalized if unicodedata.category(c) != "Mn"
    )
    cleaned = re.sub(r"[^A-Za-z0-9.\-]", "_", without_accents)
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned.strip("_")


def new_name(original_name: str, content: bytes) -> str:
    """Arma EMISOR_FECHA_IMPORTE con datos del CFDI; si falla, deja el original."""
    try:
        data = parse_cfdi(content)

        if data["issuer_name"]:
            issuer = sanitize(data["issuer_name"]) or "SIN_EMISOR"
        else:
            issuer = "SIN_EMISOR"

        date = format_date(data["date"])
        amount = data["amount"] or "SIN_TOTAL"

        return f"{issuer}_{date}_{amount}{Path(original_name).suffix}"
    except Exception:
        return original_name


def create_zip(files: list[tuple[str, bytes]]) -> io.BytesIO:
    """Empaqueta (nombre, contenido) en un ZIP en memoria y lo deja listo para leer."""
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zip_file:
        for name, content in files:
            zip_file.writestr(name, content)

    buffer.seek(0)
    return buffer


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

async def prepare_files(files: List[UploadFile]) -> list[tuple[str, bytes]]:
    """Lee cada UploadFile y devuelve (nombre_nuevo, contenido) sin duplicados."""
    prepared: list[tuple[str, bytes]] = []
    used: set[str] = set()

    for file in files:
        content = await file.read()
        name = new_name(file.filename or "file", content)

        path = Path(name)
        candidate = name
        counter = 2
        while candidate in used:
            candidate = f"{path.stem}_{counter}{path.suffix}"
            counter += 1

        used.add(candidate)
        prepared.append((candidate, content))

    return prepared


def zip_response(buffer: io.BytesIO) -> StreamingResponse:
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
async def process(
    files: Annotated[List[UploadFile], File(description="One or more files to process")],
):
    """Endpoint: recibe archivos, los renombra y responde con un ZIP."""
    prepared = await prepare_files(files)
    buffer = create_zip(prepared)
    return zip_response(buffer)
