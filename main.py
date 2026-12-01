import asyncio
import datetime
import json
import logging
import os
import random
import re
import subprocess
import sys
import edge_tts
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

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
    "Por que comprar en Incoterm CIF desde China duplica el coste en destino",
    "Como evitar recargos de Demurrage y Detention cuando llega tu contenedor",
    "Los 4 errores en factura comercial y Packing List que paran tu aduana",
    "FOB vs CIF: la trampa de los fletes baratos desde Asia que debes evitar",
    "Que es el despacho aduanero y como calcular aranceles e IVA antes",
    "Certificados CE y homologacion europea para evitar retenciones en aduana",
    "Como verificar si un proveedor de Alibaba es fabricante o intermediario",
    "Carta de credito vs transferencia bancaria en pagos internacionales",
    "Contenedor completo FCL vs grupaje LCL: cuando sale rentable cada uno",
    "El codigo TARIC y la partida arancelaria para no pagar impuestos de mas",
    "Seguro de transporte internacional ICC A vs ICC C: que cubre realmente",
    "Inspeccion pre-embarque en fabrica para evitar recibir carga defectuosa",
    "Que pasa si tu proveedor chino declara un valor mas bajo en la factura",
    "Transporte aereo vs maritimo vs tren China-Europa: tiempos y costes",
    "Como negociar plazos de produccion y penalizaciones con proveedores",
    "El Bill of Lading: diferencias entre Telex Release, Original y Waybill",
    "Costes portuarios en destino THC y T3 que nadie incluye al presupuestar",
    "Como importar muestras desde China sin bloqueos aduaneros por courier",
    "Que documentacion enviar a tu representante aduanero antes del embarque",
    "Incoterms EXW vs FCA: por que comprar Ex Works en China te quita control",
    "Control sanitario y SOIVRE en aduanas: productos con inspeccion previa",
    "Como calcular el margen real de un producto importado con aduanas",
    "Que hacer si la naviera cambia de puerto o retrasa el transbordo",
    "Errores criticos en el etiquetado de origen exigido por aduana europea",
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
            try:
                return ImageFont.truetype(ruta, tamano)
            except Exception:
                continue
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


def obtener_modelos_groq(api_key: str) -> list[str]:
    log.info("Escaneando modelos disponibles en Groq...")
    headers = {"Authorization": f"Bearer {api_key}"}
    preferidos = [
        "llama-3.3-70b-versatile",
        "openai/gpt-oss-20b",
        "llama-3.1-70b-versatile",
        "llama-3.1-8b-instant",
    ]
    encontrados = []
    try:
        resp = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers=headers,
            timeout=20,
        )
        if resp.status_code == 200:
            modelos = [
                m["id"]
                for m in resp.json().get("data", [])
                if "whisper" not in m["id"].lower()
            ]
            for pref in preferidos:
                if pref in modelos:
                    encontrados.append(pref)
            for m in modelos:
                if m not in encontrados:
                    encontrados.append(m)
    except Exception as e:
        log.warning(f"No se pudo listar modelos Groq ({e}), usando respaldo.")

    return encontrados[:4] if encontrados else preferidos


def extraer_json_seguro(texto_raw: str) -> dict:
    limpio = texto_raw.strip()
    limpio = re.sub(r"^```(?:json)?\s*", "", limpio)
    limpio = re.sub(r"\s*```$", "", limpio)
    try:
        return json.loads(limpio)
    except json.JSONDecodeError:
        inicio = limpio.find("{")
        fin = limpio.rfind("}")
        if inicio != -1 and fin != -1 and fin > inicio:
            return json.loads(limpio[inicio : fin + 1])
        raise


