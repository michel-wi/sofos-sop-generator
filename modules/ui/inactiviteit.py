import json
import streamlit as st
import streamlit.components.v1 as components

STANDAARD_TIMEOUT_SECONDEN = 1200
STANDAARD_WAARSCHUWING_VOORAF_SECONDEN = 120
MIN_TIMEOUT_SECONDEN = 10
SLAAP_PAGINA_PAD = "/app/static/slapen.html"


def bepaal_inactiviteit_config(
    timeout_seconden: int = STANDAARD_TIMEOUT_SECONDEN,
    waarschuwing_vooraf_seconden: int = STANDAARD_WAARSCHUWING_VOORAF_SECONDEN,
    idle_sec_param=None,
) -> tuple[int, int]:
    """
    Bepaalt `(timeout_seconden, waarschuwing_vooraf_seconden)` met optionele override
    via `?idle_sec=<getal>`. Ongeldige waarden (<= 0 of niet-numeriek) vallen terug op
    de standaardwaarde; positieve waarden onder 10 s worden begrensd op 10 s.
    """
    effectieve_timeout = max(MIN_TIMEOUT_SECONDEN, int(timeout_seconden))
    override_actief = False

    if idle_sec_param is not None:
        if isinstance(idle_sec_param, (list, tuple)):
            idle_sec_param = idle_sec_param[0] if idle_sec_param else None
        if idle_sec_param is not None:
            tekst = str(idle_sec_param).strip()
            if tekst:
                try:
                    geparst = int(float(tekst))
                except (ValueError, TypeError):
                    geparst = None
                if geparst is not None and geparst > 0:
                    effectieve_timeout = max(MIN_TIMEOUT_SECONDEN, geparst)
                    override_actief = True

    if override_actief or effectieve_timeout <= waarschuwing_vooraf_seconden:
        if effectieve_timeout <= 60:
            effectieve_waarschuwing = min(5, max(1, effectieve_timeout // 3))
        elif effectieve_timeout <= waarschuwing_vooraf_seconden * 2:
            effectieve_waarschuwing = max(5, effectieve_timeout // 6)
        else:
            effectieve_waarschuwing = int(waarschuwing_vooraf_seconden)
    else:
        effectieve_waarschuwing = int(waarschuwing_vooraf_seconden)

    effectieve_waarschuwing = max(1, min(effectieve_waarschuwing, effectieve_timeout - 1))
    return effectieve_timeout, effectieve_waarschuwing


def _bouw_hoofdvenster_js(
    timeout_sec: int,
    warn_before_sec: int,
    warn_after_sec: int,
    slaap_url: str,
) -> str:
    slaap_url_js = json.dumps(str(slaap_url or SLAAP_PAGINA_PAD))
    return f"""(function() {{
  var TIMEOUT_SEC = {timeout_sec};
  var WARN_BEFORE_SEC = {warn_before_sec};
  var WARN_AFTER_SEC = {warn_after_sec};
  var TIMEOUT_MS = TIMEOUT_SEC * 1000;
  var WARN_BEFORE_MS = WARN_BEFORE_SEC * 1000;
  var SLEEP_URL = {slaap_url_js};
  var BANNER_ID = "sofos-idle-warning-banner";
  var STATE_KEY = "__sofosIdleTimer";
  var ACTIVITY_EVENTS = ["click", "mousedown", "keydown", "scroll", "wheel", "touchstart"];

  var prevLastActivity = Date.now();
  var existing = window[STATE_KEY];
  if (existing) {{
    if (!existing.timedOut && typeof existing.lastActivity === "number" && existing.timeoutMs === TIMEOUT_MS) {{
      prevLastActivity = existing.lastActivity;
    }}
    if (typeof existing.cleanup === "function") {{
      try {{
        existing.cleanup();
      }} catch (e) {{}}
    }}
  }}

  var state = {{
    initialized: true,
    timedOut: false,
    lastActivity: prevLastActivity,
    lastThrottle: 0,
    timeoutMs: TIMEOUT_MS,
    warnBeforeMs: WARN_BEFORE_MS,
    warnAfterSec: WARN_AFTER_SEC,
    sleepUrl: SLEEP_URL,
    intervalId: null,
    cleanup: null
  }};
  window[STATE_KEY] = state;

  function getOrCreateBanner() {{
    var banner = document.getElementById(BANNER_ID);
    if (!banner && document.body) {{
      banner = document.createElement("div");
      banner.id = BANNER_ID;
      banner.setAttribute("role", "status");
      banner.setAttribute("aria-live", "polite");
      banner.style.cssText = [
        "display: none",
        "position: fixed",
        "bottom: 0",
        "left: 0",
        "right: 0",
        "z-index: 999999",
        "background: #fff3cd",
        "color: #664d03",
        "border-top: 2px solid #f0ad4e",
        "padding: 12px 20px",
        "font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
        "font-size: 14px",
        "font-weight: 600",
        "text-align: center",
        "box-shadow: 0 -4px 12px rgba(0, 0, 0, 0.12)"
      ].join(";");
      document.body.appendChild(banner);
    }}
    return banner;
  }}

  function hideBanner() {{
    var banner = document.getElementById(BANNER_ID);
    if (banner) {{
      banner.style.display = "none";
    }}
  }}

  function showBanner(remainingSec) {{
    var banner = getOrCreateBanner();
    if (!banner) {{
      return;
    }}
    banner.textContent =
      "\\u23f3 Inactiviteit: sessie pauzeert over " + remainingSec +
      "s — klik, typ of scroll om actief te blijven. / Session pausing in " +
      remainingSec + "s — click, type, or scroll to stay active.";
    banner.style.display = "block";
  }}

  function ensureInterval() {{
    if (state.intervalId === null) {{
      state.intervalId = window.setInterval(checkIdle, 1000);
    }}
  }}

  function onUserActivity() {{
    var now = Date.now();
    var banner = document.getElementById(BANNER_ID);
    var bannerVisible = banner && banner.style.display !== "none";
    if (!state.timedOut && !bannerVisible && (now - state.lastThrottle) < 1000) {{
      return;
    }}
    state.timedOut = false;
    state.lastThrottle = now;
    state.lastActivity = now;
    if (bannerVisible) {{
      hideBanner();
    }}
    ensureInterval();
  }}

  function onVisibilityChange() {{
    if (!document.hidden) {{
      checkIdle();
    }}
  }}

  function checkIdle() {{
    if (state.timedOut) {{
      return;
    }}
    var elapsedMs = Date.now() - state.lastActivity;
    var remainingMs = state.timeoutMs - elapsedMs;
    if (remainingMs <= 0) {{
      state.timedOut = true;
      if (state.intervalId !== null) {{
        window.clearInterval(state.intervalId);
        state.intervalId = null;
      }}
      hideBanner();
      window.location.replace(state.sleepUrl);
      return;
    }}
    if (remainingMs <= state.warnBeforeMs) {{
      var remainingSec = Math.max(1, Math.ceil(remainingMs / 1000));
      showBanner(remainingSec);
    }} else {{
      hideBanner();
    }}
  }}

  state.cleanup = function() {{
    if (state.intervalId !== null) {{
      window.clearInterval(state.intervalId);
      state.intervalId = null;
    }}
    for (var j = 0; j < ACTIVITY_EVENTS.length; j++) {{
      document.removeEventListener(ACTIVITY_EVENTS[j], onUserActivity, true);
    }}
    document.removeEventListener("visibilitychange", onVisibilityChange);
  }};

  for (var i = 0; i < ACTIVITY_EVENTS.length; i++) {{
    document.addEventListener(ACTIVITY_EVENTS[i], onUserActivity, {{
      capture: true,
      passive: true
    }});
  }}
  document.addEventListener("visibilitychange", onVisibilityChange, {{ passive: true }});

  hideBanner();
  ensureInterval();
  checkIdle();
}})();"""


def bouw_inactiviteit_html(
    timeout_seconden: int = STANDAARD_TIMEOUT_SECONDEN,
    waarschuwing_vooraf_seconden: int = STANDAARD_WAARSCHUWING_VOORAF_SECONDEN,
    slaap_url: str = SLAAP_PAGINA_PAD,
) -> str:
    """
    Genereert de HTML/JS die het inactiviteitstimer-script rechtstreeks injecteert
    in `window.parent.document.head`, zodat `window.location.replace(...)` buiten de
    gesandboxte Streamlit-iframe draait en nooit wordt geblokkeerd.
    """
    timeout_sec = max(MIN_TIMEOUT_SECONDEN, int(timeout_seconden))
    warn_before_sec = max(1, min(int(waarschuwing_vooraf_seconden), timeout_sec - 1))
    warn_after_sec = timeout_sec - warn_before_sec

    hoofdvenster_js = _bouw_hoofdvenster_js(
        timeout_sec=timeout_sec,
        warn_before_sec=warn_before_sec,
        warn_after_sec=warn_after_sec,
        slaap_url=slaap_url,
    )
    hoofdvenster_js_escaped = json.dumps(hoofdvenster_js).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8" /></head>
<body style="margin:0;padding:0;overflow:hidden;">
<script>
(function() {{
  var parentWin;
  var parentDoc;
  try {{
    parentWin = window.parent || window;
    parentDoc = parentWin.document;
  }} catch (e) {{
    return;
  }}

  var SCRIPT_ID = "sofos-idle-timer-script";
  var STATE_KEY = "__sofosIdleTimer";
  var existingState = parentWin[STATE_KEY];
  if (existingState && typeof existingState.cleanup === "function") {{
    try {{
      existingState.cleanup();
    }} catch (e) {{}}
  }}

  var oldScript = parentDoc.getElementById(SCRIPT_ID);
  if (oldScript && oldScript.parentNode) {{
    oldScript.parentNode.removeChild(oldScript);
  }}

  var scriptEl = parentDoc.createElement("script");
  scriptEl.id = SCRIPT_ID;
  scriptEl.type = "text/javascript";
  scriptEl.textContent = {hoofdvenster_js_escaped};
  (parentDoc.head || parentDoc.documentElement).appendChild(scriptEl);
}})();
</script>
</body>
</html>
"""


def injecteer_inactiviteit_timer(
    timeout_seconden: int = STANDAARD_TIMEOUT_SECONDEN,
    waarschuwing_vooraf_seconden: int = STANDAARD_WAARSCHUWING_VOORAF_SECONDEN,
):
    """
    Injecteert de client-side inactiviteitstimer in het bovenliggende venster.
    Ondersteunt optioneel `?idle_sec=<getal>` voor snelle lokale/live tests.
    """
    idle_sec_param = None
    try:
        idle_sec_param = st.query_params.get("idle_sec")
    except Exception:
        idle_sec_param = None

    effectieve_timeout, effectieve_waarschuwing = bepaal_inactiviteit_config(
        timeout_seconden=timeout_seconden,
        waarschuwing_vooraf_seconden=waarschuwing_vooraf_seconden,
        idle_sec_param=idle_sec_param,
    )
    html = bouw_inactiviteit_html(
        timeout_seconden=effectieve_timeout,
        waarschuwing_vooraf_seconden=effectieve_waarschuwing,
    )
    components.html(html, height=0, width=0)
