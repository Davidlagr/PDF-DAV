from io import BytesIO

import fitz
import streamlit as st

from modulos.utils import (
    archivo_a_pdf_bytes,
    asegurar_extension,
    formatear_tamano,
    nombre_sin_extension,
    parsear_rangos_paginas,
)


def _parsear_rotaciones_paginas(texto: str, total_paginas: int):
    """Parsea instrucciones tipo '2:90, 5:180' a {idx_0based: angulo}."""
    rotaciones = {}
    if not texto or not texto.strip():
        return rotaciones, None

    for item in texto.split(","):
        item = item.strip()
        if not item:
            continue
        if ":" not in item:
            return {}, f"Formato inválido '{item}'. Usa página:grados (ej: 2:90)."
        p_str, a_str = item.split(":", 1)
        try:
            pag = int(p_str.strip())
            ang = int(a_str.strip())
        except ValueError:
            return {}, f"Valores no numéricos en '{item}'."
        if pag < 1 or pag > total_paginas:
            return {}, f"Página {pag} fuera de rango (1 a {total_paginas})."
        if ang not in (0, 90, 180, 270):
            return {}, f"Ángulo inválido ({ang}°) en '{item}'. Usa 0, 90, 180 o 270."
        rotaciones[pag - 1] = ang

    return rotaciones, None


