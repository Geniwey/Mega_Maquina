import glob
import json
import os
import sys
import time
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError


def obtener_ruta_video() -> str:
    """Busca automáticamente el vídeo .mp4 generado más reciente en el repositorio."""
    ruta_env = os.getenv("VIDEO_PATH", "").strip()
    if ruta_env and os.path.exists(ruta_env):
        return os.path.abspath(ruta_env)

    nombres_prioritarios = [
        "video_final.mp4",
        "final.mp4",
        "reel.mp4",
        "short.mp4",
        "output.mp4",
    ]
    for nombre in nombres_prioritarios:
        if os.path.exists(nombre):
            return os.path.abspath(nombre)

    candidatos = [
        ruta
        for ruta in glob.glob("**/*.mp4", recursive=True)
        if not ruta.startswith((".git", "venv", ".venv", "env"))
    ]
    if not candidatos:
        print("ERROR: No se encontró ningún archivo .mp4 para subir a TikTok.")
        sys.exit(1)

    return os.path.abspath(max(candidatos, key=os.path.getmtime))


def construir_caption(ruta_metadatos: str = "metadatos_redes.json") -> str:
    """Lee metadatos_redes.json y construye la descripción de TikTok."""
    if not os.path.exists(ruta_metadatos):
        print("AVISO: No se encontró metadatos_redes.json. Se usará texto por defecto.")
        return "Claves sobre importación y logística internacional. #logistica #importacion #comercioexterior"

    try:
        with open(ruta_metadatos, "r", encoding="utf-8") as f:
            datos = json.load(f)
    except Exception as e:
        print(f"AVISO: Error leyendo {ruta_metadatos} ({e}). Se usará texto por defecto.")
        return "Claves sobre importación y logística internacional. #logistica #importacion #comercioexterior"

    bloque = datos.get("tiktok") if isinstance(datos.get("tiktok"), dict) else datos

    caption_directo = (
        bloque.get("tiktok_caption")
        or bloque.get("caption")
        or ""
    ).strip()

    if caption_directo:
        texto = caption_directo
    else:
        titulo = (bloque.get("titulo") or bloque.get("title") or "").strip()
        descripcion = (
            bloque.get("descripcion")
            or bloque.get("description")
            or ""
        ).strip()
        hashtags = bloque.get("hashtags") or ""
        if isinstance(hashtags, list):
            hashtags = " ".join(
                tag if str(tag).startswith("#") else f"#{tag}" for tag in hashtags
            )
        hashtags = str(hashtags).strip()

        partes = [p for p in [titulo, descripcion, hashtags] if p]
        texto = " ".join(partes) if partes else "Nuevo vídeo CIFDEF. #logistica #importacion"

    return texto[:2200]


def normalizar_cookies(raw_cookies_json: str) -> list[dict]:
    """Convierte el JSON exportado por Cookie-Editor al formato exacto de Playwright."""
    try:
        cookies_crudas = json.loads(raw_cookies_json)
    except json.JSONDecodeError as e:
        print(f"ERROR: El secreto TIKTOK_COOKIES no tiene un formato JSON válido: {e}")
        sys.exit(1)

    if not isinstance(cookies_crudas, list) or not cookies_crudas:
        print("ERROR: TIKTOK_COOKIES está vacío o no es una lista de cookies.")
        sys.exit(1)

    nombres_presentes = {str(c.get("name", "")) for c in cookies_crudas}
    if not ({"sessionid", "sid_tt", "sessionid_ss"} & nombres_presentes):
        print(
            "ERROR: Las cookies de TIKTOK_COOKIES no tienen sesión iniciada (falta 'sessionid'). "
            "Inicia sesión con @cifdeflogistics en https://www.tiktok.com/tiktokstudio/upload y vuelve a exportar."
        )
        sys.exit(1)

    mapa_samesite = {
        "no_restriction": "None",
        "none": "None",
        "lax": "Lax",
        "strict": "Strict",
    }

    cookies_limpias = []
    for c in cookies_crudas:
        nombre = c.get("name")
        valor = c.get("value")
        dominio = str(c.get("domain") or ".tiktok.com")
        if not nombre or valor is None:
            continue

        if c.get("hostOnly") is True and dominio.startswith("."):
            dominio = dominio.lstrip(".")

        samesite_raw = str(c.get("sameSite") or "Lax").lower()
        samesite = mapa_samesite.get(samesite_raw, "Lax")
        secure = bool(c.get("secure", True))
        if samesite == "None":
            secure = True

        cookie_pw = {
            "name": nombre,
            "value": str(valor),
            "domain": dominio,
            "path": c.get("path", "/"),
            "httpOnly": bool(c.get("httpOnly", False)),
            "secure": secure,
            "sameSite": samesite,
        }

        exp = c.get("expirationDate") or c.get("expires")
        if isinstance(exp, (int, float)) and exp > 0:
            cookie_pw["expires"] = int(exp)

        cookies_limpias.append(cookie_pw)

    return cookies_limpias


def cerrar_banners_cookies(page) -> None:
    """Cierra avisos de cookies si aparecen bloqueando la vista."""
    for texto in ("Aceptar todo", "Tout accepter", "Accept all", "Permitir todas"):
        try:
            btn = page.locator(f'button:has-text("{texto}")').first
            if btn.is_visible(timeout=1500):
                btn.click()
                time.sleep(1)
                return
        except Exception:
            continue


def localizar_input_archivo(page, timeout_seg: int = 35):
    """Busca input[type='file'] tanto en la página principal como dentro de iframes."""
    limite = time.time() + timeout_seg
    while time.time() < limite:
        for contexto in [page] + list(page.frames):
            try:
                loc = contexto.locator('input[type="file"]')
                if loc.count() > 0:
                    return loc.first, contexto
            except Exception:
                continue
        time.sleep(1.5)
    return None, None


