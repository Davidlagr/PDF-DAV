import base64
import json
import os
import random
import string
import tempfile
import traceback
import uuid
from io import BytesIO

import fitz
import streamlit as st
from cryptography.hazmat.primitives.serialization import pkcs12
from PIL import Image
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
from pyhanko.sign import signers
from streamlit_image_coordinates import streamlit_image_coordinates

from modulos.utils import (
    ahora_colombia,
    archivo_a_pdf_bytes,
    asegurar_extension,
    parsear_rangos_paginas,
    quitar_fondo_blanco,
)


def _envolver_texto(texto: str, max_ancho: float, font_size: float, fontname: str = "helv") -> list:
    """Divide una línea larga en múltiples renglones sin desbordar el ancho disponible."""
    if not texto:
        return []
    palabras = texto.split(" ")
    lineas = []
    actual = ""

    for palabra in palabras:
        candidato = f"{actual} {palabra}".strip() if actual else palabra
        if fitz.get_text_length(candidato, fontname=fontname, fontsize=font_size) <= max_ancho:
            actual = candidato
        else:
            if actual:
                lineas.append(actual)
            actual = palabra

    if actual:
        lineas.append(actual)
    return lineas


def dibujar_bloque_firma(page, rect: fitz.Rect, img_bytes, datos: dict, font_size: float):
    """
    Dibuja la firma visual limpia (sin recuadro exterior) con ajuste automático de línea
    y sello de hora oficial de Colombia (UTC-5).
    """
    if datos and any(datos.values()):
        if img_bytes:
            img_rect = fitz.Rect(
                rect.x0 + 5,
                rect.y0 + 5,
                rect.x0 + (rect.width * 0.35),
                rect.y1 - 5,
            )
            text_x0 = rect.x0 + (rect.width * 0.38)
            page.insert_image(img_rect, stream=img_bytes, keep_proportion=True)
        else:
            text_x0 = rect.x0 + 5

        max_ancho_texto = max(50.0, rect.x1 - text_x0 - 4)

        bloques_raw = []
        if datos.get("nombre"):
            bloques_raw.append(f"Firmado por: {datos['nombre']}")
        if datos.get("motivo"):
            bloques_raw.append(f"Motivo: {datos['motivo']}")
        if datos.get("ciudad"):
            bloques_raw.append(f"Ubicación: {datos['ciudad']}")

        contacto = []
        if datos.get("correo"):
            contacto.append(datos["correo"])
        if datos.get("telefono"):
            contacto.append(datos["telefono"])
        if contacto:
            bloques_raw.append(f"Contacto: {' | '.join(contacto)}")

        if datos.get("fecha"):
            bloques_raw.append(f"Fecha: {ahora_colombia().strftime('%Y-%m-%d %H:%M:%S')} (UTC-5)")

        lineas_finales = []
        for linea in bloques_raw:
            lineas_finales.extend(_envolver_texto(linea, max_ancho_texto, font_size, "helv"))

        y_text = rect.y0 + font_size + 4
        espaciado = font_size * 1.4

        for linea in lineas_finales:
            page.insert_text(
                fitz.Point(text_x0, y_text),
                linea,
                fontsize=font_size,
                color=(0, 0, 0),
                fontname="helv",
            )
            y_text += espaciado
    else:
        if img_bytes:
            page.insert_image(rect, stream=img_bytes, keep_proportion=False)


def _init_state():
    if "firma_x" not in st.session_state:
        st.session_state.firma_x = 50.0
    if "firma_y" not in st.session_state:
        st.session_state.firma_y = 50.0
    if "last_click_firma" not in st.session_state:
        st.session_state.last_click_firma = None

    for prefix in ("vis", "dig"):
        defaults = {
            f"check_texto_{prefix}": False if prefix == "vis" else True,
            f"nom_{prefix}": "David Moisés Lagos Riaño",
            f"mot_{prefix}": "Soy el autor de este documento" if prefix == "dig" else "Aprobación de documento",
            f"ciu_{prefix}": "Bogotá, Colombia",
            f"cor_{prefix}": "davidmlrdvm@gmail.com",
            f"tel_{prefix}": "3007351747",
            f"fec_{prefix}": True,
            f"font_{prefix}": 3.0,
            f"ancho_{prefix}": 280.0,
            f"alto_{prefix}": 80.0,
            f"fondo_{prefix}": True,
            f"img_perfil_{prefix}": None,
            f"pag_{prefix}": 1,
        }
        for k, v in defaults.items():
            if k not in st.session_state:
                st.session_state[k] = v