def normalizar_datos_ia(datos: dict, tema: str) -> dict:
    """Garantiza que todas las claves existan aunque la IA omita alguna."""
    if not isinstance(datos, dict):
        datos = {}

    escenas = datos.get("escenas")
    if not isinstance(escenas, list) or len(escenas) < 3:
        escenas = [
            {
                "narration": f"Atencion si vas a importar: {tema}.",
                "subtitle": "CLAVE DE IMPORTACION",
                "pexels_query": "cargo ship container port",
            },
            {
                "narration": "Un fallo documental o de Incoterm dispara tus costes.",
                "subtitle": "EVITA SOBRECOSTES EN PUERTO",
                "pexels_query": "customs warehouse logistics",
            },
            {
                "narration": "Revisa partida arancelaria, factura y gastos antes.",
                "subtitle": "CONTROLA TU OPERACION",
                "pexels_query": "freight crane container terminal",
            },
            {
                "narration": "Comenta ADUANA y te paso la guia completa CIFDEF.",
                "subtitle": "COMENTA ADUANA PARA LA GUIA",
                "pexels_query": "cargo plane logistics transport",
            },
        ]
    datos["escenas"] = escenas[:6]
    datos.setdefault("titulo", tema[:65])
    datos.setdefault("descripcion", f"Claves practicas sobre: {tema}.")
    datos["enlace_hotmart"] = ENLACE_HOTMART

    if not isinstance(datos.get("pexels_photo_queries"), list):
        datos["pexels_photo_queries"] = [
            "container ship ocean",
            "logistics warehouse",
            "freight port cranes",
            "international trade cargo",
        ]

    if not isinstance(datos.get("youtube_seo"), dict):
        datos["youtube_seo"] = {}
    datos["youtube_seo"].setdefault("title", f"{datos['titulo']} #Shorts")
    datos["youtube_seo"].setdefault(
        "description",
        f"{datos['descripcion']}\n\nGuia completa: {ENLACE_HOTMART}",
    )

    datos.setdefault(
        "tiktok_caption",
        "Claves de importacion y aduanas #logistica #importacion",
    )
    datos.setdefault(
        "ig_reel_caption",
        (
            f"{datos['titulo']}\n\n"
            "Comenta ADUANA y te paso la guia completa por privado.\n"
            "#comercioexterior #importacion #aduanas #logistica"
        ),
    )

    if not isinstance(datos.get("ig_post"), dict):
        datos["ig_post"] = {}
    datos["ig_post"].setdefault("titular", datos["titulo"].upper())
    datos["ig_post"].setdefault("subtitulo", "Revisa esto antes de embarcar:")
    datos["ig_post"].setdefault(
        "puntos",
        [
            "1. Calcula todos los gastos portuarios en destino.",
            "2. Verifica partida arancelaria y certificados previos.",
            "3. Revisa factura comercial y packing list antes.",
        ],
    )
    datos["ig_post"].setdefault("caption", datos["ig_reel_caption"])

    if not isinstance(datos.get("linkedin_carrusel"), dict):
        datos["linkedin_carrusel"] = {}
    datos["linkedin_carrusel"].setdefault(
        "portada_titulo", datos["titulo"].upper()
    )
    datos["linkedin_carrusel"].setdefault(
        "portada_subtitulo",
        "Protocolo operativo CIFDEF para importadores",
    )
    if not isinstance(datos["linkedin_carrusel"].get("slides"), list):
        datos["linkedin_carrusel"]["slides"] = [
            {
                "titulo": "01. EL PUNTO CRITICO",
                "texto": "Los sobrecostes aparecen por falta de control previo.",
            },
            {
                "titulo": "02. IMPACTO EN MARGEN",
                "texto": "Cada dia de demora en puerto reduce tu rentabilidad.",
            },
            {
                "titulo": "03. PROTOCOLO CIFDEF",
                "texto": "Valida documentos e Incoterms antes de pagar.",
            },
        ]

    datos.setdefault(
        "linkedin_story",
        (
            f"{datos['titulo']}\n\n"
            "En comercio exterior, anticiparse en origen ahorra miles de euros "
            "en retenciones y demoras portuarias.\n\n"
            f"Guia operativa completa aqui: {ENLACE_HOTMART}"
        ),
    )

    if not isinstance(datos.get("pinterest_pins"), list):
        datos["pinterest_pins"] = []

    return datos


