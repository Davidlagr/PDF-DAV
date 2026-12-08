import math
import zipfile
from io import BytesIO

import fitz
import streamlit as st
from PIL import Image

from modulos.utils import asegurar_extension, nombre_sin_extension, parsear_rangos_paginas


def _mostrar_galeria(pdf_bytes: bytes, num_paginas: int):
    """Muestra una galería paginada de miniaturas numeradas para identificar hojas fácilmente."""
    with st.expander("🖼️ Ver galería de miniaturas numeradas", expanded=(num_paginas <= 12)):
        por_lote = 12
        total_lotes = max(1, math.ceil(num_paginas / por_lote))
        lote = 1
        if total_lotes > 1:
            lote = st.number_input(
                f"Bloque de vista previa (1 a {total_lotes}, mostrando {por_lote} pág. por bloque):",
                min_value=1,
                max_value=total_lotes,
                value=1,
                key="lote_galeria_div",
            )

        inicio = (lote - 1) * por_lote
        fin = min(num_paginas, inicio + por_lote)

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        cols = st.columns(4)
        for pos, idx in enumerate(range(inicio, fin)):
            page = doc[idx]
            pix = page.get_pixmap(matrix=fitz.Matrix(0.35, 0.35))
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            with cols[pos % 4]:
                st.image(img, caption=f"Página {idx + 1}", use_container_width=True)
        doc.close()


