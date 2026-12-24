from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe


@require_safe
def health(request):
    """Answer without the database.

    Frequent checks then do not keep a sleeping database awake.
    """
    return HttpResponse("ok", content_type="text/plain")


@require_safe
# The page names the current script files, so an old copy would break
# after an update.
@never_cache
def interface(request):
    try:
        return HttpResponse(
            (Path(settings.FRONTEND_DIST) / "index.html").read_bytes()
        )
    except FileNotFoundError:
        raise Http404("The interface has not been built.") from None
