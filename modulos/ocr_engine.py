import csv
import io
import os
import re
import shutil
import subprocess
import tempfile
from io import BytesIO

import fitz  # PyMuPDF
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt
from pdf2docx import Converter
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


def verificar_tesseract() -> tuple:
    """
    Verifica si Tesseract OCR está instalado en el sistema y qué idiomas tiene disponibles.
    Retorna (ruta_binario_o_None, lista_idiomas).
    """
    bin_path = shutil.which("tesseract")
    if not bin_path:
        return None, []
    try:
        proc = subprocess.run(
            [bin_path, "--list-langs"],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        salida = (proc.stdout or "") + "\n" + (proc.stderr or "")
        idiomas = []
        for linea in salida.splitlines():
            limpia = linea.strip()
            if not limpia or limpia.lower().startswith("list of available"):
                continue
            idiomas.append(limpia)
        return bin_path, idiomas
    except Exception:
        return bin_path, []


def resolver_idioma_tesseract(idioma_deseado: str, disponibles: list) -> str:
    """Ajusta la cadena de idioma (ej. 'spa+eng') a los packs realmente instalados."""
    if not disponibles:
        return idioma_deseado
    pedidos = [p.strip() for p in idioma_deseado.split("+") if p.strip()]
    validos = [p for p in pedidos if p in disponibles]
    if validos:
        return "+".join(validos)
    if "spa" in disponibles:
        return "spa"
    if "eng" in disponibles:
        return "eng"
    return disponibles[0]


def _calcular_cobertura_imagenes(page: fitz.Page) -> float:
    """Calcula qué porcentaje del área de la página está cubierto por imágenes raster."""
    page_area = float(page.rect.width * page.rect.height)
    if page_area <= 0:
        return 0.0
    img_area = 0.0
    vistos = set()
    for info in page.get_images(full=True):
        xref = info[0]
        if xref in vistos:
            continue
        vistos.add(xref)
        for rect in page.get_image_rects(xref):
            inter = rect & page.rect
            if not inter.is_empty:
                img_area += float(inter.width * inter.height)
    return min(1.0, img_area / page_area)


def diagnosticar_pdf_ocr(pdf_bytes: bytes, pag_ini: int = 1, pag_fin: int = None) -> dict:
    """
    Analiza página por página si el PDF tiene texto nativo, es un escaneo puro (sin texto)
    o es un escaneo con imagen de fondo completa que pdf2docx pasaría como imagen.
    """
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    total = len(doc)
    p_ini = max(1, int(pag_ini))
    p_fin = min(total, int(pag_fin) if pag_fin else total)

    escaneadas = []
    escaneadas_con_capa = []
    digitales = []
    detalle = {}

    for num_pag in range(p_ini, p_fin + 1):
        page = doc[num_pag - 1]
        texto = page.get_text("text").strip()
        n_chars = len(texto)
        cobertura = _calcular_cobertura_imagenes(page)

        if n_chars < 40:
            tipo = "escaneada"
            escaneadas.append(num_pag)
        elif cobertura >= 0.65:
            tipo = "escaneada_con_capa"
            escaneadas_con_capa.append(num_pag)
        else:
            tipo = "digital"
            digitales.append(num_pag)

        detalle[num_pag] = {
            "tipo": tipo,
            "caracteres": n_chars,
            "cobertura_imagen": round(cobertura * 100, 1),
        }

    doc.close()

    total_rango = p_fin - p_ini + 1
    if len(digitales) == total_rango:
        recomendacion = "pdf2docx"
        resumen = (
            f"PDF digital nativo ({len(digitales)}/{total_rango} pág. con texto vectorial). "
            "La conversión directa conservará formato y texto editable."
        )
    elif len(escaneadas) == total_rango:
        recomendacion = "ocr"
        resumen = (
            f"PDF escaneado sin texto editable ({len(escaneadas)}/{total_rango} pág. son imágenes). "
            "Se aplicará OCR automático para generar texto 100% editable."
        )
    elif escaneadas_con_capa and not escaneadas:
        recomendacion = "ocr"
        resumen = (
            f"Detectadas {len(escaneadas_con_capa)}/{total_rango} pág. con imagen de fondo completa "
            "(escaneo con capa de texto). El modo Automático/OCR extraerá texto editable sin pegar imágenes."
        )
    else:
        recomendacion = "auto"
        resumen = (
            f"PDF híbrido: {len(digitales)} digital(es), {len(escaneadas)} escaneada(s) "
            f"y {len(escaneadas_con_capa)} con imagen de fondo. El modo Automático combinará ambos métodos."
        )

    return {
        "total_paginas": total,
        "rango": (p_ini, p_fin),
        "digitales": digitales,
        "escaneadas": escaneadas,
        "escaneadas_con_capa": escaneadas_con_capa,
        "detalle": detalle,
        "recomendacion": recomendacion,
        "resumen": resumen,
    }


def _umbral_otsu_puro(gray_img: Image.Image) -> int:
    """Calcula el umbral óptimo de Otsu en Python puro (sin NumPy/OpenCV)."""
    hist = gray_img.histogram()
    total = sum(hist)
    if total == 0:
        return 128

    suma_total = sum(i * h for i, h in enumerate(hist))
    suma_bg = 0.0
    peso_bg = 0
    max_var = -1.0
    umbral = 128

    for t in range(256):
        peso_bg += hist[t]
        if peso_bg == 0:
            continue
        peso_fg = total - peso_bg
        if peso_fg == 0:
            break
        suma_bg += t * hist[t]
        media_bg = suma_bg / peso_bg
        media_fg = (suma_total - suma_bg) / peso_fg
        var_entre = peso_bg * peso_fg * (media_bg - media_fg) ** 2
        if var_entre > max_var:
            max_var = var_entre
            umbral = t

    return umbral


def preprocesar_imagen_ocr(pil_img: Image.Image, binarizar_otsu: bool = False) -> Image.Image:
    """
    Mejora nitidez y contraste de páginas escaneadas usando solo Pillow
    (compatible con cualquier CPU Linux sin depender de OpenCV/AVX).
    """
    gray = pil_img.convert("L")
    gray = ImageOps.autocontrast(gray, cutoff=1)
    gray = ImageEnhance.Contrast(gray).enhance(1.35)
    gray = gray.filter(ImageFilter.UnsharpMask(radius=1.2, percent=140, threshold=3))

    if binarizar_otsu:
        umbral = _umbral_otsu_puro(gray)
        gray = gray.point(lambda p: 255 if p > umbral else 0, mode="1").convert("L")

    gray = ImageOps.expand(gray, border=20, fill=255)
    return gray


def _unir_lineas_espanol(lineas: list) -> str:
    """Une renglones de un mismo párrafo corrigiendo cortes de palabra con guion al final."""
    resultado = ""
    for linea in lineas:
        trozo = linea.strip()
        if not trozo:
            continue
        if not resultado:
            resultado = trozo
        elif resultado.endswith("-") and not resultado.endswith("--") and re.match(r"^[a-záéíóúñü]", trozo):
            resultado = resultado[:-1] + trozo
        else:
            resultado += " " + trozo
    return resultado


def parsear_tsv_a_parrafos(tsv_text: str, page_width_px: int) -> tuple:
    """
    Agrupa la salida TSV de Tesseract por (block_num, par_num, line_num) para reconstruir
    párrafos continuos, detectar alineación centrada y posibles títulos/encabezados.
    Retorna (lista_parrafos_dict, num_palabras, confianza_promedio).
    """
    reader = csv.DictReader(io.StringIO(tsv_text), delimiter="\t")
    bloques = {}
    alturas = []
    confianzas = []
    total_palabras = 0

    for row in reader:
        if row.get("level") != "5":
            continue
        palabra = (row.get("text") or "").strip()
        if not palabra:
            continue
        try:
            conf = float(row.get("conf", -1))
            b_num = int(row.get("block_num", 0))
            p_num = int(row.get("par_num", 0))
            l_num = int(row.get("line_num", 0))
            left = int(row.get("left", 0))
            width = int(row.get("width", 0))
            height = int(row.get("height", 0))
        except ValueError:
            continue

        if conf < 20 and len(palabra) == 1 and not palabra.isalnum():
            continue

        if conf >= 0:
            confianzas.append(conf)
        if height > 0:
            alturas.append(height)
        total_palabras += 1

        clave_par = (b_num, p_num)
        if clave_par not in bloques:
            bloques[clave_par] = {"lineas": {}, "lefts": [], "rights": [], "heights": []}
        par = bloques[clave_par]
        par["lineas"].setdefault(l_num, []).append(palabra)
        par["lefts"].append(left)
        par["rights"].append(left + width)
        if height > 0:
            par["heights"].append(height)

    alturas_ord = sorted(alturas)
    mediana_h = alturas_ord[len(alturas_ord) // 2] if alturas_ord else 24

    parrafos = []
    for clave in sorted(bloques.keys()):
        par = bloques[clave]
        lineas_texto = [
            " ".join(par["lineas"][ln]) for ln in sorted(par["lineas"].keys())
        ]
        texto_final = _unir_lineas_espanol(lineas_texto)
        if not texto_final:
            continue

        min_l = min(par["lefts"]) if par["lefts"] else 0
        max_r = max(par["rights"]) if par["rights"] else page_width_px
        prom_h = (sum(par["heights"]) / len(par["heights"])) if par["heights"] else mediana_h

        centro_bloque = (min_l + max_r) / 2.0
        es_centrado = (
            page_width_px > 0
            and (max_r - min_l) < (page_width_px * 0.72)
            and abs(centro_bloque - page_width_px / 2.0) < (page_width_px * 0.08)
        )
        es_titulo = (
            len(texto_final) <= 110
            and len(lineas_texto) <= 2
            and (
                (texto_final.isupper() and any(c.isalpha() for c in texto_final))
                or (prom_h >= mediana_h * 1.28)
            )
        )

        parrafos.append(
            {
                "texto": texto_final,
                "centrado": es_centrado,
                "titulo": es_titulo,
            }
        )

    conf_prom = (sum(confianzas) / len(confianzas)) if confianzas else 0.0
    return parrafos, total_palabras, round(conf_prom, 1)


def _ocr_pagina_tsv(
    page: fitz.Page,
    tesseract_bin: str,
    idioma: str,
    dpi: int,
    psm: int,
    binarizar_otsu: bool,
) -> tuple:
    """Renderiza la página a DPI alto, preprocesa con Pillow y ejecuta Tesseract TSV."""
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    proc_img = preprocesar_imagen_ocr(pil_img, binarizar_otsu=binarizar_otsu)

    with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmp_img:
        proc_img.save(tmp_img.name, format="PNG")
        ruta_img = tmp_img.name

    try:
        cmd = [
            tesseract_bin,
            ruta_img,
            "stdout",
            "-l",
            idioma,
            "--oem",
            "3",
            "--psm",
            str(psm),
            "tsv",
        ]
        proc = subprocess.run(
            cmd,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return parsear_tsv_a_parrafos(proc.stdout, proc_img.width)
    finally:
        if os.path.exists(ruta_img):
            os.remove(ruta_img)


def _extraer_parrafos_nativos_pagina(page: fitz.Page) -> list:
    """Extrae bloques de texto nativo ordenados verticalmente sin insertar imágenes de fondo."""
    parrafos = []
    bloques = page.get_text("blocks")
    bloques.sort(key=lambda b: (round(b[1], 1), round(b[0], 1)))
    ancho_pag = float(page.rect.width)

    for b in bloques:
        if len(b) >= 7 and b[6] != 0:
            continue
        crudo = (b[4] or "").strip()
        if not crudo:
            continue
        lineas = [ln.strip() for ln in crudo.splitlines() if ln.strip()]
        texto = _unir_lineas_espanol(lineas)
        if not texto:
            continue

        centro = (b[0] + b[2]) / 2.0
        es_centrado = (
            ancho_pag > 0
            and (b[2] - b[0]) < (ancho_pag * 0.72)
            and abs(centro - ancho_pag / 2.0) < (ancho_pag * 0.08)
        )
        es_titulo = len(texto) <= 110 and len(lineas) <= 2 and texto.isupper() and any(c.isalpha() for c in texto)
        parrafos.append({"texto": texto, "centrado": es_centrado, "titulo": es_titulo})

    return parrafos


def _agregar_parrafos_a_docx(doc_word: Document, parrafos: list):
    """Escribe párrafos limpios y 100% editables en python-docx."""
    for p_info in parrafos:
        p = doc_word.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(6)
        p.paragraph_format.line_spacing = 1.15
        if p_info.get("centrado"):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

        run = p.add_run(p_info["texto"])
        run.font.name = "Calibri"
        if p_info.get("titulo"):
            run.bold = True
            run.font.size = Pt(12)
        else:
            run.font.size = Pt(11)


def pdf_a_word_inteligente(
    pdf_bytes: bytes,
    pag_ini: int = 1,
    pag_fin: int = None,
    modo: str = "auto",
    idioma: str = "spa+eng",
    dpi: int = 300,
    psm: int = 3,
    binarizar_otsu: bool = False,
    saltos_pagina: bool = True,
) -> dict:
    """
    Convierte PDF a Word (.docx) verdaderamente editable.
    Modos:
      - 'auto': usa pdf2docx si todo el rango es digital nativo; si detecta escaneos o
                imágenes de fondo completas, combina extracción nativa + OCR Tesseract.
      - 'ocr': fuerza OCR en todas las páginas del rango (texto 100% editable sin imágenes).
      - 'pdf2docx': conversión clásica directa (conserva diseño/tablas en PDFs digitales).
    """
    diag = diagnosticar_pdf_ocr(pdf_bytes, pag_ini, pag_fin)
    p_ini, p_fin = diag["rango"]

    usar_pdf2docx = (modo == "pdf2docx") or (
        modo == "auto" and not diag["escaneadas"] and not diag["escaneadas_con_capa"]
    )

    if usar_pdf2docx:
        ruta_pdf = None
        ruta_docx = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp_pdf:
                tmp_pdf.write(pdf_bytes)
                ruta_pdf = tmp_pdf.name
            ruta_docx = ruta_pdf.replace(".pdf", ".docx")
            cv = Converter(ruta_pdf)
            cv.convert(ruta_docx, start=p_ini - 1, end=p_fin)
            cv.close()
            with open(ruta_docx, "rb") as f:
                docx_bytes = f.read()
            return {
                "bytes": docx_bytes,
                "motor_usado": "pdf2docx (PDF digital nativo)",
                "paginas_ocr": 0,
                "paginas_nativas": p_fin - p_ini + 1,
                "palabras_ocr": 0,
                "confianza_media": None,
            }
        finally:
            if ruta_pdf and os.path.exists(ruta_pdf):
                os.remove(ruta_pdf)
            if ruta_docx and os.path.exists(ruta_docx):
                os.remove(ruta_docx)

    necesita_ocr = (modo == "ocr") or bool(diag["escaneadas"]) or bool(diag["escaneadas_con_capa"])
    tesseract_bin, disponibles = verificar_tesseract()
    if necesita_ocr and not tesseract_bin:
        raise RuntimeError(
            "Tesseract OCR no está instalado en este entorno.\n"
            "• En Linux: sudo apt install -y tesseract-ocr tesseract-ocr-spa\n"
            "• En Streamlit Cloud: agrega 'tesseract-ocr' y 'tesseract-ocr-spa' en packages.txt"
        )

    idioma_final = resolver_idioma_tesseract(idioma, disponibles) if tesseract_bin else idioma

    doc_pdf = fitz.open(stream=pdf_bytes, filetype="pdf")
    doc_word = Document()
    for sec in doc_word.sections:
        sec.top_margin = Cm(2.0)
        sec.bottom_margin = Cm(2.0)
        sec.left_margin = Cm(2.2)
        sec.right_margin = Cm(2.2)

    paginas_ocr = 0
    paginas_nativas = 0
    total_palabras_ocr = 0
    confianzas_pag = []

    for idx_loop, num_pag in enumerate(range(p_ini, p_fin + 1)):
        page = doc_pdf[num_pag - 1]
        tipo_pag = diag["detalle"][num_pag]["tipo"]

        if modo == "ocr" or tipo_pag in ("escaneada", "escaneada_con_capa"):
            parrafos, n_pal, conf = _ocr_pagina_tsv(
                page,
                tesseract_bin=tesseract_bin,
                idioma=idioma_final,
                dpi=dpi,
                psm=psm,
                binarizar_otsu=binarizar_otsu,
            )
            paginas_ocr += 1
            total_palabras_ocr += n_pal
            if n_pal > 0:
                confianzas_pag.append(conf)
        else:
            parrafos = _extraer_parrafos_nativos_pagina(page)
            paginas_nativas += 1

        if parrafos:
            _agregar_parrafos_a_docx(doc_word, parrafos)
        else:
            doc_word.add_paragraph(f"[Página {num_pag} sin texto reconocible]")

        if saltos_pagina and idx_loop < (p_fin - p_ini):
            doc_word.add_page_break()

    doc_pdf.close()

    salida = BytesIO()
    doc_word.save(salida)

    conf_media = round(sum(confianzas_pag) / len(confianzas_pag), 1) if confianzas_pag else None
    motor_desc = (
        f"OCR Tesseract ({idioma_final}, {dpi} DPI)"
        if paginas_nativas == 0
        else f"Híbrido: {paginas_nativas} pág. nativas + {paginas_ocr} pág. OCR ({idioma_final}, {dpi} DPI)"
    )

    return {
        "bytes": salida.getvalue(),
        "motor_usado": motor_desc,
        "paginas_ocr": paginas_ocr,
        "paginas_nativas": paginas_nativas,
        "palabras_ocr": total_palabras_ocr,
        "confianza_media": conf_media,
    }


def pdf_a_pdf_buscable_ocr(
    pdf_bytes: bytes,
    pag_ini: int = 1,
    pag_fin: int = None,
    idioma: str = "spa+eng",
    dpi: int = 300,
    psm: int = 3,
    binarizar_otsu: bool = False,
) -> dict:
    """
    Convierte un PDF escaneado en un PDF buscable/seleccionable manteniendo la apariencia visual
    e incrustando una capa de texto OCR invisible encima mediante Tesseract.
    """
    tesseract_bin, disponibles = verificar_tesseract()
    if not tesseract_bin:
        raise RuntimeError(
            "Tesseract OCR no está instalado en este entorno.\n"
            "• En Linux: sudo apt install -y tesseract-ocr tesseract-ocr-spa\n"
            "• En Streamlit Cloud: agrega 'tesseract-ocr' y 'tesseract-ocr-spa' en packages.txt"
        )

    idioma_final = resolver_idioma_tesseract(idioma, disponibles)
    doc_src = fitz.open(stream=pdf_bytes, filetype="pdf")
    total = len(doc_src)
    p_ini = max(1, int(pag_ini))
    p_fin = min(total, int(pag_fin) if pag_fin else total)

    doc_out = fitz.open()
    zoom = dpi / 72.0

    with tempfile.TemporaryDirectory() as tmpdir:
        for num_pag in range(p_ini, p_fin + 1):
            page = doc_src[num_pag - 1]
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            if binarizar_otsu:
                pil_img = preprocesar_imagen_ocr(pil_img, binarizar_otsu=True)

            ruta_img = os.path.join(tmpdir, f"pag_{num_pag}.png")
            base_out = os.path.join(tmpdir, f"pag_{num_pag}_ocr")
            pil_img.save(ruta_img, format="PNG")

            subprocess.run(
                [
                    tesseract_bin,
                    ruta_img,
                    base_out,
                    "-l",
                    idioma_final,
                    "--oem",
                    "3",
                    "--psm",
                    str(psm),
                    "pdf",
                ],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            doc_pag = fitz.open(f"{base_out}.pdf")
            doc_out.insert_pdf(doc_pag)
            doc_pag.close()

    doc_src.close()
    salida = BytesIO()
    doc_out.save(salida, garbage=3, deflate=True)
    doc_out.close()

    return {
        "bytes": salida.getvalue(),
        "paginas_procesadas": p_fin - p_ini + 1,
        "idioma": idioma_final,
    }
