import asyncio
import datetime
import json
import logging
import os
import random
import re
import sys
import edge_tts
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

# Compatibilidad MoviePy 1.0.3 con Pillow moderno
if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.Resampling.LANCZOS

from moviepy.editor import (
    AudioFileClip,
    CompositeVideoClip,
    ImageClip,
    VideoFileClip,
    concatenate_videoclips,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("agencia_360")

ENLACE_HOTMART = "https://pay.hotmart.com/S107833203M?checkoutMode=10"
ARCHIVO_HISTORIAL = "historial_usados.json"

BANCO_TEMAS = [
    "Por qué comprar en Incoterm CIF desde China puede duplicarte el coste en el puerto de destino",
    "Cómo evitar los recargos de Demurrage y Detention cuando tu contenedor llega a puerto",
    "Los 4 errores en la factura comercial y Packing List que paralizan tu mercancía en aduanas",
    "FOB vs CIF: la trampa de los fletes baratos desde Asia que muchos importadores desconocen",
    "Qué es el despacho aduanero y cómo calcular aranceles e IVA de importación antes de pagar",
    "Certificados CE y homologación europea: cómo evitar que aduanas destruya o devuelva tu carga",
    "Cómo verificar si un proveedor de Alibaba es fabricante real o un intermediario con sobreprecio",
    "Carta de crédito vs transferencia bancaria: cómo blindar tus pagos internacionales",
    "Contenedor completo FCL vs grupaje marítimo LCL: cuándo te sale más rentable cada uno",
    "El código TARIC y la partida arancelaria: cómo clasificar bien tu producto para no pagar de más",
    "Seguro de transporte internacional ICC A vs ICC C: qué cubre realmente si se moja tu carga",
    "Inspección pre-embarque en fábrica: el paso barato que evita recibir mercancía defectuosa",
    "Qué pasa si tu proveedor chino declara un valor más bajo en factura para ahorrar impuestos",
    "Transporte aéreo vs marítimo vs tren China-Europa: tiempos reales y costes ocultos",
    "Cómo negociar plazos de producción y penalizaciones por retraso con proveedores asiáticos",
    "El Bill of Lading (B/L): diferencias entre Telex Release, Original y Sea Waybill",
    "Costes portuarios en destino: THC, T3, vaciado y entrega que nadie incluye en el presupuesto",
    "Cómo importar muestras desde China sin que se queden bloqueadas en aduanas por courier",
    "El papel del representante aduanero y qué documentación debes enviarle antes de que zarpe el barco",
    "Incoterms EXW vs FCA: por qué comprar Ex Works en China te deja sin control en origen",
    "Control sanitario, SOIVRE y farmacia en aduanas: productos que requieren inspección previa",
    "Cómo calcular el margen real de un producto importado incluyendo logística, aduanas y mermas",
    "Qué hacer si la naviera cambia de puerto o retrasa el transbordo de tu mercancía",
    "Errores críticos en el etiquetado de origen Made in China exigido por la aduana europea",
]


def cargar_fuente(tamano: int, negrita: bool = True):
    rutas = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
        if negrita
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
    )
    for ruta in rutas:
        if os.path.exists(ruta):
            return ImageFont.truetype(ruta, tamano)
    return ImageFont.load_default()


