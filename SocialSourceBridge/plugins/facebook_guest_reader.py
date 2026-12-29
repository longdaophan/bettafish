"""Guest-accessible public Facebook Page/post reader."""

from __future__ import annotations

from SocialSourceBridge.plugins._public_reader import PublicHtmlReaderPlugin


class FacebookGuestReaderPlugin(PublicHtmlReaderPlugin):
    plugin_id = "facebook_guest_reader"
    platform = "facebook"
    description = "Read only Facebook Pages/posts visible without signing in."
    allowed_domains = ("facebook.com",)


PLUGIN = FacebookGuestReaderPlugin()
