from io import BytesIO

import fitz
import streamlit as st
from PIL import Image, ImageEnhance

from modulos.utils import asegurar_extension, hex_a_rgb, parsear_rangos_paginas


def _aplicar_marca_texto_en_pagina(
    page: fitz.Page,
    texto: str,
    size: int,
    rgb_color: tuple,
    opacidad: float,
    angulo: int,
    mosaico: bool,
    encima: bool,
):
    rect = page.rect
    ancho_txt = fitz.get_text_length(texto, fontname="hebo", fontsize=size)
    mat_rot = fitz.Matrix(angulo)

    if mosaico:
        paso_x = max(140.0, ancho_txt + 70.0)
        paso_y = max(110.0, size * 3.0)
        y = paso_y * 0.6
        fila = 0
        while y < rect.height + paso_y * 0.5:
            offset_x = (paso_x * 0.5) if (fila % 2 == 1) else 0.0
            x = -paso_x * 0.25 + offset_x
            while x < rect.width + paso_x * 0.25:
                pivot = fitz.Point(x + ancho_txt / 2.0, y)
                page.insert_text(
                    fitz.Point(x, y),
                    texto,
                    fontsize=size,
                    fontname="hebo",
                    color=rgb_color,
                    fill_opacity=opacidad,
                    morph=(pivot, mat_rot),
                    overlay=encima,
                )
                x += paso_x
            y += paso_y
            fila += 1
    else:
        cx = rect.width / 2.0
        cy = rect.height / 2.0
        pivot = fitz.Point(cx, cy)
        page.insert_text(
            fitz.Point(cx - ancho_txt / 2.0, cy + size * 0.3),
            texto,
            fontsize=size,
            fontname="hebo",
            color=rgb_color,
            fill_opacity=opacidad,
            morph=(pivot, mat_rot),
            overlay=encima,
        )


def _preparar_logo_bytes(img_file, opacidad: float, angulo: int):
    img = Image.open(img_file).convert("RGBA")
    if angulo != 0:
        img = img.rotate(angulo, expand=True, resample=Image.Resampling.BICUBIC)
    alpha = img.split()[3]
    alpha = ImageEnhance.Brightness(alpha).enhance(opacidad)
    img.putalpha(alpha)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), img.size


def _aplicar_marca_logo_en_pagina(
    page: fitz.Page,
    logo_bytes: bytes,
    logo_size: tuple,
    escala_pct: int,
    encima: bool,
):
    rect = page.rect
    lw, lh = logo_size
    img_w = (rect.width * escala_pct) / 100.0
    img_h = (lh * img_w) / float(lw)
    x0 = (rect.width - img_w) / 2.0
    y0 = (rect.height - img_h) / 2.0
    page.insert_image(fitz.Rect(x0, y0, x0 + img_w, y0 + img_h), stream=logo_bytes, overlay=encima)


def _aplicar_foliado_en_pagina(
    page: fitz.Page,
    texto_folio: str,
    posicion: str,
    size: int,
    rgb_color: tuple,
    margen: float,
):
    rect = page.rect
    ancho_txt = fitz.get_text_length(texto_folio, fontname="helv", fontsize=size)

    if "Izquierda" in posicion:
        x = margen
    elif "Centro" in posicion:
        x = (rect.width - ancho_txt) / 2.0
    else:
        x = rect.width - margen - ancho_txt

    if "Superior" in posicion:
        y = margen + size
    else:
        y = rect.height - margen

    page.insert_text(
        fitz.Point(x, y),
        texto_folio,
        fontsize=size,
        fontname="helv",
        color=rgb_color,
        overlay=True,
    )


