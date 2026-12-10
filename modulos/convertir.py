import zipfile
from io import BytesIO

import fitz
import pandas as pd
import pdfplumber
import streamlit as st
from pptx import Presentation
from pptx.util import Inches

from modulos.ocr_engine import (
    diagnosticar_pdf_ocr,
    pdf_a_pdf_buscable_ocr,
    pdf_a_word_inteligente,
    verificar_tesseract,
)
from modulos.utils import (
    archivo_a_pdf_bytes,
    asegurar_extension,
    nombre_sin_extension,
    parsear_rangos_paginas,
)


def render():
    st.header("🔄 Convertir Archivos y OCR Inteligente")

    tab_desde, tab_hacia = st.tabs(
        [
            "📤 Desde PDF → Word (OCR) / PDF Buscable / Excel / PPT / Imágenes",
            "📥 Hacia PDF ← Word / Excel / PowerPoint / Imágenes",
        ]
    )

    # =========================================================
    # TAB 1: DESDE PDF -> OTROS FORMATOS + OCR
    # =========================================================
    with tab_desde:
        archivo_pdf = st.file_uploader("Sube tu archivo PDF", type=["pdf"], key="up_conv_desde")
        if archivo_pdf:
            pdf_bytes = archivo_pdf.getvalue()
            base_name = nombre_sin_extension(archivo_pdf.name)
            doc_info = fitz.open(stream=pdf_bytes, filetype="pdf")
            num_paginas = len(doc_info)
            doc_info.close()

            st.info(f"📄 **{archivo_pdf.name}** — {num_paginas} página(s).")

            formato = st.radio(
                "Selecciona el formato de destino:",
                [
                    "Word (.docx) — Texto 100% editable (con OCR inteligente)",
                    "PDF Buscable (OCR) — Mantiene diseño y permite copiar/buscar texto",
                    "Excel (.xlsx) — Extraer tablas con vista previa",
                    "PowerPoint (.pptx) — Diapositivas a proporción real",
                    "Imágenes (PNG / JPG en .zip)",
                ],
                key="fmt_conv_desde",
            )

            # ---- WORD CON DETECCIÓN AUTOMÁTICA Y OCR ----
            if formato.startswith("Word"):
                c1, c2 = st.columns(2)
                with c1:
                    pag_ini = st.number_input("Desde página:", 1, num_paginas, 1, key="w_ini")
                with c2:
                    pag_fin = st.number_input("Hasta página:", 1, num_paginas, num_paginas, key="w_fin")

                if pag_ini <= pag_fin:
                    diag = diagnosticar_pdf_ocr(pdf_bytes, int(pag_ini), int(pag_fin))
                    if diag["recomendacion"] == "pdf2docx":
                        st.success(f"🔎 {diag['resumen']}")
                    else:
                        st.warning(f"🔎 {diag['resumen']}")

                modo_label = st.radio(
                    "Modo de reconocimiento:",
                    [
                        "Automático inteligente (Recomendado — detecta escaneos y aplica OCR)",
                        "Forzar OCR — Texto 100% editable sin imágenes de fondo",
                        "Diseño exacto (pdf2docx — solo para PDFs digitales nativos)",
                    ],
                    index=0,
                    key="w_modo_ocr",
                )
                modo_map = {
                    "Automático inteligente (Recomendado — detecta escaneos y aplica OCR)": "auto",
                    "Forzar OCR — Texto 100% editable sin imágenes de fondo": "ocr",
                    "Diseño exacto (pdf2docx — solo para PDFs digitales nativos)": "pdf2docx",
                }
                modo_sel = modo_map[modo_label]

                idioma_ocr = "spa+eng"
                dpi_ocr = 300
                psm_ocr = 3
                binarizar = False
                saltos_pag = True

                if modo_sel != "pdf2docx":
                    tess_bin, tess_langs = verificar_tesseract()
                    if not tess_bin:
                        st.error(
                            "⚠️ Tesseract OCR no está instalado en el servidor. "
                            "Agrega `tesseract-ocr` y `tesseract-ocr-spa` a `packages.txt`."
                        )
                    else:
                        st.caption(f"✅ Motor OCR activo | Idiomas disponibles: `{', '.join(tess_langs) or 'predeterminado'}`")

                    with st.expander("⚙️ Ajustes avanzados de OCR (calidad y limpieza)", expanded=False):
                        co1, co2, co3 = st.columns(3)
                        with co1:
                            idioma_ocr = st.selectbox(
                                "Idioma del documento:",
                                ["spa+eng", "spa", "eng"],
                                format_func=lambda x: {"spa+eng": "Español + Inglés", "spa": "Solo Español", "eng": "Solo Inglés"}[x],
                                key="w_lang_ocr",
                            )
                        with co2:
                            dpi_ocr = st.select_slider(
                                "Resolución OCR (DPI):",
                                options=[200, 300, 400],
                                value=300,
                                key="w_dpi_ocr",
                            )
                        with co3:
                            psm_label = st.selectbox(
                                "Estructura de página:",
                                ["Automática (Recomendado)", "Bloque único de texto", "Texto disperso / formularios"],
                                key="w_psm_ocr",
                            )
                            psm_ocr = {
                                "Automática (Recomendado)": 3,
                                "Bloque único de texto": 6,
                                "Texto disperso / formularios": 11,
                            }[psm_label]

                        binarizar = st.checkbox(
                            "🖤 Limpieza agresiva (Binarización Otsu para escaneos oscuros, grises o con sombras)",
                            value=False,
                            key="w_otsu_ocr",
                        )
                        saltos_pag = st.checkbox(
                            "Insertar salto de página entre hojas",
                            value=True,
                            key="w_break_ocr",
                        )

                nombre_w = st.text_input("Nombre del archivo Word:", value=f"{base_name}_editable.docx", key="out_w")

                if st.button("🔄 Convertir a Word Editable", type="primary"):
                    if pag_ini > pag_fin:
                        st.error("La página inicial no puede ser mayor que la final.")
                    else:
                        with st.spinner("Reconociendo texto y construyendo documento Word editable..."):
                            try:
                                res = pdf_a_word_inteligente(
                                    pdf_bytes,
                                    pag_ini=int(pag_ini),
                                    pag_fin=int(pag_fin),
                                    modo=modo_sel,
                                    idioma=idioma_ocr,
                                    dpi=int(dpi_ocr),
                                    psm=int(psm_ocr),
                                    binarizar_otsu=binarizar,
                                    saltos_pagina=saltos_pag,
                                )
                                st.success(f"¡Conversión exitosa! Motor utilizado: **{res['motor_usado']}**")
                                if res["paginas_ocr"] > 0:
                                    cm1, cm2, cm3 = st.columns(3)
                                    cm1.metric("Páginas OCR", res["paginas_ocr"])
                                    cm2.metric("Palabras reconocidas", res["palabras_ocr"])
                                    cm3.metric(
                                        "Confianza promedio",
                                        f"{res['confianza_media']}%" if res["confianza_media"] is not None else "N/D",
                                    )
                                st.download_button(
                                    label="⬇️ Descargar Word Editable (.docx)",
                                    data=res["bytes"],
                                    file_name=asegurar_extension(nombre_w, ".docx", f"{base_name}_editable.docx"),
                                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                )
                            except Exception as e:
                                st.error(f"Error al convertir a Word: {e}")

            # ---- PDF BUSCABLE (OCR) ----
            elif formato.startswith("PDF Buscable"):
                st.caption(
                    "Ideal para actas, resoluciones o expedientes escaneados: conserva la imagen exacta "
                    "pero incrusta una capa invisible de texto para buscar (Ctrl+F) y copiar."
                )
                c1, c2 = st.columns(2)
                with c1:
                    p_ini_b = st.number_input("Desde página:", 1, num_paginas, 1, key="b_ini")
                with c2:
                    p_fin_b = st.number_input("Hasta página:", 1, num_paginas, num_paginas, key="b_fin")

                co1, co2 = st.columns(2)
                with co1:
                    lang_b = st.selectbox("Idioma OCR:", ["spa+eng", "spa", "eng"], key="b_lang")
                with co2:
                    dpi_b = st.select_slider("Resolución (DPI):", options=[200, 300, 400], value=300, key="b_dpi")
                otsu_b = st.checkbox("Limpieza agresiva (Blanco y negro Otsu para escaneos sucios)", value=False, key="b_otsu")
                nombre_b = st.text_input("Nombre del PDF buscable:", value=f"{base_name}_ocr.pdf", key="out_b")

                if st.button("🔎 Generar PDF Buscable (OCR)", type="primary"):
                    if p_ini_b > p_fin_b:
                        st.error("La página inicial no puede ser mayor que la final.")
                    else:
                        with st.spinner("Ejecutando OCR e incrustando capa de texto..."):
                            try:
                                res_b = pdf_a_pdf_buscable_ocr(
                                    pdf_bytes,
                                    pag_ini=int(p_ini_b),
                                    pag_fin=int(p_fin_b),
                                    idioma=lang_b,
                                    dpi=int(dpi_b),
                                    binarizar_otsu=otsu_b,
                                )
                                st.success(
                                    f"¡PDF buscable generado! ({res_b['paginas_procesadas']} pág., idioma `{res_b['idioma']}`)"
                                )
                                st.download_button(
                                    label="⬇️ Descargar PDF Buscable (.pdf)",
                                    data=res_b["bytes"],
                                    file_name=asegurar_extension(nombre_b, ".pdf", f"{base_name}_ocr.pdf"),
                                    mime="application/pdf",
                                )
                            except Exception as e:
                                st.error(f"Error al generar PDF buscable: {e}")

            # ---- EXCEL ----
            elif formato.startswith("Excel"):
                unir_hoja = st.checkbox(
                    "Unir todas las tablas compatibles en una sola hoja de Excel",
                    value=False,
                    key="excel_merge_sheets",
                )
                nombre_x = st.text_input("Nombre del archivo Excel:", value=f"{base_name}.xlsx", key="out_x")

                if st.button("🔍 Extraer y Previsualizar Tablas", type="primary"):
                    with st.spinner("Escaneando tablas con pdfplumber..."):
                        try:
                            tablas = []
                            with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
                                for p_num, page in enumerate(pdf.pages, start=1):
                                    for table in page.extract_tables() or []:
                                        if not table:
                                            continue
                                        if len(table) > 1:
                                            cols = [str(c).strip() if c else f"Col_{i+1}" for i, c in enumerate(table[0])]
                                            df = pd.DataFrame(table[1:], columns=cols)
                                        else:
                                            df = pd.DataFrame(table)
                                        tablas.append((p_num, df))

                            if not tablas:
                                st.warning(
                                    "No se detectaron tablas estructuradas. Si el PDF es escaneado, "
                                    "conviértelo primero a **PDF Buscable (OCR)** y vuelve a intentarlo."
                                )
                            else:
                                st.success(f"Se encontraron **{len(tablas)} tabla(s)**.")
                                for idx_t, (p_num, df) in enumerate(tablas[:5], start=1):
                                    with st.expander(f"Vista previa — Tabla {idx_t} (Pág. {p_num})", expanded=(idx_t == 1)):
                                        st.dataframe(df, use_container_width=True)
                                if len(tablas) > 5:
                                    st.caption(f"... y {len(tablas) - 5} tabla(s) adicional(es) incluidas en el Excel.")

                                salida_excel = BytesIO()
                                with pd.ExcelWriter(salida_excel, engine="openpyxl") as writer:
                                    if unir_hoja:
                                        dfs = [df.reset_index(drop=True) for _, df in tablas]
                                        try:
                                            combinado = pd.concat(dfs, ignore_index=True)
                                            combinado.to_excel(writer, sheet_name="Tablas_Unidas", index=False)
                                        except Exception:
                                            for i, (_, df) in enumerate(tablas, start=1):
                                                df.to_excel(writer, sheet_name=f"Tabla_{i}", index=False)
                                    else:
                                        for i, (_, df) in enumerate(tablas, start=1):
                                            df.to_excel(writer, sheet_name=f"Tabla_{i}", index=False)

                                st.download_button(
                                    label="⬇️ Descargar Excel (.xlsx)",
                                    data=salida_excel.getvalue(),
                                    file_name=asegurar_extension(nombre_x, ".xlsx", f"{base_name}.xlsx"),
                                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                )
                        except Exception as e:
                            st.error(f"Error al extraer tablas: {e}")

            # ---- POWERPOINT ----
            elif formato.startswith("PowerPoint"):
                calidad_ppt = st.select_slider(
                    "Calidad de renderizado de diapositivas:",
                    options=["Estándar (144 DPI)", "Alta (216 DPI)"],
                    value="Alta (216 DPI)",
                    key="cal_ppt",
                )
                zoom_ppt = 2.0 if "144" in calidad_ppt else 3.0
                nombre_p = st.text_input("Nombre del PowerPoint:", value=f"{base_name}.pptx", key="out_p")

                if st.button("🔄 Convertir a PowerPoint", type="primary"):
                    with st.spinner("Generando diapositivas respetando la proporción original..."):
                        try:
                            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                            prs = Presentation()
                            first_rect = doc[0].rect
                            prs.slide_width = Inches(first_rect.width / 72.0)
                            prs.slide_height = Inches(first_rect.height / 72.0)
                            blank_layout = prs.slide_layouts[6]

                            for page in doc:
                                pix = page.get_pixmap(matrix=fitz.Matrix(zoom_ppt, zoom_ppt))
                                slide = prs.slides.add_slide(blank_layout)
                                slide.shapes.add_picture(
                                    BytesIO(pix.tobytes("png")),
                                    0,
                                    0,
                                    width=prs.slide_width,
                                    height=prs.slide_height,
                                )
                            doc.close()

                            salida_ppt = BytesIO()
                            prs.save(salida_ppt)
                            st.success("¡Presentación generada sin distorsión!")
                            st.download_button(
                                label="⬇️ Descargar PowerPoint (.pptx)",
                                data=salida_ppt.getvalue(),
                                file_name=asegurar_extension(nombre_p, ".pptx", f"{base_name}.pptx"),
                                mime="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                            )
                        except Exception as e:
                            st.error(f"Error creando PowerPoint: {e}")

            # ---- IMÁGENES ----
            else:
                c_i1, c_i2 = st.columns(2)
                with c_i1:
                    fmt_img = st.radio("Formato de imagen:", ["PNG (Sin pérdida)", "JPG (Más liviano)"], horizontal=True, key="fmt_img_out")
                with c_i2:
                    dpi_img = st.select_slider("Resolución (DPI):", options=[100, 150, 200, 300], value=150, key="dpi_img_out")

                alc_img = st.radio("Páginas a exportar:", ["Todas", "Rango personalizado"], horizontal=True, key="alc_img_out")
                rng_img = ""
                if alc_img == "Rango personalizado":
                    rng_img = st.text_input("Páginas (Ej: 1, 3-5):", key="rng_img_out")

                ext_img = "png" if fmt_img.startswith("PNG") else "jpg"
                nombre_imgs = st.text_input(
                    "Nombre del archivo de salida:",
                    value=f"{base_name}_imagenes.zip",
                    key="out_imgs_zip",
                )

                if st.button("🖼️ Convertir PDF a Imágenes", type="primary"):
                    if alc_img == "Todas":
                        idxs = list(range(num_paginas))
                    else:
                        idxs, err = parsear_rangos_paginas(rng_img, num_paginas)
                        if err:
                            st.error(err)
                            return

                    zoom = dpi_img / 72.0
                    with st.spinner(f"Renderizando {len(idxs)} imagen(es) a {dpi_img} DPI..."):
                        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                        if len(idxs) == 1:
                            pix = doc[idxs[0]].get_pixmap(matrix=fitz.Matrix(zoom, zoom))
                            img_bytes = pix.tobytes(ext_img)
                            doc.close()
                            st.success("¡Imagen generada!")
                            st.download_button(
                                label=f"⬇️ Descargar {ext_img.upper()}",
                                data=img_bytes,
                                file_name=f"{base_name}_pag_{idxs[0]+1}.{ext_img}",
                                mime=f"image/{'png' if ext_img == 'png' else 'jpeg'}",
                            )
                        else:
                            zip_buf = BytesIO()
                            with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                                for i in idxs:
                                    pix = doc[i].get_pixmap(matrix=fitz.Matrix(zoom, zoom))
                                    zf.writestr(f"{base_name}_pag_{i+1:03d}.{ext_img}", pix.tobytes(ext_img))
                            doc.close()
                            st.success(f"¡{len(idxs)} imágenes exportadas en ZIP!")
                            st.download_button(
                                label="⬇️ Descargar ZIP de Imágenes",
                                data=zip_buf.getvalue(),
                                file_name=asegurar_extension(nombre_imgs, ".zip", f"{base_name}_imagenes.zip"),
                                mime="application/zip",
                            )

    # =========================================================
    # TAB 2: HACIA PDF <- WORD, EXCEL, PPT, IMÁGENES
    # =========================================================
    with tab_hacia:
        st.caption("Convierte documentos de Office (Word, Excel, PowerPoint) o imágenes a PDF usando LibreOffice.")
        archivos_in = st.file_uploader(
            "Sube uno o varios archivos para convertir a PDF",
            type=["docx", "doc", "xlsx", "xls", "pptx", "ppt", "odt", "png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="up_conv_hacia",
        )
        if archivos_in:
            modo_lote = "Unir todos en un solo PDF"
            if len(archivos_in) > 1:
                modo_lote = st.radio(
                    "Modo de salida para múltiples archivos:",
                    ["Unir todos en un solo PDF", "Descargar cada PDF por separado en un .zip"],
                    key="modo_lote_hacia",
                )

            if len(archivos_in) == 1:
                def_name = f"{nombre_sin_extension(archivos_in[0].name)}.pdf"
            elif modo_lote.startswith("Unir"):
                def_name = "documentos_convertidos.pdf"
            else:
                def_name = "pdfs_convertidos.zip"

            nombre_sal_h = st.text_input("Nombre del archivo de salida:", value=def_name, key="out_conv_hacia")

            if st.button("📥 Convertir a PDF", type="primary"):
                convertidos = []
                for f in archivos_in:
                    pdf_b, pdf_n = archivo_a_pdf_bytes(f, cache_prefix="hacia_pdf")
                    convertidos.append((pdf_n, pdf_b))

                if len(convertidos) == 1:
                    st.success("¡Archivo convertido a PDF con éxito!")
                    st.download_button(
                        label="⬇️ Descargar PDF",
                        data=convertidos[0][1],
                        file_name=asegurar_extension(nombre_sal_h, ".pdf", def_name),
                        mime="application/pdf",
                    )
                elif modo_lote.startswith("Unir"):
                    doc_unido = fitz.open()
                    for _, pdf_b in convertidos:
                        d_tmp = fitz.open(stream=pdf_b, filetype="pdf")
                        doc_unido.insert_pdf(d_tmp)
                        d_tmp.close()
                    out_u = BytesIO()
                    doc_unido.save(out_u)
                    doc_unido.close()
                    st.success(f"¡{len(convertidos)} archivos convertidos y unidos en un solo PDF!")
                    st.download_button(
                        label="⬇️ Descargar PDF Unido",
                        data=out_u.getvalue(),
                        file_name=asegurar_extension(nombre_sal_h, ".pdf", "documentos_convertidos.pdf"),
                        mime="application/pdf",
                    )
                else:
                    zip_buf = BytesIO()
                    nombres_usados = {}
                    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                        for pdf_n, pdf_b in convertidos:
                            if pdf_n in nombres_usados:
                                nombres_usados[pdf_n] += 1
                                base = nombre_sin_extension(pdf_n)
                                nombre_en_zip = f"{base}_{nombres_usados[pdf_n]}.pdf"
                            else:
                                nombres_usados[pdf_n] = 1
                                nombre_en_zip = pdf_n
                            zf.writestr(nombre_en_zip, pdf_b)
                    st.success(f"¡{len(convertidos)} archivos convertidos a PDF!")
                    st.download_button(
                        label="⬇️ Descargar ZIP con PDFs",
                        data=zip_buf.getvalue(),
                        file_name=asegurar_extension(nombre_sal_h, ".zip", "pdfs_convertidos.zip"),
                        mime="application/zip",
                    )