def generar_contenido_ia(api_key: str, tema: str) -> dict:
    modelos = obtener_modelos_groq(api_key)
    prompt = f"""
Eres director de contenidos de CIFDEF (comercio exterior, aduanas e importaciones).
Tema de hoy: "{tema}"
Enlace del producto (Guia Importacion y Aduanas 17 EUR): {ENLACE_HOTMART}

Devuelve SOLO un JSON valido sin markdown con estas claves:
{{
  "titulo": "Titulo directo (max 65 caracteres)",
  "descripcion": "Resumen practico de 2 lineas",
  "escenas": [
    {{
      "narration": "Frase hablada gancho inicial (12-16 palabras)",
      "subtitle": "TEXTO CORTO EN PANTALLA (MAX 6 PALABRAS)",
      "pexels_query": "cargo ship container port"
    }},
    {{
      "narration": "Frase sobre el problema o coste oculto (14-18 palabras)",
      "subtitle": "EL COSTE OCULTO EN ADUANAS",
      "pexels_query": "customs warehouse logistics"
    }},
    {{
      "narration": "Frase con el error tecnico clave (14-18 palabras)",
      "subtitle": "ERROR CRITICO EN DOCUMENTACION",
      "pexels_query": "shipping container crane"
    }},
    {{
      "narration": "Frase con la solucion practica (14-18 palabras)",
      "subtitle": "COMO BLINDAR TU OPERACION",
      "pexels_query": "freight warehouse inspection"
    }},
    {{
      "narration": "Llamada a la accion invitando a comentar ADUANA (12-16 palabras)",
      "subtitle": "COMENTA ADUANA PARA LA GUIA",
      "pexels_query": "cargo plane airport freight"
    }}
  ],
  "pexels_photo_queries": [
    "container ship ocean aerial",
    "customs warehouse boxes",
    "freight port cranes",
    "international trade logistics"
  ],
  "youtube_seo": {{
    "title": "Titulo SEO con #Shorts (max 85 caracteres)",
    "description": "Descripcion SEO corta con enlace {ENLACE_HOTMART}"
  }},
  "tiktok_caption": "Gancho corto con 2 hashtags (MENOS DE 80 CARACTERES)",
  "ig_reel_caption": "Copy para Reel con CTA: Comenta ADUANA y te paso la guia + hashtags",
  "ig_post": {{
    "titular": "TITULAR CORTO EN MAYUSCULAS (MAX 7 PALABRAS)",
    "subtitulo": "Frase explicativa breve",
    "puntos": [
      "1. Primer punto accionable claro",
      "2. Segundo punto accionable claro",
      "3. Tercer punto accionable claro"
    ],
    "caption": "Copy educativo para Instagram Feed con CTA ADUANA + hashtags"
  }},
  "linkedin_carrusel": {{
    "portada_titulo": "TITULO B2B DE ALTO IMPACTO",
    "portada_subtitulo": "Subtitulo profesional para importadores",
    "slides": [
      {{"titulo": "01. EL PROBLEMA", "texto": "Explicacion de 25-35 palabras."}},
      {{"titulo": "02. EL IMPACTO", "texto": "Explicacion de 25-35 palabras."}},
      {{"titulo": "03. LA SOLUCION", "texto": "Explicacion de 25-35 palabras."}}
    ]
  }},
  "linkedin_story": "Post narrativo B2B de 3 parrafos cortos y enlace {ENLACE_HOTMART}",
  "pinterest_pins": [
    {{
      "title": "Titulo SEO Pin 1",
      "description": "Descripcion SEO sobre importacion y aduanas.",
      "overlay_titulo": "EVITA SOBRECOSTES EN ADUANAS",
      "overlay_sub": "Guia practica de importacion"
    }},
    {{
      "title": "Titulo SEO Pin 2",
      "description": "Descripcion SEO sobre Incoterms y contenedores.",
      "overlay_titulo": "IMPORTA SIN BLOQUEOS NI MULTAS",
      "overlay_sub": "Checklist de comercio exterior"
    }},
    {{
      "title": "Titulo SEO Pin 3",
      "description": "Descripcion SEO sobre proveedores y aranceles.",
      "overlay_titulo": "DOMINA TUS IMPORTACIONES",
      "overlay_sub": "Manual operativo CIFDEF"
    }}
  ]
}}
"""

    for modelo in modelos:
        try:
            log.info(f"Generando guion y copies con {modelo}...")
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": modelo,
                    "messages": [
                        {
                            "role": "system",
                            "content": "Responde solo con JSON valido.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.7,
                    "max_tokens": 3000,
                },
                timeout=60,
            )
            if resp.status_code != 200:
                log.warning(f"Modelo {modelo} devolvio HTTP {resp.status_code}.")
                continue
            raw = resp.json()["choices"][0]["message"]["content"]
            parsed = extraer_json_seguro(raw)
            return normalizar_datos_ia(parsed, tema)
        except Exception as e:
            log.warning(f"Fallo con {modelo}: {e}")
            continue

    log.warning("Todos los modelos Groq fallaron; usando plantilla de respaldo.")
    return normalizar_datos_ia({}, tema)


