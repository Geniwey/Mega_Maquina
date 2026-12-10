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
    "El timo del flete de 300 EUR desde China que acaba en 2.400 EUR de multa en puerto",
    "Por que comprar en Incoterm CIF en Alibaba es regalar tu margen en destino",
    "Como evitar pagar 150 EUR al dia de Demurrage cuando aduanas frena tu contenedor",
    "Los 3 datos de la factura comercial que hacen que aduanas bloquee tu carga",
    "FOB vs CIF: la trampa oculta que usan los transitarios asiaticos con novatos",
    "Cuanto pagas realmente de aranceles e IVA al importar a Espana (calculo real)",
    "Sin marcado CE real aduanas destruye tu mercancia: como verificarlo antes",
    "Como detectar en 2 minutos si un proveedor de Alibaba es un intermediario caro",
    "Nunca pagues el 100% por adelantado a China sin clausula de inspeccion previa",
    "Grupaje maritimo LCL vs contenedor completo: cuando te clavan gastos ocultos",
    "El error con el codigo TARIC que te hace pagar el doble de arancel legal",
    "Que pasa si tu proveedor chino baja el valor de la factura para ahorrar IVA",
    "Seguro de carga ICC C vs ICC A: por que no cobras nada si se moja tu palet",
    "El documento Telex Release que si no pides deja tu mercancia atrapada en barco",
    "Gastos THC y T3 en puerto espanol: la factura sorpresa que nadie te avisa",
    "Como traer muestras desde China por avion sin que DHL o FedEx te cobren 90 EUR",
    "Incoterms EXW en China: por que aceptarlo te deja vendido ante la aduana",
    "Control SOIVRE y sanidad: productos que jamas debes importar sin permiso",
    "Como calcular si un producto de China es rentable antes de gastar un euro",
    "Etiquetado Made in China obligatorio: el fallo de 2 centimos que para un palet",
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
    if not isinstance(datos, dict):
        datos = {}

    datos.setdefault("titulo", tema[:65])
    datos.setdefault("descripcion", f"Claves practicas sobre: {tema}.")
    datos["enlace_hotmart"] = ENLACE_HOTMART
    datos.setdefault("hook_visual", "NO IMPORTES SIN SABER ESTO")
    datos.setdefault("dato_cifra", "-1.850 EUR EN ADUANAS")

    escenas = datos.get("escenas")
    if not isinstance(escenas, list) or len(escenas) < 5:
        escenas = [
            {
                "narration": "Si compras en China asi, vas a perder dinero en puerto.",
                "dato_pantalla": "ALERTA IMPORTADORES",
                "pexels_query": "cargo ship ocean aerial",
            },
            {
                "narration": "El proveedor te ofrece envio regalado para cerrar la venta.",
                "dato_pantalla": "FLETE BARATO = TRAMPA",
                "pexels_query": "container port crane",
            },
            {
                "narration": "Pero al llegar a Espana te clavan gastos ocultos en destino.",
                "dato_pantalla": "+1.400 EUR SORPRESA",
                "pexels_query": "shipping containers stack",
            },
            {
                "narration": "Y cada dia parado en aduanas suma ciento cincuenta euros.",
                "dato_pantalla": "150 EUR / DIA MULTA",
                "pexels_query": "customs warehouse inspection",
            },
            {
                "narration": "La solucion es negociar en FOB y revisar documentos antes.",
                "dato_pantalla": "FOB = TU CONTROLAS",
                "pexels_query": "logistics business contract",
            },
            {
                "narration": "Asi sabes al centimo cuanto pagas antes de soltar un euro.",
                "dato_pantalla": "0 EUR SOBRECOSTES",
                "pexels_query": "cargo truck highway",
            },
            {
                "narration": "He reunido todo el protocolo paso a paso en una guia.",
                "dato_pantalla": "CHECKLIST COMPLETO",
                "pexels_query": "port terminal sunset",
            },
            {
                "narration": "Comenta ADUANA ahora y te la envio por privado.",
                "dato_pantalla": "COMENTA ADUANA",
                "pexels_query": "cargo plane airport",
            },
        ]
    datos["escenas"] = escenas[:8]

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
        "Evita sobrecostes al importar de China #importacion #aduanas",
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
Eres un editor viral de TikTok/Reels y director de CIFDEF (importaciones y aduanas).
Tema de hoy: "{tema}"
Producto a vender (Guia Practica de Importacion y Aduanas - 17 EUR): {ENLACE_HOTMART}

