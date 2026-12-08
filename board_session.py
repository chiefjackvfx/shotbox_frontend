"""A dashboard's in-memory board browser contexts. Never consult the artist picker."""
import re

from PyQt6.QtCore import QUrl


def origin(url):
    return (url.scheme(), url.host(), url.port(443 if url.scheme() == 'https' else 80))


def public_image_url(url):
    host = url.host().lower()
    label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
    return (url.isValid() and url.scheme() == 'https' and not url.userInfo()
            and url.port(443) == 443 and len(host) <= 253
            and re.fullmatch(rf'(?:{label}\.)+{label}', host)
            and not re.fullmatch(r'\d+|0x[0-9a-f]+|localhost|local|internal|lan|home|corp|arpa',
                                 host.rsplit('.', 1)[-1]))


class BoardSessions:
    def __init__(self):
        self._profiles = {}

    def reset(self):
        # Detach synchronously; closing pages may still await deferred deletion.
        self._profiles.clear()

    def page(self, url, view):
        from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor

        key = origin(url)
        profile = self._profiles.get(key)
        if profile is None:
            class OriginFilter(QWebEngineUrlRequestInterceptor):
                def interceptRequest(self, info):
                    target = QUrl(info.requestUrl())
                    if (info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeImage
                            and info.requestMethod() == b'GET' and public_image_url(target)
                            and origin(info.firstPartyUrl()) == key
                            and re.search(r'/job/[0-9]+/board/(?:personal/[0-9]+/)?(?:editor/)?$', info.firstPartyUrl().path())):
                        return
                    if target.scheme() in ('ws', 'wss'):
                        target.setScheme('https' if target.scheme() == 'wss' else 'http')
                    info.block(origin(target) != key or bool(target.userInfo()))

            profile = QWebEngineProfile()
            profile.setHttpUserAgent(profile.httpUserAgent() + " ShotboxDesktop/1")
            profile.origin_filter = OriginFilter(profile)
            profile.setUrlRequestInterceptor(profile.origin_filter)
            self._profiles[key] = profile
        page = QWebEnginePage(profile, view)
        # Keep the profile alive through native page destruction, even after reset.
        view.destroyed.connect(lambda _, held=profile: None)
        return page
