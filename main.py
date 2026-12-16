import asyncio
import datetime
import json
import logging
import math
import os
import random
import re
import subprocess
import sys
import wave
import edge_tts
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.Resampling.LANCZOS

from moviepy.editor import (
    AudioFileClip,
    CompositeAudioClip,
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
    "El timo del flete de 300 EUR desde China que acaba en 2.400 EUR en puerto",
    "Por que comprar en Incoterm CIF en Alibaba es regalar tu margen",
    "Como evitar pagar 150 EUR al dia de Demurrage cuando aduanas frena tu carga",
    "Los 3 datos de la factura comercial que hacen que aduanas bloquee tu palet",
    "FOB vs CIF: la trampa oculta que usan los transitarios asiaticos",
    "Cuanto pagas realmente de aranceles e IVA al importar a Espana",
    "Sin marcado CE real aduanas destruye tu mercancia: como verificarlo",
    "Como detectar en 2 minutos si un proveedor de Alibaba es intermediario",
    "Nunca pagues el 100% por adelantado a China sin inspeccion previa",
    "Grupaje maritimo LCL vs contenedor completo: cuando te clavan gastos",
    "El error con el codigo TARIC que te hace pagar el doble de arancel",
    "Que pasa si tu proveedor chino baja el valor de la factura para ahorrar IVA",
    "Seguro de carga ICC C vs ICC A: por que no cobras nada si se moja tu carga",
    "El documento Telex Release que si no pides deja tu mercancia atrapada",
    "Gastos THC y T3 en puerto espanol: la factura sorpresa en destino",
    "Como traer muestras desde China por avion sin que el courier te clave 90 EUR",
    "Incoterms EXW en China: por que aceptarlo te deja vendido en aduanas",
    "Control SOIVRE y sanidad: productos que jamas debes importar sin permiso",
    "Como calcular si un producto de China es rentable antes de invertir",
    "Etiquetado Made in China obligatorio: el fallo de 2 centimos que para un palet",
    "Que hacer si tu mercancia entra en circuito rojo en la aduana espanola",
    "Como negociar precio objetivo en Alibaba sin que bajen la calidad",
    "Diferencia entre representante aduanero y transitario: quien te defiende",
    "Importar electronica y baterias desde China: requisitos ADR y certificados",
    "Como evitar que te copien el producto en fabrica al pedir muestras",
    "Que es el EORI y por que sin este numero tu mercancia no sale de puerto",
    "Packing List mal hecho: el motivo numero uno de inspeccion fisica",
    "Como importar textiles y ropa sin bloqueo por etiquetado de composicion",
    "El truco de dividir envios en paquetes pequenos que ya detecta aduanas",
    "Cuando conviene traer por tren China-Europa frente a barco o avion",
    "Como calcular el coste puesto en almacen Landed Cost antes de comprar",
    "Que seguros exigir cuando compras en condiciones CIF o CIP",
    "Los 5 documentos obligatorios antes de que el barco salga de Shenzhen",
    "Como reclamar a un proveedor chino si la mercancia llega defectuosa",
    "Importar juguetes o productos infantiles: ensayos EN71 obligatorios",
    "Por que el precio EXW de Alibaba nunca es el precio real de compra",
    "Como ahorrar hasta un 22% consolidando carga de varios proveedores",
    "Aduanas en Canarias, Ceuta y Melilla: errores tipicos con el DUA",
    "Que pasa cuando el Bill of Lading llega tarde y el barco ya atraco",
    "Como validar certificados CE falsos que envian proveedores en PDF",
    "Errores al pagar por transferencia SWIFT vs Trade Assurance en Alibaba",
    "Checklist de 7 puntos antes de transferir el primer euro a Asia",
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
                    "tiktok_mensual": data.get("tiktok_mensual", {}),
                }
        except Exception:
            pass
    return {
        "pexels_video_ids": [],
        "pexels_photo_ids": [],
        "temas_usados": [],
        "tiktok_mensual": {},
    }