def video_es_valido(ruta: str) -> bool:
    if not os.path.exists(ruta) or os.path.getsize(ruta) < 50_000:
        return False
    try:
        clip = VideoFileClip(ruta)
        ok = clip.duration is not None and clip.duration > 0.6 and clip.w > 0
        clip.close()
        return ok
    except Exception:
        return False


def descargar_video_pexels_unico(
    api_key: str,
    query: str,
    historial: dict,
    usados_sesion: set,
    idx: int,
) -> str:
    headers = {"Authorization": api_key}
    consultas = [
        query,
        "cargo ship container port",
        "logistics warehouse freight",
        "cargo plane airport",
    ]
    usados_global = set(historial.get("pexels_video_ids", []))

    for permitir_repetido_global in (False, True):
        for q in consultas:
            for p in (random.randint(1, 4), 1):
                try:
                    r = requests.get(
                        "https://api.pexels.com/videos/search",
                        headers=headers,
                        params={
                            "query": q,
                            "orientation": "portrait",
                            "per_page": 15,
                            "page": p,
                        },
                        timeout=25,
                    )
                    if r.status_code != 200:
                        continue
                    videos = r.json().get("videos", [])
                    random.shuffle(videos)
                    for vid in videos:
                        vid_id = vid.get("id")
                        if not vid_id or vid_id in usados_sesion:
                            continue
                        if not permitir_repetido_global and vid_id in usados_global:
                            continue

                        archivos = [
                            f
                            for f in vid.get("video_files", [])
                            if f.get("file_type") == "video/mp4"
                            and (f.get("height") or 0) >= 720
                        ]
                        if not archivos:
                            archivos = [
                                f
                                for f in vid.get("video_files", [])
                                if f.get("file_type") == "video/mp4"
                            ]
                        if not archivos:
                            continue

                        archivos.sort(
                            key=lambda x: abs((x.get("height") or 1280) - 1280)
                        )
                        ruta_local = f"clip_tmp_{idx}.mp4"
                        with requests.get(
                            archivos[0]["link"], stream=True, timeout=45
                        ) as dl:
                            dl.raise_for_status()
                            with open(ruta_local, "wb") as out:
                                for chunk in dl.iter_content(chunk_size=262144):
                                    out.write(chunk)

                        if video_es_valido(ruta_local):
                            usados_sesion.add(vid_id)
                            if vid_id not in usados_global:
                                historial["pexels_video_ids"].append(vid_id)
                            return ruta_local
                        if os.path.exists(ruta_local):
                            os.remove(ruta_local)
                except Exception:
                    continue

    raise RuntimeError(f"No se pudo descargar ningun clip valido para escena {idx}.")


def descargar_fotos_pexels_unicas(
    api_key: str,
    queries: list[str],
    historial: dict,
    cantidad: int = 4,
) -> list[str]:
    headers = {"Authorization": api_key}
    usados_global = set(historial.get("pexels_photo_ids", []))
    usados_sesion = set()
    rutas = []
    pool_queries = list(queries) + [
        "container ship",
        "freight logistics",
        "customs cargo",
        "port terminal",
    ]

    for i in range(cantidad):
        q = pool_queries[i % len(pool_queries)]
        descargada = False
        for permitir_rep in (False, True):
            for p in (random.randint(1, 4), 1):
                try:
                    r = requests.get(
                        "https://api.pexels.com/v1/search",
                        headers=headers,
                        params={
                            "query": q,
                            "orientation": "portrait",
                            "per_page": 15,
                            "page": p,
                        },
                        timeout=25,
                    )
                    if r.status_code != 200:
                        continue
                    fotos = r.json().get("photos", [])
                    random.shuffle(fotos)
                    for foto in fotos:
                        fid = foto.get("id")
                        if not fid or fid in usados_sesion:
                            continue
                        if not permitir_rep and fid in usados_global:
                            continue
                        src = foto.get("src", {})
                        url_img = src.get("large2x") or src.get("large")
                        if not url_img:
                            continue
                        ruta = f"foto_pexels_{i+1}.jpg"
                        img_data = requests.get(url_img, timeout=30).content
                        with open(ruta, "wb") as f:
                            f.write(img_data)
                        Image.open(ruta).verify()
                        usados_sesion.add(fid)
                        if fid not in usados_global:
                            historial["pexels_photo_ids"].append(fid)
                        rutas.append(ruta)
                        descargada = True
                        break
                except Exception:
                    continue
                if descargada:
                    break
            if descargada:
                break

        if not descargada:
            ruta = f"foto_pexels_{i+1}.jpg"
            img = Image.new("RGB", (1080, 1500), (16, 28, 48))
            img.save(ruta, quality=92)
            rutas.append(ruta)

    return rutas


