from pathlib import Path
import unittest

from modules.ui.inactiviteit import (
    MIN_TIMEOUT_SECONDEN,
    SLAAP_PAGINA_PAD,
    STANDAARD_TIMEOUT_SECONDEN,
    STANDAARD_WAARSCHUWING_VOORAF_SECONDEN,
    _bouw_hoofdvenster_js,
    bepaal_inactiviteit_config,
    bouw_inactiviteit_html,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestInactiviteitSlaapstand(unittest.TestCase):
    def test_statische_slaappagina_bestaat_zonder_websocket(self):
        pad = PROJECT_ROOT / "static" / "slapen.html"
        self.assertTrue(pad.exists(), "static/slapen.html moet bestaan")
        inhoud = pad.read_text(encoding="utf-8")
        self.assertIn('href="/"', inhoud)
        self.assertIn("Sessie gepauzeerd wegens inactiviteit", inhoud)
        self.assertIn("Sessie hervatten / Reopen SOP Creator", inhoud)
        self.assertNotIn("WebSocket", inhoud)
        self.assertNotIn("websocket", inhoud.lower())
        self.assertNotIn("<script", inhoud.lower())

    def test_standaard_config_en_queryparam_overrides(self):
        # Standaard: 1200 s timeout, waarschuwing 120 s vooraf (dus bij 1080 s)
        timeout, warn_before = bepaal_inactiviteit_config()
        self.assertEqual(timeout, STANDAARD_TIMEOUT_SECONDEN)
        self.assertEqual(warn_before, STANDAARD_WAARSCHUWING_VOORAF_SECONDEN)
        self.assertEqual(timeout - warn_before, 1080)

        # Korte testparameter idle_sec=15 -> 15 s timeout, 5 s vooraf waarschuwen
        timeout_15, warn_15 = bepaal_inactiviteit_config(idle_sec_param="15")
        self.assertEqual(timeout_15, 15)
        self.assertEqual(warn_15, 5)

        # Te lage waarde (< 10 s) wordt begrensd op minimaal 10 s
        timeout_laag, warn_laag = bepaal_inactiviteit_config(idle_sec_param="3")
        self.assertEqual(timeout_laag, MIN_TIMEOUT_SECONDEN)
        self.assertGreaterEqual(warn_laag, 1)
        self.assertLess(warn_laag, timeout_laag)

        # Ongeldige of niet-positieve waarden vallen terug op standaard (1200 s)
        for ongeldig in ("0", "-10", "abc", ""):
            t, w = bepaal_inactiviteit_config(idle_sec_param=ongeldig)
            self.assertEqual(t, STANDAARD_TIMEOUT_SECONDEN)
            self.assertEqual(w, STANDAARD_WAARSCHUWING_VOORAF_SECONDEN)

    def test_script_wordt_geinjecteerd_in_hoofdvenster_head_zonder_mousemove(self):
        html_standaard = bouw_inactiviteit_html()
        # Controleer injectie in hoofdvenster (document.head) buiten de gesandboxte iframe
        self.assertIn("window.parent", html_standaard)
        self.assertIn('parentDoc.createElement("script")', html_standaard)
        self.assertIn("parentDoc.head", html_standaard)
        self.assertIn("appendChild(scriptEl)", html_standaard)
        self.assertIn("sofos-idle-timer-script", html_standaard)
        self.assertIn("window.location.replace", html_standaard)
        self.assertIn("var TIMEOUT_SEC = 1200;", html_standaard)
        self.assertIn("var WARN_AFTER_SEC = 1080;", html_standaard)
        self.assertIn(SLAAP_PAGINA_PAD, html_standaard)

        # Controleer dat er nergens mousemove of pointermove wordt geregistreerd
        self.assertNotIn("mousemove", html_standaard.lower())
        self.assertNotIn("pointermove", html_standaard.lower())

        # Controleer de geïnjecteerde hoofdvenster-JS direct
        js_standaard = _bouw_hoofdvenster_js(1200, 120, 1080, SLAAP_PAGINA_PAD)
        self.assertIn("Date.now()", js_standaard)
        self.assertIn("window.location.replace(state.sleepUrl)", js_standaard)
        self.assertIn("capture: true", js_standaard)
        self.assertIn("passive: true", js_standaard)
        for verplicht_event in ("click", "mousedown", "keydown", "scroll", "wheel", "touchstart"):
            self.assertIn(f'"{verplicht_event}"', js_standaard)
        self.assertNotIn("mousemove", js_standaard.lower())
        self.assertNotIn("pointermove", js_standaard.lower())

        # Korte testwaarde
        html_test = bouw_inactiviteit_html(timeout_seconden=15, waarschuwing_vooraf_seconden=5)
        self.assertIn("var TIMEOUT_SEC = 15;", html_test)
        self.assertIn("var WARN_BEFORE_SEC = 5;", html_test)
        self.assertIn("var WARN_AFTER_SEC = 10;", html_test)

    def test_dockerfile_en_streamlit_config_hebben_static_serving_aan(self):
        dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("ENV STREAMLIT_SERVER_ENABLE_STATIC_SERVING=true", dockerfile)
        self.assertIn("EXPOSE 8080", dockerfile)

        config_toml = (PROJECT_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
        self.assertIn("enableStaticServing = true", config_toml)


if __name__ == "__main__":
    unittest.main()
