import glob
import json
import os
import sys
import time
import urllib.parse
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError


def limpiar_enlace(url: str) -> str:
    """Elimina redirecciones de Google Search si el enlace viene envuelto."""
    url = (url or "").strip()
    if "google.com/search" in url and "q=" in url:
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        destino = params.get("q", [""])[0].strip()
        if destino.startswith("http"):
            return destino
    return url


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
        print("ERROR: No se encontró ningún archivo .mp4 para subir a Pinterest.")
        sys.exit(1)

    return os.path.abspath(max(candidatos, key=os.path.getmtime))


def construir_datos_pin(ruta_metadatos: str = "metadatos_redes.json") -> dict:
    """Lee metadatos_redes.json y prepara título, descripción, enlace y tablero."""
    enlace_defecto = limpiar_enlace(
        os.getenv("PINTEREST_LINK", "https://pay.hotmart.com/S107833203M?checkoutMode=10")
    )
    tablero_defecto = os.getenv("PINTEREST_BOARD", "importación").strip()

    if not os.path.exists(ruta_metadatos):
        print("AVISO: No se encontró metadatos_redes.json. Se usarán datos por defecto.")
        return {
            "titulo": "Importación y logística internacional | CIFDEF",
            "descripcion": "Claves prácticas sobre importaciones, aduanas y comercio exterior. #importacion #logistica #comercioexterior",
            "enlace": enlace_defecto,
            "tablero": tablero_defecto,
        }

    try:
        with open(ruta_metadatos, "r", encoding="utf-8") as f:
            datos = json.load(f)
    except Exception as e:
        print(f"AVISO: Error leyendo {ruta_metadatos} ({e}). Se usarán datos por defecto.")
        return {
            "titulo": "Importación y logística internacional | CIFDEF",
            "descripcion": "Claves prácticas sobre importaciones, aduanas y comercio exterior. #importacion #logistica #comercioexterior",
            "enlace": enlace_defecto,
            "tablero": tablero_defecto,
        }

    bloque = datos.get("pinterest") if isinstance(datos.get("pinterest"), dict) else datos

    titulo = (bloque.get("titulo") or bloque.get("title") or "Nuevo vídeo CIFDEF").strip()
    descripcion = (
        bloque.get("pinterest_description")
        or bloque.get("descripcion")
        or bloque.get("description")
        or ""
    ).strip()

    hashtags = bloque.get("hashtags") or ""
    if isinstance(hashtags, list):
        hashtags = " ".join(
            tag if str(tag).startswith("#") else f"#{tag}" for tag in hashtags
        )
    hashtags = str(hashtags).strip()

    if hashtags and hashtags not in descripcion:
        descripcion = f"{descripcion}\n\n{hashtags}".strip()

    if not descripcion:
        descripcion = "Claves prácticas sobre importaciones, aduanas y logística internacional. #comercioexterior #logistica"

    enlace_bruto = bloque.get("enlace") or bloque.get("link") or enlace_defecto
    enlace = limpiar_enlace(enlace_bruto)
    tablero = (bloque.get("tablero") or bloque.get("board") or tablero_defecto).strip()

    return {
        "titulo": titulo[:100],
        "descripcion": descripcion[:750],
        "enlace": enlace,
        "tablero": tablero,
    }


def normalizar_cookies(raw_cookies_json: str) -> list[dict]:
    """Convierte el JSON exportado por Cookie-Editor al formato exacto de Playwright."""
    try:
        cookies_crudas = json.loads(raw_cookies_json)
    except json.JSONDecodeError as e:
        print(f"ERROR: El secreto PINTEREST_COOKIES no tiene un formato JSON válido: {e}")
        sys.exit(1)

    if not isinstance(cookies_crudas, list) or not cookies_crudas:
        print("ERROR: PINTEREST_COOKIES está vacío o no es una lista de cookies.")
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
        dominio = c.get("domain", ".pinterest.com")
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


def buscar_elemento_visible(page, selectores: list[str]):
    """Devuelve el primer elemento realmente visible que coincida con los selectores."""
    for sel in selectores:
        try:
            for el in page.locator(sel).all():
                if el.is_visible():
                    return el
        except Exception:
            continue
    return None


def seleccionar_tablero(page, nombre_tablero: str) -> bool:
    """Abre el desplegable de tableros de Pinterest y elige el tablero objetivo."""
    selectores_dropdown = [
        'button[data-test-id="board-dropdown-select-button"]',
        'div[data-test-id="board-dropdown-select-button"]',
        '[data-test-id="board-dropdown-select-button"]',
        'button:has-text("Elige un tablero")',
        'div[role="button"]:has-text("Elige un tablero")',
        'button:has-text("Selecciona un tablero")',
        'div[role="button"]:has-text("Selecciona un tablero")',
        'button:has-text("Choose a board")',
    ]

    boton_dropdown = buscar_elemento_visible(page, selectores_dropdown)
    if not boton_dropdown:
        print("AVISO: No se encontró el botón desplegable de tableros.")
        return False

    boton_dropdown.click()
    time.sleep(2.5)

    selectores_opcion = [
        f'div[data-test-id*="board-row"]:has-text("{nombre_tablero}")',
        f'div[role="button"]:has-text("{nombre_tablero}")',
        f'li:has-text("{nombre_tablero}")',
        'div[data-test-id*="board-row"]',
        'div[data-test-id="board-selection-item"]',
    ]

    opcion = buscar_elemento_visible(page, selectores_opcion)
    if opcion:
        opcion.click()
        print(f"      Tablero seleccionado correctamente ({nombre_tablero}).")
        time.sleep(1.5)
        return True

    print("AVISO: Se abrió el menú de tableros pero no se pudo marcar ninguno.")
    return False