def _update_firma_pos():
    st.session_state.firma_x = st.session_state.slider_firma_x
    st.session_state.firma_y = st.session_state.slider_firma_y


def _aplicar_plantilla(prefix: str):
    file = st.session_state.get(f"load_prof_{prefix}")
    if file is not None:
        try:
            texto_json = file.getvalue().decode("utf-8")
            data = json.loads(texto_json)

            if "incluir_texto" in data:
                st.session_state[f"check_texto_{prefix}"] = bool(data["incluir_texto"])
            if "nombre" in data:
                st.session_state[f"nom_{prefix}"] = str(data["nombre"])
            if "motivo" in data:
                st.session_state[f"mot_{prefix}"] = str(data["motivo"])
            if "ciudad" in data:
                st.session_state[f"ciu_{prefix}"] = str(data["ciudad"])
            if "correo" in data:
                st.session_state[f"cor_{prefix}"] = str(data["correo"])
            if "telefono" in data:
                st.session_state[f"tel_{prefix}"] = str(data["telefono"])
            if "fecha" in data:
                st.session_state[f"fec_{prefix}"] = bool(data["fecha"])
            if "font_size" in data:
                st.session_state[f"font_{prefix}"] = float(data["font_size"])
            if "ancho" in data:
                st.session_state[f"ancho_{prefix}"] = float(data["ancho"])
            if "alto" in data:
                st.session_state[f"alto_{prefix}"] = float(data["alto"])
            if "quitar_fondo" in data:
                st.session_state[f"fondo_{prefix}"] = bool(data["quitar_fondo"])

            if data.get("imagen_b64"):
                st.session_state[f"img_perfil_{prefix}"] = base64.b64decode(data["imagen_b64"])
            else:
                st.session_state[f"img_perfil_{prefix}"] = None

            st.session_state.msg_exito_firma = "¡Plantilla cargada exitosamente!"
        except Exception as e:
            st.session_state.msg_error_firma = f"Error al cargar plantilla: {e}"


def _panel_plantilla_cargar(prefix: str):
    """Panel superior para cargar plantilla JSON antes de configurar los campos."""
    with st.expander("📁 Cargar plantilla de firma guardada (.json)", expanded=False):
        st.file_uploader("Sube tu archivo .json", type=["json"], key=f"load_prof_{prefix}")
        st.button(
            "Aplicar Plantilla",
            key=f"btn_apply_{prefix}",
            on_click=_aplicar_plantilla,
            args=(prefix,),
        )


def _panel_plantilla_guardar(prefix: str, archivo_firma):
    """Panel para exportar la configuración actual como plantilla JSON reutilizable."""
    with st.expander("💾 Guardar configuración actual como plantilla (.json)", expanded=False):
        img_to_save = archivo_firma.getvalue() if archivo_firma else st.session_state[f"img_perfil_{prefix}"]
        perfil_data = {
            "incluir_texto": st.session_state[f"check_texto_{prefix}"],
            "nombre": st.session_state[f"nom_{prefix}"],
            "motivo": st.session_state[f"mot_{prefix}"],
            "ciudad": st.session_state[f"ciu_{prefix}"],
            "correo": st.session_state[f"cor_{prefix}"],
            "telefono": st.session_state[f"tel_{prefix}"],
            "fecha": st.session_state[f"fec_{prefix}"],
            "font_size": st.session_state[f"font_{prefix}"],
            "ancho": st.session_state[f"ancho_{prefix}"],
            "alto": st.session_state[f"alto_{prefix}"],
            "quitar_fondo": st.session_state[f"fondo_{prefix}"],
            "imagen_b64": base64.b64encode(img_to_save).decode("utf-8") if img_to_save else None,
        }
        etiqueta = "visual" if prefix == "vis" else "digital"
        st.download_button(
            label="⬇️ Descargar plantilla (.json)",
            data=json.dumps(perfil_data, indent=4),
            file_name=f"plantilla_firma_{etiqueta}.json",
            mime="application/json",
            key=f"down_prof_{prefix}",
        )


