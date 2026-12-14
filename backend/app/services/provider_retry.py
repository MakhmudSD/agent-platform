import random
import time

from google.api_core.exceptions import ServerError, TooManyRequests

from app.services.retry_wait import _server_suggested_delay

TRANSIENT = (TooManyRequests, ServerError, TimeoutError, ConnectionError)


def retry_transient(request, attempts=2):
    for attempt in range(attempts):
        try:
            return request()
        except TRANSIENT as exc:
            if attempt + 1 == attempts:
                raise
            hinted = _server_suggested_delay(exc) if isinstance(exc, TooManyRequests) else None
            delay = min(8.0, max(hinted or 0, .5 * 2 ** attempt) + random.uniform(0, .25))
            time.sleep(delay)