def render():
    st.header("©️ Marca de Agua y Foliado Automático")
    archivo_pdf = st.file_uploader("Sube tu archivo PDF", type=["pdf"], key="up_marca")
    if not archivo_pdf:
        return

    pdf_bytes = archivo_pdf.getvalue()
    doc_info = fitz.open(stream=pdf_bytes, filetype="pdf")
    num_paginas = len(doc_info)
    doc_info.close()

    st.info(f"📄 **{archivo_pdf.name}** — {num_paginas} página(s).")

    tab_marca, tab_folio = st.tabs(["💧 Marca de Agua (Texto / Logo)", "🔢 Foliado / Numeración de Páginas"])

    # =========================================================
    # TAB 1: MARCA DE AGUA
    # =========================================================
    with tab_marca:
        col_cfg, col_prev = st.columns([1.15, 1.0], gap="large")

        with col_cfg:
            tipo = st.radio("Tipo de marca:", ["Texto", "Imagen (Logo)"], horizontal=True, key="tipo_wm")
            capa = st.radio(
                "Posición respecto al contenido:",
                ["Detrás del texto (Recomendado)", "Encima del contenido"],
                horizontal=True,
                key="capa_wm",
            )
            encima = capa.startswith("Encima")

            alcance_wm = st.radio("Aplicar en:", ["Todas las páginas", "Rango personalizado"], horizontal=True, key="alc_wm")
            rango_wm_txt = ""
            if alcance_wm == "Rango personalizado":
                rango_wm_txt = st.text_input("Páginas (Ej: 1, 3-6):", key="rng_wm")

            logo_bytes, logo_size = None, None

            if tipo == "Texto":
                texto_marca = st.text_input("Texto de la marca de agua:", "CONFIDENCIAL", key="txt_wm")
                c1, c2 = st.columns(2)
                with c1:
                    color_hex = st.color_picker("Color", "#7A7A7A", key="col_wm")
                    size_marca = st.slider("Tamaño de fuente", 14, 140, 52, key="sz_wm")
                with c2:
                    opacidad = st.slider("Opacidad", 0.05, 1.0, 0.25, step=0.05, key="op_wm")
                    angulo = st.slider("Ángulo de rotación (°)", -90, 90, 45, step=5, key="ang_wm")
                mosaico = st.checkbox("Repetir en mosaico (cuadrícula)", value=False, key="mos_wm")
                rgb_color = hex_a_rgb(color_hex)
            else:
                img_marca = st.file_uploader("Sube tu logo (PNG con transparencia recomendado)", type=["png", "jpg", "jpeg"], key="img_wm")
                c1, c2, c3 = st.columns(3)
                with c1:
                    escala_img = st.slider("Escala (%)", 10, 100, 45, key="esc_wm")
                with c2:
                    opacidad_img = st.slider("Opacidad", 0.05, 1.0, 0.25, step=0.05, key="op_img_wm")
                with c3:
                    angulo_img = st.slider("Rotación (°)", -90, 90, 0, step=15, key="ang_img_wm")

                if img_marca:
                    logo_bytes, logo_size = _preparar_logo_bytes(img_marca, opacidad_img, angulo_img)

            nombre_sal_wm = st.text_input(
                "Nombre del PDF final:",
                value=f"marca_agua_{archivo_pdf.name}",
                key="out_wm",
            )

            if st.button("💧 Aplicar Marca de Agua", type="primary", use_container_width=True):
                if tipo == "Imagen (Logo)" and not logo_bytes:
                    st.warning("Sube primero la imagen del logo.")
                else:
                    if alcance_wm == "Todas las páginas":
                        idxs = list(range(num_paginas))
                    else:
                        idxs, err = parsear_rangos_paginas(rango_wm_txt, num_paginas)
                        if err:
                            st.error(err)
                            return

                    with st.spinner("Aplicando marca de agua..."):
                        doc_final = fitz.open(stream=pdf_bytes, filetype="pdf")
                        for i in idxs:
                            if tipo == "Texto":
                                _aplicar_marca_texto_en_pagina(
                                    doc_final[i], texto_marca, size_marca, rgb_color, opacidad, angulo, mosaico, encima
                                )
                            else:
                                _aplicar_marca_logo_en_pagina(doc_final[i], logo_bytes, logo_size, escala_img, encima)
                        salida = BytesIO()
                        doc_final.save(salida)
                        doc_final.close()

                    st.success(f"¡Marca de agua aplicada en {len(idxs)} página(s)!")
                    st.download_button(
                        label="⬇️ Descargar PDF con Marca de Agua",
                        data=salida.getvalue(),
                        file_name=asegurar_extension(nombre_sal_wm, ".pdf", "marca_agua.pdf"),
                        mime="application/pdf",
                    )

        with col_prev:
            st.subheader("Vista Previa en Vivo")
            pag_prev = st.number_input("Página a previsualizar:", 1, num_paginas, 1, key="pag_prev_wm")
            doc_p = fitz.open(stream=pdf_bytes, filetype="pdf")
            p_obj = doc_p[pag_prev - 1]
            if tipo == "Texto" and texto_marca.strip():
                _aplicar_marca_texto_en_pagina(
                    p_obj, texto_marca, size_marca, rgb_color, opacidad, angulo, mosaico, encima
                )
            elif tipo == "Imagen (Logo)" and logo_bytes:
                _aplicar_marca_logo_en_pagina(p_obj, logo_bytes, logo_size, escala_img, encima)
            pix = p_obj.get_pixmap(matrix=fitz.Matrix(1.0, 1.0))
            st.image(Image.frombytes("RGB", [pix.width, pix.height], pix.samples), use_container_width=True)
            doc_p.close()

    # =========================================================
    # TAB 2: FOLIADO / NUMERACIÓN AUTOMÁTICA
    # =========================================================
    with tab_folio:
        col_fc, col_fp = st.columns([1.15, 1.0], gap="large")

        with col_fc:
            formato_folio = st.selectbox(
                "Formato de numeración:",
                [
                    "Página {n} de {total}",
                    "{n} / {total}",
                    "Folio {n:03d}",
                    "Folio {n} de {total}",
                    "Personalizado",
                ],
                key="fmt_folio",
            )
            if formato_folio == "Personalizado":
                plantilla_folio = st.text_input(
                    "Plantilla (usa {n} y {total}):",
                    value="Expediente - Pág. {n} de {total}",
                    key="custom_folio",
                )
            else:
                plantilla_folio = formato_folio

            c_f1, c_f2 = st.columns(2)
            with c_f1:
                posicion_folio = st.selectbox(
                    "Posición:",
                    [
                        "Inferior Derecha",
                        "Inferior Centro",
                        "Inferior Izquierda",
                        "Superior Derecha",
                        "Superior Centro",
                        "Superior Izquierda",
                    ],
                    key="pos_folio",
                )
                empezar_en = st.number_input("Iniciar numeración en:", min_value=1, value=1, key="start_folio")
            with c_f2:
                tam_folio = st.slider("Tamaño de fuente", 7, 24, 10, key="sz_folio")
                margen_folio = st.slider("Margen desde el borde (pt)", 10, 80, 28, key="mrg_folio")

            c_f3, c_f4 = st.columns(2)
            with c_f3:
                color_folio_hex = st.color_picker("Color del folio", "#222222", key="col_folio")
            with c_f4:
                omitir_primera = st.checkbox("Omitir página 1 (portada)", value=False, key="skip1_folio")

            rgb_folio = hex_a_rgb(color_folio_hex)
            nombre_sal_folio = st.text_input(
                "Nombre del PDF foliado:",
                value=f"foliado_{archivo_pdf.name}",
                key="out_folio",
            )

            total_calculado = num_paginas - (1 if omitir_primera else 0) + (int(empezar_en) - 1)

            if st.button("🔢 Aplicar Foliado", type="primary", use_container_width=True):
                try:
                    _ = plantilla_folio.format(n=1, total=max(1, total_calculado))
                except Exception as e:
                    st.error(f"Plantilla inválida (usa {{n}} y {{total}}): {e}")
                    return

                with st.spinner("Foliando documento..."):
                    doc_f = fitz.open(stream=pdf_bytes, filetype="pdf")
                    contador = int(empezar_en)
                    for i, page in enumerate(doc_f):
                        if omitir_primera and i == 0:
                            continue
                        txt_f = plantilla_folio.format(n=contador, total=total_calculado)
                        _aplicar_foliado_en_pagina(page, txt_f, posicion_folio, tam_folio, rgb_folio, float(margen_folio))
                        contador += 1
                    salida_f = BytesIO()
                    doc_f.save(salida_f)
                    doc_f.close()

                st.success("¡Foliado aplicado con éxito!")
                st.download_button(
                    label="⬇️ Descargar PDF Foliado",
                    data=salida_f.getvalue(),
                    file_name=asegurar_extension(nombre_sal_folio, ".pdf", "foliado.pdf"),
                    mime="application/pdf",
                )

        with col_fp:
            st.subheader("Vista Previa del Foliado")
            pag_prev_f = st.number_input("Página a previsualizar:", 1, num_paginas, 1, key="pag_prev_folio")
            doc_pf = fitz.open(stream=pdf_bytes, filetype="pdf")
            p_f = doc_pf[pag_prev_f - 1]
            if not (omitir_primera and pag_prev_f == 1):
                num_mostrar = int(empezar_en) + (pag_prev_f - 1) - (1 if omitir_primera else 0)
                try:
                    txt_prev = plantilla_folio.format(n=num_mostrar, total=total_calculado)
                    _aplicar_foliado_en_pagina(p_f, txt_prev, posicion_folio, tam_folio, rgb_folio, float(margen_folio))
                except Exception:
                    pass
            pix_f = p_f.get_pixmap(matrix=fitz.Matrix(1.0, 1.0))
            st.image(Image.frombytes("RGB", [pix_f.width, pix_f.height], pix_f.samples), use_container_width=True)
            doc_pf.close()