def guardar_historial(historial: dict) -> None:
    historial["pexels_video_ids"] = historial["pexels_video_ids"][-800:]
    historial["pexels_photo_ids"] = historial["pexels_photo_ids"][-800:]
    historial["temas_usados"] = historial["temas_usados"][-200:]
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
    datos.setdefault("comp_mal_label", "Sin Control (CIF)")
    datos.setdefault("comp_mal_valor", "3.200 EUR")
    datos.setdefault("comp_bien_label", "Metodo CIFDEF (FOB)")
    datos.setdefault("comp_bien_valor", "1.350 EUR")

    escenas = datos.get("escenas")
    if not isinstance(escenas, list) or len(escenas) < 6:
        escenas = [
            {
                "narration": "Si compras en China asi, vas a perder dinero en puerto.",
                "dato_pantalla": "ALERTA IMPORTADORES",
                "pexels_query": "cargo ship ocean aerial",
            },
            {
                "narration": "El proveedor te ofrece envio regalado para cerrar la venta.",
                "dato_pantalla": "FLETE BARATO = CEBO",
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
                "narration": "Tienes todo el sistema y plantillas en mi guia operativa.",
                "dato_pantalla": "GUIA PASO A PASO",
                "pexels_query": "port terminal sunset",
            },
            {
                "narration": "Comenta ADUANA ahora y te envio el enlace por privado.",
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
        (
            f"{datos['descripcion']}\n\n"
            f"Descarga la Guia Operativa de Importacion y Aduanas: {ENLACE_HOTMART}\n\n"
            "Tags: importar de china, aduanas espana, incoterms, comercio exterior"
        ),
    )

    datos.setdefault(
        "tiktok_caption",
        "Evita sobrecostes al importar de China #importardechina #aduanas",
    )
    datos.setdefault(
        "ig_reel_caption",
        (
            f"{datos['titulo']}\n\n"
            "Guarda este video antes de pagar a tu proveedor.\n"
            "Comenta ADUANA y te envio la guia completa por privado.\n"
            "#comercioexterior #importardechina #aduanas #logistica"
        ),
    )

    if not isinstance(datos.get("ig_post"), dict):
        datos["ig_post"] = {}
    datos["ig_post"].setdefault("titular", datos["titulo"].upper())
    datos["ig_post"].setdefault("subtitulo", "Compara antes de transferir:")
    datos["ig_post"].setdefault(
        "error_novato",
        "Pagar en CIF sin desglose de gastos portuarios ni revisar partida TARIC.",
    )
    datos["ig_post"].setdefault(
        "metodo_cifdef",
        "Negociar FOB, validar factura y calcular IVA + arancel antes de embarcar.",
    )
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
        "Protocolo ejecutivo CIFDEF para operaciones de comercio exterior",
    )
    if not isinstance(datos["linkedin_carrusel"].get("slides"), list):
        datos["linkedin_carrusel"]["slides"] = [
            {
                "titulo": "01. DIAGNOSTICO DE RIESGO",
                "kpi": "HASTA +38% DE SOBRECOSTE",
                "texto": "Los sobrecostes aparecen por delegar el control logistico en origen.",
            },
            {
                "titulo": "02. IMPACTO EN MARGEN",
                "kpi": "120-180 EUR / DIA EN PUERTO",
                "texto": "Cada dia de retencion aduanera erode el margen neto de la operacion.",
            },
            {
                "titulo": "03. PROTOCOLO OPERATIVO",
                "kpi": "CONTROL TOTAL EN ORIGEN",
                "texto": "Valida Incoterms, partida TARIC y certificados antes del embarque.",
            },
        ]

    datos.setdefault(
        "linkedin_story",
        (
            f"{datos['titulo']}\n\n"
            "En comercio exterior, anticiparse en origen ahorra miles de euros "
            "en retenciones y demoras portuarias.\n\n"
            f"Guia operativa completa y plantillas aqui: {ENLACE_HOTMART}\n\n"
            "#ComercioExterior #LogisticaInternacional #Importacion"
        ),
    )

    if not isinstance(datos.get("pinterest_pins"), list):
        datos["pinterest_pins"] = []

    return datos


