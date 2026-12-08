import datetime
import os
import subprocess
import tempfile
from io import BytesIO

import fitz  # PyMuPDF
import streamlit as st
from PIL import Image, ImageOps

CO_TZ = datetime.timezone(datetime.timedelta(hours=-5))

OFFICE_EXTS = (".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".odt", ".ods", ".odp")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")


def ahora_colombia() -> datetime.datetime:
    """Devuelve la fecha y hora actual en zona horaria de Colombia (UTC-5)."""
    return datetime.datetime.now(CO_TZ)


def formatear_tamano(num_bytes: int) -> str:
    """Convierte bytes en una cadena legible (B, KB, MB)."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    kb = num_bytes / 1024.0
    if kb < 1024:
        return f"{kb:.1f} KB"
    return f"{kb / 1024.0:.2f} MB"


def asegurar_extension(nombre: str, extension: str, defecto: str) -> str:
    """Normaliza el nombre de salida asegurando la extensión esperada."""
    limpio = (nombre or "").strip() or defecto
    if not extension.startswith("."):
        extension = "." + extension
    if not limpio.lower().endswith(extension.lower()):
        limpio += extension
    return limpio


def nombre_sin_extension(nombre: str) -> str:
    """Retorna el nombre base del archivo sin su última extensión."""
    return os.path.splitext(nombre)[0]


def hex_a_rgb(hex_color: str) -> tuple:
    """Convierte un color hexadecimal (#RRGGBB) a tupla RGB en escala 0..1."""
    limpio = hex_color.lstrip("#")
    return tuple(int(limpio[i : i + 2], 16) / 255.0 for i in (0, 2, 4))


def parsear_rangos_paginas(
    texto: str,
    total_paginas: int,
    permitir_orden_personalizado: bool = False,
):
    """
    Convierte una cadena como '1, 3, 5-8' en índices 0-based.
    Si permitir_orden_personalizado=True conserva el orden exacto (incluyendo rangos inversos '5-3' o repeticiones).
    Retorna (lista_indices, mensaje_error_o_None).
    """
    if not texto or not texto.strip():
        return [], "No se ingresaron páginas."

    indices = []
    vistos = set()

    for parte in texto.split(","):
        parte = parte.strip()
        if not parte:
            continue
        if "-" in parte:
            trozos = parte.split("-")
            if len(trozos) != 2:
                return [], f"Rango inválido: '{parte}'."
            try:
                inicio = int(trozos[0].strip())
                fin = int(trozos[1].strip())
            except ValueError:
                return [], f"Rango no numérico: '{parte}'."

            if inicio < 1 or fin < 1 or inicio > total_paginas or fin > total_paginas:
                return [], f"El rango '{parte}' está fuera del límite (1 a {total_paginas})."

            if permitir_orden_personalizado:
                paso = 1 if inicio <= fin else -1
                rango = range(inicio - 1, fin - 1 + paso, paso)
            else:
                lo, hi = min(inicio, fin), max(inicio, fin)
                rango = range(lo - 1, hi)

            for idx in rango:
                if permitir_orden_personalizado:
                    indices.append(idx)
                elif idx not in vistos:
                    vistos.add(idx)
                    indices.append(idx)
        else:
            try:
                num = int(parte)
            except ValueError:
                return [], f"Número de página inválido: '{parte}'."
            if num < 1 or num > total_paginas:
                return [], f"La página {num} está fuera del límite (1 a {total_paginas})."
            idx = num - 1
            if permitir_orden_personalizado:
                indices.append(idx)
            elif idx not in vistos:
                vistos.add(idx)
                indices.append(idx)

    if not indices:
        return [], "La selección no produjo páginas válidas."

    if not permitir_orden_personalizado:
        indices.sort()

    return indices, None


def convertir_office_a_pdf(file_bytes: bytes, filename: str) -> bytes:
    """Convierte documentos Office (Word, Excel, PowerPoint, ODF) a PDF usando LibreOffice headless."""
    ext = os.path.splitext(filename)[1].lower() or ".docx"
    with tempfile.TemporaryDirectory() as tmpdir:
        ruta_entrada = os.path.join(tmpdir, f"entrada{ext}")
        with open(ruta_entrada, "wb") as f:
            f.write(file_bytes)

        subprocess.run(
            [
                "libreoffice",
                "--headless",
                "--convert-to",
                "pdf",
                ruta_entrada,
                "--outdir",
                tmpdir,
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        ruta_pdf = os.path.join(tmpdir, "entrada.pdf")
        with open(ruta_pdf, "rb") as f:
            return f.read()


def imagen_a_pdf_bytes(img_bytes: bytes) -> bytes:
    """Convierte una imagen (PNG/JPG/WEBP/etc.) a un PDF de 1 página respetando orientación EXIF y proporción."""
    img = Image.open(BytesIO(img_bytes))
    img = ImageOps.exif_transpose(img)

    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        fondo = Image.new("RGB", img.size, (255, 255, 255))
        rgba = img.convert("RGBA")
        fondo.paste(rgba, mask=rgba.split()[3])
        img = fondo
    else:
        img = img.convert("RGB")

    buf_jpg = BytesIO()
    img.save(buf_jpg, format="JPEG", quality=92)
    jpg_bytes = buf_jpg.getvalue()

    ancho_px, alto_px = img.size
    # Escalado cómodo a ancho Carta/A4 (~595 pt) preservando relación de aspecto
    ancho_pt = 595.0
    alto_pt = ancho_pt * (alto_px / float(ancho_px))

    doc = fitz.open()
    page = doc.new_page(width=ancho_pt, height=alto_pt)
    page.insert_image(fitz.Rect(0, 0, ancho_pt, alto_pt), stream=jpg_bytes)
    salida = BytesIO()
    doc.save(salida)
    doc.close()
    return salida.getvalue()


def archivo_a_pdf_bytes(archivo, cache_prefix: str = "conv"):
    """
    Convierte PDF, Word/Office o Imagen a bytes de PDF usando caché en session_state.
    Retorna (pdf_bytes, nombre_pdf).
    """
    fid = getattr(archivo, "file_id", archivo.name)
    session_key = f"cache_pdf_{cache_prefix}_{fid}"
    nombre_lower = archivo.name.lower()
    nombre_pdf = f"{nombre_sin_extension(archivo.name)}.pdf"

    if session_key in st.session_state:
        return st.session_state[session_key], nombre_pdf

    raw_bytes = archivo.getvalue()

    if nombre_lower.endswith(".pdf"):
        pdf_result = raw_bytes
    elif nombre_lower.endswith(OFFICE_EXTS):
        with st.spinner(f"Convirtiendo {archivo.name} a PDF con LibreOffice..."):
            try:
                pdf_result = convertir_office_a_pdf(raw_bytes, archivo.name)
            except Exception as e:
                st.error(f"Falló la conversión de {archivo.name}: {e}")
                st.info(
                    "💡 Si ejecutas en Streamlit Cloud, verifica que el archivo `packages.txt` "
                    "contenga `libreoffice`."
                )
                st.stop()
    elif nombre_lower.endswith(IMAGE_EXTS):
        pdf_result = imagen_a_pdf_bytes(raw_bytes)
    else:
        st.error(f"Formato no soportado: {archivo.name}")
        st.stop()

    st.session_state[session_key] = pdf_result
    return pdf_result, nombre_pdf


def quitar_fondo_blanco(img_source, umbral: int = 200) -> bytes:
    """Elimina píxeles blancos o muy claros de una imagen y retorna PNG RGBA en bytes."""
    firma_img = Image.open(img_source).convert("RGBA")
    datas = firma_img.getdata()
    new_data = [
        (255, 255, 255, 0)
        if (item[0] > umbral and item[1] > umbral and item[2] > umbral)
        else item
        for item in datas
    ]
    firma_img.putdata(new_data)
    out = BytesIO()
    firma_img.save(out, format="PNG")
    return out.getvalue()