def ajustar_imagen_fondo(ruta_img: str, ancho: int, alto: int) -> Image.Image:
    try:
        img = Image.open(ruta_img).convert("RGB")
    except Exception:
        img = Image.new("RGB", (ancho, alto), (16, 28, 48))

    ratio_obj = ancho / alto
    ratio_act = img.width / max(img.height, 1)
    if ratio_act > ratio_obj:
        nuevo_w = int(img.height * ratio_obj)
        left = (img.width - nuevo_w) // 2
        img = img.crop((left, 0, left + nuevo_w, img.height))
    else:
        nuevo_h = int(img.width / ratio_obj)
        top = (img.height - nuevo_h) // 2
        img = img.crop((0, top, img.width, top + nuevo_h))
    return img.resize((ancho, alto), Image.Resampling.LANCZOS)


def envolver_texto(
    draw: ImageDraw.ImageDraw, texto: str, fuente, max_ancho: int
) -> list[str]:
    palabras = str(texto).split()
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
        sub = info.get("overlay_sub") or "Guia practica de importacion CIFDEF"

        base = ajustar_imagen_fondo(fotos[idx % len(fotos)], 1000, 1500)
        overlay = Image.new("RGBA", (1000, 1500), (8, 16, 30, 145))
        comp = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(comp)

        draw.rounded_rectangle([(60, 60), (340, 130)], radius=16, fill=(212, 168, 56))
        draw.text(
            (95, 76), "CIFDEF PRO", fill=(12, 20, 35), font=cargar_fuente(34, True)
        )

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

        draw.rounded_rectangle([(70, 1280), (930, 1390)], radius=24, fill=(212, 168, 56))
        draw.text(
            (225, 1312),
            "DESCARGAR GUIA COMPLETA ->",
            fill=(12, 20, 35),
            font=cargar_fuente(36, True),
        )

        comp.save(f"pines/pin_{idx+1}.jpg", quality=92)
        log.info(f"Pin {idx+1} generado con foto real unica.")


def fabricar_post_ig(datos: dict, foto: str) -> None:
    ig = datos.get("ig_post", {})
    titular = (ig.get("titular") or "3 ERRORES QUE BLOQUEAN TU IMPORTACION").upper()
    subtitulo = ig.get("subtitulo") or "Revisa esto antes de pagar a tu proveedor:"
    puntos = ig.get("puntos") or [
        "1. Comprar en CIF sin conocer los gastos en destino.",
        "2. No revisar la partida arancelaria antes del embarque.",
        "3. Enviar mercancia sin certificado CE ni factura correcta.",
    ]

    base = ajustar_imagen_fondo(foto, 1080, 1350)
    overlay = Image.new("RGBA", (1080, 1350), (10, 18, 34, 185))
    comp = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(comp)

    draw.rounded_rectangle([(65, 60), (330, 125)], radius=14, fill=(212, 168, 56))
    draw.text(
        (95, 75), "CIFDEF | GUIA", fill=(10, 18, 34), font=cargar_fuente(30, True)
    )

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
        draw.rounded_rectangle(
            [(65, y), (1015, y + 155)], radius=20, fill=(22, 35, 60)
        )
        py = y + 28
        for l_p in envolver_texto(draw, punto, f_punto, 880):
            draw.text((95, py), l_p, fill=(248, 250, 252), font=f_punto)
            py += 44
        y += 180

    draw.rounded_rectangle(
        [(65, 1170), (1015, 1265)], radius=20, fill=(212, 168, 56)
    )
    draw.text(
        (145, 1198),
        'COMENTA "ADUANA" Y TE ENVIO LA GUIA',
        fill=(10, 18, 34),
        font=cargar_fuente(33, True),
    )

    comp.save("ig_post_estatico.jpg", quality=93)
    log.info("Post estatico IG generado (1080x1350).")