def generar_contenido_ia(api_key: str, tema: str) -> dict:
    modelos = obtener_modelos_groq(api_key)
    prompt = f"""
Eres director creativo de contenidos virales y estratega SEO de CIFDEF (importaciones y aduanas).
Tema de hoy: "{tema}"
Producto a vender (Guia Operativa Importacion y Aduanas - 17 EUR): {ENLACE_HOTMART}

Genera un paquete omnicanal ULTRA DINAMICO, enfocado a retencion, SEO y conversion.
El guion de video tiene 8 micro-escenas de 9 a 12 palabras con cifras reales en euros y cierre en bucle invitando a comentar ADUANA.
Devuelve SOLO un JSON valido sin markdown:
{{
  "titulo": "Titulo SEO de alto CTR (max 65 caracteres)",
  "descripcion": "Resumen practico de 2 lineas con palabras clave de importacion",
  "hook_visual": "TITULAR DE CHOQUE EN 4-5 PALABRAS MAYUSCULAS",
  "dato_cifra": "-2.100 EUR EN PUERTO",
  "comp_mal_label": "Sin Control (CIF)",
  "comp_mal_valor": "3.400 EUR",
  "comp_bien_label": "Con Guia CIFDEF",
  "comp_bien_valor": "1.300 EUR",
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
      "narration": "Prueba de valor: tienes todo el sistema listo en la guia",
      "dato_pantalla": "GUIA + PLANTILLAS 17 EUR",
      "pexels_query": "port terminal sunset"
    }},
    {{
      "narration": "Comenta ADUANA ahora y te la envio antes de que pierdas dinero",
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
    "title": "Titulo SEO buscable con #Shorts (max 82 caracteres)",
    "description": "Descripcion SEO con palabras clave + enlace directo {ENLACE_HOTMART}"
  }},
  "tiktok_caption": "Gancho corto con 2 hashtags (ESTRICTAMENTE MENOS DE 80 CARACTERES)",
  "ig_reel_caption": "Copy viral para guardar + Comenta ADUANA y te paso la guia + hashtags SEO",
  "ig_post": {{
    "titular": "TITULAR DE INFOGRAFIA EN MAYUSCULAS (MAX 7 PALABRAS)",
    "subtitulo": "Guarda esta comparativa antes de importar:",
    "error_novato": "Frase corta sobre el error caro que comete la mayoria",
    "metodo_cifdef": "Frase corta sobre como lo resuelve el metodo CIFDEF",
    "puntos": [
      "1. Primer punto accionable con cifra",
      "2. Segundo punto accionable claro",
      "3. Tercer punto accionable claro"
    ],
    "caption": "Copy educativo para Instagram Feed con CTA ADUANA + hashtags"
  }},
  "linkedin_carrusel": {{
    "portada_titulo": "TITULO B2B DE ALTO IMPACTO",
    "portada_subtitulo": "Protocolo ejecutivo para responsables de compras e importadores",
    "slides": [
      {{"titulo": "01. EL RIESGO OCULTO", "kpi": "+35% SOBRECOSTE", "texto": "Explicacion ejecutiva de 22-30 palabras."}},
      {{"titulo": "02. IMPACTO EN CAJA", "kpi": "150 EUR/DIA DEMORA", "texto": "Explicacion ejecutiva de 22-30 palabras."}},
      {{"titulo": "03. PROTOCOLO CIFDEF", "kpi": "CONTROL EN ORIGEN", "texto": "Explicacion ejecutiva de 22-30 palabras."}}
    ]
  }},
  "linkedin_story": "Post ejecutivo B2B con gancho, 3 puntos clave y enlace {ENLACE_HOTMART}",
  "pinterest_pins": [
    {{
      "title": "Como importar de China a Espana sin sobrecostes en aduanas",
      "description": "Guia practica de comercio exterior: calcula aranceles, IVA, Incoterms FOB y evita retenciones aduaneras antes de pagar a tu proveedor.",
      "overlay_titulo": "EVITA SOBRECOSTES EN ADUANAS",
      "overlay_sub": "Guia practica de importacion CIFDEF"
    }},
    {{
      "title": "Checklist de importacion y documentos aduaneros obligatorios",
      "description": "Revisa factura comercial, packing list, codigo TARIC y marcado CE paso a paso para importar mercancia sin bloqueos en puerto.",
      "overlay_titulo": "CHECKLIST ANTES DE IMPORTAR",
      "overlay_sub": "3 pasos para pasar aduana sin multas"
    }},
    {{
      "title": "FOB vs CIF: como ahorrar hasta 2.000 EUR al importar contenedores",
      "description": "Descubre la diferencia real entre comprar FOB y CIF en Alibaba y controla los gastos portuarios en destino con nuestra plantilla.",
      "overlay_titulo": "AHORRA EN CADA IMPORTACION",
      "overlay_sub": "Calcula tu coste real puesto en almacen"
    }}
  ]
}}
"""

    for modelo in modelos:
        try:
            log.info(f"Generando guion viral y copies SEO con {modelo}...")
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
                    "max_tokens": 3600,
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
    """Genera 3 Pines SEO con 3 disenos editoriales distintos (1000x1500)."""
    os.makedirs("pines", exist_ok=True)
    pines_meta = datos.get("pinterest_pins", [])
    ig_puntos = datos.get("ig_post", {}).get("puntos") or [
        "1. Exige Incoterm FOB para controlar el flete.",
        "2. Verifica partida TARIC antes del embarque.",
        "3. Revisa factura comercial y Packing List.",
    ]

    for idx in range(3):
        info = pines_meta[idx] if idx < len(pines_meta) else {}
        tit = (info.get("overlay_titulo") or "EVITA SOBRECOSTES EN ADUANAS").upper()
        sub = info.get("overlay_sub") or "Guia practica de importacion CIFDEF"

        base = ajustar_imagen_fondo(fotos[idx % len(fotos)], 1000, 1500)
        overlay = Image.new("RGBA", (1000, 1500), (8, 15, 28, 175))
        comp = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(comp)

        # Cabecera comun de marca
        draw.rounded_rectangle([(60, 60), (360, 128)], radius=16, fill=(212, 168, 56))
        draw.text(
            (92, 75), "CIFDEF | GUIA", fill=(12, 20, 35), font=cargar_fuente(32, True)
        )

        if idx == 1:
            # Diseno Pin 2: Checklist Guardable de 3 pasos (alto CTR en Pinterest)
            f_tit = cargar_fuente(58, True)
            y = 195
            for linea in envolver_texto(draw, tit, f_tit, 880)[:3]:
                draw.text((60, y), linea, fill=(255, 255, 255), font=f_tit)
                y += 72
            y += 30
            f_pt = cargar_fuente(34, True)
            for p_txt in ig_puntos[:3]:
                draw.rounded_rectangle(
                    [(60, y), (940, y + 185)],
                    radius=22,
                    fill=(18, 30, 52),
                    outline=(212, 168, 56),
                    width=2,
                )
                py = y + 32
                for lp in envolver_texto(draw, p_txt, f_pt, 810)[:3]:
                    draw.text((95, py), lp, fill=(248, 250, 252), font=f_pt)
                    py += 44
                y += 215
        elif idx == 2:
            # Diseno Pin 3: Comparativa visual de ahorro en euros
            f_tit = cargar_fuente(58, True)
            y = 200
            for linea in envolver_texto(draw, tit, f_tit, 880)[:3]:
                draw.text((60, y), linea, fill=(255, 255, 255), font=f_tit)
                y += 72
            y += 40
            draw.rounded_rectangle(
                [(60, y), (940, y + 230)], radius=24, fill=(65, 20, 28)
            )
            draw.text(
                (95, y + 30),
                "SIN CONTROL EN ORIGEN:",
                fill=(252, 165, 165),
                font=cargar_fuente(30, True),
            )
            draw.text(
                (95, y + 85),
                datos.get("comp_mal_valor", "3.400 EUR"),
                fill=(255, 255, 255),
                font=cargar_fuente(66, True),
            )
            y += 265
            draw.rounded_rectangle(
                [(60, y), (940, y + 230)], radius=24, fill=(16, 62, 48)
            )
            draw.text(
                (95, y + 30),
                "CON PROTOCOLO CIFDEF:",
                fill=(110, 231, 183),
                font=cargar_fuente(30, True),
            )
            draw.text(
                (95, y + 85),
                datos.get("comp_bien_valor", "1.300 EUR"),
                fill=(255, 255, 255),
                font=cargar_fuente(66, True),
            )
        else:
            # Diseno Pin 1: Portada Editorial Hero
            f_tit = cargar_fuente(68, True)
            y = 480
            for linea in envolver_texto(draw, tit, f_tit, 870)[:4]:
                draw.text((65, y), linea, fill=(255, 255, 255), font=f_tit)
                y += 86
            draw.rectangle([(65, y + 20), (300, y + 32)], fill=(212, 168, 56))
            f_sub = cargar_fuente(38, False)
            for linea in envolver_texto(draw, sub, f_sub, 870)[:3]:
                y += 55
                draw.text((65, y), linea, fill=(225, 232, 240), font=f_sub)

        draw.rounded_rectangle([(60, 1290), (940, 1405)], radius=24, fill=(212, 168, 56))
        draw.text(
            (195, 1326),
            "DESCARGAR GUIA OPERATIVA ->",
            fill=(12, 20, 35),
            font=cargar_fuente(36, True),
        )

        comp.save(f"pines/pin_{idx+1}.jpg", quality=92)
        log.info(f"Pin SEO {idx+1} generado con diseno nativo.")


