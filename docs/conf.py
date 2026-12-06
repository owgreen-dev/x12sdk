"""Sphinx configuration for the x12sdk documentation site."""

import x12sdk

project = "x12sdk"
author = "owgreen-dev and the x12sdk contributors"
copyright = (
    "2026, owgreen-dev and contributors; original work © IBM (LinuxForHealth x12)"
)
release = x12sdk.__version__
version = release

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.viewcode",
    "sphinx.ext.intersphinx",
    "sphinx_sitemap",
]

source_suffix = {".md": "markdown"}
root_doc = "index"
exclude_patterns = ["_build"]

myst_enable_extensions = ["colon_fence", "deflist"]
myst_heading_anchors = 3

autodoc_member_order = "bysource"
autodoc_typehints = "description"
autodoc_default_options = {"members": True, "undoc-members": False}

intersphinx_mapping = {"python": ("https://docs.python.org/3", None)}

# The guides cover what each module is for; module docstrings are written
# for help() and the source, not as reStructuredText, so they are left out.
# The generated transaction models are not documented class by class.
nitpick_ignore_regex = [("py:class", r"x12sdk\.(models|v5010|v4010)\..*")]


def _skip_module_docstrings(app, what, name, obj, options, lines):
    if what == "module":
        lines.clear()


def _home_page_at_the_site_root(app, pagename, templatename, context, doctree):
    """
    Names the home page by the site root, not index.html, in its canonical
    link and in the sitemap, so search engines see one URL for it.
    """
    if pagename != root_doc:
        return
    context["pageurl"] = html_baseurl
    links = getattr(app, "sitemap_links", None)
    if links is not None:
        links.put(("", None))


def setup(app):
    app.connect("autodoc-process-docstring", _skip_module_docstrings)
    app.connect("html-page-context", _home_page_at_the_site_root)


html_theme = "furo"
# The home page's title is this alone, and other pages read "<page> - this",
# so it says what the library does for anyone searching.
html_title = "x12sdk: Python HIPAA X12 835/837 parser and generator"
html_baseurl = "https://owgreen-dev.github.io/x12sdk/"
# sitemap.xml for search engines, at the site root with no version in the URLs.
sitemap_url_scheme = "{link}"
# The home page is added as the site root (see setup). Search, the indexes and
# the highlighted source pages are left out: nothing there to land on.
sitemap_excludes = [
    "index.html",
    "search.html",
    "genindex.html",
    "py-modindex.html",
    "_modules/*",
]
# llms.txt, a plain-text map of the docs for AI assistants, is copied to the
# site root as it is.
html_extra_path = ["_extra"]
html_theme_options = {
    "source_repository": "https://github.com/owgreen-dev/x12sdk/",
    "source_branch": "main",
    "source_directory": "docs/",
    "announcement": (
        '<a href="https://huggingface.co/spaces/owgreen-dev/x12sdk-playground">'
        "Try x12sdk in your browser</a>: check a file, get a CSV, or generate "
        "samples, with nothing to install."
    ),
    "footer_icons": [
        {
            "name": "GitHub",
            "url": "https://github.com/owgreen-dev/x12sdk",
            "html": "GitHub",
            "class": "",
        }
    ],
}
html_static_path = []
templates_path = ["_templates"]
