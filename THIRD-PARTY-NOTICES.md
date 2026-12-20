# Third-party software / Λογισμικό τρίτων

School Schedule AI itself is proprietary (see [LICENSE](LICENSE)). The Windows
package also contains the third-party components listed below. Each one remains
under its own license, and those licenses, not the School Schedule AI license,
govern its use.

Το School Schedule AI είναι ιδιόκτητο λογισμικό (βλ. [LICENSE](LICENSE)). Το πακέτο
για Windows περιέχει επιπλέον τα παρακάτω στοιχεία τρίτων. Καθένα διέπεται από
τη δική του άδεια και όχι από την άδεια του School Schedule AI.

The license names below are taken from each component's own published metadata
and are provided for convenience; the license text shipped with each component
is authoritative.

## Application (.NET)

| Component | Version | License |
|---|---|---|
| .NET runtime | 10 | MIT |
| Avalonia (Avalonia, Avalonia.Desktop, Avalonia.Themes.Fluent, Avalonia.Controls.DataGrid) | 11.3.13 | MIT |
| CommunityToolkit.Mvvm | 8.4.2 | MIT |
| System.Security.Cryptography.ProtectedData | 10.0.12 | MIT |
| System.Speech | 10.0.12 | MIT |
| Tmds.DBus.Protocol | 0.21.3 | MIT |
| SkiaSharp and HarfBuzzSharp (used by Avalonia) | as resolved by NuGet | MIT |
| ANGLE (used by Avalonia) | as resolved by NuGet | BSD-3-Clause |

## Runtime

| Component | Version | License |
|---|---|---|
| CPython | 3.12.10 | PSF-2.0 |
| Microsoft Visual C++ Redistributable (runtime libraries) | as bundled | Microsoft Software License Terms |

## Python packages

Exact versions are pinned in `native-windows/runtime/requirements-release.lock`
and `native-windows/runtime/requirements-windows.txt`.

| Package | Version | License |
|---|---|---|
| absl-py | 2.4.0 | Apache-2.0 |
| aiohappyeyeballs | 2.6.2 | Python Software Foundation License |
| aiohttp | 3.13.5 | Apache-2.0 AND MIT |
| aiosignal | 1.4.0 | Apache Software License |
| altair | 6.1.0 | BSD-3-Clause |
| annotated-types | 0.7.0 | MIT License |
| anyio | 4.13.0 | MIT |
| attrs | 26.1.0 | MIT |
| auth0-python | 5.6.0 | MIT License |
| Authlib | 1.7.2 | BSD License |
| blinker | 1.9.0 | MIT License |
| cachetools | 7.1.4 | MIT |
| certifi | 2026.5.20 | Mozilla Public License 2.0 (MPL 2.0) |
| cffi | 2.0.0 | MIT |
| charset-normalizer | 3.4.7 | MIT |
| click | 8.4.1 | BSD-3-Clause |
| colorama | 0.4.6 | BSD License |
| cryptography | 48.0.0 | Apache-2.0 OR BSD-3-Clause |
| ecdsa | 0.19.2 | MIT |
| et_xmlfile | 2.0.0 | MIT License |
| frozenlist | 1.8.0 | Apache-2.0 |
| gitdb | 4.0.12 | BSD License |
| GitPython | 3.1.50 | BSD-3-Clause |
| h11 | 0.16.0 | MIT License |
| httpcore | 1.0.9 | BSD-3-Clause |
| httptools | 0.8.0 | MIT |
| httpx | 0.28.1 | BSD License |
| idna | 3.17 | BSD-3-Clause |
| immutabledict | 4.3.1 | MIT |
| itsdangerous | 2.2.0 | BSD License |
| Jinja2 | 3.1.6 | BSD License |
| joserfc | 1.6.8 | BSD License |
| jsonschema | 4.26.0 | MIT |
| jsonschema-specifications | 2025.9.1 | MIT |
| MarkupSafe | 3.0.3 | BSD-3-Clause |
| multidict | 6.7.1 | Apache License 2.0 |
| narwhals | 2.21.2 | MIT License |
| numpy | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| olefile | 0.47 | BSD License |
| openpyxl | 3.1.5 | MIT License |
| ortools | 9.15.6755 | Apache Software License |
| packaging | 26.2 | Apache-2.0 OR BSD-2-Clause |
| pandas | 2.3.3 | BSD 3-Clause License |
| pillow | 12.2.0 | MIT-CMU |
| pillow_heif | 1.8.1 | BSD-3-Clause |
| propcache | 0.5.2 | Apache Software License |
| protobuf | 6.33.6 | 3-Clause BSD License |
| pyarrow | 24.0.0 | Apache-2.0 |
| pyasn1 | 0.6.3 | BSD-2-Clause |
| pycparser | 3.0 | BSD-3-Clause |
| pycryptodome | 3.23.0 | BSD License, Public Domain |
| pydantic | 2.13.4 | MIT |
| pydantic_core | 2.46.4 | MIT |
| pydeck | 0.9.2 | Apache License 2.0 |
| PyJWT | 2.13.0 | MIT |
| pypdf | 6.20.0 | BSD-3-Clause |
| pypdfium2 | 5.14.0 | BSD-3-Clause, Apache-2.0, dependency licenses |
| python-dateutil | 2.9.0.post0 | BSD License, Apache Software License |
| python-dotenv | 1.2.2 | BSD-3-Clause |
| python-jose | 3.5.0 | MIT License |
| python-multipart | 0.0.29 | Apache-2.0 |
| pytz | 2026.2 | MIT License |
| referencing | 0.37.0 | MIT |
| reportlab | 5.0.1 | BSD License |
| requests | 2.34.2 | Apache Software License |
| rpds-py | 2026.5.1 | MIT |
| rsa | 4.9.1 | Apache Software License |
| six | 1.17.0 | MIT License |
| smmap | 5.0.3 | BSD License |
| starlette | 1.2.1 | BSD-3-Clause |
| streamlit | 1.58.0 | Apache-2.0 |
| striprtf | 0.0.33 | BSD-3-Clause |
| tenacity | 9.1.4 | Apache Software License |
| toml | 0.10.2 | MIT License |
| typing_extensions | 4.15.0 | PSF-2.0 |
| typing-inspection | 0.4.2 | MIT |
| tzdata | 2026.2 | Apache-2.0 |
| urllib3 | 2.7.0 | MIT |
| uvicorn | 0.48.0 | BSD-3-Clause |
| watchdog | 6.0.0 | Apache Software License |
| websockets | 16.0 | BSD-3-Clause |
| xlrd | 2.0.2 | BSD License |
| yarl | 1.24.2 | Apache-2.0 |