def fabricar_post_ig(datos: dict, foto: str) -> None:
    """Infografia editorial VS para maximizar guardados en Instagram Feed."""
    ig = datos.get("ig_post", {})
    titular = (ig.get("titular") or "3 ERRORES QUE BLOQUEAN TU IMPORTACION").upper()
    subtitulo = ig.get("subtitulo") or "Guarda esta comparativa antes de pagar:"
    err_txt = ig.get("error_novato") or "Comprar CIF sin calcular gastos en puerto."
    ok_txt = ig.get("metodo_cifdef") or "Exigir FOB y revisar factura y TARIC antes."

    base = ajustar_imagen_fondo(foto, 1080, 1350)
    overlay = Image.new("RGBA", (1080, 1350), (10, 17, 32, 195))
    comp = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(comp)

    draw.rounded_rectangle([(65, 58), (345, 120)], radius=14, fill=(212, 168, 56))
    draw.text(
        (92, 72), "CIFDEF | ANALISIS", fill=(10, 17, 32), font=cargar_fuente(28, True)
    )
    draw.text(
        (735, 74), "GUARDAR POST 📌", fill=(212, 168, 56), font=cargar_fuente(28, True)
    )

    f_tit = cargar_fuente(56, True)
    y = 175
    for linea in envolver_texto(draw, titular, f_tit, 950)[:3]:
        draw.text((65, y), linea, fill=(255, 255, 255), font=f_tit)
        y += 70

    f_sub = cargar_fuente(33, False)
    y += 12
    for linea in envolver_texto(draw, subtitulo, f_sub, 950)[:2]:
        draw.text((65, y), linea, fill=(212, 168, 56), font=f_sub)
        y += 44

    # Tarjeta Roja: Lo que hace el 90%
    y += 30
    draw.rounded_rectangle(
        [(65, y), (1015, y + 290)],
        radius=24,
        fill=(55, 20, 28),
        outline=(239, 68, 68),
        width=3,
    )
    draw.text(
        (100, y + 28),
        "❌ LO QUE HACE EL 90% (PIERDE MARGEN)",
        fill=(252, 165, 165),
        font=cargar_fuente(30, True),
    )
    py = y + 85
    f_box = cargar_fuente(35, True)
    for l_err in envolver_texto(draw, err_txt, f_box, 880)[:3]:
        draw.text((100, py), l_err, fill=(255, 255, 255), font=f_box)
        py += 48

    # Tarjeta Verde/Dorada: Protocolo CIFDEF
    y += 325
    draw.rounded_rectangle(
        [(65, y), (1015, y + 290)],
        radius=24,
        fill=(16, 52, 44),
        outline=(52, 211, 153),
        width=3,
    )
    draw.text(
        (100, y + 28),
        "✅ PROTOCOLO CIFDEF (CONTROLA TODO)",
        fill=(110, 231, 183),
        font=cargar_fuente(30, True),
    )
    py = y + 85
    for l_ok in envolver_texto(draw, ok_txt, f_box, 880)[:3]:
        draw.text((100, py), l_ok, fill=(255, 255, 255), font=f_box)
        py += 48

    draw.rounded_rectangle(
        [(65, 1175), (1015, 1270)], radius=20, fill=(212, 168, 56)
    )
    draw.text(
        (145, 1204),
        'COMENTA "ADUANA" Y TE ENVIO LA GUIA',
        fill=(10, 17, 32),
        font=cargar_fuente(33, True),
    )

    comp.save("ig_post_estatico.jpg", quality=93)
    log.info("Infografia comparativa IG generada (1080x1350).")


