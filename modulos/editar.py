from io import BytesIO

import fitz
import streamlit as st
from PIL import Image
from streamlit_image_coordinates import streamlit_image_coordinates

from modulos.utils import asegurar_extension, hex_a_rgb

FUENTES_PDF = {
    "Helvética": ("helv", "hebo", "heit"),
    "Times New Roman": ("tiro", "tibo", "tiit"),
    "Courier": ("cour", "cobo", "coit"),
}


def _init_state():
    defaults = {
        "texto_x": 50.0,
        "texto_y": 50.0,
        "last_click_texto": None,
        "elementos_edit": [],
        "pdf_actual_form": None,
        "pag_edit": 1,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _update_texto_pos():
    st.session_state.texto_x = st.session_state.slider_texto_x
    st.session_state.texto_y = st.session_state.slider_texto_y


def _dibujar_elemento(page: fitz.Page, elem: dict):
    """Renderiza un elemento (texto, símbolo vectorial o corrector blanco) sobre la página."""
    tipo = elem["tipo"]
    if tipo == "texto":
        page.insert_text(
            fitz.Point(elem["x"], elem["y"]),
            elem["texto"],
            fontsize=elem["size"],
            color=elem["color"],
            fontname=elem.get("fontname", "helv"),
        )
    elif tipo == "corrector":
        rect = fitz.Rect(
            elem["x"],
            elem["y"],
            elem["x"] + elem["w"],
            elem["y"] + elem["h"],
        )
        page.draw_rect(rect, color=elem["color"], fill=elem["color"], width=0)
    elif tipo == "simbolo":
        s = elem["size"]
        x, y = elem["x"], elem["y"]
        simbolo = elem["simbolo"]
        color = elem["color"]
        grosor = max(1.2, s * 0.14)
        if simbolo == "✔ Check":
            p1 = fitz.Point(x, y - s * 0.35)
            p2 = fitz.Point(x + s * 0.35, y)
            p3 = fitz.Point(x + s * 0.95, y - s * 0.85)
            page.draw_polyline([p1, p2, p3], color=color, width=grosor)
        elif simbolo == "✖ Equis (X)":
            page.draw_line(fitz.Point(x, y - s * 0.8), fitz.Point(x + s * 0.8, y), color=color, width=grosor)
            page.draw_line(fitz.Point(x, y), fitz.Point(x + s * 0.8, y - s * 0.8), color=color, width=grosor)
        elif simbolo == "● Punto":
            page.draw_circle(fitz.Point(x + s * 0.35, y - s * 0.35), s * 0.32, color=color, fill=color)
        elif simbolo == "☐ Cuadro vacío":
            rect = fitz.Rect(x, y - s * 0.85, x + s * 0.85, y)
            page.draw_rect(rect, color=color, width=max(1.0, s * 0.08))


def _extraer_campos_acroform(pdf_bytes: bytes) -> list:
    """Inspecciona campos interactivos nativos AcroForm en todas las páginas."""
    campos = []
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    for p_idx, page in enumerate(doc):
        for w in page.widgets() or []:
            if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                continue
            campos.append(
                {
                    "pagina": p_idx + 1,
                    "nombre": w.field_name or f"campo_p{p_idx+1}",
                    "etiqueta": w.field_label or w.field_name or f"Campo (Pág. {p_idx+1})",
                    "tipo": w.field_type,
                    "valor": w.field_value,
                    "opciones": w.choice_values or [],
                }
            )
    doc.close()
    return campos


def render():
    _init_state()

    st.header("📝 Editar y Rellenar Formularios PDF")
    archivo_pdf = st.file_uploader("Sube el formulario PDF a rellenar o editar", type=["pdf"], key="up_editar")
    if not archivo_pdf:
        return

    pdf_bytes = archivo_pdf.getvalue()

    if st.session_state.pdf_actual_form != archivo_pdf.file_id:
        st.session_state.elementos_edit = []
        st.session_state.pdf_actual_form = archivo_pdf.file_id
        st.session_state.texto_x = 50.0
        st.session_state.texto_y = 50.0
        st.session_state.last_click_texto = None
        st.session_state.pag_edit = 1

    campos_nativos = _extraer_campos_acroform(pdf_bytes)

    tab_libre, tab_acro = st.tabs(
        [
            "✏️ Editor Visual Libre (Texto, Checks y Corrector)",
            f"📋 Campos Interactivos Detectados ({len(campos_nativos)})",
        ]
    )

    # =========================================================
    # TAB 1: EDITOR VISUAL LIBRE
    # =========================================================
    with tab_libre:
        doc_info = fitz.open(stream=pdf_bytes, filetype="pdf")
        num_paginas = len(doc_info)
        if st.session_state.pag_edit > num_paginas:
            st.session_state.pag_edit = num_paginas
        pagina_actual = st.session_state.pag_edit

        page_info = doc_info[pagina_actual - 1]
        max_width = float(page_info.rect.width)
        max_height = float(page_info.rect.height)
        doc_info.close()

        def sync_pag_top():
            st.session_state.pag_edit = st.session_state.pag_edit_top

        def sync_pag_bot():
            st.session_state.pag_edit = st.session_state.pag_edit_bot

        col_herr, col_vista = st.columns([1.15, 1.85], gap="large")

        with col_herr:
            st.subheader("1. Nuevo Elemento")
            tipo_elem = st.radio(
                "Tipo de inserción:",
                ["Texto", "Casilla / Símbolo (✔ / ✖)", "Corrector blanco (Tapar)"],
                horizontal=True,
                key="tipo_elem_edit",
            )

            preview_elem = None

            if tipo_elem == "Texto":
                texto_ins = st.text_input("Texto a insertar:", "Texto de ejemplo", key="txt_ins_edit")
                c_f1, c_f2 = st.columns(2)
                with c_f1:
                    familia = st.selectbox("Tipografía:", list(FUENTES_PDF.keys()), key="fam_edit")
                with c_f2:
                    estilo = st.selectbox("Estilo:", ["Normal", "Negrita", "Cursiva"], key="est_edit")
                c_f3, c_f4 = st.columns(2)
                with c_f3:
                    tam_fuente = st.slider("Tamaño", 6, 72, 11, key="sz_edit")
                with c_f4:
                    color_hex = st.color_picker("Color", "#000000", key="col_edit")

                idx_est = {"Normal": 0, "Negrita": 1, "Cursiva": 2}[estilo]
                fontname = FUENTES_PDF[familia][idx_est]

                if texto_ins.strip():
                    preview_elem = {
                        "tipo": "texto",
                        "pagina": pagina_actual,
                        "texto": texto_ins,
                        "x": st.session_state.texto_x,
                        "y": st.session_state.texto_y,
                        "size": tam_fuente,
                        "color": hex_a_rgb(color_hex),
                        "fontname": fontname,
                    }

            elif tipo_elem.startswith("Casilla"):
                c_s1, c_s2, c_s3 = st.columns([2, 1, 1])
                with c_s1:
                    simbolo = st.selectbox(
                        "Símbolo:",
                        ["✔ Check", "✖ Equis (X)", "● Punto", "☐ Cuadro vacío"],
                        key="simb_edit",
                    )
                with c_s2:
                    tam_simb = st.slider("Tamaño", 8, 40, 14, key="sz_simb_edit")
                with c_s3:
                    color_simb = st.color_picker("Color", "#000000", key="col_simb_edit")

                preview_elem = {
                    "tipo": "simbolo",
                    "pagina": pagina_actual,
                    "simbolo": simbolo,
                    "x": st.session_state.texto_x,
                    "y": st.session_state.texto_y,
                    "size": tam_simb,
                    "color": hex_a_rgb(color_simb),
                }

            else:
                c_c1, c_c2, c_c3 = st.columns(3)
                with c_c1:
                    corr_w = st.slider("Ancho", 10.0, 400.0, 100.0, key="cw_edit")
                with c_c2:
                    corr_h = st.slider("Alto", 8.0, 200.0, 18.0, key="ch_edit")
                with c_c3:
                    corr_col = st.color_picker("Fondo", "#FFFFFF", key="ccol_edit")

                preview_elem = {
                    "tipo": "corrector",
                    "pagina": pagina_actual,
                    "x": st.session_state.texto_x,
                    "y": st.session_state.texto_y,
                    "w": corr_w,
                    "h": corr_h,
                    "color": hex_a_rgb(corr_col),
                }

            st.slider(
                "Ajuste Fino X",
                0.0,
                max_width,
                value=min(st.session_state.texto_x, max_width),
                key="slider_texto_x",
                on_change=_update_texto_pos,
            )
            st.slider(
                "Ajuste Fino Y",
                0.0,
                max_height,
                value=min(st.session_state.texto_y, max_height),
                key="slider_texto_y",
                on_change=_update_texto_pos,
            )

            if st.button("➕ Fijar este elemento en el documento", type="primary", use_container_width=True):
                if preview_elem:
                    st.session_state.elementos_edit.append(preview_elem)
                    st.session_state.texto_y = min(max_height, st.session_state.texto_y + 22.0)
                    st.rerun()

            st.divider()
            st.subheader(f"📋 Elementos Agregados ({len(st.session_state.elementos_edit)})")

            if st.session_state.elementos_edit:
                for i, elem in enumerate(st.session_state.elementos_edit):
                    c1, c2 = st.columns([4.2, 0.8])
                    if elem["tipo"] == "texto":
                        nuevo_txt = c1.text_input(
                            f"Pág {elem['pagina']}",
                            value=elem["texto"],
                            key=f"edit_item_{i}",
                        )
                        elem["texto"] = nuevo_txt
                    elif elem["tipo"] == "simbolo":
                        c1.write(f"**Pág {elem['pagina']}:** {elem['simbolo']} (x={elem['x']:.0f}, y={elem['y']:.0f})")
                    else:
                        c1.write(
                            f"**Pág {elem['pagina']}:** ⬜ Corrector {elem['w']:.0f}×{elem['h']:.0f}"
                        )

                    if c2.button("🗑️", key=f"del_edit_{i}"):
                        st.session_state.elementos_edit.pop(i)
                        st.rerun()

                if st.button("🧹 Limpiar todos los elementos", use_container_width=True):
                    st.session_state.elementos_edit = []
                    st.rerun()

                st.divider()
                nombre_sal = st.text_input(
                    "Nombre del archivo final:",
                    value=f"editado_{archivo_pdf.name}",
                    key="out_edit_libre",
                )
                if st.button("⬇️ Aplicar Cambios y Generar PDF", type="primary", use_container_width=True):
                    with st.spinner("Aplicando cambios..."):
                        doc_final = fitz.open(stream=pdf_bytes, filetype="pdf")
                        for elem in st.session_state.elementos_edit:
                            _dibujar_elemento(doc_final[elem["pagina"] - 1], elem)
                        salida = BytesIO()
                        doc_final.save(salida)
                        doc_final.close()

                    st.success("¡PDF editado con éxito!")
                    st.download_button(
                        label="⬇️ Descargar PDF Final",
                        data=salida.getvalue(),
                        file_name=asegurar_extension(nombre_sal, ".pdf", "editado.pdf"),
                        mime="application/pdf",
                    )
            else:
                st.info("Haz clic en la vista previa para posicionar y pulsa **Fijar este elemento**.")

        with col_vista:
            st.subheader("Vista Previa Interactiva (Clic para posicionar)")
            st.number_input(
                f"Página actual (1 a {num_paginas}):",
                min_value=1,
                max_value=max(1, num_paginas),
                value=pagina_actual,
                key="pag_edit_top",
                on_change=sync_pag_top,
            )

            doc_prev = fitz.open(stream=pdf_bytes, filetype="pdf")
            page_prev = doc_prev[pagina_actual - 1]
            for elem in st.session_state.elementos_edit:
                if elem["pagina"] == pagina_actual:
                    _dibujar_elemento(page_prev, elem)
            if preview_elem:
                _dibujar_elemento(page_prev, preview_elem)
                # Mostrar borde guía discreto cuando es corrector blanco en vista previa
                if preview_elem["tipo"] == "corrector":
                    guia = fitz.Rect(
                        preview_elem["x"],
                        preview_elem["y"],
                        preview_elem["x"] + preview_elem["w"],
                        preview_elem["y"] + preview_elem["h"],
                    )
                    page_prev.draw_rect(guia, color=(0.2, 0.5, 0.9), width=0.8, dashes="[3 2]")

            pix = page_prev.get_pixmap(matrix=fitz.Matrix(1.5, 1.5))
            img_pil = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            doc_prev.close()

            coords = streamlit_image_coordinates(img_pil, key="click_texto")
            if coords is not None:
                click_id = f"{coords['x']}-{coords['y']}"
                if st.session_state.last_click_texto != click_id:
                    st.session_state.last_click_texto = click_id
                    st.session_state.texto_x = float(coords["x"]) / 1.5
                    st.session_state.texto_y = float(coords["y"]) / 1.5
                    st.rerun()

            st.number_input(
                f"Página actual (1 a {num_paginas}):",
                min_value=1,
                max_value=max(1, num_paginas),
                value=pagina_actual,
                key="pag_edit_bot",
                on_change=sync_pag_bot,
            )

    # =========================================================
    # TAB 2: CAMPOS INTERACTIVOS ACROFORM NATIVOS
    # =========================================================
    with tab_acro:
        if not campos_nativos:
            st.info(
                "Este PDF no contiene campos de formulario AcroForm nativos. "
                "Usa la pestaña **Editor Visual Libre** para rellenarlo manualmente."
            )
        else:
            st.success(f"Se detectaron **{len(campos_nativos)} campo(s) interactivo(s)** en el documento.")
            valores_nuevos = {}
            for idx_c, campo in enumerate(campos_nativos):
                clave_w = f"acro_{archivo_pdf.file_id}_{idx_c}_{campo['nombre']}"
                titulo = f"[Pág. {campo['pagina']}] {campo['etiqueta']}"
                tipo_c = campo["tipo"]

                if tipo_c == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                    val_actual = bool(campo["valor"] and str(campo["valor"]).lower() not in ("off", "false", "0", ""))
                    valores_nuevos[(campo["pagina"], campo["nombre"])] = st.checkbox(
                        titulo, value=val_actual, key=clave_w
                    )
                elif tipo_c in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX) and campo["opciones"]:
                    opciones = [o[0] if isinstance(o, (tuple, list)) else str(o) for o in campo["opciones"]]
                    idx_def = opciones.index(campo["valor"]) if campo["valor"] in opciones else 0
                    valores_nuevos[(campo["pagina"], campo["nombre"])] = st.selectbox(
                        titulo, opciones, index=idx_def, key=clave_w
                    )
                else:
                    valores_nuevos[(campo["pagina"], campo["nombre"])] = st.text_input(
                        titulo, value=str(campo["valor"] or ""), key=clave_w
                    )

            aplanar = st.checkbox(
                "🔒 Aplanar campos (convertir a texto fijo no editable)",
                value=False,
                key="flatten_acro",
            )
            nombre_acro = st.text_input(
                "Nombre del PDF diligenciado:",
                value=f"diligenciado_{archivo_pdf.name}",
                key="out_acro",
            )

            if st.button("💾 Guardar Formulario Diligenciado", type="primary"):
                with st.spinner("Rellenando campos AcroForm..."):
                    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                    for p_idx, page in enumerate(doc):
                        for w in page.widgets() or []:
                            clave = (p_idx + 1, w.field_name or f"campo_p{p_idx+1}")
                            if clave in valores_nuevos:
                                w.field_value = valores_nuevos[clave]
                                w.update()

                    salida = BytesIO()
                    if aplanar:
                        if hasattr(doc, "bake"):
                            doc.bake()
                        else:
                            st.warning("La versión instalada de PyMuPDF no soporta aplanado directo; se guardó con los campos actualizados.")
                    doc.save(salida)
                    doc.close()

                st.success("¡Formulario diligenciado con éxito!")
                st.download_button(
                    label="⬇️ Descargar Formulario PDF",
                    data=salida.getvalue(),
                    file_name=asegurar_extension(nombre_acro, ".pdf", "diligenciado.pdf"),
                    mime="application/pdf",
                )
