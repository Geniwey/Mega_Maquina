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
    """Lee metadatos_redes.json (si existe) y construye la descripción de TikTok."""
    if not os.path.exists(ruta_metadatos):
        print("AVISO: No se encontró metadatos_redes.json. Se usará texto por defecto.")
        return "Nuevo vídeo disponible. #fyp #actualidad #noticias"

    try:
        with open(ruta_metadatos, "r", encoding="utf-8") as f:
            datos = json.load(f)
    except Exception as e:
        print(f"AVISO: Error leyendo {ruta_metadatos} ({e}). Se usará texto por defecto.")
        return "Nuevo vídeo disponible. #fyp #actualidad #noticias"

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
        texto = " ".join(partes) if partes else "Nuevo vídeo disponible. #fyp"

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
        dominio = c.get("domain", ".tiktok.com")
        if not nombre or valor is None:
            continue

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


def subir_video_tiktok(video_path: str, caption: str, cookies: list[dict]) -> None:
    """Abre TikTok Studio con las cookies de sesión y publica el vídeo."""
    print(f"[1/4] Iniciando navegador con sesión de TikTok ({len(cookies)} cookies cargadas)...")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 900},
            locale="fr-FR",
        )
        context.add_cookies(cookies)
        page = context.new_page()

        print("[2/4] Abriendo TikTok Studio...")
        page.goto(
            "https://www.tiktok.com/tiktokstudio/upload?from=webapp",
            wait_until="domcontentloaded",
            timeout=60000,
        )
        time.sleep(5)

        if "/login" in page.url:
            print("ERROR: TikTok redirigió al login. Vuelve a exportar TIKTOK_COOKIES desde tu navegador.")
            browser.close()
            sys.exit(1)

        print(f"[3/4] Cargando archivo de vídeo ({os.path.basename(video_path)})...")
        try:
            input_file = page.locator('input[type="file"]').first
            input_file.wait_for(state="attached", timeout=30000)
            input_file.set_input_files(video_path)
        except PlaywrightTimeoutError:
            print("ERROR: No se encontró el selector de subida de archivo en TikTok Studio.")
            browser.close()
            sys.exit(1)

        try:
            editor = page.locator('div[contenteditable="true"]').first
            editor.wait_for(state="visible", timeout=90000)
            time.sleep(3)

            editor.click()
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            time.sleep(0.5)
            page.keyboard.insert_text(caption)
            print("      Descripción insertada correctamente.")
        except PlaywrightTimeoutError:
            print("AVISO: No se pudo editar la descripción automáticamente; se continuará con la publicación.")

        print("[4/4] Esperando validación del vídeo y publicando...")
        time.sleep(10)

        selector_boton = (
            'button[data-e2e="post_video_button"], '
            'button:has-text("Publier"), '
            'button:has-text("Publicar"), '
            'button:has-text("Post")'
        )

        boton_publicar = page.locator(selector_boton).last
        try:
            boton_publicar.wait_for(state="visible", timeout=60000)
            for _ in range(30):
                if boton_publicar.is_enabled():
                    break
                time.sleep(2)

            boton_publicar.click()
            print("      Botón de publicación pulsado. Esperando confirmación...")
            time.sleep(12)
        except PlaywrightTimeoutError:
            print("ERROR: El botón de publicar no estuvo disponible a tiempo.")
            browser.close()
            sys.exit(1)

        try:
            confirmar = page.locator(
                'button:has-text("Publier maintenant"), '
                'button:has-text("Publicar ahora"), '
                'button:has-text("Post now")'
            ).first
            if confirmar.is_visible(timeout=4000):
                confirmar.click()
                time.sleep(6)
        except Exception:
            pass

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