def fabricar_pdf_linkedin(datos: dict, fotos: list[str]) -> None:
    """Carrusel PDF B2B ejecutivo de 6 diapositivas con KPIs."""
    car = datos.get("linkedin_carrusel", {})
    p_tit = (
        car.get("portada_titulo")
        or datos.get("titulo", "CLAVES DE IMPORTACION")
    ).upper()
    p_sub = (
        car.get("portada_subtitulo")
        or "Protocolo ejecutivo CIFDEF para operaciones internacionales"
    )
    slides_data = car.get("slides") or []
    puntos_check = datos.get("ig_post", {}).get("puntos") or [
        "1. Validar Incoterm FOB/FCA antes de emitir pago.",
        "2. Confirmar partida arancelaria TARIC y certificados.",
        "3. Auditar factura comercial y Packing List.",
    ]

    paginas = []

    # Slide 1: Portada
    base0 = ajustar_imagen_fondo(fotos[0], 1080, 1350)
    ov0 = Image.new("RGBA", (1080, 1350), (11, 20, 38, 200))
    s0 = Image.alpha_composite(base0.convert("RGBA"), ov0).convert("RGB")
    d0 = ImageDraw.Draw(s0)
    d0.rounded_rectangle([(70, 75), (380, 140)], radius=14, fill=(212, 168, 56))
    d0.text(
        (100, 90), "CIFDEF | B2B", fill=(11, 20, 38), font=cargar_fuente(32, True)
    )
    d0.text(
        (910, 92), "01 / 06", fill=(212, 168, 56), font=cargar_fuente(28, True)
    )
    y = 350
    f_pt = cargar_fuente(62, True)
    for l in envolver_texto(d0, p_tit, f_pt, 940)[:4]:
        d0.text((70, y), l, fill=(255, 255, 255), font=f_pt)
        y += 80
    d0.rectangle([(70, y + 20), (310, y + 32)], fill=(212, 168, 56))
    y += 65
    f_ps = cargar_fuente(35, False)
    for l in envolver_texto(d0, p_sub, f_ps, 940)[:3]:
        d0.text((70, y), l, fill=(220, 228, 238), font=f_ps)
        y += 48
    d0.text(
        (70, 1210),
        "Desliza para ver el analisis operativo ->",
        fill=(212, 168, 56),
        font=cargar_fuente(34, True),
    )
    paginas.append(s0)

    # Slides 2, 3, 4: Desarrollo con KPI destacado
    for i, sl in enumerate(slides_data[:3]):
        s = Image.new("RGB", (1080, 1350), (14, 24, 44))
        d = ImageDraw.Draw(s)
        d.rectangle([(0, 0), (1080, 18)], fill=(212, 168, 56))
        d.text(
            (75, 85),
            f"CIFDEF | ANALISIS OPERATIVO",
            fill=(212, 168, 56),
            font=cargar_fuente(28, True),
        )
        d.text(
            (910, 85),
            f"0{i+2} / 06",
            fill=(148, 163, 184),
            font=cargar_fuente(28, True),
        )
        y = 200
        f_st = cargar_fuente(52, True)
        for l in envolver_texto(d, (sl.get("titulo") or "").upper(), f_st, 930)[:2]:
            d.text((75, y), l, fill=(255, 255, 255), font=f_st)
            y += 68

        kpi = (sl.get("kpi") or "IMPACTO DIRECTO EN MARGEN").upper()
        d.rounded_rectangle(
            [(75, y + 25), (1005, y + 115)], radius=18, fill=(26, 42, 72)
        )
        d.text(
            (105, y + 50),
            f"DATO CLAVE: {kpi}",
            fill=(255, 215, 64),
            font=cargar_fuente(32, True),
        )

        y += 165
        f_tx = cargar_fuente(39, False)
        for l in envolver_texto(d, sl.get("texto") or "", f_tx, 930)[:6]:
            d.text((75, y), l, fill=(230, 236, 245), font=f_tx)
            y += 58

        d.text(
            (75, 1230),
            "CIFDEF Logistics - Comercio Exterior y Aduanas",
            fill=(148, 163, 184),
            font=cargar_fuente(26, False),
        )
        paginas.append(s)

    # Slide 5: Checklist Ejecutivo
    s5 = Image.new("RGB", (1080, 1350), (14, 24, 44))
    d5 = ImageDraw.Draw(s5)
    d5.rectangle([(0, 0), (1080, 18)], fill=(212, 168, 56))
    d5.text(
        (75, 85),
        "CHECKLIST DE CONTROL PREVIO",
        fill=(212, 168, 56),
        font=cargar_fuente(28, True),
    )
    d5.text(
        (910, 85), "05 / 06", fill=(148, 163, 184), font=cargar_fuente(28, True)
    )
    y = 210
    for pt in puntos_check[:3]:
        d5.rounded_rectangle(
            [(75, y), (1005, y + 210)], radius=22, fill=(22, 36, 62)
        )
        py = y + 38
        for lp in envolver_texto(d5, pt, cargar_fuente(36, True), 860)[:3]:
            d5.text((110, py), lp, fill=(255, 255, 255), font=cargar_fuente(36, True))
            py += 48
        y += 245
    paginas.append(s5)

    # Slide 6: Cierre Conversion
    sc = Image.new("RGB", (1080, 1350), (11, 20, 38))
    dc = ImageDraw.Draw(sc)
    dc.text(
        (910, 85), "06 / 06", fill=(212, 168, 56), font=cargar_fuente(28, True)
    )
    dc.rounded_rectangle(
        [(75, 240), (1005, 1020)], radius=28, fill=(22, 36, 62)
    )
    dc.text(
        (125, 310),
        "BLINDA TUS IMPORTACIONES HOY",
        fill=(212, 168, 56),
        font=cargar_fuente(30, True),
    )
    y = 400
    f_cta = cargar_fuente(48, True)
    for l in envolver_texto(
        dc, "Guia Operativa de Importacion y Aduanas + Plantillas", f_cta, 830
    ):
        dc.text((125, y), l, fill=(255, 255, 255), font=f_cta)
        y += 64
    dc.text(
        (125, y + 25),
        "✓ Calculadora de aranceles e IVA",
        fill=(226, 232, 240),
        font=cargar_fuente(32, False),
    )
    dc.text(
        (125, y + 75),
        "✓ Protocolo anti-sobrecostes CIF / FOB",
        fill=(226, 232, 240),
        font=cargar_fuente(32, False),
    )
    dc.rounded_rectangle(
        [(125, 820), (955, 925)], radius=20, fill=(212, 168, 56)
    )
    dc.text(
        (195, 854),
        "ACCEDE DESDE EL ENLACE DEL POST",
        fill=(11, 20, 38),
        font=cargar_fuente(33, True),
    )
    paginas.append(sc)

    paginas[0].save(
        "linkedin_carrusel.pdf",
        save_all=True,
        append_images=paginas[1:],
        resolution=150.0,
    )
    log.info("PDF LinkedIn ejecutivo generado (6 diapositivas).")


