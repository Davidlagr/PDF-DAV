import streamlit as st

from modulos import (
    comprimir,
    convertir,
    dividir,
    editar,
    firmar,
    marca_agua,
    seguridad,
    unir,
)

st.set_page_config(
    page_title="Gestor PDF Pro",
    page_icon="📄",
    layout="wide",
)

MODULOS = {
    "🗜️ Comprimir PDF": comprimir.render,
    "🔗 Unir y Reorganizar": unir.render,
    "✂️ Dividir o Quitar Hojas": dividir.render,
    "✍️ Firmar PDF / Word": firmar.render,
    "📝 Editar y Rellenar PDF": editar.render,
    "©️ Marca de Agua y Foliado": marca_agua.render,
    "🔐 Proteger / Desbloquear PDF": seguridad.render,
    "🔄 Convertir Archivos": convertir.render,
}

st.sidebar.title("📄 Gestor PDF Pro")
st.sidebar.caption("Suite documental modular")

opcion = st.sidebar.radio(
    "Selecciona una herramienta:",
    list(MODULOS.keys()),
)

st.sidebar.divider()
st.sidebar.caption("Zona horaria de sellado: Colombia (UTC-5)")

MODULOS[opcion]()