def render():
    st.header("🔗 Unir y Reorganizar Documentos")
    st.caption("Combina PDFs, archivos de Word (.docx) e imágenes (PNG/JPG) en el orden exacto que necesites.")

    archivos = st.file_uploader(
        "Sube los archivos a unir (PDF, Word o Imágenes)",
        type=["pdf", "docx", "png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True,
        key="uploader_unir",
    )

    if not archivos:
        return

    archivos_dict = {f.file_id: f for f in archivos}

    if "orden_unir" not in st.session_state:
        st.session_state.orden_unir = []
    if "rotaciones_archivo_unir" not in st.session_state:
        st.session_state.rotaciones_archivo_unir = {}

    # Sincronizar lista con los archivos actualmente cargados
    st.session_state.orden_unir = [
        fid for fid in st.session_state.orden_unir if fid in archivos_dict
    ]
    for f in archivos:
        if f.file_id not in st.session_state.orden_unir:
            st.session_state.orden_unir.append(f.file_id)

    def mover_archivo(idx, direccion):
        lista = st.session_state.orden_unir
        nuevo_idx = idx + direccion
        if 0 <= nuevo_idx < len(lista):
            lista[idx], lista[nuevo_idx] = lista[nuevo_idx], lista[idx]

    def ordenar_lista(mapa, reverso=False):
        st.session_state.orden_unir.sort(
            key=lambda fid: mapa[fid].name.lower(),
            reverse=reverso,
        )

    def invertir_lista():
        st.session_state.orden_unir.reverse()

    st.subheader("1. Ordenar y Rotar Archivos")
    c_b1, c_b2, c_b3, _ = st.columns([1.2, 1.2, 1.2, 2.4])
    with c_b1:
        st.button("🔤 Orden A → Z", on_click=ordenar_lista, args=(archivos_dict, False), use_container_width=True)
    with c_b2:
        st.button("🔤 Orden Z → A", on_click=ordenar_lista, args=(archivos_dict, True), use_container_width=True)
    with c_b3:
        st.button("🔄 Invertir orden", on_click=invertir_lista, use_container_width=True)

    archivos_ordenados = [archivos_dict[fid] for fid in st.session_state.orden_unir]
    pdfs_preparados = []
    total_paginas = 0

    for idx, archivo in enumerate(archivos_ordenados):
        pdf_bytes, nombre_pdf = archivo_a_pdf_bytes(archivo, cache_prefix="unir")
        doc_info = fitz.open(stream=pdf_bytes, filetype="pdf")
        num_pags = len(doc_info)
        doc_info.close()
        total_paginas += num_pags

        c_num, c_nom, c_rot, c_up, c_down = st.columns([0.6, 4.4, 1.4, 0.7, 0.7])
        with c_num:
            st.markdown(f"**#{idx + 1}**")
        with c_nom:
            ext = archivo.name.rsplit(".", 1)[-1].upper()
            st.markdown(
                f"📄 `{archivo.name}` — **{ext}** | *{num_pags} pág.* ({formatear_tamano(len(archivo.getvalue()))})"
            )
        with c_rot:
            rot = st.selectbox(
                "Rotar",
                options=[0, 90, 180, 270],
                format_func=lambda g: f"↻ {g}°",
                key=f"rot_unir_{archivo.file_id}",
                label_visibility="collapsed",
            )
        with c_up:
            st.button(
                "⬆️",
                key=f"up_unir_{archivo.file_id}",
                disabled=(idx == 0),
                on_click=mover_archivo,
                args=(idx, -1),
            )
        with c_down:
            st.button(
                "⬇️",
                key=f"down_unir_{archivo.file_id}",
                disabled=(idx == len(archivos_ordenados) - 1),
                on_click=mover_archivo,
                args=(idx, 1),
            )

        pdfs_preparados.append((archivo.name, pdf_bytes, rot))

    st.info(f"📊 Total combinado: **{len(pdfs_preparados)} archivo(s)** | **{total_paginas} páginas**.")

    st.subheader("2. Opciones Avanzadas y Salida")
    col_o1, col_o2 = st.columns(2)
    with col_o1:
        nombre_salida = st.text_input("Nombre del archivo final:", value="documento_unido.pdf", key="out_unir")
        orden_hojas = st.text_input(
            "Reorganizar páginas finales (opcional, ej: 1-3, 5, 4):",
            placeholder="Dejar vacío para conservar el orden de arriba",
            key="orden_hojas_unir",
        )
    with col_o2:
        rot_paginas = st.text_input(
            "Rotar páginas específicas del resultado (opcional, ej: 2:90, 4:180):",
            placeholder="página:grados (90, 180 o 270)",
            key="rot_pags_unir",
        )
        agregar_marcadores = st.checkbox(
            "🔖 Crear índice / marcadores automáticos con el nombre de cada archivo",
            value=True,
            key="toc_unir",
        )

    if st.button("🔗 Unir y Procesar", type="primary"):
        with st.spinner("Uniendo y organizando documentos..."):
            doc_final = fitz.open()
            toc = []
            pagina_cursor = 1

            for nombre_orig, pdf_bytes, rot_archivo in pdfs_preparados:
                doc_temp = fitz.open(stream=pdf_bytes, filetype="pdf")
                if rot_archivo != 0:
                    for p in doc_temp:
                        p.set_rotation((p.rotation + rot_archivo) % 360)
                toc.append([1, nombre_sin_extension(nombre_orig), pagina_cursor])
                pagina_cursor += len(doc_temp)
                doc_final.insert_pdf(doc_temp)
                doc_temp.close()

            # Aplicar rotaciones puntuales por página antes o después de reordenar
            if rot_paginas.strip():
                mapa_rot, err_rot = _parsear_rotaciones_paginas(rot_paginas, len(doc_final))
                if err_rot:
                    doc_final.close()
                    st.error(err_rot)
                    st.stop()
                for idx_p, ang in mapa_rot.items():
                    p_obj = doc_final[idx_p]
                    p_obj.set_rotation((p_obj.rotation + ang) % 360)

            if orden_hojas.strip():
                nuevo_orden, err_ord = parsear_rangos_paginas(
                    orden_hojas, len(doc_final), permitir_orden_personalizado=True
                )
                if err_ord:
                    doc_final.close()
                    st.error(err_ord)
                    st.stop()
                doc_final.select(nuevo_orden)
            elif agregar_marcadores and toc:
                doc_final.set_toc(toc)

            salida_pdf = BytesIO()
            doc_final.save(salida_pdf)
            doc_final.close()

            st.success("¡Documento unido y procesado con éxito!")
            st.download_button(
                label="⬇️ Descargar PDF Unido",
                data=salida_pdf.getvalue(),
                file_name=asegurar_extension(nombre_salida, ".pdf", "documento_unido.pdf"),
                mime="application/pdf",
            )
