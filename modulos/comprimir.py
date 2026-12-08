from io import BytesIO

import fitz
import streamlit as st
from PIL import Image

from modulos.utils import asegurar_extension, formatear_tamano


def _recomprimir_imagenes(doc: fitz.Document, dpi_objetivo: int, calidad_jpeg: int, escala_grises: bool) -> int:
    """
    Recomprime imágenes embebidas sin máscara de transparencia para lograr reducción real de peso.
    Retorna la cantidad de imágenes optimizadas.
    """
    procesados = set()
    optimizadas = 0

    for page in doc:
        imagenes = page.get_images(full=True)
        for img_info in imagenes:
            xref = img_info[0]
            smask = img_info[1]
            if xref in procesados:
                continue
            procesados.add(xref)

            # Evitar corromper logos/firmas con canal alfa (smask > 0)
            if smask > 0:
                continue

            try:
                base = doc.extract_image(xref)
                orig_bytes = base.get("image")
                orig_w = base.get("width", 0)
                orig_h = base.get("height", 0)
                if not orig_bytes or orig_w < 60 or orig_h < 60:
                    continue

                pil_img = Image.open(BytesIO(orig_bytes))
                if pil_img.mode in ("RGBA", "LA", "P"):
                    continue

                # Estimar tamaño máximo en píxeles según el rectángulo donde se dibuja en la página
                rects = page.get_image_rects(xref)
                if rects:
                    max_rect_w = max(r.width for r in rects)
                    max_rect_h = max(r.height for r in rects)
                    target_w = max(60, int((max_rect_w / 72.0) * dpi_objetivo))
                    target_h = max(60, int((max_rect_h / 72.0) * dpi_objetivo))
                else:
                    # Respaldo conservador si no hay rectángulo directo
                    factor = min(1.0, dpi_objetivo / 200.0)
                    target_w = max(60, int(orig_w * factor))
                    target_h = max(60, int(orig_h * factor))

                if orig_w > target_w or orig_h > target_h:
                    pil_img.thumbnail((target_w, target_h), Image.Resampling.LANCZOS)

                if escala_grises:
                    pil_img = pil_img.convert("L")
                else:
                    pil_img = pil_img.convert("RGB")

                buf = BytesIO()
                pil_img.save(buf, format="JPEG", quality=calidad_jpeg, optimize=True)
                nuevo_bytes = buf.getvalue()

                if len(nuevo_bytes) < len(orig_bytes):
                    page.replace_image(xref, stream=nuevo_bytes)
                    optimizadas += 1
            except Exception:
                continue

    return optimizadas


def render():
    st.header("🗜️ Comprimir PDF")
    st.caption("Optimiza la estructura interna y recomprime imágenes escaneadas para reducir el peso real.")

    archivo_pdf = st.file_uploader("Sube tu archivo PDF", type=["pdf"], key="up_comprimir")
    if not archivo_pdf:
        return

    bytes_original = archivo_pdf.getvalue()
    peso_original = len(bytes_original)
    st.info(f"📄 Archivo cargado: **{archivo_pdf.name}** ({formatear_tamano(peso_original)})")

    preset = st.radio(
        "Perfil de compresión:",
        [
            "Ligero (Sin pérdida visual — solo limpieza de estructura)",
            "Balanceado (Recomendado — 150 DPI, calidad 75%)",
            "Máximo (Escaneos pesados — 100 DPI, calidad 55%)",
            "Personalizado",
        ],
        index=1,
    )

    if preset.startswith("Ligero"):
        recomprimir = False
        dpi_obj, cal_jpeg, grises = 200, 85, False
    elif preset.startswith("Balanceado"):
        recomprimir = True
        dpi_obj, cal_jpeg, grises = 150, 75, False
    elif preset.startswith("Máximo"):
        recomprimir = True
        dpi_obj, cal_jpeg, grises = 100, 55, False
    else:
        recomprimir = True
        col_c1, col_c2 = st.columns(2)
        with col_c1:
            dpi_obj = st.slider("Resolución máxima de imágenes (DPI)", 72, 300, 140, step=10)
        with col_c2:
            cal_jpeg = st.slider("Calidad JPEG (%)", 30, 95, 70, step=5)
        grises = False

    if recomprimir:
        grises = st.checkbox(
            "🖤 Convertir imágenes a escala de grises (ideal para documentos escaneados en blanco y negro)",
            value=grises,
        )

    nombre_salida = st.text_input(
        "Nombre del archivo de salida:",
        value=f"comprimido_{archivo_pdf.name}",
        key="out_comprimir",
    )

    if st.button("🗜️ Comprimir PDF", type="primary"):
        with st.spinner("Optimizando estructura e imágenes..."):
            doc = fitz.open(stream=bytes_original, filetype="pdf")
            imgs_opt = 0
            if recomprimir:
                imgs_opt = _recomprimir_imagenes(doc, dpi_obj, cal_jpeg, grises)

            salida_pdf = BytesIO()
            doc.save(
                salida_pdf,
                garbage=4 if recomprimir else 3,
                deflate=True,
                deflate_images=True,
                deflate_fonts=True,
                clean=True,
            )
            doc.close()

            bytes_final = salida_pdf.getvalue()
            peso_final = len(bytes_final)
            ahorro_bytes = peso_original - peso_final
            ahorro_pct = (ahorro_bytes / peso_original * 100.0) if peso_original > 0 else 0.0

            col_m1, col_m2, col_m3 = st.columns(3)
            col_m1.metric("Peso original", formatear_tamano(peso_original))
            col_m2.metric("Peso comprimido", formatear_tamano(peso_final))
            col_m3.metric(
                "Reducción",
                f"{ahorro_pct:.1f}%",
                delta=f"-{formatear_tamano(ahorro_bytes)}" if ahorro_bytes >= 0 else f"+{formatear_tamano(-ahorro_bytes)}",
                delta_color="normal" if ahorro_bytes >= 0 else "inverse",
            )

            if recomprimir:
                st.caption(f"Imágenes recomprimidas: **{imgs_opt}**.")

            if peso_final >= peso_original:
                st.warning(
                    "Este PDF ya estaba muy optimizado o contenía solo texto vectorial. "
                    "Puedes intentar el perfil **Máximo** o activar **escala de grises** si contiene escaneos."
                )
            else:
                st.success("¡Compresión completada con éxito!")

            st.download_button(
                label="⬇️ Descargar PDF Comprimido",
                data=bytes_final,
                file_name=asegurar_extension(nombre_salida, ".pdf", "comprimido.pdf"),
                mime="application/pdf",
            )