def _resolver_paginas_destino(alcance: str, pagina_actual: int, num_paginas: int, rango_txt: str):
    """Determina la lista de índices 0-based donde se estampará el bloque visual."""
    if alcance == "Solo página seleccionada":
        return [pagina_actual - 1], None
    if alcance == "Última página automáticamente":
        return [num_paginas - 1], None
    if alcance == "Todas las páginas (Visado)":
        return list(range(num_paginas)), None
    return parsear_rangos_paginas(rango_txt, num_paginas, permitir_orden_personalizado=False)


def render():
    _init_state()

    st.header("✍️ Firmar Documento (PDF y Word)")

    if "msg_exito_firma" in st.session_state:
        st.success(st.session_state.pop("msg_exito_firma"))
    if "msg_error_firma" in st.session_state:
        st.error(st.session_state.pop("msg_error_firma"))

    def sync_pag_vis_top():
        st.session_state.pag_vis = st.session_state.pag_vis_top

    def sync_pag_vis_bot():
        st.session_state.pag_vis = st.session_state.pag_vis_bot

    def sync_pag_dig_top():
        st.session_state.pag_dig = st.session_state.pag_dig_top

    def sync_pag_dig_bot():
        st.session_state.pag_dig = st.session_state.pag_dig_bot

    tipo_firma = st.radio(
        "Elige el tipo de firma:",
        [
            "Firma Visual (Imagen y/o Texto en el documento)",
            "Firma Digital Criptográfica (Archivo .p12 / .pfx)",
        ],
        key="radio_tipo_firma",
    )

    # =========================================================
    # RAMA 1: FIRMA VISUAL
    # =========================================================
    if tipo_firma.startswith("Firma Visual"):
        _panel_plantilla_cargar("vis")

        archivo_subido = st.file_uploader(
            "Paso 1: Sube el documento a firmar (PDF o Word)",
            type=["pdf", "docx"],
            key="pdf_firma_vis",
        )
        if not archivo_subido:
            return

        pdf_bytes, nombre_pdf = archivo_a_pdf_bytes(archivo_subido, cache_prefix="vis")
        doc_info = fitz.open(stream=pdf_bytes, filetype="pdf")
        num_paginas = len(doc_info)

        if st.session_state.pag_vis > num_paginas:
            st.session_state.pag_vis = num_paginas
        pagina_firma = st.session_state.pag_vis

        page_info = doc_info[pagina_firma - 1]
        max_width = float(page_info.rect.width)
        max_height = float(page_info.rect.height)
        doc_info.close()

        st.divider()
        st.checkbox("📝 Añadir datos de texto junto a la rúbrica", key="check_texto_vis")

        datos_texto_firma = {}
        if st.session_state.check_texto_vis:
            st.subheader("Datos del Firmante")
            col_d1, col_d2 = st.columns(2)
            with col_d1:
                st.text_input("Nombre completo:", key="nom_vis")
                st.text_input("Motivo de la firma:", key="mot_vis")
                st.text_input("Ciudad / Ubicación:", key="ciu_vis")
            with col_d2:
                st.text_input("Correo electrónico:", key="cor_vis")
                st.text_input("Número de teléfono:", key="tel_vis")
                st.checkbox("Incluir Fecha y Hora (Colombia UTC-5)", key="fec_vis")
                st.slider("Tamaño de la letra (Fuente)", 2.0, 16.0, step=0.5, key="font_vis")

            datos_texto_firma = {
                "nombre": st.session_state.nom_vis,
                "motivo": st.session_state.mot_vis,
                "ciudad": st.session_state.ciu_vis,
                "correo": st.session_state.cor_vis,
                "telefono": st.session_state.tel_vis,
                "fecha": st.session_state.fec_vis,
            }

        archivo_firma = st.file_uploader(
            "Sube la imagen de tu rúbrica (Opcional si usas texto)",
            type=["png", "jpg", "jpeg"],
            key="img_firma_vis",
        )
        firma_bytes = None
        img_source = (
            archivo_firma
            if archivo_firma
            else (BytesIO(st.session_state.img_perfil_vis) if st.session_state.img_perfil_vis else None)
        )

        if img_source:
            st.checkbox("Quitar fondo blanco de la firma", key="fondo_vis")
            if st.session_state.fondo_vis:
                firma_bytes = quitar_fondo_blanco(img_source)
            else:
                img_tmp = Image.open(img_source).convert("RGBA")
                buf_tmp = BytesIO()
                img_tmp.save(buf_tmp, format="PNG")
                firma_bytes = buf_tmp.getvalue()

        st.subheader("Ajustes del Bloque / Imagen")
        col_t1, col_t2 = st.columns(2)
        with col_t1:
            ancho_firma = st.slider("Ancho", 10.0, 600.0, key="ancho_vis")
        with col_t2:
            alto_firma = st.slider("Alto", 10.0, 300.0, key="alto_vis")

        col_p1, col_p2 = st.columns(2)
        with col_p1:
            st.slider(
                "Horizontal (X)",
                0.0,
                max_width,
                value=min(st.session_state.firma_x, max_width),
                key="slider_firma_x",
                on_change=_update_firma_pos,
            )
        with col_p2:
            st.slider(
                "Vertical (Y)",
                0.0,
                max_height,
                value=min(st.session_state.firma_y, max_height),
                key="slider_firma_y",
                on_change=_update_firma_pos,
            )

        rect_firma = fitz.Rect(
            st.session_state.firma_x,
            st.session_state.firma_y,
            st.session_state.firma_x + ancho_firma,
            st.session_state.firma_y + alto_firma,
        )

        st.subheader("Vista Previa Interactiva (Clic para posicionar)")
        st.number_input(
            f"Página a previsualizar / firmar (1 a {num_paginas}):",
            min_value=1,
            max_value=max(1, num_paginas),
            value=pagina_firma,
            key="pag_vis_top",
            on_change=sync_pag_vis_top,
        )

        doc_preview = fitz.open(stream=pdf_bytes, filetype="pdf")
        page_preview = doc_preview[pagina_firma - 1]
        dibujar_bloque_firma(page_preview, rect_firma, firma_bytes, datos_texto_firma, st.session_state.font_vis)
        pix = page_preview.get_pixmap(matrix=fitz.Matrix(1.5, 1.5))
        img_pil = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        doc_preview.close()

        coords = streamlit_image_coordinates(img_pil, key="click_firma_vis")
        if coords is not None:
            click_id = f"{coords['x']}-{coords['y']}"
            if st.session_state.last_click_firma != click_id:
                st.session_state.last_click_firma = click_id
                st.session_state.firma_x = float(coords["x"]) / 1.5
                st.session_state.firma_y = float(coords["y"]) / 1.5
                st.rerun()

        st.number_input(
            f"Página a previsualizar / firmar (1 a {num_paginas}):",
            min_value=1,
            max_value=max(1, num_paginas),
            value=pagina_firma,
            key="pag_vis_bot",
            on_change=sync_pag_vis_bot,
        )

        st.divider()
        _panel_plantilla_guardar("vis", archivo_firma)

        st.subheader("Alcance, Seguridad y Salida")
        col_a1, col_a2 = st.columns(2)
        with col_a1:
            alcance_vis = st.selectbox(
                "¿Dónde estampar la firma visual?",
                [
                    "Solo página seleccionada",
                    "Última página automáticamente",
                    "Todas las páginas (Visado)",
                    "Rango personalizado",
                ],
                key="alcance_vis",
            )
            rango_vis = ""
            if alcance_vis == "Rango personalizado":
                rango_vis = st.text_input("Páginas (Ej: 1-3, 5):", key="rango_vis_txt")
        with col_a2:
            nombre_salida_vis = st.text_input(
                "Nombre del documento final:",
                value=f"firmado_{nombre_pdf}",
                key="out_firma_vis",
            )
            bloquear_pdf = st.checkbox(
                "🔒 Bloquear PDF contra modificaciones (AES-256)",
                key="block_vis",
            )

        if st.button("✍️ Aplicar Firma y Descargar", type="primary"):
            if not firma_bytes and not st.session_state.check_texto_vis:
                st.warning("Debes subir una imagen o habilitar el texto para poder firmar.")
                return

            paginas_dest, err_p = _resolver_paginas_destino(alcance_vis, pagina_firma, num_paginas, rango_vis)
            if err_p:
                st.error(err_p)
                return

            with st.spinner("Procesando documento final..."):
                doc_final = fitz.open(stream=pdf_bytes, filetype="pdf")
                for idx_p in paginas_dest:
                    dibujar_bloque_firma(
                        doc_final[idx_p],
                        rect_firma,
                        firma_bytes,
                        datos_texto_firma,
                        st.session_state.font_vis,
                    )

                salida_pdf = BytesIO()
                if bloquear_pdf:
                    owner_pw = "".join(random.choices(string.ascii_letters + string.digits, k=16))
                    perms = fitz.PDF_PERM_PRINT | fitz.PDF_PERM_ACCESSIBILITY
                    doc_final.save(
                        salida_pdf,
                        encryption=fitz.PDF_ENCRYPT_AES_256,
                        owner_pw=owner_pw,
                        permissions=perms,
                    )
                else:
                    doc_final.save(salida_pdf)
                doc_final.close()

            st.success(f"¡Firma aplicada en {len(paginas_dest)} página(s)!")
            st.download_button(
                label="⬇️ Descargar Documento Firmado",
                data=salida_pdf.getvalue(),
                file_name=asegurar_extension(nombre_salida_vis, ".pdf", f"firmado_{nombre_pdf}"),
                mime="application/pdf",
            )

    # =========================================================
    # RAMA 2: FIRMA DIGITAL CRIPTOGRÁFICA (.p12 / .pfx)
    # =========================================================
    else:
        st.info("Aplica una firma digital criptográfica subiendo tu certificado PKCS#12 (.p12 o .pfx).")
        _panel_plantilla_cargar("dig")

        col_f1, col_f2 = st.columns(2)
        with col_f1:
            archivo_subido = st.file_uploader(
                "1. Sube el documento a firmar (PDF o Word)",
                type=["pdf", "docx"],
                key="pdf_crypto",
            )
        with col_f2:
            archivo_p12 = st.file_uploader(
                "2. Sube tu certificado (.p12 / .pfx)",
                type=["p12", "pfx"],
                key="p12_crypto",
            )

        pdf_bytes = None
        nombre_pdf = ""
        num_paginas = 1
        if archivo_subido:
            pdf_bytes, nombre_pdf = archivo_a_pdf_bytes(archivo_subido, cache_prefix="dig")
            doc_tmp = fitz.open(stream=pdf_bytes, filetype="pdf")
            num_paginas = len(doc_tmp)
            doc_tmp.close()

        password_certificado = st.text_input("3. Contraseña del certificado:", type="password", key="pwd_p12")

        st.checkbox("✒️ Añadir bloque de firma profesional (Rúbrica + Datos textuales)", key="check_texto_dig")
        firma_bytes = None
        rect_firma = None
        pagina_firma = 1
        datos_texto_firma = {}
        archivo_firma = None
        alcance_dig = "Solo página seleccionada"
        rango_dig = ""

        if st.session_state.check_texto_dig and pdf_bytes:
            doc_info = fitz.open(stream=pdf_bytes, filetype="pdf")
            if st.session_state.pag_dig > num_paginas:
                st.session_state.pag_dig = num_paginas
            pagina_firma = st.session_state.pag_dig
            page_info = doc_info[pagina_firma - 1]
            max_width = float(page_info.rect.width)
            max_height = float(page_info.rect.height)
            doc_info.close()

            st.divider()
            st.subheader("Datos del Firmante")
            col_d1, col_d2 = st.columns(2)
            with col_d1:
                st.text_input("Nombre completo:", key="nom_dig")
                st.text_input("Motivo de la firma:", key="mot_dig")
                st.text_input("Ciudad / Ubicación:", key="ciu_dig")
            with col_d2:
                st.text_input("Correo electrónico:", key="cor_dig")
                st.text_input("Número de teléfono:", key="tel_dig")
                st.checkbox("Incluir Fecha y Hora (Colombia UTC-5)", key="fec_dig")
                st.slider("Tamaño de la letra (Fuente)", 2.0, 16.0, step=0.5, key="font_dig")

            datos_texto_firma = {
                "nombre": st.session_state.nom_dig,
                "motivo": st.session_state.mot_dig,
                "ciudad": st.session_state.ciu_dig,
                "correo": st.session_state.cor_dig,
                "telefono": st.session_state.tel_dig,
                "fecha": st.session_state.fec_dig,
            }

            archivo_firma = st.file_uploader(
                "Sube la imagen de tu rúbrica (Recomendado)",
                type=["png", "jpg", "jpeg"],
                key="img_firma_dig",
            )
            img_source = (
                archivo_firma
                if archivo_firma
                else (BytesIO(st.session_state.img_perfil_dig) if st.session_state.img_perfil_dig else None)
            )

            if img_source:
                st.checkbox("Quitar fondo blanco", key="fondo_dig")
                if st.session_state.fondo_dig:
                    firma_bytes = quitar_fondo_blanco(img_source)
                else:
                    img_tmp = Image.open(img_source).convert("RGBA")
                    buf_tmp = BytesIO()
                    img_tmp.save(buf_tmp, format="PNG")
                    firma_bytes = buf_tmp.getvalue()

            st.subheader("Ajuste del Bloque de Firma")
            col_t1, col_t2 = st.columns(2)
            with col_t1:
                ancho_firma = st.slider("Ancho del bloque", 10.0, 600.0, key="ancho_dig")
            with col_t2:
                alto_firma = st.slider("Alto del bloque", 10.0, 300.0, key="alto_dig")

            col_p1, col_p2 = st.columns(2)
            with col_p1:
                st.slider(
                    "Horizontal (X)",
                    0.0,
                    max_width,
                    value=min(st.session_state.firma_x, max_width),
                    key="slider_firma_x",
                    on_change=_update_firma_pos,
                )
            with col_p2:
                st.slider(
                    "Vertical (Y)",
                    0.0,
                    max_height,
                    value=min(st.session_state.firma_y, max_height),
                    key="slider_firma_y",
                    on_change=_update_firma_pos,
                )

            rect_firma = fitz.Rect(
                st.session_state.firma_x,
                st.session_state.firma_y,
                st.session_state.firma_x + ancho_firma,
                st.session_state.firma_y + alto_firma,
            )

            st.subheader("Vista Previa Interactiva (Clic para posicionar)")
            st.number_input(
                f"Página a previsualizar / firmar (1 a {num_paginas}):",
                min_value=1,
                max_value=max(1, num_paginas),
                value=pagina_firma,
                key="pag_dig_top",
                on_change=sync_pag_dig_top,
            )

            doc_preview = fitz.open(stream=pdf_bytes, filetype="pdf")
            page_preview = doc_preview[pagina_firma - 1]
            dibujar_bloque_firma(page_preview, rect_firma, firma_bytes, datos_texto_firma, st.session_state.font_dig)
            pix = page_preview.get_pixmap(matrix=fitz.Matrix(1.5, 1.5))
            img_pil = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            doc_preview.close()

            coords = streamlit_image_coordinates(img_pil, key="click_crypto_prev")
            if coords is not None:
                click_id = f"{coords['x']}-{coords['y']}"
                if st.session_state.last_click_firma != click_id:
                    st.session_state.last_click_firma = click_id
                    st.session_state.firma_x = float(coords["x"]) / 1.5
                    st.session_state.firma_y = float(coords["y"]) / 1.5
                    st.rerun()

            st.number_input(
                f"Página a previsualizar / firmar (1 a {num_paginas}):",
                min_value=1,
                max_value=max(1, num_paginas),
                value=pagina_firma,
                key="pag_dig_bot",
                on_change=sync_pag_dig_bot,
            )

            st.divider()
            _panel_plantilla_guardar("dig", archivo_firma)

            alcance_dig = st.selectbox(
                "¿Dónde estampar el bloque visual antes de sellar digitalmente?",
                [
                    "Solo página seleccionada",
                    "Última página automáticamente",
                    "Todas las páginas (Visado)",
                    "Rango personalizado",
                ],
                key="alcance_dig",
            )
            if alcance_dig == "Rango personalizado":
                rango_dig = st.text_input("Páginas para el bloque visual (Ej: 1-3, 5):", key="rango_dig_txt")

            st.divider()

        if archivo_p12 and password_certificado:
            if st.button("🔍 Diagnosticar Certificado"):
                try:
                    private_key, cert, _extras = pkcs12.load_key_and_certificates(
                        archivo_p12.getvalue(),
                        password_certificado.encode("utf-8"),
                    )
                    st.success("Certificado cargado correctamente.")
                    st.write("Clave privada presente:", private_key is not None)
                    st.write("Certificado presente:", cert is not None)
                    if cert:
                        valido_hasta = getattr(cert, "not_valid_after_utc", getattr(cert, "not_valid_after", "N/D"))
                        st.code(f"Titular: {cert.subject}\nVálido hasta: {valido_hasta}")
                except Exception as e:
                    st.error(f"ERROR REAL: {e}")
                    st.code(traceback.format_exc())

        if archivo_subido and archivo_p12 and password_certificado:
            nombre_salida_dig = st.text_input(
                "Nombre del PDF firmado:",
                value=f"firmado_digital_{nombre_pdf}",
                key="out_firma_dig",
            )

            if st.button("🔐 Firmar Documento Digitalmente", type="primary"):
                with st.spinner("Procesando firma criptográfica..."):
                    ruta_p12 = None
                    try:
                        password_bytes = password_certificado.encode("utf-8")

                        with tempfile.NamedTemporaryFile(delete=False, suffix=".p12") as tmp_p12:
                            tmp_p12.write(archivo_p12.getvalue())
                            ruta_p12 = tmp_p12.name

                        signer = signers.SimpleSigner.load_pkcs12(
                            pfx_file=ruta_p12,
                            passphrase=password_bytes,
                        )
                        if signer is None:
                            st.error("No fue posible inicializar el firmante con el certificado suministrado.")
                            st.stop()

                        if st.session_state.check_texto_dig and rect_firma:
                            paginas_dest, err_p = _resolver_paginas_destino(
                                alcance_dig, pagina_firma, num_paginas, rango_dig
                            )
                            if err_p:
                                st.error(err_p)
                                st.stop()

                            doc_visual = fitz.open(stream=pdf_bytes, filetype="pdf")
                            for idx_p in paginas_dest:
                                dibujar_bloque_firma(
                                    doc_visual[idx_p],
                                    rect_firma,
                                    firma_bytes,
                                    datos_texto_firma,
                                    st.session_state.font_dig,
                                )
                            pdf_base = BytesIO()
                            doc_visual.save(pdf_base)
                            doc_visual.close()
                        else:
                            pdf_base = BytesIO(pdf_bytes)

                        pdf_writer = IncrementalPdfFileWriter(pdf_base)
                        campo_unico = f"FirmaDigitalLegal_{uuid.uuid4().hex[:8]}"

                        signers.sign_pdf(
                            pdf_writer,
                            signers.PdfSignatureMetadata(
                                field_name=campo_unico,
                                location=datos_texto_firma.get("ciudad", ""),
                                reason=datos_texto_firma.get("motivo", ""),
                            ),
                            signer=signer,
                            in_place=True,
                        )

                        st.success("¡PDF firmado correctamente con bloque visual y certificado digital!")
                        st.download_button(
                            label="⬇️ Descargar Documento Firmado",
                            data=pdf_base.getvalue(),
                            file_name=asegurar_extension(
                                nombre_salida_dig, ".pdf", f"firmado_digital_{nombre_pdf}"
                            ),
                            mime="application/pdf",
                        )

                    except Exception as e:
                        st.error(f"ERROR REAL: {e}")
                        st.code(traceback.format_exc())
                    finally:
                        if ruta_p12 and os.path.exists(ruta_p12):
                            try:
                                os.remove(ruta_p12)
                            except Exception:
                                pass
