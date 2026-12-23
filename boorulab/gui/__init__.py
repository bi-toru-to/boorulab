"""The local web app: ``boorulab app`` serves it on 127.0.0.1 and opens the browser.

:mod:`boorulab.gui.server` is the HTTP layer over :class:`boorulab.service.Service`;
``static/`` is the front end -- plain ES modules and CSS, no build step. Its look is
entirely CSS custom properties (``static/css/tokens.css``), so a theme is a small CSS
file that redefines them; see ``static/themes/``.
"""

from .server import create_app, run_app

__all__ = ["create_app", "run_app"]