def render():
    st.header("✂️ Dividir, Quitar o Rotar Hojas")
    archivo_pdf = st.file_uploader("Sube tu archivo PDF", type=["pdf"], key="up_dividir")
    if not archivo_pdf:
        return

    pdf_bytes = archivo_pdf.getvalue()
    doc_info = fitz.open(stream=pdf_bytes, filetype="pdf")
    num_paginas = len(doc_info)
    doc_info.close()

    st.info(f"📄 **{archivo_pdf.name}** tiene **{num_paginas} página(s)** (numeradas del 1 al {num_paginas}).")
    _mostrar_galeria(pdf_bytes, num_paginas)

    modo = st.radio(
        "¿Qué deseas hacer?",
        [
            "Conservar páginas (Extraer en un PDF)",
            "Eliminar páginas (Quitar hojas)",
            "Dividir en múltiples PDFs (.zip)",
            "Rotar páginas específicas",
        ],
        key="modo_dividir",
    )

    base_name = nombre_sin_extension(archivo_pdf.name)

    # ---------------------------------------------------------
    # MODO 1 y 2: Extraer / Eliminar
    # ---------------------------------------------------------
    if modo in ("Conservar páginas (Extraer en un PDF)", "Eliminar páginas (Quitar hojas)"):
        paginas_input = st.text_input(
            "Ingresa las páginas o rangos separados por comas (Ej: 1, 3, 5-8):",
            key="input_pags_div",
        )
        prefijo = "extraido" if modo.startswith("Conservar") else "recortado"
        nombre_salida = st.text_input(
            "Nombre del PDF resultante:",
            value=f"{prefijo}_{archivo_pdf.name}",
            key="out_div_single",
        )

        if st.button("✂️ Procesar Documento", type="primary"):
            idxs, err = parsear_rangos_paginas(paginas_input, num_paginas, permitir_orden_personalizado=False)
            if err:
                st.error(err)
                return

            if modo.startswith("Eliminar"):
                idx_finales = [i for i in range(num_paginas) if i not in set(idxs)]
            else:
                idx_finales = idxs

            if not idx_finales:
                st.error("La selección dejó el documento sin páginas.")
                return

            with st.spinner("Generando documento..."):
                doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                doc.select(idx_finales)
                salida = BytesIO()
                doc.save(salida)
                doc.close()

            st.success(f"¡Listo! El nuevo documento tiene **{len(idx_finales)} página(s)**.")
            st.download_button(
                label="⬇️ Descargar PDF Modificado",
                data=salida.getvalue(),
                file_name=asegurar_extension(nombre_salida, ".pdf", "modificado.pdf"),
                mime="application/pdf",
            )

    # ---------------------------------------------------------
    # MODO 3: Dividir en múltiples PDFs (.zip)
    # ---------------------------------------------------------
    elif modo == "Dividir en múltiples PDFs (.zip)":
        submodo = st.radio(
            "Método de división:",
            [
                "Cada N páginas (bloques iguales)",
                "Por bloques personalizados (separados por punto y coma ';')",
                "Una página por archivo (todos individuales)",
            ],
            key="submodo_zip_div",
        )

        bloques = []
        if submodo.startswith("Cada N"):
            n_pags = st.number_input(
                "Cantidad de páginas por archivo:",
                min_value=1,
                max_value=max(1, num_paginas),
                value=min(2, num_paginas),
                key="n_pags_zip",
            )
        elif submodo.startswith("Por bloques"):
            bloques_txt = st.text_input(
                "Define cada PDF separado por ';' (Ej: 1-3; 4-6; 7,9):",
                placeholder="1-3; 4-8; 9-12",
                key="bloques_txt_zip",
            )

        nombre_zip = st.text_input(
            "Nombre del archivo ZIP:",
            value=f"dividido_{base_name}.zip",
            key="out_div_zip",
        )

        if st.button("📦 Dividir y Generar ZIP", type="primary"):
            if submodo.startswith("Cada N"):
                for start in range(0, num_paginas, int(n_pags)):
                    bloques.append(list(range(start, min(num_paginas, start + int(n_pags)))))
            elif submodo.startswith("Una página"):
                bloques = [[i] for i in range(num_paginas)]
            else:
                if not bloques_txt.strip():
                    st.error("Debes especificar al menos un bloque de páginas.")
                    return
                for b_str in bloques_txt.split(";"):
                    b_str = b_str.strip()
                    if not b_str:
                        continue
                    idxs, err = parsear_rangos_paginas(b_str, num_paginas, permitir_orden_personalizado=True)
                    if err:
                        st.error(f"Error en bloque '{b_str}': {err}")
                        return
                    bloques.append(idxs)

            if not bloques:
                st.error("No se generaron bloques válidos.")
                return

            with st.spinner(f"Creando {len(bloques)} archivos PDF en ZIP..."):
                zip_buf = BytesIO()
                doc_src = fitz.open(stream=pdf_bytes, filetype="pdf")
                with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                    for num_parte, idxs in enumerate(bloques, start=1):
                        nuevo = fitz.open()
                        for i in idxs:
                            nuevo.insert_pdf(doc_src, from_page=i, to_page=i)
                        pdf_part = BytesIO()
                        nuevo.save(pdf_part)
                        nuevo.close()
                        zf.writestr(f"{base_name}_parte_{num_parte:02d}.pdf", pdf_part.getvalue())
                doc_src.close()

            st.success(f"¡Documento dividido en **{len(bloques)} archivos PDF**!")
            st.download_button(
                label="⬇️ Descargar ZIP con PDFs",
                data=zip_buf.getvalue(),
                file_name=asegurar_extension(nombre_zip, ".zip", "dividido.zip"),
                mime="application/zip",
            )

    # ---------------------------------------------------------
    # MODO 4: Rotar páginas específicas
    # ---------------------------------------------------------
    else:
        col_r1, col_r2 = st.columns(2)
        with col_r1:
            aplicar_a = st.radio("Aplicar rotación a:", ["Todas las páginas", "Páginas específicas"], key="rot_scope_div")
        with col_r2:
            angulo = st.selectbox("Ángulo de rotación (sentido horario):", [90, 180, 270], format_func=lambda g: f"↻ {g}°")

        pags_rot_txt = ""
        if aplicar_a == "Páginas específicas":
            pags_rot_txt = st.text_input("Páginas a rotar (Ej: 1, 4-6):", key="pags_rot_div")

        nombre_salida = st.text_input(
            "Nombre del PDF rotado:",
            value=f"rotado_{archivo_pdf.name}",
            key="out_div_rot",
        )

        if st.button("🔄 Aplicar Rotación", type="primary"):
            if aplicar_a == "Todas las páginas":
                idxs = list(range(num_paginas))
            else:
                idxs, err = parsear_rangos_paginas(pags_rot_txt, num_paginas, permitir_orden_personalizado=False)
                if err:
                    st.error(err)
                    return

            with st.spinner("Rotando páginas..."):
                doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                for i in idxs:
                    p = doc[i]
                    p.set_rotation((p.rotation + angulo) % 360)
                salida = BytesIO()
                doc.save(salida)
                doc.close()

            st.success(f"¡Rotación de {angulo}° aplicada a {len(idxs)} página(s)!")
            st.download_button(
                label="⬇️ Descargar PDF Rotado",
                data=salida.getvalue(),
                file_name=asegurar_extension(nombre_salida, ".pdf", "rotado.pdf"),
                mime="application/pdf",
            )