## HEIC image support: freely copyable components

To read HEIC photos, the Windows package includes the `pillow_heif` binary
package. That package bundles codec libraries which are free software, and the
binary package as a whole is distributed under the GPL, version 2:

| Library | Version | License | Source code |
|---|---|---|---|
| libheif | 1.23.6 | LGPL-3.0 | https://github.com/strukturag/libheif/tree/v1.23.6 |
| libde265 | 1.1.3 | LGPL-3.0 | https://github.com/strukturag/libde265/tree/v1.1.3 |
| x265 | 4.3 | GPL-2.0 | https://github.com/Multicorewareinc/x265/tree/4.3 |
| MinGW-w64 runtime (libgcc, libstdc++, libwinpthread) | as bundled | GPL-3.0 with GCC exception, MIT, BSD | https://sourceforge.net/p/mingw-w64/mingw-w64/ |

**You may copy, modify and redistribute these libraries freely, under their own
licenses.** The restrictions of the School Schedule AI license do not apply to
them. Their full license texts ship inside the package, in
`runtime/.python/Lib/site-packages/pillow_heif-*.dist-info/licenses/`.

**Μπορείτε να αντιγράφετε, να τροποποιείτε και να αναδιανέμετε ελεύθερα αυτές
τις βιβλιοθήκες, σύμφωνα με τις δικές τους άδειες.** Οι περιορισμοί της άδειας
του School Schedule AI δεν ισχύουν γι' αυτές. Τα πλήρη κείμενα των αδειών τους
βρίσκονται μέσα στο πακέτο, στον φάκελο
`runtime/.python/Lib/site-packages/pillow_heif-*.dist-info/licenses/`.

## Optional external FET / Προαιρετικό εξωτερικό FET

[FET](https://lalescu.ro/liviu/fet/) by Liviu Lalescu and Volker Dirr is
licensed under the [GNU Affero General Public License, version 3](https://opensource.org/license/agpl-3-0).
FET is installed separately and is not included in this package. School Schedule AI
can run `fet-cl.exe` as a separate local process and exchange XML files with it.

Το [FET](https://lalescu.ro/liviu/fet/) των Liviu Lalescu και Volker Dirr
διατίθεται με την [GNU AGPLv3](https://opensource.org/license/agpl-3-0).
Το FET εγκαθίσταται χωριστά και δεν περιλαμβάνεται στο πακέτο.
Το School Schedule AI μπορεί να εκτελέσει το `fet-cl.exe` ως ξεχωριστή
τοπική διεργασία και να ανταλλάξει μαζί του αρχεία XML.

[Official FET download / Επίσημη λήψη FET](https://lalescu.ro/liviu/fet/download.html)