def subir_video_pinterest(video_path: str, datos_pin: dict, cookies: list[dict]) -> None:
    """Abre la herramienta de creación de Pines de Pinterest con sesión iniciada y publica el vídeo."""
    print(f"[1/5] Iniciando navegador con sesión de Pinterest ({len(cookies)} cookies cargadas)...")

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
            locale="es-ES",
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        context.add_cookies(cookies)
        page = context.new_page()

        print("[2/5] Abriendo herramienta de creación de Pines en Pinterest...")
        page.goto(
            "https://es.pinterest.com/pin-creation-tool/",
            wait_until="domcontentloaded",
            timeout=60000,
        )
        time.sleep(6)

        if "/login" in page.url:
            print("ERROR: Pinterest redirigió al login. Vuelve a exportar PINTEREST_COOKIES desde tu navegador.")
            browser.close()
            sys.exit(1)

        print(f"[3/5] Subiendo archivo de vídeo ({os.path.basename(video_path)})...")
        try:
            input_file = page.locator('input[type="file"]').first
            input_file.wait_for(state="attached", timeout=30000)
            input_file.set_input_files(video_path)
        except PlaywrightTimeoutError:
            print("ERROR: No se encontró el selector de subida de archivo en Pinterest.")
            browser.close()
            sys.exit(1)

        time.sleep(10)

        print("[4/5] Rellenando título, descripción, enlace y tablero...")
        try:
            campo_titulo = page.locator(
                'input[id*="storyboard-selector-title"], '
                'input[placeholder*="título" i], '
                'input[placeholder*="title" i]'
            ).first
            campo_titulo.wait_for(state="visible", timeout=60000)
            campo_titulo.fill(datos_pin["titulo"])
            print(f"      Título añadido: {datos_pin['titulo']}")
        except PlaywrightTimeoutError:
            print("AVISO: No se encontró el campo de título; se continuará.")

        try:
            campo_desc = page.locator(
                'div[role="textbox"], '
                'div[contenteditable="true"], '
                'textarea[placeholder*="descripción" i]'
            ).first
            if campo_desc.is_visible(timeout=5000):
                campo_desc.click()
                page.keyboard.insert_text(datos_pin["descripcion"])
                print("      Descripción añadida.")
        except Exception:
            print("AVISO: No se pudo rellenar la descripción automáticamente.")

        if datos_pin["enlace"]:
            try:
                campo_enlace = page.locator(
                    'input[id*="WebsiteField"], '
                    'input[placeholder*="enlace" i], '
                    'input[placeholder*="link" i], '
                    'input[type="url"]'
                ).first
                if campo_enlace.is_visible(timeout=5000):
                    campo_enlace.fill(datos_pin["enlace"])
                    print(f"      Enlace añadido: {datos_pin['enlace']}")
            except Exception:
                print("AVISO: No se encontró campo de enlace.")

        seleccionar_tablero(page, datos_pin["tablero"])

        print("[5/5] Esperando procesamiento de vídeo y publicando Pin...")
        selectores_publicar = [
            'div[data-test-id="storyboard-creation-nav-done"] button',
            'button[data-test-id="storyboard-creation-nav-done"]',
            'button:has-text("Publicar")',
            'button:has-text("Publish")',
        ]

        boton_publicar = None
        limite = time.time() + 90
        while time.time() < limite:
            candidato = buscar_elemento_visible(page, selectores_publicar)
            if candidato and candidato.is_enabled():
                boton_publicar = candidato
                break
            time.sleep(2.5)

        if not boton_publicar:
            try:
                page.screenshot(path="debug_pinterest.png", full_page=True)
            except Exception:
                pass
            print("ERROR: El botón Publicar no estuvo visible/habilitado a tiempo en Pinterest.")
            browser.close()
            sys.exit(1)

        boton_publicar.click()
        print("      Botón Publicar pulsado. Esperando confirmación de Pinterest...")
        time.sleep(15)

        print("ÉXITO: Vídeo enviado a Pinterest correctamente.")
        browser.close()


def main():
    raw_cookies = os.getenv("PINTEREST_COOKIES", "").strip()
    if not raw_cookies:
        print("ERROR: Falta la variable de entorno PINTEREST_COOKIES en GitHub Secrets.")
        sys.exit(1)

    cookies = normalizar_cookies(raw_cookies)
    video_path = obtener_ruta_video()
    datos_pin = construir_datos_pin("metadatos_redes.json")
    subir_video_pinterest(video_path, datos_pin, cookies)


if __name__ == "__main__":
    main()