Crea un guion ULTRA DINAMICO de 8 micro-escenas cortas (9 a 13 palabras por escena) con cifras reales en euros, ritmo agresivo que enganche en el segundo 1 y cierre invitando a comentar ADUANA.
Devuelve SOLO un JSON valido sin markdown:
{{
  "titulo": "Titulo directo con gancho (max 65 caracteres)",
  "descripcion": "Resumen practico de 2 lineas",
  "hook_visual": "TITULAR DE CHOQUE EN 4-5 PALABRAS MAYUSCULAS",
  "dato_cifra": "-1.850 EUR EN PUERTO",
  "escenas": [
    {{
      "narration": "Gancho brutal de 10-12 palabras sobre dinero perdido o trampa",
      "dato_pantalla": "TRAMPA DE 2.400 EUR",
      "pexels_query": "cargo ship ocean aerial"
    }},
    {{
      "narration": "Frase rapida explicando como cae el importador (10-12 palabras)",
      "dato_pantalla": "FLETE REGALADO = CEBO",
      "pexels_query": "container port crane"
    }},
    {{
      "narration": "Dato concreto del sobrecoste oculto en destino (10-12 palabras)",
      "dato_pantalla": "+1.400 EUR EN DESTINO",
      "pexels_query": "shipping containers stack"
    }},
    {{
      "narration": "Consecuencia si aduanas retiene el contenedor (10-12 palabras)",
      "dato_pantalla": "150 EUR/DIA PARADO",
      "pexels_query": "customs warehouse boxes"
    }},
    {{
      "narration": "Primer paso practico para bloquear el abuso (10-12 palabras)",
      "dato_pantalla": "EXIGE INCOTERM FOB",
      "pexels_query": "logistics business desk"
    }},
    {{
      "narration": "Segundo paso de control documental antes de pagar (10-12 palabras)",
      "dato_pantalla": "REVISA PACKING LIST",
      "pexels_query": "warehouse worker tablet"
    }},
    {{
      "narration": "Prueba de valor: tienes todo el sistema listo (10-12 palabras)",
      "dato_pantalla": "GUIA PASO A PASO",
      "pexels_query": "port terminal sunset"
    }},
    {{
      "narration": "Comenta la palabra ADUANA y te la mando por privado",
      "dato_pantalla": "COMENTA ADUANA",
      "pexels_query": "cargo plane airport"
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
  "ig_reel_caption": "Copy directo con 3 puntos clave + Comenta ADUANA y te envio la guia + hashtags",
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
            log.info(f"Generando guion viral y copies con {modelo}...")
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
                    "temperature": 0.78,
                    "max_tokens": 3400,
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
        "shipping container crane",
        "freight truck highway",
    ]
    usados_global = set(historial.get("pexels_video_ids", []))

    for permitir_repetido_global in (False, True):
        for q in consultas:
            for p in (random.randint(1, 5), 1):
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

    raise RuntimeError(f"No se pudo descargar clip valido para escena {idx}.")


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


async def _tts_async(texto: str, ruta_mp3: str, voz: str, rate: str, pitch: str) -> None:
    comunicador = edge_tts.Communicate(texto, voice=voz, rate=rate, pitch=pitch)
    await comunicador.save(ruta_mp3)


def sintetizar_voz_blindada(texto: str, ruta_mp3: str) -> None:
    intentos = [
        ("es-ES-AlvaroNeural", "+18%", "+2Hz"),
        ("es-ES-AlvaroNeural", "+15%", "+0Hz"),
        ("es-ES-ElviraNeural", "+15%", "+0Hz"),
    ]
    for voz, rate, pitch in intentos:
        try:
            asyncio.run(_tts_async(texto, ruta_mp3, voz, rate, pitch))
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
            "3",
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


def trocear_palabras_dinamicas(texto: str, duracion_total: float) -> list[tuple[list[str], float, float]]:
    """Divide la locucion en golpes de 3 palabras sincronizados por longitud."""
    palabras = [p for p in str(texto).split() if p]
    if not palabras:
        return [(["CIFDEF"], 0.0, duracion_total)]

    grupos = [palabras[i : i + 3] for i in range(0, len(palabras), 3)]
    pesos = [sum(len(w) for w in g) + 2 for g in grupos]
    peso_total = max(sum(pesos), 1)

    resultado = []
    t_actual = 0.0
    for idx, grupo in enumerate(grupos):
        if idx == len(grupos) - 1:
            dur = max(duracion_total - t_actual, 0.25)
        else:
            dur = max((pesos[idx] / peso_total) * duracion_total, 0.35)
        resultado.append((grupo, t_actual, dur))
        t_actual += dur
    return resultado


def crear_frame_dinamico(
    palabras_grupo: list[str],
    dato_superior: str,
    progreso: float,
    es_hook: bool = False,
    hook_titulo: str = "",
    hook_cifra: str = "",
    es_cta: bool = False,
) -> np.ndarray:
    lienzo = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(lienzo)

    # Sombreado superior e inferior para maxima legibilidad sobre cualquier clip
    draw.rectangle([(0, 0), (1080, 340)], fill=(8, 12, 22, 135))
    draw.rectangle([(0, 1020), (1080, 1920)], fill=(8, 12, 22, 155))

    # Pastilla de marca superior discreta
    draw.rounded_rectangle(
        [(330, 88), (750, 142)], radius=24, fill=(12, 22, 40, 220)
    )
    draw.text(
        (372, 101),
        "CIFDEF | ADUANAS PRO",
        fill=(212, 168, 56, 255),
        font=cargar_fuente(25, True),
    )

    if es_hook:
        # Tarjeta de Hook Explosivo en el tercio superior (0.0s - 3.0s)
        draw.rounded_rectangle(
            [(70, 230), (1010, 620)],
            radius=28,
            fill=(15, 23, 42, 238),
            outline=(239, 68, 68, 255),
            width=5,
        )
        draw.rounded_rectangle(
            [(105, 258), (470, 314)], radius=14, fill=(220, 38, 38, 255)
        )
        draw.text(
            (130, 271),
            "ALERTA IMPORTADOR",
            fill=(255, 255, 255, 255),
            font=cargar_fuente(26, True),
        )

        f_hk = cargar_fuente(54, True)
        y_hk = 340
        for linea in envolver_texto(draw, hook_titulo.upper(), f_hk, 860)[:2]:
            draw.text((105, y_hk), linea, fill=(255, 255, 255, 255), font=f_hk)
            y_hk += 66

        draw.rounded_rectangle(
            [(105, 505), (975, 585)], radius=18, fill=(255, 215, 64, 255)
        )
        bbox_c = draw.textbbox((0, 0), hook_cifra.upper(), font=cargar_fuente(42, True))
        xc = (1080 - (bbox_c[2] - bbox_c[0])) // 2
        draw.text(
            (xc, 522),
            hook_cifra.upper(),
            fill=(12, 18, 32, 255),
            font=cargar_fuente(42, True),
        )

    elif es_cta:
        # Vista previa visual de la Guia Operativa CIFDEF en el cierre
        draw.rounded_rectangle(
            [(170, 230), (910, 660)],
            radius=28,
            fill=(15, 25, 45, 240),
            outline=(212, 168, 56, 255),
            width=4,
        )
        draw.rounded_rectangle(
            [(210, 265), (530, 318)], radius=12, fill=(212, 168, 56, 255)
        )
        draw.text(
            (232, 277),
            "MANUAL + CHECKLIST",
            fill=(12, 22, 40, 255),
            font=cargar_fuente(24, True),
        )
        draw.text(
            (210, 345),
            "GUIA IMPORTACION",
            fill=(255, 255, 255, 255),
            font=cargar_fuente(48, True),
        )
        draw.text(
            (210, 405),
            "Y ADUANAS CIFDEF",
            fill=(255, 215, 64, 255),
            font=cargar_fuente(48, True),
        )
        draw.text(
            (210, 485),
            "✓ Plantilla calculo aranceles e IVA",
            fill=(226, 232, 240, 255),
            font=cargar_fuente(28, False),
        )
        draw.text(
            (210, 530),
            "✓ Clausulas anti-estafa Alibaba / CIF",
            fill=(226, 232, 240, 255),
            font=cargar_fuente(28, False),
        )
        draw.text(
            (210, 575),
            "✓ Checklist despacho sin retenciones",
            fill=(226, 232, 240, 255),
            font=cargar_fuente(28, False),
        )

    elif dato_superior:
        # Pastilla de dato/cifra en escenas intermedias
        f_dato = cargar_fuente(36, True)
        txt_d = dato_superior.upper()
        bbox_d = draw.textbbox((0, 0), txt_d, font=f_dato)
        w_d = min((bbox_d[2] - bbox_d[0]) + 70, 940)
        x_d = (1080 - w_d) // 2
        draw.rounded_rectangle(
            [(x_d, 440), (x_d + w_d, 515)],
            radius=20,
            fill=(255, 215, 64, 245),
        )
        x_txt_d = (1080 - (bbox_d[2] - bbox_d[0])) // 2
        draw.text((x_txt_d, 458), txt_d, fill=(12, 18, 32, 255), font=f_dato)

    # Subtitulos dinamicos de 3 palabras en el centro-bajo (zona de lectura natural)
    fuente_sub = cargar_fuente(66, True)
    palabras_upper = [p.upper() for p in palabras_grupo]
    espacio = 22
    anchos = []
    for p in palabras_upper:
        bb = draw.textbbox((0, 0), p, font=fuente_sub)
        anchos.append(bb[2] - bb[0])

    ancho_total = sum(anchos) + espacio * max(len(palabras_upper) - 1, 0)
    if ancho_total > 940:
        fuente_sub = cargar_fuente(52, True)
        anchos = []
        for p in palabras_upper:
            bb = draw.textbbox((0, 0), p, font=fuente_sub)
            anchos.append(bb[2] - bb[0])
        ancho_total = sum(anchos) + espacio * max(len(palabras_upper) - 1, 0)

    x_cursor = (1080 - ancho_total) // 2
    y_sub = 1210

    # Fondo pill oscuro detras del bloque de 3 palabras
    draw.rounded_rectangle(
        [(max(x_cursor - 34, 40), y_sub - 22), (min(x_cursor + ancho_total + 34, 1040), y_sub + 92)],
        radius=24,
        fill=(10, 15, 26, 215),
    )

    for idx_p, palabra in enumerate(palabras_upper):
        color = (255, 215, 64, 255) if idx_p == len(palabras_upper) - 1 else (255, 255, 255, 255)
        draw.text((x_cursor + 3, y_sub + 3), palabra, fill=(0, 0, 0, 255), font=fuente_sub)
        draw.text((x_cursor, y_sub), palabra, fill=color, font=fuente_sub)
        x_cursor += anchos[idx_p] + espacio

    # Barra de progreso dorada inferior
    draw.rectangle([(0, 1906), (1080, 1920)], fill=(30, 41, 59, 200))
    draw.rectangle(
        [(0, 1906), (int(1080 * progreso), 1920)], fill=(255, 215, 64, 255)
    )

    return np.array(lienzo)


def renderizar_video(datos: dict, pexels_key: str, historial: dict) -> None:
    log.info("Renderizando MP4 dinamico (8 cortes + subtitulos palabra por palabra)...")
    escenas = datos.get("escenas", [])
    hook_titulo = datos.get("hook_visual") or "NO IMPORTES SIN SABER ESTO"
    hook_cifra = datos.get("dato_cifra") or "-1.850 EUR EN ADUANAS"

    clips_finales = []
    recursos_abiertos = []
    archivos_limpiar = []
    usados_sesion = set()

    try:
        total_esc = max(len(escenas), 1)
        for idx, esc in enumerate(escenas):
            narration = (esc.get("narration") or "").strip()
            dato_sup = (esc.get("dato_pantalla") or "").strip()
            query = (esc.get("pexels_query") or "cargo ship container").strip()

            ruta_audio = f"voz_tmp_{idx}.mp3"
            sintetizar_voz_blindada(narration, ruta_audio)
            archivos_limpiar.append(ruta_audio)

            audio_clip = AudioFileClip(ruta_audio)
            recursos_abiertos.append(audio_clip)
            duracion = max(audio_clip.duration + 0.15, 2.0)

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

            # Alterna zoom in y zoom out rapido en cada corte para mayor dinamismo visual
            if idx % 2 == 0:
                vid_zoom = vid_sub.resize(
                    lambda t, d=duracion: 1.0 + 0.08 * (t / d)
                ).set_position("center")
            else:
                vid_zoom = vid_sub.resize(
                    lambda t, d=duracion: 1.08 - 0.08 * (t / d)
                ).set_position("center")

            progreso = (idx + 1) / total_esc
            es_hook = idx == 0
            es_cta = idx == len(escenas) - 1

            grupos_palabras = trocear_palabras_dinamicas(narration, duracion)
            capas_overlay = []
            for palabras_g, t_ini, t_dur in grupos_palabras:
                frame_np = crear_frame_dinamico(
                    palabras_grupo=palabras_g,
                    dato_superior=dato_sup,
                    progreso=progreso,
                    es_hook=es_hook,
                    hook_titulo=hook_titulo,
                    hook_cifra=hook_cifra,
                    es_cta=es_cta,
                )
                clip_ov = (
                    ImageClip(frame_np)
                    .set_start(t_ini)
                    .set_duration(t_dur)
                )
                capas_overlay.append(clip_ov)

            comp = CompositeVideoClip(
                [vid_zoom] + capas_overlay, size=(1080, 1920)
            ).set_audio(audio_clip)
            clips_finales.append(comp)

        video_completo = concatenate_videoclips(clips_finales, method="compose")
        video_completo.write_videofile(
            "video_final.mp4",
            fps=30,
            codec="libx264",
            audio_codec="aac",
            bitrate="4500k",
            preset="veryfast",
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
    tk_defecto = "Evita sobrecostes al importar de China #importacion #aduanas"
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

    log.info("Arrancando Agencia 360 (Modo Gancho Viral + Subtitulos Dinamicos)...")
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
