# Third-party notices

Bootstrap 5.3.9 CSS is distributed unchanged under the MIT license. The
[license](static/vendor/bootstrap/LICENSE) is included alongside the stylesheet.
The original file is available at
https://cdn.jsdelivr.net/npm/bootstrap@5.3.9/dist/css/bootstrap.min.css;
upstream source is at https://github.com/twbs/bootstrap/tree/v5.3.9.
The stylesheet's SHA-384 integrity matches the official Bootstrap documentation:
`yEPZ7jP9S0QKiUQ0m3jjsO4ProIW7wvR9gXkI7JOGa2XVsw53Yke2bsdkBbjmmiX`.
Only the CSS is included, not JavaScript or optional debugging source maps.

Bootstrap Icons 1.13.1 is distributed unchanged under the MIT license. The
[license](static/vendor/bootstrap-icons/LICENSE) is included alongside the
minified icon-font stylesheet and its WOFF/WOFF2 fonts. Upstream files are
available at https://github.com/twbs/icons/tree/v1.13.1/font. The complete icon
set is served locally; no CDN or JavaScript is required.

Direct Python dependencies are pinned in requirements.txt. Their upstream
license notices are retained in the installed distributions:

- [Django](https://pypi.org/project/Django/) — BSD-3-Clause.
- [django-bootstrap5 26.4](https://pypi.org/project/django-bootstrap5/26.4/) — BSD-3-Clause; server-side Bootstrap form rendering.
- [django-tables2 3.0.1](https://pypi.org/project/django-tables2/3.0.1/) — BSD-2-Clause; server-side HTML table generation.
- [django-filter 26.2](https://pypi.org/project/django-filter/26.2/) — BSD-3-Clause; validated queryset filters.

Django's transitive dependencies also retain their upstream notices:
asgiref uses BSD-3-Clause and sqlparse uses BSD. See their package metadata
and included license files. No third-party JavaScript or CDN assets are loaded
by these extensions.
