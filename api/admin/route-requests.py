"""Vercel entrypoint for the protected route-request admin feed.

The local backend dispatches paths inside ``api.routes``. Vercel uses
filesystem-based function routing, so this exact entrypoint is required for
``/api/admin/route-requests`` to reach that existing handler.
"""

from api.routes import handler