def fabricar_pdf_linkedin(datos: dict, fotos: list[str]) -> None:
    car = datos.get("linkedin_carrusel", {})
    p_tit = (
        car.get("portada_titulo")
        or datos.get("titulo", "CLAVES DE IMPORTACION")
    ).upper()
    p_sub = (
        car.get("portada_subtitulo")
        or "Protocolo operativo CIFDEF para evitar sobrecostes"
    )
    slides_data = car.get("slides") or []

    paginas = []

    base0 = ajustar_imagen_fondo(fotos[0], 1080, 1350)
    ov0 = Image.new("RGBA", (1080, 1350), (12, 22, 40, 195))
    s0 = Image.alpha_composite(base0.convert("RGBA"), ov0).convert("RGB")
    d0 = ImageDraw.Draw(s0)
    d0.rounded_rectangle([(70, 75), (360, 140)], radius=14, fill=(212, 168, 56))
    d0.text(
        (100, 90), "CIFDEF B2B", fill=(12, 22, 40), font=cargar_fuente(32, True)
    )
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
    d0.text(
        (70, 1210),
        "Desliza para ver el protocolo completo ->",
        fill=(212, 168, 56),
        font=cargar_fuente(34, True),
    )
    paginas.append(s0)

    total_sl = max(len(slides_data[:3]), 1)
    for i, sl in enumerate(slides_data[:3]):
        s = Image.new("RGB", (1080, 1350), (15, 25, 45))
        d = ImageDraw.Draw(s)
        d.rectangle([(0, 0), (1080, 18)], fill=(212, 168, 56))
        d.text(
            (75, 85),
            f"CIFDEF | PASO {i+1} DE {total_sl}",
            fill=(212, 168, 56),
            font=cargar_fuente(28, True),
        )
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
        pie_linkedin = "CIFDEF Logistics - Comercio Exterior y Aduanas"
        d.text(
            (75, 1230),
            pie_linkedin,
            fill=(148, 163, 184),
            font=cargar_fuente(26, False),
        )
        paginas.append(s)

    sc = Image.new("RGB", (1080, 1350), (12, 22, 40))
    dc = ImageDraw.Draw(sc)
    dc.rounded_rectangle(
        [(75, 260), (1005, 980)], radius=28, fill=(22, 36, 62)
    )
    dc.text(
        (125, 330),
        "QUIERES EVITAR RETENCIONES Y SOBRECOSTES?",
        fill=(212, 168, 56),
        font=cargar_fuente(30, True),
    )
    y = 420
    f_cta = cargar_fuente(48, True)
    texto_cta = "Accede a la Guia Operativa Completa de Importacion CIFDEF"
    for l in envolver_texto(dc, texto_cta, f_cta, 830):
        dc.text((125, y), l, fill=(255, 255, 255), font=f_cta)
        y += 64
    dc.rounded_rectangle(
        [(125, 770), (955, 875)], radius=20, fill=(212, 168, 56)
    )
    dc.text(
        (210, 804),
        "ENLACE EN EL POST DE LINKEDIN",
        fill=(12, 22, 40),
        font=cargar_fuente(34, True),
    )
    paginas.append(sc)

    paginas[0].save(
        "linkedin_carrusel.pdf",
        save_all=True,
        append_images=paginas[1:],
        resolution=150.0,
    )
    log.info("PDF LinkedIn generado (5 diapositivas).")


async def _tts_async(texto: str, ruta_mp3: str, voz: str) -> None:
    comunicador = edge_tts.Communicate(texto, voice=voz, rate="+10%")
    await comunicador.save(ruta_mp3)


