"""Guest-accessible public LinkedIn Page/post reader."""

from __future__ import annotations

from SocialSourceBridge.plugins._public_reader import PublicHtmlReaderPlugin


class LinkedInGuestReaderPlugin(PublicHtmlReaderPlugin):
    plugin_id = "linkedin_guest_reader"
    platform = "linkedin"
    description = "Read only LinkedIn Pages/posts visible without signing in."
    allowed_domains = ("linkedin.com",)


PLUGIN = LinkedInGuestReaderPlugin()