async def _tts_async(
    texto: str, ruta_mp3: str, voz: str, rate: str, pitch: str
) -> None:
    comunicador = edge_tts.Communicate(texto, voice=voz, rate=rate, pitch=pitch)
    await comunicador.save(ruta_mp3)


def sintetizar_voz_blindada(texto: str, ruta_mp3: str) -> None:
    intentos = [
        ("es-ES-AlvaroNeural", "+18%", "+2Hz"),
        ("es-ES-AlvaroNeural", "+14%", "+0Hz"),
        ("es-ES-ElviraNeural", "+15%", "+0Hz"),
    ]
    for voz, rate, pitch in intentos:
        try:
            asyncio.run(_tts_async(texto, ruta_mp3, voz, rate, pitch))
            if os.path.exists(ruta_mp3) and os.path.getsize(ruta_mp3) > 1000:
                return
        except Exception as e:
            log.warning(f"Reintentando TTS ({voz}): {e}")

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


def generar_cama_sonora_wav(duracion_seg: float, ruta_wav: str) -> bool:
    """Sintetiza impacto grave inicial + pulso ambiental sutil sin red."""
    try:
        sr = 24000
        n = int(max(duracion_seg, 1.0) * sr)
        t = np.linspace(0, duracion_seg, n, endpoint=False)

        # Acorde ambiental grave (Do menor / Sol) muy suave
        pad = (
            0.35 * np.sin(2 * np.pi * 65.41 * t)
            + 0.25 * np.sin(2 * np.pi * 98.00 * t)
            + 0.20 * np.sin(2 * np.pi * 130.81 * t)
        )
        # Pulso ritmico sutil cada 0.52s
        pulso = 0.5 + 0.5 * np.sin(2 * np.pi * 1.92 * t)
        senal = pad * (0.4 + 0.6 * pulso) * 0.045

        # Golpe grave de atencion en los primeros 0.35s
        n_hit = min(int(0.35 * sr), n)
        th = np.linspace(0, 0.35, n_hit, endpoint=False)
        freq_sweep = 110.0 * np.exp(-6.0 * th) + 38.0
        hit = np.sin(2 * np.pi * freq_sweep * th) * np.exp(-7.5 * th) * 0.22
        senal[:n_hit] += hit

        # Fade out final de 0.4s
        n_fade = min(int(0.4 * sr), n)
        senal[-n_fade:] *= np.linspace(1.0, 0.0, n_fade)

        pcm = np.clip(senal * 32767, -32768, 32767).astype(np.int16)
        with wave.open(ruta_wav, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        return True
    except Exception as e:
        log.warning(f"No se pudo generar cama sonora ({e}), usando solo voz.")
        return False


def trocear_karaoke_palabra_a_palabra(
    texto: str, duracion_total: float
) -> list[tuple[list[str], int, float, float]]:
    """Genera estados palabra por palabra en bloques de 3 palabras."""
    palabras = [p for p in str(texto).split() if p]
    if not palabras:
        return [(["CIFDEF"], 0, 0.0, duracion_total)]

    pesos = [max(len(w), 2) for w in palabras]
    peso_total = max(sum(pesos), 1)

    eventos = []
    t_actual = 0.0
    for idx_global, palabra in enumerate(palabras):
        bloque_idx = (idx_global // 3) * 3
        grupo = palabras[bloque_idx : bloque_idx + 3]
        pos_en_grupo = idx_global - bloque_idx

        if idx_global == len(palabras) - 1:
            dur = max(duracion_total - t_actual, 0.16)
        else:
            dur = max((pesos[idx_global] / peso_total) * duracion_total, 0.16)
        eventos.append((grupo, pos_en_grupo, t_actual, dur))
        t_actual += dur
    return eventos


def crear_vineta_cinematografica() -> np.ndarray:
    """Capa RGBA precalculada para dar contraste de cine al video stock."""
    lienzo = Image.new("RGBA", (1080, 1920), (8, 14, 26, 48))
    draw = ImageDraw.Draw(lienzo)
    for i in range(18):
        alpha_top = int(165 * (1 - i / 18))
        draw.rectangle(
            [(0, i * 24), (1080, (i + 1) * 24)], fill=(6, 10, 20, alpha_top)
        )
    for i in range(28):
        alpha_bot = int(205 * (i / 28))
        y0 = 1040 + i * 32
        draw.rectangle([(0, y0), (1080, y0 + 32)], fill=(6, 10, 20, alpha_bot))
    return np.array(lienzo)


def crear_frame_dinamico(
    palabras_grupo: list[str],
    indice_activo: int,
    dato_superior: str,
    progreso: float,
    modo_escena: str,
    datos: dict,
) -> np.ndarray:
    lienzo = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(lienzo)

    # Pastilla de marca superior
    draw.rounded_rectangle(
        [(325, 86), (755, 140)], radius=24, fill=(10, 18, 34, 225)
    )
    draw.text(
        (366, 99),
        "CIFDEF | ADUANAS PRO",
        fill=(255, 215, 64, 255),
        font=cargar_fuente(25, True),
    )

    if modo_escena == "hook":
        hook_titulo = datos.get("hook_visual") or "NO IMPORTES SIN SABER ESTO"
        hook_cifra = datos.get("dato_cifra") or "-2.100 EUR EN ADUANAS"
        draw.rounded_rectangle(
            [(68, 220), (1012, 625)],
            radius=28,
            fill=(12, 19, 36, 242),
            outline=(239, 68, 68, 255),
            width=5,
        )
        draw.rounded_rectangle(
            [(102, 248), (520, 304)], radius=14, fill=(220, 38, 38, 255)
        )
        draw.text(
            (126, 261),
            "ERROR QUE CUESTA DINERO",
            fill=(255, 255, 255, 255),
            font=cargar_fuente(25, True),
        )
        f_hk = cargar_fuente(54, True)
        y_hk = 330
        for linea in envolver_texto(draw, hook_titulo.upper(), f_hk, 865)[:2]:
            draw.text((102, y_hk), linea, fill=(255, 255, 255, 255), font=f_hk)
            y_hk += 66

        draw.rounded_rectangle(
            [(102, 505), (978, 588)], radius=18, fill=(255, 215, 64, 255)
        )
        f_cf = cargar_fuente(42, True)
        bbox_c = draw.textbbox((0, 0), hook_cifra.upper(), font=f_cf)
        xc = (1080 - (bbox_c[2] - bbox_c[0])) // 2
        draw.text(
            (xc, 523), hook_cifra.upper(), fill=(12, 18, 32, 255), font=f_cf
        )

    elif modo_escena == "comparativa":
        # Grafico visual de barras comparando perdida vs ahorro
        draw.rounded_rectangle(
            [(85, 250), (995, 610)],
            radius=26,
            fill=(12, 20, 38, 238),
            outline=(212, 168, 56, 255),
            width=3,
        )
        draw.text(
            (125, 282),
            "COSTE REAL DE LA OPERACION",
            fill=(212, 168, 56, 255),
            font=cargar_fuente(28, True),
        )
        lbl_mal = datos.get("comp_mal_label", "Sin Control (CIF)")
        val_mal = datos.get("comp_mal_valor", "3.400 EUR")
        draw.text(
            (125, 345),
            f"{lbl_mal}: {val_mal}",
            fill=(252, 165, 165, 255),
            font=cargar_fuente(30, True),
        )
        draw.rounded_rectangle(
            [(125, 390), (945, 434)], radius=12, fill=(220, 38, 38, 255)
        )

        lbl_bien = datos.get("comp_bien_label", "Metodo CIFDEF")
        val_bien = datos.get("comp_bien_valor", "1.300 EUR")
        draw.text(
            (125, 462),
            f"{lbl_bien}: {val_bien}",
            fill=(110, 231, 183, 255),
            font=cargar_fuente(30, True),
        )
        draw.rounded_rectangle(
            [(125, 508), (470, 552)], radius=12, fill=(16, 185, 129, 255)
        )

    elif modo_escena == "producto":
        # Tarjeta 3D visual de la Guia de 17 EUR
        draw.rounded_rectangle(
            [(145, 225), (935, 665)],
            radius=28,
            fill=(14, 24, 44, 244),
            outline=(255, 215, 64, 255),
            width=4,
        )
        draw.rounded_rectangle(
            [(185, 260), (625, 314)], radius=12, fill=(255, 215, 64, 255)
        )
        draw.text(
            (208, 272),
            "SISTEMA + PLANTILLAS (17 EUR)",
            fill=(12, 20, 35, 255),
            font=cargar_fuente(24, True),
        )
        draw.text(
            (185, 342),
            "GUIA IMPORTACION",
            fill=(255, 255, 255, 255),
            font=cargar_fuente(48, True),
        )
        draw.text(
            (185, 402),
            "Y ADUANAS CIFDEF",
            fill=(255, 215, 64, 255),
            font=cargar_fuente(48, True),
        )
        draw.text(
            (185, 482),
            "✓ Calculadora aranceles e IVA real",
            fill=(226, 232, 240, 255),
            font=cargar_fuente(28, False),
        )
        draw.text(
            (185, 528),
            "✓ Clausulas anti-estafa Alibaba / CIF",
            fill=(226, 232, 240, 255),
            font=cargar_fuente(28, False),
        )
        draw.text(
            (185, 574),
            "✓ Checklist despacho sin retenciones",
            fill=(226, 232, 240, 255),
            font=cargar_fuente(28, False),
        )

    elif modo_escena == "cta":
        draw.rounded_rectangle(
            [(110, 260), (970, 585)],
            radius=28,
            fill=(12, 20, 38, 242),
            outline=(255, 215, 64, 255),
            width=4,
        )
        draw.text(
            (225, 305),
            "RECIBE EL ENLACE AHORA",
            fill=(255, 215, 64, 255),
            font=cargar_fuente(34, True),
        )
        draw.rounded_rectangle(
            [(165, 375), (915, 470)], radius=20, fill=(255, 215, 64, 255)
        )
        draw.text(
            (255, 402),
            'COMENTA "ADUANA" 👇',
            fill=(12, 18, 32, 255),
            font=cargar_fuente(44, True),
        )
        draw.text(
            (245, 505),
            "O accede directo en el link de la bio",
            fill=(226, 232, 240, 255),
            font=cargar_fuente(30, False),
        )

    elif dato_superior:
        f_dato = cargar_fuente(36, True)
        txt_d = dato_superior.upper()
        bbox_d = draw.textbbox((0, 0), txt_d, font=f_dato)
        w_d = min((bbox_d[2] - bbox_d[0]) + 76, 940)
        x_d = (1080 - w_d) // 2
        draw.rounded_rectangle(
            [(x_d, 435), (x_d + w_d, 512)],
            radius=20,
            fill=(255, 215, 64, 248),
        )
        x_txt_d = (1080 - (bbox_d[2] - bbox_d[0])) // 2
        draw.text((x_txt_d, 454), txt_d, fill=(12, 18, 32, 255), font=f_dato)

    # Subtitulos Karaoke palabra por palabra con pastilla activa dorada
    fuente_sub = cargar_fuente(64, True)
    palabras_upper = [p.upper() for p in palabras_grupo]
    espacio = 26
    anchos = []
    for p in palabras_upper:
        bb = draw.textbbox((0, 0), p, font=fuente_sub)
        anchos.append(bb[2] - bb[0])

    ancho_total = sum(anchos) + espacio * max(len(palabras_upper) - 1, 0)
    if ancho_total > 900:
        fuente_sub = cargar_fuente(50, True)
        anchos = []
        for p in palabras_upper:
            bb = draw.textbbox((0, 0), p, font=fuente_sub)
            anchos.append(bb[2] - bb[0])
        ancho_total = sum(anchos) + espacio * max(len(palabras_upper) - 1, 0)

    x_cursor = (1080 - ancho_total) // 2
    y_sub = 1210

    draw.rounded_rectangle(
        [
            (max(x_cursor - 38, 35), y_sub - 24),
            (min(x_cursor + ancho_total + 38, 1045), y_sub + 94),
        ],
        radius=26,
        fill=(8, 13, 24, 225),
    )

    for idx_p, palabra in enumerate(palabras_upper):
        w_p = anchos[idx_p]
        if idx_p == indice_activo:
            draw.rounded_rectangle(
                [(x_cursor - 12, y_sub - 10), (x_cursor + w_p + 12, y_sub + 78)],
                radius=14,
                fill=(255, 215, 64, 255),
            )
            draw.text(
                (x_cursor, y_sub),
                palabra,
                fill=(10, 16, 28, 255),
                font=fuente_sub,
            )
        else:
            draw.text(
                (x_cursor + 3, y_sub + 3),
                palabra,
                fill=(0, 0, 0, 255),
                font=fuente_sub,
            )
            draw.text(
                (x_cursor, y_sub),
                palabra,
                fill=(255, 255, 255, 255),
                font=fuente_sub,
            )
        x_cursor += w_p + espacio

    # Barra de progreso inferior
    draw.rectangle([(0, 1906), (1080, 1920)], fill=(30, 41, 59, 210))
    draw.rectangle(
        [(0, 1906), (int(1080 * progreso), 1920)], fill=(255, 215, 64, 255)
    )

    return np.array(lienzo)


def renderizar_video(datos: dict, pexels_key: str, historial: dict) -> None:
    log.info("Renderizando MP4 dinamico (8 cortes + karaoke + cama sonora)...")
    escenas = datos.get("escenas", [])
    clips_finales = []
    recursos_abiertos = []
    archivos_limpiar = []
    usados_sesion = set()

    vineta_np = crear_vineta_cinematografica()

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
            duracion = max(audio_clip.duration + 0.12, 1.9)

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

            if idx % 2 == 0:
                vid_zoom = vid_sub.resize(
                    lambda t, d=duracion: 1.0 + 0.08 * (t / d)
                ).set_position("center")
            else:
                vid_zoom = vid_sub.resize(
                    lambda t, d=duracion: 1.08 - 0.08 * (t / d)
                ).set_position("center")

            vineta_clip = ImageClip(vineta_np).set_duration(duracion)

            if idx == 0:
                modo = "hook"
            elif idx in (2, 4):
                modo = "comparativa"
            elif idx == len(escenas) - 2:
                modo = "producto"
            elif idx == len(escenas) - 1:
                modo = "cta"
            else:
                modo = "dato"

            progreso = (idx + 1) / total_esc
            eventos_karaoke = trocear_karaoke_palabra_a_palabra(narration, duracion)
            capas_overlay = [vineta_clip]

            for palabras_g, idx_act, t_ini, t_dur in eventos_karaoke:
                frame_np = crear_frame_dinamico(
                    palabras_grupo=palabras_g,
                    indice_activo=idx_act,
                    dato_superior=dato_sup,
                    progreso=progreso,
                    modo_escena=modo,
                    datos=datos,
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

        # Mezclar cama sonora ambiental sutil si se genera con exito
        ruta_cama = "cama_sonora_tmp.wav"
        archivos_limpiar.append(ruta_cama)
        if generar_cama_sonora_wav(video_completo.duration, ruta_cama):
            cama_clip = AudioFileClip(ruta_cama).set_duration(
                video_completo.duration
            )
            recursos_abiertos.append(cama_clip)
            audio_mezclado = CompositeAudioClip([video_completo.audio, cama_clip])
            video_completo = video_completo.set_audio(audio_mezclado)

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
    tk_defecto = "Evita sobrecostes al importar de China #importardechina #aduanas"
    tk = " ".join((datos.get("tiktok_caption") or tk_defecto).split())
    if len(tk) > 84:
        tk = tk[:84].rsplit(" ", 1)[0]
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

    log.info("Arrancando Agencia 360 Pro (Frecuencia Full + SEO + Karaoke)...")
    historial = cargar_historial()
    tema = seleccionar_tema_nuevo(historial)
    log.info(f"Tema seleccionado hoy: {tema}")

    datos = generar_contenido_ia(groq_key, tema)

    log.info("Fabricando Pines SEO, Infografia IG y PDF LinkedIn B2B...")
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
