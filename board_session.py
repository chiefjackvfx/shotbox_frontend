"""A dashboard's in-memory board browser contexts. Never consult the artist picker."""
from PyQt6.QtCore import QUrl


def origin(url):
    return (url.scheme(), url.host(), url.port(443 if url.scheme() == 'https' else 80))


class BoardSessions:
    def __init__(self):
        self._profiles = {}

    def reset(self):
        # Detach synchronously; closing pages may still await deferred deletion.
        self._profiles.clear()

    def page(self, url, view):
        from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor

        key = origin(url)
        profile = self._profiles.get(key)
        if profile is None:
            class OriginFilter(QWebEngineUrlRequestInterceptor):
                def interceptRequest(self, info):
                    target = QUrl(info.requestUrl())
                    if target.scheme() in ('ws', 'wss'):
                        target.setScheme('https' if target.scheme() == 'wss' else 'http')
                    info.block(origin(target) != key or bool(target.userInfo()))

            profile = QWebEngineProfile()
            profile.origin_filter = OriginFilter(profile)
            profile.setUrlRequestInterceptor(profile.origin_filter)
            self._profiles[key] = profile
        page = QWebEnginePage(profile, view)
        # Keep the profile alive through native page destruction, even after reset.
        view.destroyed.connect(lambda _, held=profile: None)
        return page
