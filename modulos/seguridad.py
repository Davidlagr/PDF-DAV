import zipfile
from io import BytesIO

import fitz
import streamlit as st

from modulos.utils import asegurar_extension, formatear_tamano, nombre_sin_extension


def _inspeccionar_pdf(pdf_bytes: bytes) -> dict:
    """Diagnostica cifrado, permisos, metadatos y presencia de firmas digitales."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    info = {
        "cifrado": doc.is_encrypted,
        "paginas": len(doc) if not doc.needs_pass else None,
        "necesita_clave": doc.needs_pass,
        "metadatos": {},
        "firmas_digitales": 0,
        "permisos": {},
    }

    if not doc.needs_pass:
        info["metadatos"] = {k: v for k, v in (doc.metadata or {}).items() if v}
        perms = doc.permissions
        info["permisos"] = {
            "Imprimir": bool(perms & fitz.PDF_PERM_PRINT),
            "Copiar": bool(perms & fitz.PDF_PERM_COPY),
            "Modificar": bool(perms & fitz.PDF_PERM_MODIFY),
            "Anotar": bool(perms & fitz.PDF_PERM_ANNOTATE),
        }
        firmas = 0
        for page in doc:
            for w in page.widgets() or []:
                if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                    firmas += 1
        info["firmas_digitales"] = firmas

    doc.close()
    return info


def _mostrar_inspector(nombre: str, pdf_bytes: bytes) -> dict:
    diag = _inspeccionar_pdf(pdf_bytes)
    with st.expander(f"🔎 Inspector de Seguridad — {nombre}", expanded=True):
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Peso", formatear_tamano(len(pdf_bytes)))
        c2.metric("Cifrado", "Sí 🔒" if diag["cifrado"] else "No 🔓")
        c3.metric("Páginas", diag["paginas"] if diag["paginas"] is not None else "Bloqueado")
        c4.metric("Firmas Digitales", diag["firmas_digitales"])

        if diag["firmas_digitales"] > 0:
            st.warning(
                "⚠️ Este PDF contiene **firma(s) digital(es) criptográfica(s)**. "
                "Encriptar, desbloquear o limpiar metadatos reescribirá el archivo e **invalidará las firmas previas**."
            )

        if diag["permisos"]:
            etiquetas = [f"{'✅' if ok else '🚫'} {k}" for k, ok in diag["permisos"].items()]
            st.write("**Permisos actuales:** " + "  |  ".join(etiquetas))

        if diag["metadatos"]:
            st.write("**Metadatos detectados:**")
            st.json(diag["metadatos"])
        elif not diag["necesita_clave"]:
            st.caption("Sin metadatos visibles en el archivo.")

    return diag


def render():
    st.header("🔐 Proteger, Desbloquear y Limpiar Metadatos")

    tab_prot, tab_desb, tab_meta = st.tabs(
        [
            "🔒 Proteger PDF (Individual o Lote)",
            "🔓 Desbloquear PDF",
            "🧼 Limpiar Metadatos (Privacidad)",
        ]
    )

    # =========================================================
    # TAB 1: PROTEGER (INDIVIDUAL O LOTES .ZIP)
    # =========================================================
    with tab_prot:
        archivos_prot = st.file_uploader(
            "Sube uno o varios PDFs para proteger con AES-256",
            type=["pdf"],
            accept_multiple_files=True,
            key="up_prot_seg",
        )

        if archivos_prot:
            if len(archivos_prot) == 1:
                _mostrar_inspector(archivos_prot[0].name, archivos_prot[0].getvalue())
            else:
                st.info(f"📦 Modo lote activo: **{len(archivos_prot)} archivos** se protegerán y empacarán en un `.zip`.")

            col1, col2 = st.columns(2)
            with col1:
                user_pass = st.text_input("Contraseña de Apertura (para leer):", type="password", key="u_pw_seg")
            with col2:
                owner_pass = st.text_input("Contraseña Maestra (para editar/permisos):", type="password", key="o_pw_seg")

            st.subheader("Permisos para Lectores")
            cp1, cp2, cp3, cp4 = st.columns(4)
            with cp1:
                perm_imprimir = st.checkbox("Permitir Imprimir", value=True, key="p_imp_seg")
            with cp2:
                perm_copiar = st.checkbox("Permitir Copiar", value=True, key="p_cop_seg")
            with cp3:
                perm_editar = st.checkbox("Permitir Modificar", value=False, key="p_edt_seg")
            with cp4:
                perm_anotar = st.checkbox("Permitir Comentarios", value=False, key="p_ano_seg")

            limpiar_al_proteger = st.checkbox("🧼 Limpiar metadatos ocultos al proteger", value=False, key="cln_prot_seg")

            default_out = (
                f"protegido_{archivos_prot[0].name}"
                if len(archivos_prot) == 1
                else "documentos_protegidos.zip"
            )
            nombre_sal_prot = st.text_input("Nombre del archivo de salida:", value=default_out, key="out_prot_seg")

            if st.button("🔒 Proteger y Generar", type="primary"):
                if not user_pass and not owner_pass:
                    st.error("Debes ingresar al menos una contraseña.")
                else:
                    perms = fitz.PDF_PERM_ACCESSIBILITY
                    if perm_imprimir:
                        perms |= fitz.PDF_PERM_PRINT
                    if perm_copiar:
                        perms |= fitz.PDF_PERM_COPY
                    if perm_editar:
                        perms |= fitz.PDF_PERM_MODIFY
                    if perm_anotar:
                        perms |= fitz.PDF_PERM_ANNOTATE

                    o_pw_final = owner_pass if owner_pass else user_pass

                    with st.spinner("Cifrando con AES-256..."):
                        if len(archivos_prot) == 1:
                            doc = fitz.open(stream=archivos_prot[0].getvalue(), filetype="pdf")
                            if doc.needs_pass:
                                doc.close()
                                st.error("El documento ya requiere contraseña de apertura. Desbloquéalo primero.")
                                return
                            if limpiar_al_proteger:
                                doc.set_metadata({})
                                doc.del_xml_metadata()
                            salida = BytesIO()
                            doc.save(
                                salida,
                                encryption=fitz.PDF_ENCRYPT_AES_256,
                                user_pw=user_pass,
                                owner_pw=o_pw_final,
                                permissions=perms,
                            )
                            doc.close()
                            st.success("¡Documento protegido exitosamente con AES-256!")
                            st.download_button(
                                label="⬇️ Descargar PDF Protegido",
                                data=salida.getvalue(),
                                file_name=asegurar_extension(nombre_sal_prot, ".pdf", "protegido.pdf"),
                                mime="application/pdf",
                            )
                        else:
                            zip_buf = BytesIO()
                            errores = []
                            with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                                for f in archivos_prot:
                                    doc = fitz.open(stream=f.getvalue(), filetype="pdf")
                                    if doc.needs_pass:
                                        errores.append(f.name)
                                        doc.close()
                                        continue
                                    if limpiar_al_proteger:
                                        doc.set_metadata({})
                                        doc.del_xml_metadata()
                                    out_b = BytesIO()
                                    doc.save(
                                        out_b,
                                        encryption=fitz.PDF_ENCRYPT_AES_256,
                                        user_pw=user_pass,
                                        owner_pw=o_pw_final,
                                        permissions=perms,
                                    )
                                    doc.close()
                                    zf.writestr(f"protegido_{f.name}", out_b.getvalue())

                            if errores:
                                st.warning(f"Se omitieron archivos ya bloqueados: {', '.join(errores)}")
                            st.success("¡Lote protegido con éxito!")
                            st.download_button(
                                label="⬇️ Descargar ZIP Protegido",
                                data=zip_buf.getvalue(),
                                file_name=asegurar_extension(nombre_sal_prot, ".zip", "protegidos.zip"),
                                mime="application/zip",
                            )

    # =========================================================
    # TAB 2: DESBLOQUEAR
    # =========================================================
    with tab_desb:
        archivo_desb = st.file_uploader("Sube el PDF protegido", type=["pdf"], key="up_desb_seg")
        if archivo_desb:
            pdf_bytes = archivo_desb.getvalue()
            _mostrar_inspector(archivo_desb.name, pdf_bytes)

            pass_actual = st.text_input("Contraseña actual del documento:", type="password", key="pwd_desb_seg")
            nombre_sal_desb = st.text_input(
                "Nombre del PDF desbloqueado:",
                value=f"desbloqueado_{archivo_desb.name}",
                key="out_desb_seg",
            )

            if st.button("🔓 Desbloquear y Descargar", type="primary"):
                with st.spinner("Verificando contraseña..."):
                    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                    if not doc.is_encrypted:
                        doc.close()
                        st.warning("Este PDF no tiene cifrado ni contraseña.")
                    elif doc.authenticate(pass_actual):
                        salida = BytesIO()
                        doc.save(salida, encryption=fitz.PDF_ENCRYPT_NONE)
                        doc.close()
                        st.success("¡Documento desbloqueado exitosamente!")
                        st.download_button(
                            label="⬇️ Descargar PDF Liberado",
                            data=salida.getvalue(),
                            file_name=asegurar_extension(nombre_sal_desb, ".pdf", "desbloqueado.pdf"),
                            mime="application/pdf",
                        )
                    else:
                        doc.close()
                        st.error("❌ Contraseña incorrecta. El documento continúa bloqueado.")

    # =========================================================
    # TAB 3: LIMPIAR METADATOS
    # =========================================================
    with tab_meta:
        st.caption("Elimina autor, software creador, fechas internas y datos XMP antes de compartir un documento.")
        archivo_meta = st.file_uploader("Sube el PDF a sanitizar", type=["pdf"], key="up_meta_seg")
        if archivo_meta:
            pdf_bytes = archivo_meta.getvalue()
            diag = _mostrar_inspector(archivo_meta.name, pdf_bytes)

            nombre_sal_meta = st.text_input(
                "Nombre del PDF limpio:",
                value=f"sin_metadatos_{nombre_sin_extension(archivo_meta.name)}.pdf",
                key="out_meta_seg",
            )

            if st.button("🧼 Eliminar Metadatos", type="primary"):
                if diag["necesita_clave"]:
                    st.error("El documento requiere contraseña. Desbloquéalo primero en la pestaña anterior.")
                else:
                    with st.spinner("Limpiando metadatos..."):
                        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                        doc.set_metadata({})
                        doc.del_xml_metadata()
                        salida = BytesIO()
                        doc.save(salida, garbage=3, deflate=True)
                        doc.close()

                    st.success("¡Metadatos eliminados correctamente!")
                    st.download_button(
                        label="⬇️ Descargar PDF Sin Metadatos",
                        data=salida.getvalue(),
                        file_name=asegurar_extension(nombre_sal_meta, ".pdf", "sin_metadatos.pdf"),
                        mime="application/pdf",
                    )