def sintetizar_voz_blindada(texto: str, ruta_mp3: str) -> None:
    voces = ["es-ES-AlvaroNeural", "es-ES-ElviraNeural", "es-ES-AlvaroNeural"]
    for voz in voces:
        try:
            asyncio.run(_tts_async(texto, ruta_mp3, voz))
            if os.path.exists(ruta_mp3) and os.path.getsize(ruta_mp3) > 1000:
                return
        except Exception as e:
            log.warning(f"Reintentando TTS ({voz}): {e}")

    log.warning("TTS no disponible; generando pista de audio de respaldo.")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=24000:cl=mono",
            "-t",
            "4",
            "-q:a",
            "9",
            "-acodec",
            "libmp3lame",
            ruta_mp3,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def crear_overlay_subtitulo(texto: str, progreso: float) -> np.ndarray:
    lienzo = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(lienzo)

    draw.rounded_rectangle(
        [(310, 95), (770, 155)], radius=26, fill=(12, 22, 40, 210)
    )
    draw.text(
        (352, 110),
        "CIFDEF | COMERCIO EXTERIOR",
        fill=(212, 168, 56, 255),
        font=cargar_fuente(26, True),
    )

    fuente = cargar_fuente(54, True)
    lineas = envolver_texto(draw, texto.upper(), fuente, 900)
    alto_bloque = max(len(lineas), 1) * 68 + 44
    y_inicio = 1360 - (alto_bloque // 2)

    draw.rounded_rectangle(
        [(65, y_inicio), (1015, y_inicio + alto_bloque)],
        radius=24,
        fill=(10, 16, 28, 220),
        outline=(212, 168, 56, 255),
        width=3,
    )

    y_txt = y_inicio + 22
    for idx_l, linea in enumerate(lineas):
        bbox = draw.textbbox((0, 0), linea, font=fuente)
        x_txt = (1080 - (bbox[2] - bbox[0])) // 2
        color = (
            (255, 215, 64, 255)
            if idx_l == len(lineas) - 1
            else (255, 255, 255, 255)
        )
        draw.text((x_txt, y_txt), linea, fill=color, font=fuente)
        y_txt += 68

    draw.rectangle([(0, 1906), (1080, 1920)], fill=(30, 41, 59, 200))
    draw.rectangle(
        [(0, 1906), (int(1080 * progreso), 1920)], fill=(212, 168, 56, 255)
    )

    return np.array(lienzo)


def renderizar_video(datos: dict, pexels_key: str, historial: dict) -> None:
    log.info("Renderizando MP4 vertical (1080x1920) sin clips repetidos...")
    escenas = datos.get("escenas", [])
    clips_finales = []
    recursos_abiertos = []
    archivos_limpiar = []
    usados_sesion = set()

    try:
        for idx, esc in enumerate(escenas):
            narration = (esc.get("narration") or "").strip()
            subtitle = (esc.get("subtitle") or "").strip()
            query = (esc.get("pexels_query") or "cargo ship container").strip()

            ruta_audio = f"voz_tmp_{idx}.mp3"
            sintetizar_voz_blindada(narration, ruta_audio)
            archivos_limpiar.append(ruta_audio)

            audio_clip = AudioFileClip(ruta_audio)
            recursos_abiertos.append(audio_clip)
            duracion = max(audio_clip.duration + 0.25, 2.5)

            ruta_vid = descargar_video_pexels_unico(
                pexels_key, query, historial, usados_sesion, idx
            )
            archivos_limpiar.append(ruta_vid)

            vid_raw = VideoFileClip(ruta_vid).without_audio()
            recursos_abiertos.append(vid_raw)
            if vid_raw.duration < duracion:
                reps = int(duracion // max(vid_raw.duration, 0.5)) + 1
                vid_raw = concatenate_videoclips([vid_raw] * reps)
            vid_sub = vid_raw.subclip(0, duracion)

            ratio_obj = 1080 / 1920
            ratio_act = vid_sub.w / max(vid_sub.h, 1)
            if ratio_act > ratio_obj:
                vid_sub = vid_sub.resize(height=1920)
                x_center = vid_sub.w / 2
                vid_sub = vid_sub.crop(
                    x1=x_center - 540, y1=0, x2=x_center + 540, y2=1920
                )
            else:
                vid_sub = vid_sub.resize(width=1080)
                y_center = vid_sub.h / 2
                vid_sub = vid_sub.crop(
                    x1=0, y1=y_center - 960, x2=1080, y2=y_center + 960
                )

            vid_zoom = vid_sub.resize(
                lambda t, d=duracion: 1.0 + 0.05 * (t / d)
            ).set_position("center")

            progreso = (idx + 1) / max(len(escenas), 1)
            overlay_np = crear_overlay_subtitulo(subtitle, progreso)
            overlay_clip = ImageClip(overlay_np).set_duration(duracion)

            comp = CompositeVideoClip(
                [vid_zoom, overlay_clip], size=(1080, 1920)
            ).set_audio(audio_clip)
            clips_finales.append(comp)

        video_completo = concatenate_videoclips(clips_finales, method="compose")
        video_completo.write_videofile(
            "video_final.mp4",
            fps=30,
            codec="libx264",
            audio_codec="aac",
            bitrate="4500k",
            preset="medium",
            threads=4,
            ffmpeg_params=["-pix_fmt", "yuv420p"],
            logger=None,
        )
        video_completo.close()
    finally:
        for c in clips_finales:
            try:
                c.close()
            except Exception:
                pass
        for r in recursos_abiertos:
            try:
                r.close()
            except Exception:
                pass
        for tmp in archivos_limpiar:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except Exception:
                    pass


def exportar_metadatos(datos: dict) -> None:
    tk_defecto = "Claves de importacion y aduanas #logistica #importacion"
    tk = " ".join((datos.get("tiktok_caption") or tk_defecto).split())
    if len(tk) > 86:
        tk = tk[:86].rsplit(" ", 1)[0]
    datos["tiktok_caption"] = tk

    metadatos = {
        "generado_utc": datetime.datetime.utcnow().isoformat(),
        "titulo": datos.get("titulo", ""),
        "descripcion": datos.get("descripcion", ""),
        "enlace_hotmart": ENLACE_HOTMART,
        "contenido": datos,
        "tiktok": {"tiktok_caption": tk},
        "instagram": {
            "ig_reel_caption": datos.get("ig_reel_caption", ""),
            "ig_post_caption": datos.get("ig_post", {}).get("caption", ""),
        },
        "linkedin": {
            "linkedin_story": datos.get("linkedin_story", ""),
        },
        "pinterest": {
            "enlace": ENLACE_HOTMART,
            "tablero": "importación",
            "pins": datos.get("pinterest_pins", []),
        },
    }

    with open("metadatos_redes.json", "w", encoding="utf-8") as f:
        json.dump(metadatos, f, ensure_ascii=False, indent=2)

    with open("TEXTOS_PARA_REDES.txt", "w", encoding="utf-8") as f:
        f.write(f"=== TEMA: {datos.get('titulo', '')} ===\n\n")
        yt_t = datos.get("youtube_seo", {}).get("title", "")
        yt_d = datos.get("youtube_seo", {}).get("description", "")
        f.write(f"[YOUTUBE SHORTS]\n{yt_t}\n{yt_d}\n\n")
        f.write(f"[TIKTOK]\n{tk}\n\n")
        f.write(f"[INSTAGRAM REEL]\n{datos.get('ig_reel_caption', '')}\n\n")
        ig_p = datos.get("ig_post", {}).get("caption", "")
        f.write(f"[INSTAGRAM POST ESTATICO]\n{ig_p}\n\n")
        f.write(f"[LINKEDIN]\n{datos.get('linkedin_story', '')}\n\n")


def main():
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    pexels_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not groq_key or not pexels_key:
        log.error("Faltan GROQ_API_KEY o PEXELS_API_KEY.")
        sys.exit(1)

    log.info("Arrancando Agencia 360 (Blindada y Formatos Nativos)...")
    historial = cargar_historial()
    tema = seleccionar_tema_nuevo(historial)
    log.info(f"Tema seleccionado hoy: {tema}")

    datos = generar_contenido_ia(groq_key, tema)

    log.info("Fabricando Pines, Post IG y PDF LinkedIn con fotos unicas...")
    fotos = descargar_fotos_pexels_unicas(
        pexels_key, datos.get("pexels_photo_queries", []), historial, cantidad=4
    )
    fabricar_pines(datos, fotos)
    fabricar_post_ig(datos, fotos[3])
    fabricar_pdf_linkedin(datos, fotos)

    renderizar_video(datos, pexels_key, historial)
    exportar_metadatos(datos)
    guardar_historial(historial)

    for f_foto in fotos:
        if os.path.exists(f_foto):
            try:
                os.remove(f_foto)
            except Exception:
                pass

    log.info("Operacion completada con exito. Arsenal omnicanal listo.")


if __name__ == "__main__":
    main()