def cargar_historial() -> dict:
    if os.path.exists(ARCHIVO_HISTORIAL):
        try:
            with open(ARCHIVO_HISTORIAL, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {
                    "pexels_video_ids": list(data.get("pexels_video_ids", [])),
                    "pexels_photo_ids": list(data.get("pexels_photo_ids", [])),
                    "temas_usados": list(data.get("temas_usados", [])),
                }
        except Exception:
            pass
    return {"pexels_video_ids": [], "pexels_photo_ids": [], "temas_usados": []}


def guardar_historial(historial: dict) -> None:
    historial["pexels_video_ids"] = historial["pexels_video_ids"][-600:]
    historial["pexels_photo_ids"] = historial["pexels_photo_ids"][-600:]
    historial["temas_usados"] = historial["temas_usados"][-150:]
    with open(ARCHIVO_HISTORIAL, "w", encoding="utf-8") as f:
        json.dump(historial, f, ensure_ascii=False, indent=2)


def seleccionar_tema_nuevo(historial: dict) -> str:
    usados = set(historial.get("temas_usados", []))
    disponibles = [t for t in BANCO_TEMAS if t not in usados]
    if not disponibles:
        historial["temas_usados"] = []
        disponibles = BANCO_TEMAS[:]
    tema = random.choice(disponibles)
    historial["temas_usados"].append(tema)
    return tema


def obtener_modelo_groq(api_key: str) -> str:
    log.info("📡 Escaneando modelos disponibles en Groq...")
    headers = {"Authorization": f"Bearer {api_key}"}
    preferidos = [
        "llama-3.3-70b-versatile",
        "openai/gpt-oss-20b",
        "llama-3.1-70b-versatile",
        "llama-3.1-8b-instant",
    ]
    try:
        resp = requests.get("https://api.groq.com/openai/v1/models", headers=headers, timeout=20)
        if resp.status_code == 200:
            modelos = [m["id"] for m in resp.json().get("data", []) if "whisper" not in m["id"].lower()]
            for pref in preferidos:
                if pref in modelos:
                    return pref
            if modelos:
                return modelos[0]
    except Exception as e:
        log.warning(f"⚠️ No se pudo listar modelos Groq ({e}), usando modelo por defecto.")
    return "llama-3.3-70b-versatile"


def generar_contenido_ia(api_key: str, tema: str) -> dict:
    modelo = obtener_modelo_groq(api_key)
    log.info(f"🧠 Generando guion y copies nativos con {modelo}...")

    prompt = f"""
Eres el director de estrategia y contenidos de CIFDEF, marca referente en comercio exterior, aduanas e importaciones desde Asia a España/Europa.
Tema obligatorio de hoy: "{tema}"
Enlace del producto (Guía Práctica de Importación y Aduanas CIFDEF - 17€): {ENLACE_HOTMART}

Devuelve ÚNICAMENTE un JSON válido (sin markdown ni texto extra) con esta estructura exacta:
{{
  "titulo": "Título directo y potente (máx 65 caracteres)",
  "descripcion": "Resumen práctico de 2 líneas",
  "enlace_hotmart": "{ENLACE_HOTMART}",
  "escenas": [
    {{
      "narration": "Frase hablada de impacto inicial (12-16 palabras)",
      "subtitle": "TEXTO CORTO EN PANTALLA (MAX 6 PALABRAS)",
      "pexels_query": "search query in english for vertical logistics video 1"
    }},
    {{
      "narration": "Frase explicando el problema o coste oculto (14-18 palabras)",
      "subtitle": "EL COSTE OCULTO EN ADUANAS",
      "pexels_query": "different search query in english for port customs 2"
    }},
    {{
      "narration": "Frase con el dato o error técnico clave (14-18 palabras)",
      "subtitle": "ERROR CRÍTICO EN DOCUMENTACIÓN",
      "pexels_query": "different search query in english for warehouse inspection 3"
    }},
    {{
      "narration": "Frase con la solución práctica que protege tu margen (14-18 palabras)",
      "subtitle": "CÓMO BLINDAR TU OPERACIÓN",
      "pexels_query": "different search query in english for container crane freight 4"
    }},
    {{
      "narration": "Llamada a la acción directa invitando a comentar ADUANA o ver la guía completa (12-16 palabras)",
      "subtitle": "COMENTA ADUANA PARA LA GUÍA",
      "pexels_query": "different search query in english for cargo plane or train logistics 5"
    }}
  ],
  "pexels_photo_queries": [
    "container ship ocean aerial",
    "customs warehouse boxes logistics",
    "freight port cranes sunset",
    "international trade business desk"
  ],
  "youtube_seo": {{
    "title": "Título SEO atractivo con #Shorts (máx 85 caracteres)",
    "description": "Descripción SEO de 3 párrafos cortos con palabras clave de importación, aduanas y comercio exterior + enlace {ENLACE_HOTMART}"
  }},
  "tiktok_caption": "Gancho corto con 2 hashtags (ESTRICTAMENTE MENOS DE 82 CARACTERES)",
  "ig_reel_caption": "Copy directo y magnético para Reel de Instagram con 3 bullets rápidos y CTA: Comenta ADUANA y te paso la guía completa por privado. + 5 hashtags",
  "ig_post": {{
    "titular": "TITULAR CORTO EN MAYÚSCULAS (MAX 7 PALABRAS)",
    "subtitulo": "Frase explicativa breve (máx 12 palabras)",
    "puntos": [
      "1. Primer punto accionable claro (máx 11 palabras)",
      "2. Segundo punto accionable claro (máx 11 palabras)",
      "3. Tercer punto accionable claro (máx 11 palabras)"
    ],
    "caption": "Copy educativo largo para guardar en Instagram Feed con ejemplo práctico y CTA a comentar ADUANA + hashtags"
  }},
  "linkedin_carrusel": {{
    "portada_titulo": "TÍTULO B2B DE ALTO IMPACTO (MAX 8 PALABRAS)",
    "portada_subtitulo": "Subtítulo profesional para importadores y empresas",
    "slides": [
      {{
        "titulo": "01. EL PROBLEMA REAL",
        "texto": "Explicación clara y directa de 25-35 palabras sobre el fallo habitual en la operativa."
      }},
      {{
        "titulo": "02. IMPACTO EN TU MARGEN",
        "texto": "Explicación clara y directa de 25-35 palabras sobre sobrecostes, retrasos o retenciones."
      }},
      {{
        "titulo": "03. PROTOCOLO DE CONTROL",
        "texto": "Explicación clara y directa de 25-35 palabras sobre cómo resolverlo antes del embarque."
      }}
    ]
  }},
  "linkedin_story": "Post narrativo B2B en primera persona para LinkedIn (4 párrafos cortos, tono profesional de consultor de comercio exterior, caso real de operativa portuaria/aduanera, cierre con reflexión y enlace {ENLACE_HOTMART})",
  "pinterest_pins": [
    {{
      "title": "Título SEO Pinterest Pin 1 (máx 85 caracteres)",
      "description": "Descripción rica en palabras clave sobre importación, aduanas y logística internacional para posicionar en búsquedas.",
      "overlay_titulo": "EVITA SOBRESCOSTES EN ADUANAS",
      "overlay_sub": "Guía práctica de importación paso a paso"
    }},
    {{
      "title": "Título SEO Pinterest Pin 2 (máx 85 caracteres)",
      "description": "Descripción práctica sobre Incoterms, contenedores y control de costes en compras internacionales.",
      "overlay_titulo": "IMPORTA SIN BLOQUEOS NI MULTAS",
      "overlay_sub": "Checklist profesional de comercio exterior"
    }},
    {{
      "title": "Título SEO Pinterest Pin 3 (máx 85 caracteres)",
      "description": "Consejos clave para negociar con proveedores y calcular impuestos de aduana sin sorpresas.",
      "overlay_titulo": "DOMINA TUS IMPORTACIONES",
      "overlay_sub": "Manual operativo CIFDEF"
    }}
  ]
}}
"""
    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": modelo,
            "messages": [
                {"role": "system", "content": "Responde exclusivamente con JSON válido sin bloques de código markdown."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.75,
            "max_tokens": 3200,
        },
        timeout=60,
    )
    resp.raise_for_status()
    raw = resp.json()["choices"][0]["message"]["content"].strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    return json.loads(raw)


def descargar_video_pexels_unico(api_key: str, query: str, historial: dict, usados_sesion: set, idx: int) -> str:
    headers = {"Authorization": api_key}
    consultas = [query, "cargo ship container port", "logistics warehouse freight", "cargo plane airport"]
    usados_global = set(historial.get("pexels_video_ids", []))

    for q in consultas:
        pagina = random.randint(1, 4)
        for p in (pagina, 1):
            try:
                r = requests.get(
                    "https://api.pexels.com/videos/search",
                    headers=headers,
                    params={"query": q, "orientation": "portrait", "per_page": 15, "page": p},
                    timeout=20,
                )
                if r.status_code != 200:
                    continue
                videos = r.json().get("videos", [])
                random.shuffle(videos)
                for vid in videos:
                    vid_id = vid.get("id")
                    if not vid_id or vid_id in usados_sesion or vid_id in usados_global:
                        continue
                    archivos = [
                        f for f in vid.get("video_files", [])
                        if f.get("file_type") == "video/mp4" and (f.get("height") or 0) >= 720
                    ]
                    if not archivos:
                        archivos = [f for f in vid.get("video_files", []) if f.get("file_type") == "video/mp4"]
                    if not archivos:
                        continue
                    archivos.sort(key=lambda x: abs((x.get("height") or 1280) - 1280))
                    url_mp4 = archivos[0]["link"]
                    ruta_local = f"clip_tmp_{idx}.mp4"
                    with requests.get(url_mp4, stream=True, timeout=45) as dl:
                        dl.raise_for_status()
                        with open(ruta_local, "wb") as out:
                            for chunk in dl.iter_content(chunk_size=1024 * 256):
                                out.write(chunk)
                    usados_sesion.add(vid_id)
                    historial["pexels_video_ids"].append(vid_id)
                    return ruta_local
            except Exception:
                continue

    # Si se agotaran todos los nuevos, reutiliza uno cualquiera distinto en la sesión
    r = requests.get(
        "https://api.pexels.com/videos/search",
        headers=headers,
        params={"query": query, "orientation": "portrait", "per_page": 15, "page": random.randint(1, 5)},
        timeout=20,
    )
    videos = r.json().get("videos", [])
    random.shuffle(videos)
    for vid in videos:
        if vid.get("id") not in usados_sesion:
            archivos = [f for f in vid.get("video_files", []) if f.get("file_type") == "video/mp4"]
            if archivos:
                ruta_local = f"clip_tmp_{idx}.mp4"
                with requests.get(archivos[0]["link"], stream=True, timeout=45) as dl:
                    with open(ruta_local, "wb") as out:
                        for chunk in dl.iter_content(chunk_size=1024 * 256):
                            out.write(chunk)
                usados_sesion.add(vid.get("id"))
                return ruta_local
    raise RuntimeError("No se pudo descargar vídeo de Pexels.")


def descargar_fotos_pexels_unicas(api_key: str, queries: list[str], historial: dict, cantidad: int = 4) -> list[str]:
    headers = {"Authorization": api_key}
    usados_global = set(historial.get("pexels_photo_ids", []))
    usados_sesion = set()
    rutas = []
    pool_queries = queries + ["container ship", "freight logistics", "customs cargo", "port terminal"]

    for i in range(cantidad):
        q = pool_queries[i % len(pool_queries)]
        descargada = False
        for p in (random.randint(1, 4), 1):
            try:
                r = requests.get(
                    "https://api.pexels.com/v1/search",
                    headers=headers,
                    params={"query": q, "orientation": "portrait", "per_page": 15, "page": p},
                    timeout=20,
                )
                if r.status_code != 200:
                    continue
                fotos = r.json().get("photos", [])
                random.shuffle(fotos)
                for foto in fotos:
                    fid = foto.get("id")
                    if not fid or fid in usados_sesion or fid in usados_global:
                        continue
                    url_img = foto.get("src", {}).get("large2x") or foto.get("src", {}).get("large")
                    if not url_img:
                        continue
                    ruta = f"foto_pexels_{i+1}.jpg"
                    img_data = requests.get(url_img, timeout=30).content
                    with open(ruta, "wb") as f:
                        f.write(img_data)
                    usados_sesion.add(fid)
                    historial["pexels_photo_ids"].append(fid)
                    rutas.append(ruta)
                    descargada = True
                    break
            except Exception:
                continue
            if descargada:
                break

        if not descargada:
            ruta = f"foto_pexels_{i+1}.jpg"
            img = Image.new("RGB", (1080, 1500), (16, 28, 48))
            img.save(ruta, quality=92)
            rutas.append(ruta)

    return rutas


def ajustar_imagen_fondo(ruta_img: str, ancho: int, alto: int) -> Image.Image:
    img = Image.open(ruta_img).convert("RGB")
    ratio_obj = ancho / alto
    ratio_act = img.width / img.height
    if ratio_act > ratio_obj:
        nuevo_w = int(img.height * ratio_obj)
        left = (img.width - nuevo_w) // 2
        img = img.crop((left, 0, left + nuevo_w, img.height))
    else:
        nuevo_h = int(img.width / ratio_obj)
        top = (img.height - nuevo_h) // 2
        img = img.crop((0, top, img.width, top + nuevo_h))
    return img.resize((ancho, alto), Image.Resampling.LANCZOS)


def envolver_texto(draw: ImageDraw.ImageDraw, texto: str, fuente, max_ancho: int) -> list[str]:
    palabras = texto.split()
    lineas = []
    actual = ""
    for palabra in palabras:
        prueba = f"{actual} {palabra}".strip()
        bbox = draw.textbbox((0, 0), prueba, font=fuente)
        if (bbox[2] - bbox[0]) <= max_ancho:
            actual = prueba
        else:
            if actual:
                lineas.append(actual)
            actual = palabra
    if actual:
        lineas.append(actual)
    return lineas


def fabricar_pines(datos: dict, fotos: list[str]) -> None:
    os.makedirs("pines", exist_ok=True)
    pines_meta = datos.get("pinterest_pins", [])
    for idx in range(3):
        info = pines_meta[idx] if idx < len(pines_meta) else {}
        tit = (info.get("overlay_titulo") or "EVITA SOBRECOSTES EN ADUANAS").upper()
        sub = info.get("overlay_sub") or "Guía práctica de importación CIFDEF"

        base = ajustar_imagen_fondo(fotos[idx % len(fotos)], 1000, 1500)
        overlay = Image.new("RGBA", (1000, 1500), (8, 16, 30, 145))
        comp = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(comp)

        # Banda superior de marca
        draw.rounded_rectangle([(60, 60), (340, 130)], radius=16, fill=(212, 168, 56))
        draw.text((95, 76), "CIFDEF PRO", fill=(12, 20, 35), font=cargar_fuente(34, True))

        # Caja central de título
        f_tit = cargar_fuente(66, True)
        lineas = envolver_texto(draw, tit, f_tit, 860)
        y = 520
        for linea in lineas:
            draw.text((70, y), linea, fill=(255, 255, 255), font=f_tit)
            y += 84

        draw.rectangle([(70, y + 18), (290, y + 28)], fill=(212, 168, 56))
        f_sub = cargar_fuente(38, False)
        for linea in envolver_texto(draw, sub, f_sub, 860):
            y += 52
            draw.text((70, y), linea, fill=(225, 232, 240), font=f_sub)

        # Botón inferior
        draw.rounded_rectangle([(70, 1280), (930, 1390)], radius=24, fill=(212, 168, 56))
        draw.text((225, 1312), "DESCARGAR GUÍA COMPLETA →", fill=(12, 20, 35), font=cargar_fuente(36, True))

        ruta_pin = f"pines/pin_{idx+1}.jpg"
        comp.save(ruta_pin, quality=92)
        log.info(f"📌 Pin {idx+1} generado con foto real única.")


def fabricar_post_ig(datos: dict, foto: str) -> None:
    ig = datos.get("ig_post", {})
    titular = (ig.get("titular") or "3 ERRORES QUE BLOQUEAN TU IMPORTACIÓN").upper()
    subtitulo = ig.get("subtitulo") or "Revisa esto antes de pagar a tu proveedor:"
    puntos = ig.get("puntos") or [
        "1. Comprar en CIF sin conocer los gastos en destino.",
        "2. No revisar la partida arancelaria antes del embarque.",
        "3. Enviar mercancía sin certificado CE ni factura correcta.",
    ]

    base = ajustar_imagen_fondo(foto, 1080, 1350)
    overlay = Image.new("RGBA", (1080, 1350), (10, 18, 34, 185))
    comp = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(comp)

    draw.rounded_rectangle([(65, 60), (330, 125)], radius=14, fill=(212, 168, 56))
    draw.text((95, 75), "CIFDEF | GUÍA", fill=(10, 18, 34), font=cargar_fuente(30, True))

    f_tit = cargar_fuente(58, True)
    y = 190
    for linea in envolver_texto(draw, titular, f_tit, 950):
        draw.text((65, y), linea, fill=(255, 255, 255), font=f_tit)
        y += 74

    f_sub = cargar_fuente(34, False)
    y += 15
    for linea in envolver_texto(draw, subtitulo, f_sub, 950):
        draw.text((65, y), linea, fill=(212, 168, 56), font=f_sub)
        y += 46

    y += 35
    f_punto = cargar_fuente(34, True)
    for punto in puntos[:3]:
        draw.rounded_rectangle([(65, y), (1015, y + 155)], radius=20, fill=(22, 35, 60))
        py = y + 28
        for l_p in envolver_texto(draw, punto, f_punto, 880):
            draw.text((95, py), l_p, fill=(248, 250, 252), font=f_punto)
            py += 44
        y += 180

    draw.rounded_rectangle([(65, 1170), (1015, 1265)], radius=20, fill=(212, 168, 56))
    draw.text((145, 1198), 'COMENTA "ADUANA" Y TE ENVÍO LA GUÍA 📩', fill=(10, 18, 34), font=cargar_fuente(33, True))

    comp.save("ig_post_estatico.jpg", quality=93)
    log.info("📷 Post estático IG generado (1080x1350).")


def fabricar_pdf_linkedin(datos: dict, fotos: list[str]) -> None:
    car = datos.get("linkedin_carrusel", {})
    p_tit = (car.get("portada_titulo") or datos.get("titulo", "CLAVES DE IMPORTACIÓN")).upper()
    p_sub = car.get("portada_subtitulo") or "Protocolo operativo CIFDEF para evitar sobrecostes"
    slides_data = car.get("slides") or []

    paginas = []

    # Portada
    base0 = ajustar_imagen_fondo(fotos[0], 1080, 1350)
    ov0 = Image.new("RGBA", (1080, 1350), (12, 22, 40, 195))
    s0 = Image.alpha_composite(base0.convert("RGBA"), ov0).convert("RGB")
    d0 = ImageDraw.Draw(s0)
    d0.rounded_rectangle([(70, 75), (360, 140)], radius=14, fill=(212, 168, 56))
    d0.text((100, 90), "CIFDEF B2B", fill=(12, 22, 40), font=cargar_fuente(32, True))
    y = 380
    f_pt = cargar_fuente(64, True)
    for l in envolver_texto(d0, p_tit, f_pt, 940):
        d0.text((70, y), l, fill=(255, 255, 255), font=f_pt)
        y += 82
    d0.rectangle([(70, y + 20), (310, y + 32)], fill=(212, 168, 56))
    y += 65
    f_ps = cargar_fuente(36, False)
    for l in envolver_texto(d0, p_sub, f_ps, 940):
        d0.text((70, y), l, fill=(220, 228, 238), font=f_ps)
        y += 48
    d0.text((70, 1210), "Desliza para ver el protocolo completo →", fill=(212, 168, 56), font=cargar_fuente(34, True))
    paginas.append(s0)

    # Slides de contenido
    for i, sl in enumerate(slides_data[:3]):
        s = Image.new("RGB", (1080, 1350), (15, 25, 45))
        d = ImageDraw.Draw(s)
        d.rectangle([(0, 0), (1080, 18)], fill=(212, 168, 56))
        d.text((75, 85), f"CIFDEF | PASO {i+1} DE {len(slides_data[:3])}", fill=(212, 168, 56), font=cargar_fuente(28, True))
        y = 220
        f_st = cargar_fuente(54, True)
        for l in envolver_texto(d, (sl.get("titulo") or "").upper(), f_st, 930):
            d.text((75, y), l, fill=(255, 255, 255), font=f_st)
            y += 70
        d.rectangle([(75, y + 20), (260, y + 30)], fill=(212, 168, 56))
        y += 85
        f_tx = cargar_fuente(40, False)
        for l in envolver_texto(d, sl.get("texto") or "", f_tx, 930):
            d.text((75, y), l, fill=(230, 236, 245), font=f_tx)
            y += 58
        d.text((75, 1230), "CIFDEF Logistics — Comercio Exterior y