def buscar_boton_visible(contexto, selectores: list[str]):
    """Devuelve el primer botón visible que coincida con alguno de los selectores."""
    for sel in selectores:
        try:
            elementos = contexto.locator(sel).all()
            for el in elementos:
                if el.is_visible():
                    return el
        except Exception:
            continue
    return None


STEALTH_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
window.chrome = { runtime: {}, loadTimes: function(){}, csi: function(){}, app: {} };
Object.defineProperty(navigator, 'languages', { get: () => ['es-ES', 'es', 'en-US', 'en'] });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
const getParameter = WebGLRenderingContext.prototype.getParameter;
WebGLRenderingContext.prototype.getParameter = function(parameter) {
    if (parameter === 37445) return 'Intel Inc.';
    if (parameter === 37446) return 'Intel Iris OpenGL Engine';
    return getParameter.apply(this, arguments);
};
"""


def subir_video_tiktok(video_path: str, caption: str, cookies: list[dict]) -> None:
    """Abre TikTok Studio con las cookies de sesión y publica el vídeo."""
    print(f"[1/4] Iniciando navegador con sesión de TikTok ({len(cookies)} cookies válidas)...")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-infobars",
                "--window-size=1366,900",
            ],
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/134.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 900},
            locale="es-ES",
            timezone_id="Europe/Madrid",
        )
        context.add_init_script(STEALTH_SCRIPT)
        context.add_cookies(cookies)
        page = context.new_page()

        print("[2/4] Abriendo TikTok Studio...")
        page.goto(
            "https://www.tiktok.com/tiktokstudio/upload?from=webapp",
            wait_until="domcontentloaded",
            timeout=60000,
        )
        time.sleep(7)
        cerrar_banners_cookies(page)
        print(f"      URL actual: {page.url}")

        if "/login" in page.url:
            print(
                "ERROR: TikTok redirigió al login. Exporta TIKTOK_COOKIES estando dentro de "
                "https://www.tiktok.com/tiktokstudio/upload con @cifdeflogistics iniciado."
            )
            browser.close()
            sys.exit(1)

        print(f"[3/4] Cargando archivo de vídeo ({os.path.basename(video_path)})...")
        input_file, marco_activo = localizar_input_archivo(page, timeout_seg=35)

        if not input_file:
            print("      Reintentando en ruta alternativa de creador...")
            page.goto(
                "https://www.tiktok.com/creator-center/upload",
                wait_until="domcontentloaded",
                timeout=60000,
            )
            time.sleep(6)
            cerrar_banners_cookies(page)
            input_file, marco_activo = localizar_input_archivo(page, timeout_seg=25)

        if not input_file:
            print(f"ERROR: No se encontró el selector de subida en TikTok Studio (URL: {page.url}).")
            browser.close()
            sys.exit(1)

        input_file.set_input_files(video_path)
        print("      Archivo cargado en TikTok Studio. Esperando editor...")

        editor_listo = False
        for contexto_ed in ([marco_activo, page] if marco_activo != page else [page]):
            try:
                editor = contexto_ed.locator('div[contenteditable="true"]').first
                editor.wait_for(state="visible", timeout=75000)
                time.sleep(3)
                editor.click()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                time.sleep(0.5)
                page.keyboard.insert_text(caption)
                print("      Descripción insertada correctamente.")
                editor_listo = True
                break
            except PlaywrightTimeoutError:
                continue

        if not editor_listo:
            print("AVISO: No se pudo editar la descripción automáticamente; se continuará con la publicación.")

        print("[4/4] Esperando validación del vídeo y publicando...")
        time.sleep(12)

        selectores_publicar = [
            'button[data-e2e="post_video_button"]',
            'button:has-text("Publicar")',
            'button:has-text("Publier")',
            'button:has-text("Post")',
        ]

        boton_publicar = None
        limite_btn = time.time() + 75
        while time.time() < limite_btn:
            for ctx in ([marco_activo, page] if marco_activo != page else [page]):
                candidato = buscar_boton_visible(ctx, selectores_publicar)
                if candidato and candidato.is_enabled():
                    boton_publicar = candidato
                    break
            if boton_publicar:
                break
            time.sleep(2)

        if not boton_publicar:
            print("ERROR: El botón de publicar no estuvo habilitado a tiempo en TikTok.")
            browser.close()
            sys.exit(1)

        boton_publicar.click()
        print("      Botón de publicación pulsado. Esperando confirmación...")
        time.sleep(10)

        for ctx in ([marco_activo, page] if marco_activo != page else [page]):
            confirmar = buscar_boton_visible(
                ctx,
                [
                    'button:has-text("Publicar ahora")',
                    'button:has-text("Publier maintenant")',
                    'button:has-text("Post now")',
                ],
            )
            if confirmar:
                confirmar.click()
                time.sleep(6)
                break

        print("ÉXITO: Vídeo enviado a TikTok correctamente.")
        browser.close()


def main():
    raw_cookies = os.getenv("TIKTOK_COOKIES", "").strip()
    if not raw_cookies:
        print("ERROR: Falta la variable de entorno TIKTOK_COOKIES en GitHub Secrets.")
        sys.exit(1)

    cookies = normalizar_cookies(raw_cookies)
    video_path = obtener_ruta_video()
    caption = construir_caption("metadatos_redes.json")
    subir_video_tiktok(video_path, caption, cookies)


if __name__ == "__main__":
    main()
