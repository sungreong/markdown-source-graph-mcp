"""Serve the local dashboard as a single offline document."""

from functools import cache
from importlib.resources import files


@cache
def dashboard_html() -> str:
    web = files(__package__).joinpath("web")
    template = web.joinpath("dashboard.html").read_text(encoding="utf-8")
    return (
        template.replace("/* dashboard.css */", web.joinpath("dashboard.css").read_text(encoding="utf-8"))
        .replace("/* dashboard.js */", "\n".join(
            web.joinpath(name).read_text(encoding="utf-8") for name in ("wiki.js", "dashboard.js")
        ))
    )
